"""Stage 4, approval: a person looks at the contact sheet and approves or rejects the batch.

An approval moves the pictures to approved/<slug>/<batch>/ and writes approval.json (approval id,
batch id, time, who approved, and a checksum of every file). Packaging refuses a batch without that
record. A rejection moves the pictures to rejected/ with its reason, and can add terms to the
account's lint so the template is stopped next time.

Only the command line's approve command calls approve(), and it runs only for a person at a terminal.
"""
import secrets
import shutil

from ..core import SetError
from . import batches, filters, lint
from .workspace import read_json, sha256_of, write_json


def awaiting(studio):
    """[(slug, batch, filter record)] of the batches that stand before review, held ones included."""
    out = []
    base = studio.root / "raw"
    if base.is_dir():
        for path in sorted(base.glob("*/*/filter.json")):
            result = read_json(path)
            if result["state"] in ("passed", "held"):
                out.append((result["account"], result["batch"], result))
    return out


def reviewable(studio, slug, batch):
    """The batch record and filter record of a batch a person may decide on now."""
    raw = studio.stage_dir("raw", slug, batch)
    if not (raw / "batch.json").exists():
        stage = batches.load(studio, slug, batch)[0]
        raise SetError(f"batch {slug}/{batch} is not before review (it is in {stage})")
    if not (raw / "filter.json").exists():
        raise SetError(f"batch {slug}/{batch} has not been through the filters: run filter {slug} {batch}")
    return read_json(raw / "batch.json"), read_json(raw / "filter.json")


def pick_names(record, kept, drop):
    """The kept pictures a reviewer names by number or name."""
    by = {}
    for job in batches.deliverables(record):
        if job["name"] in kept:
            by[job["name"]] = job
            by[job["id"]] = job
            by[str(int(job["id"]))] = job
    unknown = [d for d in drop if d not in by]
    if unknown:
        raise SetError(f"not pictures of this batch's review: {', '.join(unknown)}")
    return {by[d]["name"] for d in drop}


def approve(studio, slug, batch, by, drop=(), reason="", incomplete=False):
    """Approve what the filters kept, minus the pictures the reviewer drops. Returns the approval record.
    A story or sequence that lost pictures is approved only with incomplete=True; a voiced work never."""
    by = str(by or "").strip()
    if not by:
        raise SetError("an approval names who approved")
    studio.load_account(slug)  # an account whose config is refused cannot approve anything
    record, result = reviewable(studio, slug, batch)
    if result["state"] == "held":
        raise SetError(f"batch {slug}/{batch} is held by the filters and cannot be approved: {result['held_reason']}")
    if result["state"] != "passed":
        raise SetError(f"batch {slug}/{batch} has nothing to approve (filters: {result['state']})")
    dropped = pick_names(record, result["kept"], [str(d).strip() for d in drop if str(d).strip()])
    jobs = [j for j in batches.deliverables(record) if j["name"] in result["kept"]]
    keep = [j for j in jobs if j["name"] not in dropped]
    if not keep:
        raise SetError("that drops every picture: reject the batch instead")
    if dropped and not str(reason).strip():
        raise SetError("dropping pictures needs a reason")
    whole = result["complete"] and not dropped
    if not whole and record["kind"] in ("story", "sequence", "voiced") and not (incomplete and record["kind"] != "voiced"):
        raise SetError(f"this {record['kind']} would go out with pictures missing: run redo {slug} {batch} to make them again"
                       + ("" if record["kind"] == "voiced" else ", or approve with --incomplete"))
    target = studio.stage_dir("approved", slug, batch)
    target.mkdir(parents=True, exist_ok=True)
    for job in jobs:
        if job["name"] in dropped:
            filters.reject_file(studio, record, job, f"review: {reason}", "review", by)
    files = []
    for job in keep:
        src = batches.picture(studio, record, job)
        dst = target / src.name
        shutil.move(str(src), str(dst))
        files.append({"name": job["name"], "file": dst.name, "sha256": sha256_of(dst), "text": job.get("text", ""),
                      "hash": result["scores"].get(job["name"], {}).get("hash")})
    now = studio.now()
    approval = {
        "approval_id": f"apr-{now:%Y%m%d}-{secrets.token_hex(4)}", "account": slug, "batch": batch,
        "time": now.isoformat(timespec="seconds"), "approved_by": by, "files": files,
        "dropped": sorted(dropped), "drop_reason": str(reason).strip() or None,
        "complete": whole,
        "template": record["template"], "model": record["model"],
    }
    record["state"] = "approved"
    write_json(target / "batch.json", record)
    write_json(target / "filter.json", result)  # what the filters found stays with the batch
    write_json(target / "approval.json", approval)
    shutil.rmtree(studio.stage_dir("raw", slug, batch), ignore_errors=True)
    studio.log("approvals", event="approved", account=slug, batch=batch, approval_id=approval["approval_id"],
               by=by, files=len(files), dropped=len(dropped))
    return approval


def reject(studio, slug, batch, by, reason, block=()):
    """Reject the whole batch. block lists terms the account's lint refuses from now on."""
    if not str(reason or "").strip():
        raise SetError("a rejection needs a reason")
    record, result = reviewable(studio, slug, batch)
    for job in batches.deliverables(record):
        if job["name"] in result["kept"]:
            filters.reject_file(studio, record, job, f"review: {reason}", "review", by)
    folder = studio.stage_dir("rejected", slug, batch)
    record["state"] = "rejected"
    write_json(folder / "batch.json", record)
    write_json(folder / "filter.json", result)
    for term in block:
        lint.add_term(studio, slug, term, reason, studio.now().date().isoformat())
    shutil.rmtree(studio.stage_dir("raw", slug, batch), ignore_errors=True)
    studio.log("approvals", event="rejected", account=slug, batch=batch, by=by, reason=reason, blocked=list(block))


def redo(studio, slug, batch):
    """Send the pictures the filters rejected back to the queue with new seeds. In a sequence every
    later step is made again too, since each starts from the one before. Returns how many jobs."""
    record, result = reviewable(studio, slug, batch)
    names = {r["name"] for r in result["rejected"]}
    if not names:
        raise SetError("the filters rejected nothing in this batch")
    again, hit = [], False
    for job in record["jobs"]:
        hit = hit or job["name"] in names
        if job["name"] in names or (record["kind"] == "sequence" and hit):
            again.append(job)
    raw = studio.stage_dir("raw", slug, batch)
    for job in again:
        old = batches.picture(studio, record, job)
        if old.exists():
            old.unlink()
        job.update(state="pending", seed=job["seed"] + 1000, attempts=0)
        job.pop("file", None)
    record["state"] = "queued"
    batches.save_queued(studio, record)
    for name in ("batch.json", "filter.json"):
        (raw / name).unlink(missing_ok=True)
    shutil.rmtree(raw / "review", ignore_errors=True)
    studio.log("scheduler", event="redo", account=slug, batch=batch, jobs=[j["id"] for j in again])
    return len(again)
