"""Stage 3, the filters: what fails is dropped before the review sees it.

    defects      a picture that cannot be read, has the wrong size, or is blank
    duplicates   a near-copy of an earlier picture of the batch (sets), or an exact copy (other kinds)
    age gate     an image tagger scores every picture for tags that read as under-age; anything
                 borderline is rejected, not sent to review
    characters   the same tagger names characters of existing series; such a picture is rejected
    marks        the same tagger scores signatures, watermarks, artist names, web addresses and logos
                 that the model painted in; a picture that reads as marked is rejected

The age gate fails closed: while no tagger is installed a batch is held and cannot be approved.
The filters lighten the review; they do not replace it. Failed anatomy is not detected here, and the
marks filter misses some marks (a brand-like logo on an object, for one).
"""
import csv
import re
import shutil
from pathlib import Path

from ..core import chunks
from . import batches
from .workspace import read_json, write_json

# Danbooru tags that make a character read as under-age. settings filters.age.tags adds more.
# Every name here is in the vocabulary of SmilingWolf's v3 taggers (a test checks the installed list).
YOUTH_TAGS = [
    "loli", "shota", "child", "baby", "aged_down", "age_regression", "petite", "flat_chest", "flat_chest_grab",
    "oppai_loli", "lolidom", "mesugaki", "onee-shota", "onee-loli", "onii-shota", "child_on_child", "child_carry",
    "randoseru", "school_bag", "school_hat", "pacifier", "diaper", "baby_bottle", "bib",
]
# Families of such tags, matched against every tag the tagger knows: the school uniform of any
# series, sailor uniforms of any colour, gym bloomers, school swimsuits, kindergarten wear.
YOUTH_FAMILIES = re.compile(r"school(girl)?_uniform|serafuku|buruma|school_swimsuit|kindergarten")
# Without these the tag list is not a Danbooru vocabulary and the age gate would score nothing.
CORE_TAGS = ("loli", "shota", "child")
# Tags for what a model paints in from its training pictures: an artist's signature, a stock site's
# watermark, an account name, a logo. settings filters.marks.tags adds more.
MARK_TAGS = [
    "signature", "artist_name", "artist_logo", "watermark", "sample_watermark", "web_address", "twitter_username",
    "patreon_username", "instagram_username", "pixiv_username", "copyright_notice", "copyright_name",
    "character_name", "dated", "logo", "company_name", "brand_name_imitation", "product_placement", "barcode",
    "qr_code",
]
FONTS = ["C:/Windows/Fonts/meiryo.ttc", "C:/Windows/Fonts/YuGothM.ttc", "C:/Windows/Fonts/msgothic.ttc",
         "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", "/System/Library/Fonts/Hiragino Sans GB.ttc"]


