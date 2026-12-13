"""Stages 5 and 6: package an approved batch for its platforms, and record what was posted.

Packaging takes a batch only with its approval record, and only if every file still is the file
that was approved. A package holds the pictures in order, the story text, one folder per platform
with its caption, AI label and what that platform asks for, and metadata.json, which ties the post
to its batch, approval, template version and model version.

Posting itself is done by hand (or by an uploader added later): `due` lists what is ready and whether
the account's posting window is open, `posted` writes posted/<slug>/<post>.json.
"""
import shutil
import zipfile

from ..core import SetError, check_name
from . import episode as episodes
from . import voice as voices
from .workspace import PLATFORMS, in_window, read_json, sha256_of, write_json

# Public platforms: they get the previews and the public cut; the full set goes to the paid platforms.
PREVIEW_PLATFORMS = ("x", "pixiv", "youtube", "instagram", "tiktok")
ORDERED = ("story", "sequence")  # kinds whose pictures are read in order: their clips are joined into an episode
# What each platform asks of a post (the playbook's platform rules). Shown in the package as a checklist.
CHECKLIST = {
    "patreon": ["18+ page; explicit work stays behind the paywall", "illustrated or animated AI only: no photoreal people"],
    "subscribestar": ["no fictional incest, feral or gore themes (processor rules, March 2026)"],
    "dlsite": ["submit to the AI section with the AI disclosure", "at most 2 fully-AI works per circle per month, shared with any other AI release of the circle",
               "no photoreal or real-person lookalikes", "allow for DLsite's review before the release date"],
    "pixiv": ["set the AI-generated flag on the work", "set the age rating that fits the pictures"],
    "x": ["mark the media as sensitive (content warning)", "never in the avatar, header or live video"],
    "fanvue": ["AI label in bio, caption or watermark; never claim to be real", "no copyrighted characters; characters clearly adult"],
    "youtube": ["the public cut only: no nudity or sexual content", "set the AI use (altered or synthetic content) disclosure if a viewer could take the video for real",
                "link no adult page from the video or the channel"],
    "instagram": ["the public cut only: no nudity or sexual content", "turn on the made-with-AI label: unlabelled realistic AI posts are not recommended to new viewers",
                  "link no adult page from the post or the profile"],
    "tiktok": ["the public cut only: no nudity or sexual content", "turn on the AI-generated label: unlabelled realistic AI content can be removed",
               "link no adult page from the video or the profile"],
}


def cut(path, clips, files):
    """Join clips, given as [(number, file, story text)], into one video at path, with subtitles beside
    it when any clip has text. Adds what it made to files and returns the paths."""
    lengths = episodes.join([c[1] for c in clips], path)
    made = [path]
    files.append({"file": path.name, "sha256": sha256_of(path), "seconds": round(sum(lengths), 1), "clips": [c[0] for c in clips]})
    text = episodes.subtitles([c[2] for c in clips], lengths)
    if text:
        sub = path.with_suffix(".srt")
        sub.write_text(text, encoding="utf-8")
        made.append(sub)
        files.append({"file": sub.name, "sha256": sha256_of(sub)})
    return made


def package(studio, slug, batch, post=None):
    """Build packaged/<slug>/<post>/ from an approved batch. Returns (folder, metadata)."""
    reason = studio.paused(slug)
    if reason:
        raise SetError(f"packaging is stopped: {reason}")
    acc = studio.load_account(slug)
    approved = studio.stage_dir("approved", slug, batch)
    if not (approved / "approval.json").exists():
        raise SetError(f"batch {slug}/{batch} has no approval record: only an approved batch is packaged")
    approval, record = read_json(approved / "approval.json"), read_json(approved / "batch.json")
    if not approval.get("approval_id") or not approval.get("approved_by") or approval.get("batch") != batch:
        raise SetError(f"the approval record of {slug}/{batch} is incomplete: the batch needs a new review")
    for f in approval["files"]:
        path = approved / f["file"]
        if not path.exists() or sha256_of(path) != f["sha256"]:
            raise SetError(f"{f['file']} is missing or is no longer the file that was approved: the batch needs a new review")
    if record["kind"] == "voiced" and not approval.get("complete"):
        raise SetError("a voiced work needs every scene's picture: this approval lacks some")
    post = check_name("a post name", post or batch)
    folder = studio.stage_dir("packaged", slug, post)
    if folder.exists():
        raise SetError(f"{folder} exists: choose another post name, or delete that package first")
    try:
        meta = build(studio, acc, record, approval, approved, folder, post)
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    studio.log("posting", event="packaged", account=slug, post=post, batch=batch, approval_id=approval["approval_id"])
    return folder, meta


