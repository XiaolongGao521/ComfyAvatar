"""Batch records: one JSON file that follows a batch from the queue to the approved folder.

    queue/<slug>/<batch>.json            while jobs are pending
    raw/<slug>/<batch>/batch.json        once every picture is made
    approved/<slug>/<batch>/batch.json   a copy, beside the approval record
"""
import re
from datetime import date

from ..core import SetError, check_name
from . import templates
from .workspace import read_json, write_json

STAGES = ("queue", "raw", "rejected", "approved", "packaged")


def job_class(job):
    """What the scheduler counts a job as: still, clip or train."""
    return job["kind"] if job["kind"] in ("clip", "train") else "still"


def deliverables(record):
    """The jobs whose pictures are the batch's output (not the parts a composite is built from)."""
    return [j for j in record["jobs"] if not j.get("part")]


def exists(studio, slug, batch):
    return studio.queue_file(slug, batch).exists() or any(
        studio.stage_dir(stage, slug, batch).exists() for stage in STAGES[1:])


def new_name(studio, slug, stem):
    base = f"{studio.now():%Y%m%d}-{stem}"
    name, n = base, 1
    while exists(studio, slug, name):
        n += 1
        name = f"{base}-{n}"
    return name


def plan(studio, slug, template, batch=None, count=None, deadline=None, seed=None, save=True):
    """Stage 1: turn a template into a queued batch. Returns the record."""
    acc = studio.load_account(slug)
    fields, jobs = templates.build(studio, acc, template, count, seed)
    if batch:
        check_name("a batch name", batch)
        if exists(studio, slug, batch):
            raise SetError(f'account {slug} already has a batch "{batch}"')
    else:
        batch = new_name(studio, slug, template)
    if deadline:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(deadline)):
            raise SetError("a deadline is a date: YYYY-MM-DD")
        date.fromisoformat(deadline)
    record = {
        "account": slug, "batch": batch, "state": "queued", "created": studio.now().isoformat(timespec="seconds"),
        "deadline": deadline or None, "platforms": acc["platforms"], "labels": acc["labels"], **fields, "jobs": jobs,
    }
    if save:
        write_json(studio.queue_file(slug, batch), record)
        studio.log("scheduler", event="queued", account=slug, batch=batch, jobs=len(jobs), template=fields["template"])
    return record


def plan_clips(studio, slug, batch, only=None, profile=None, motion=None):
    """Queue one video clip per approved picture of a batch (or those named in only). Clips start from
    approved pictures only, and come back through the filters and the review as a batch of their own."""
    from .. import video
    from . import lint
    acc = studio.load_account(slug)
    approved = studio.stage_dir("approved", slug, batch)
    if not (approved / "approval.json").exists():
        raise SetError(f"batch {slug}/{batch} is not approved: clips are made from approved pictures only")
    approval, source = read_json(approved / "approval.json"), read_json(approved / "batch.json")
    profile = profile or studio.settings()["scheduler"].get("video_profile") or (studio.cfg.get("video") or {}).get("profile")
    video.profile_of(studio.cfg, profile)
    by_name = {j["name"]: j for j in source["jobs"]}
    wanted = {w.strip().lstrip("0") for w in only.split(",") if w.strip()} if only else None
    jobs, texts, previews = [], [], []
    for number, f in enumerate(approval["files"], start=1):
        if not f["file"].endswith(".png") or (wanted is not None and f["name"].lstrip("0") not in wanted):
            continue
        if number in (source.get("previews") or []):
            previews.append(len(jobs) + 1)  # a public picture gives a public clip
        job = by_name[f["name"]]
        prompt = str(motion or job.get("motion") or "").strip()
        if not prompt:
            raise SetError(f'picture {f["name"]} has no "motion" in its template: pass --motion, or add one')
        texts.append((f"motion of {f['name']}", prompt))
        n = len(jobs) + 1
        jobs.append({"id": f"{n:03d}", "name": f"{f['name']}-clip", "kind": "clip", "prompt": prompt, "seed": job["seed"],
                     "source": str(approved / f["file"]), "profile": profile, "text": job.get("text", ""), "state": "pending"})
    if not jobs:
        raise SetError("no approved pictures match")
    lint.check(texts, lint.account_terms(studio, acc))
    name = new_name(studio, slug, f"{batch}-clips") if exists(studio, slug, f"{batch}-clips") else f"{batch}-clips"
    record = {
        "account": slug, "batch": name, "state": "queued", "created": studio.now().isoformat(timespec="seconds"),
        "deadline": None, "platforms": acc["platforms"], "labels": acc["labels"], "kind": "clips", "title": source["title"],
        "captions": source["captions"], "previews": previews, "template": source["template"],
        "model": dict(source["model"], video_profile=profile), "from_batch": batch, "from_kind": source["kind"],
        "from_approval": approval["approval_id"],
        "jobs": jobs,
    }
    write_json(studio.queue_file(slug, name), record)
    studio.log("scheduler", event="queued", account=slug, batch=name, jobs=len(jobs), template=record["template"])
    return record


def queued(studio):
    """Every batch in the queue, oldest first."""
    base = studio.root / "queue"
    out = []
    if base.is_dir():
        for path in sorted(base.glob("*/*.json")):
            out.append(read_json(path))
    return sorted(out, key=lambda r: r.get("created", ""))


def save_queued(studio, record):
    write_json(studio.queue_file(record["account"], record["batch"]), record)


def load(studio, slug, batch):
    """(stage, record) of a batch wherever it stands now."""
    path = studio.queue_file(slug, batch)
    if path.exists():
        return "queue", read_json(path)
    for stage in ("approved", "raw", "rejected"):
        path = studio.stage_dir(stage, slug, batch) / "batch.json"
        if path.exists():
            return stage, read_json(path)
    raise SetError(f'account {slug} has no batch "{batch}"')


def picture(studio, record, job, stage="raw"):
    """Where a job's finished picture (or clip) is kept."""
    folder = studio.stage_dir(stage, record["account"], record["batch"])
    if job.get("part"):
        folder = folder / "parts"
    return folder / (job.get("file") or f"{job['name']}.png")


def requeue(studio, slug=None):
    """Failed jobs go back to pending, unchanged. Returns how many."""
    n = 0
    for record in queued(studio):
        if slug and record["account"] != slug:
            continue
        changed = False
        for job in record["jobs"]:
            if job["state"] == "failed":
                job.update(state="pending", attempts=0)
                job.pop("error", None)
                n += 1
                changed = True
        if changed:
            record["state"] = "queued"
            save_queued(studio, record)
            studio.log("scheduler", event="requeued", account=record["account"], batch=record["batch"])
    return n