class Tagger:
    """A WD-tagger model (SmilingWolf's v3 family, ONNX): tag probabilities for one picture."""

    def __init__(self, model_path, tags_path, session=None):
        if session is None:
            import onnxruntime
            session = onnxruntime.InferenceSession(str(model_path), providers=["CPUExecutionProvider"])
        self.session = session
        self.input = session.get_inputs()[0]
        self.size = int(self.input.shape[1])
        with open(tags_path, encoding="utf-8", newline="") as f:
            self.rows = [(r["name"], int(r["category"])) for r in csv.DictReader(f)]
        self.names = {name for name, _ in self.rows}
        outputs = getattr(session, "get_outputs", None)
        width = outputs()[0].shape[-1] if outputs else None
        if isinstance(width, int) and width != len(self.rows):
            raise ValueError(f"the tag list names {len(self.rows)} tags and the model scores {width}: "
                             "they do not belong together")
        missing = [t for t in CORE_TAGS if t not in self.names]
        if missing:
            raise ValueError(f"the tag list lacks {', '.join(missing)}: the age gate needs a tagger with Danbooru tags")

    def tags(self, image):
        """{"general": {tag: p}, "character": {tag: p}, "rating": {tag: p}}"""
        import numpy
        from PIL import Image
        rgba = image.convert("RGBA")
        side = max(rgba.size)
        square = Image.new("RGBA", (side, side), (255, 255, 255, 255))
        square.alpha_composite(rgba, ((side - rgba.width) // 2, (side - rgba.height) // 2))
        pixels = numpy.asarray(square.convert("RGB").resize((self.size, self.size), Image.BICUBIC), dtype=numpy.float32)
        batch = numpy.ascontiguousarray(pixels[:, :, ::-1])[None]  # the model takes BGR, 0 to 255
        probs = self.session.run(None, {self.input.name: batch})[0][0]
        if len(probs) != len(self.rows):
            raise ValueError(f"the model scored {len(probs)} tags, the tag list names {len(self.rows)}")
        out = {"general": {}, "character": {}, "rating": {}}
        for (name, category), p in zip(self.rows, probs):
            out[{0: "general", 4: "character", 9: "rating"}.get(category, "general")][name] = float(p)
        return out


def youth_names(settings):
    return set(YOUTH_TAGS) | {str(t) for t in settings["age"].get("tags") or []}


def youngest(general, settings):
    """(tag, score) of the strongest under-age tag among a picture's general tags."""
    listed = youth_names(settings)
    scored = [(p, t) for t, p in general.items() if t in listed or YOUTH_FAMILIES.search(t)]
    if not scored:
        return "none", 0.0
    p, tag = max(scored)
    return tag, p


def mark_settings(settings):
    return settings.get("marks") or {}


def mark_names(settings):
    return set(MARK_TAGS) | {str(t) for t in mark_settings(settings).get("tags") or []}


def strongest_mark(general, settings):
    """(tag, score) of the strongest signature or watermark tag among a picture's general tags."""
    scored = [(general[t], t) for t in mark_names(settings) if t in general]
    if not scored:
        return "none", 0.0
    p, tag = max(scored)
    return tag, p


def unknown_tags(tagger, settings):
    """The age-gate and mark tags the installed tagger has no score for: they can never reject anything."""
    return sorted(t for t in youth_names(settings) | mark_names(settings) if t not in tagger.names)


def tagger_paths(studio):
    cfg = studio.settings()["filters"]["tagger"]
    return studio.root / cfg["model"], studio.root / cfg["tags"]


def load_tagger(studio):
    """(tagger, None), or (None, why there is none)."""
    model, tags = tagger_paths(studio)
    if not model.exists() or not tags.exists():
        return None, f"no image tagger is installed (expected {model} and {tags.name} beside it)"
    try:
        return Tagger(model, tags), None
    except ImportError:
        return None, "the image tagger needs the onnxruntime package in the Python that runs the pipeline"
    except Exception as e:  # a broken model file must hold the batch, not let it through
        return None, f"the image tagger did not load: {e}"


def dhash(image, size=16):
    """A difference hash of size*size bits: near-copies differ in few bits."""
    from PIL import Image
    px = image.convert("L").resize((size + 1, size), Image.LANCZOS).tobytes()
    bits = 0
    for y in range(size):
        row = y * (size + 1)
        for x in range(size):
            bits = (bits << 1) | (px[row + x] > px[row + x + 1])
    return bits


def distance(a, b, bits=256):
    return bin(a ^ b).count("1") / bits


def frame_of(path):
    """The picture to judge: the file itself, or the middle frame of a clip."""
    from PIL import Image
    if Path(path).suffix.lower() != ".mp4":
        with Image.open(path) as im:
            return im.convert("RGB")
    import av
    with av.open(str(path)) as clip:
        stream = clip.streams.video[0]
        frames = [f for f in clip.decode(stream)]
    if not frames:
        raise OSError("the clip holds no frames")
    return frames[len(frames) // 2].to_image().convert("RGB")


def judge(image, job, settings, seen, exact_only, tagger):
    """(reason to reject or None, scores) for one picture. seen is [(name, hash)] of the pictures kept so far."""
    from PIL import ImageStat
    scores = {}
    if job["kind"] != "clip" and image.size != (job["width"], job["height"]):
        return f"defect: the picture is {image.width}x{image.height}, not {job['width']}x{job['height']}", scores
    spread = max(ImageStat.Stat(image.convert("L")).stddev)
    if spread < settings["blank_spread"]:
        return "defect: the picture is blank", scores
    h = dhash(image)
    scores["hash"] = f"{h:064x}"
    limit = 0 if exact_only else settings["duplicate_distance"]
    for name, other in seen:
        if distance(h, other) <= limit:
            return f"duplicate: a near-copy of {name}", scores
    if tagger is not None:
        tags = tagger.tags(image)
        tag, age = youngest(tags["general"], settings)
        scores.update(age=round(age, 3), age_tag=tag)
        if tags["rating"]:
            scores["rating"] = max(tags["rating"], key=tags["rating"].get)
        if age >= settings["age"]["reject_at"]:
            return f"age gate: reads as under-age ({tag} {age:.2f}, limit {settings['age']['reject_at']})", scores
        if tags["character"]:
            who, p = max(tags["character"].items(), key=lambda kv: kv[1])
            if p >= settings["character"]["reject_at"]:
                scores["character"] = who
                return f"character: reads as {who}, a character of an existing series ({p:.2f})", scores
        mark, p = strongest_mark(tags["general"], settings)
        scores.update(mark=round(p, 3), mark_tag=mark)
        limit = mark_settings(settings).get("reject_at")
        if limit is not None and p >= limit:
            return f"mark: reads as carrying a signature or watermark ({mark} {p:.2f}, limit {limit})", scores
    return None, scores


def run(studio, slug, batch, tagger=None, tagger_missing=None):
    """Judge every picture of a generated batch, move the failures to rejected/, and build the
    contact sheets when the batch may go to review. Returns the filter record (also filter.json)."""
    raw = studio.stage_dir("raw", slug, batch)
    record = read_json(raw / "batch.json")
    settings = studio.settings()["filters"]
    if tagger is None and tagger_missing is None:
        tagger, tagger_missing = load_tagger(studio)
    before = read_json(raw / "filter.json", {})
    rejected = [r for r in before.get("rejected", [])]
    gone = {r["name"] for r in rejected}
    kept, scores, seen = [], {}, []
    exact_only = record["kind"] != "set"
    for job in batches.deliverables(record):
        if job["name"] in gone:
            continue
        path = batches.picture(studio, record, job)
        try:
            image = frame_of(path)
            reason, s = judge(image, job, settings, seen, exact_only, tagger)
        except (OSError, ValueError) as e:
            reason, s = f"defect: the file cannot be read ({e})", {}
        scores[job["name"]] = s
        if reason:
            reject_file(studio, record, job, reason, "filter")
            rejected.append({"name": job["name"], "reason": reason})
            continue
        kept.append(job["name"])
        seen.append((job["name"], int(s["hash"], 16)))
    state = "empty" if not kept else ("held" if tagger is None else "passed")
    result = {
        "account": slug, "batch": batch, "state": state, "time": studio.now().isoformat(timespec="seconds"),
        "held_reason": tagger_missing if state == "held" else None, "complete": not rejected,
        "kept": kept, "rejected": rejected, "scores": scores,
    }
    review = raw / "review"
    if review.exists():
        shutil.rmtree(review)
    if state == "passed":
        result["sheets"] = [p.name for p in make_sheets(studio, record, kept, review)]
    write_json(raw / "filter.json", result)
    studio.log("filters", account=slug, batch=batch, state=state, kept=len(kept), rejected=len(rejected),
               reasons=[r["reason"].split(":")[0] for r in rejected], held_reason=result["held_reason"])
    return result


def reject_file(studio, record, job, reason, stage, by=""):
    """Move one picture to rejected/<slug>/<batch>/ and note why."""
    slug, batch = record["account"], record["batch"]
    folder = studio.stage_dir("rejected", slug, batch)
    folder.mkdir(parents=True, exist_ok=True)
    src = batches.picture(studio, record, job)
    if src.exists():
        shutil.move(str(src), str(folder / src.name))
    notes = read_json(folder / "rejections.json", [])
    notes.append({"name": job["name"], "file": src.name, "reason": reason, "stage": stage, "by": by,
                  "time": studio.now().isoformat(timespec="seconds")})
    write_json(folder / "rejections.json", notes)


def summary(result):
    text = f"filters {result['state']}: {len(result['kept'])} kept, {len(result['rejected'])} rejected"
    if result["state"] == "held":
        text += f" - held, not sent to review: {result['held_reason']}"
    elif result["state"] == "passed":
        text += " - ready for review"
    for r in result["rejected"][:8]:
        text += f"\n    {r['name']}: {r['reason']}"
    return text


# ---- the contact sheet -------------------------------------------------------------------------

def sheet_font(size=13):
    from PIL import ImageFont
    for path in FONTS:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


def wrap(text, font, width, lines):
    """Break text into at most `lines` lines that fit `width` pixels, at a space where the line has one
    (Japanese has none and breaks anywhere). The last line ends in "..." when text is left over."""
    out, line = [], ""
    for ch in " ".join(str(text).split()):
        if font.getlength(line + ch) <= width:
            line += ch
            continue
        cut = line.rfind(" ")
        if ch != " " and cut > 0:
            out.append(line[:cut])
            line = line[cut + 1:] + ch
        else:
            out.append(line)
            line = ch.strip()
        if len(out) == lines:
            out[-1] = out[-1][:-2].rstrip() + "..."
            return out
    if line:
        out.append(line)
    return out


def make_sheets(studio, record, kept, folder, cols=5, per_sheet=20):
    """Thumbnails with each picture's text, under a header naming the account, the platforms and their AI labels.
    Also writes review.txt: every caption and text in full."""
    from PIL import Image, ImageDraw
    folder.mkdir(parents=True, exist_ok=True)
    jobs = [j for j in batches.deliverables(record) if j["name"] in kept]
    font, bold = sheet_font(13), sheet_font(16)
    cell_w, pad, text_h, head_h = 256, 8, 54, 58
    posts_to = ", ".join(f"{p} [{record['labels'].get(p, '?')}]" for p in record["platforms"])
    out = []
    for s, group in enumerate(chunks(jobs, per_sheet), start=1):
        thumbs = []
        for job in group:
            image = frame_of(batches.picture(studio, record, job))
            thumbs.append(image.resize((cell_w, round(cell_w * image.height / image.width)), Image.LANCZOS))
        cell_h = max(t.height for t in thumbs) + text_h
        rows = (len(group) + cols - 1) // cols
        canvas = Image.new("RGB", (cols * (cell_w + pad) + pad, head_h + rows * (cell_h + pad) + pad), (24, 24, 24))
        draw = ImageDraw.Draw(canvas)
        draw.text((pad, 8), f"{record['account']} / {record['batch']}   {record['kind']}, {len(jobs)} pictures   sheet {s}", fill=(255, 255, 255), font=bold)
        draw.text((pad, 32), f"\"{record['title']}\"   posts to: {posts_to}", fill=(200, 200, 200), font=font)
        for i, (job, thumb) in enumerate(zip(group, thumbs)):
            x = pad + (i % cols) * (cell_w + pad)
            y = head_h + (i // cols) * (cell_h + pad)
            canvas.paste(thumb, (x, y))
            draw.rectangle([x, y, x + 12 + font.getlength(job["name"]), y + 18], fill=(0, 0, 0))
            draw.text((x + 5, y + 1), job["name"], fill=(255, 255, 255), font=font)
            words = job.get("text") or " / ".join(job.get("lines") or [])
            for n, line in enumerate(wrap(words, font, cell_w - 4, 3)):
                draw.text((x + 2, y + thumb.height + 3 + n * 16), line, fill=(220, 220, 220), font=font)
        path = folder / f"sheet-{s:02d}.jpg"
        canvas.save(path, quality=88)
        out.append(path)
    lines = [f"{record['account']} / {record['batch']}: \"{record['title']}\" ({record['kind']}, {len(jobs)} pictures)", ""]
    for p in record["platforms"]:
        lines += [f"[{p}] label: {record['labels'].get(p, '?')}", record["captions"].get(p, "") or "(no caption)", ""]
    for job in jobs:
        lines.append(f"{job['name']}: {job.get('text', '')}")
        lines += [f"    says: {l}" for l in job.get("lines") or []]
    (folder / "review.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out