def build(studio, acc, record, approval, approved, folder, post):
    from PIL import Image
    images = folder / "images"
    images.mkdir(parents=True)
    by_name = {j["name"]: j for j in record["jobs"]}
    files, numbered = [], {}
    for n, f in enumerate(approval["files"], start=1):
        ext = f["file"].rsplit(".", 1)[-1]
        dst = images / f"{n:02d}.{ext}"
        shutil.copy2(approved / f["file"], dst)
        files.append({"file": f"images/{dst.name}", "sha256": f["sha256"], "from": f["file"]})
        numbered[f["name"]] = dst
    texts = [(n, f.get("text", "")) for n, f in enumerate(approval["files"], start=1) if f.get("text")]
    if texts:
        (folder / "text.txt").write_text("\n\n".join(f"{n:02d}. {t}" for n, t in texts) + "\n", encoding="utf-8")
    wanted = [n for n in record.get("previews") or [] if 1 <= n <= len(approval["files"])]
    paid, public = [], []  # finished videos: for the paid platforms, and the cut the public platforms get
    if record["kind"] == "voiced":
        work = folder / "work.mp4"
        voice = (studio.settings()["tts"]["voices"] or {}).get(record.get("voice", "default"))
        if not voice:
            raise SetError(f'voice "{record.get("voice", "default")}" is not under tts.voices in studio.yaml')
        scenes = []
        for f in approval["files"]:
            sounds = []
            for i, line in enumerate(by_name[f["name"]].get("lines") or [], start=1):
                sounds.append(voices.speak(line, folder / "voice" / f"{f['name']}-{i:02d}.wav", voice))
            scenes.append((numbered[f["name"]], sounds))
        seconds = voices.assemble(scenes, work)
        files.append({"file": "work.mp4", "sha256": sha256_of(work), "seconds": round(seconds, 1), "voice": voice})
        paid = [work]
    elif record["kind"] == "clips" and record.get("from_kind") in ORDERED:
        # The clips of a story are one episode: all of them for the paid platforms, and the ones the
        # template lists under "previews" as the public cut.
        clips = [(n, numbered[f["name"]], f.get("text", "")) for n, f in enumerate(approval["files"], start=1)
                 if f["file"].endswith(".mp4")]
        if clips:
            paid = cut(folder / "episode.mp4", clips, files)
            shown = [c for c in clips if c[0] in wanted]
            if shown:
                public = cut(folder / "public.mp4", shown, files)
    platforms = {}
    for p in acc["platforms"]:
        out = folder / p
        out.mkdir()
        label = acc["labels"][p]
        caption = record["captions"].get(p, "")
        (out / "caption.txt").write_text((caption + "\n\n" if caption else "") + label + "\n", encoding="utf-8")
        (out / "checklist.txt").write_text("\n".join(
            [f"[ ] the post carries the AI label: {label}"] + [f"[ ] {line}" for line in CHECKLIST.get(p, [])]) + "\n", encoding="utf-8")
        made = ["caption.txt", "checklist.txt"]
        if p in PREVIEW_PLATFORMS:
            for n in wanted:
                src = images / f"{n:02d}.png"
                if src.exists():
                    with Image.open(src) as im:
                        im = im.convert("RGB")
                        im.thumbnail((1280, 1280), Image.LANCZOS)
                        im.save(out / f"preview-{n:02d}.jpg", quality=90)
                    made.append(f"preview-{n:02d}.jpg")
            for src in public:
                shutil.copy2(src, out / src.name)
                made.append(src.name)
        elif paid:
            for src in paid:
                shutil.copy2(src, out / src.name)
                made.append(src.name)
        else:
            with zipfile.ZipFile(out / f"{post}.zip", "w", zipfile.ZIP_STORED) as z:
                for src in sorted(images.iterdir()):
                    z.write(src, src.name)
                if texts:
                    z.write(folder / "text.txt", "text.txt")
            made.append(f"{post}.zip")
        platforms[p] = {"label": label, "files": made}
    meta = {
        "account": acc["slug"], "post": post, "batch": record["batch"], "kind": record["kind"], "title": record["title"],
        "approval_id": approval["approval_id"], "approved_by": approval["approved_by"], "approved_time": approval["time"],
        "template": record["template"], "model": record["model"], "platforms": platforms, "files": files,
        "packaged": studio.now().isoformat(timespec="seconds"),
    }
    write_json(folder / "metadata.json", meta)
    return meta


def packages(studio):
    base = studio.root / "packaged"
    return [read_json(p) for p in sorted(base.glob("*/*/metadata.json"))] if base.is_dir() else []


def posted_record(studio, slug, post):
    return read_json(studio.stage_dir("posted", slug) / f"{post}.json", {})


def due(studio):
    """[{account, post, platform, window_open, note}]: packaged, not yet recorded as posted."""
    reason = studio.paused()
    if reason:
        raise SetError(f"posting is stopped: {reason}")
    now, out = studio.now(), []
    for meta in packages(studio):
        slug = meta["account"]
        if studio.paused(slug):
            continue
        acc = studio.load_account(slug)
        done = {p["platform"] for p in posted_record(studio, slug, meta["post"]).get("posts", [])}
        states = [in_window(w, now) for w in acc["posting_windows"]]
        for platform in meta["platforms"]:
            if platform not in done:
                out.append({"account": slug, "post": meta["post"], "platform": platform,
                            "window_open": any(s[0] for s in states), "windows": acc["posting_windows"],
                            "note": next((s[1] for s in states if s[1]), None)})
    return out


def month_count(studio, platform, month):
    """Posts recorded on a platform in a month (YYYY-MM), over all accounts."""
    base = studio.root / "posted"
    n = 0
    if base.is_dir():
        for path in base.glob("*/*.json"):
            n += sum(1 for p in read_json(path).get("posts", []) if p["platform"] == platform and p["time"][:7] == month)
    return n


def mark_posted(studio, slug, post, platform, url, when=None):
    """Record one post: platform, URL, time, batch id and approval id."""
    folder = studio.stage_dir("packaged", slug, post)
    if not (folder / "metadata.json").exists():
        raise SetError(f"there is no package {slug}/{post}: only packaged, approved work is recorded as posted")
    meta = read_json(folder / "metadata.json")
    if not meta.get("approval_id"):
        raise SetError(f"package {slug}/{post} carries no approval id")
    if platform not in meta["platforms"]:
        raise SetError(f"package {slug}/{post} was made for {', '.join(meta['platforms'])}, not {platform}")
    if not str(url).startswith(("http://", "https://")):
        raise SetError("the URL of the post starts with http:// or https://")
    when = when or studio.now().isoformat(timespec="seconds")
    limit = PLATFORMS.get(platform, {}).get("monthly_limit")
    if limit and month_count(studio, platform, when[:7]) >= limit:
        raise SetError(f"{platform} takes {limit} fully-AI works per circle per month, and {limit} are recorded for {when[:7]}")
    record = posted_record(studio, slug, post) or {
        "account": slug, "post": post, "batch": meta["batch"], "approval_id": meta["approval_id"],
        "template": meta["template"], "model": meta["model"], "posts": []}
    if any(p["platform"] == platform for p in record["posts"]):
        raise SetError(f"{slug}/{post} is already recorded as posted on {platform}")
    record["posts"].append({"platform": platform, "url": url, "time": when, "label": meta["platforms"][platform]["label"]})
    write_json(studio.stage_dir("posted", slug) / f"{post}.json", record)
    studio.log("posting", event="posted", account=slug, post=post, platform=platform, url=url,
               batch=meta["batch"], approval_id=meta["approval_id"], while_paused=bool(studio.paused(slug)))
    return record
