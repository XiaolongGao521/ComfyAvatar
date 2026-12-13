"""Stage 2, the GPU scheduler: one worker serves every account's queue, a few jobs at a turn.

Order: batches with a release deadline first (earliest date), then the account furthest behind its
week's quota, then the one served longest ago. An account that has made its day's quota waits for
tomorrow. Video and training run only inside the night window; the first video account always may,
a later one only while every account's stills quota for the day is met. The worker stops on the
kill switch and on low disk, waits while the GPU is too hot, and writes why to logs/scheduler.jsonl.
"""
import os
import shutil
import subprocess
import time
from datetime import date, timedelta
from pathlib import Path

from .. import video
from ..core import SetError, alive, input_dir, output_dir
from . import batches, graphs
from .workspace import in_window, write_json


def gpu_temp():
    """The hottest GPU's temperature in degrees C, or None when nvidia-smi cannot say."""
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=temperature.gpu", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=15)
        return max(int(v) for v in out.stdout.split())
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def free_gb(path):
    return shutil.disk_usage(path).free / 1024 ** 3


def output_counts(rows, now):
    """{(account, class): {"day": n, "week": n}} of finished jobs, from the scheduler log."""
    today = now.date()
    week = today - timedelta(days=6)
    out = {}
    for r in rows:
        if r.get("event") != "job":
            continue
        try:
            day = date.fromisoformat(str(r.get("time", ""))[:10])
        except ValueError:
            continue
        c = out.setdefault((r.get("account"), r.get("cls")), {"day": 0, "week": 0})
        c["day"] += day == today
        c["week"] += week <= day <= today
    return out


def ready_jobs(record, limit):
    """The next jobs of a batch that can run now: up to limit pictures from text that share their
    LoRAs, or one job that starts from pictures already made."""
    done = {j["id"] for j in record["jobs"] if j["state"] == "done"}
    pending = [j for j in record["jobs"] if j["state"] == "pending"]
    for job in pending:
        needs = job.get("after") or []
        needs = [needs] if isinstance(needs, str) else needs
        if any(n not in done for n in needs):
            continue
        if job["kind"] != "still":
            return [job]
        same = [j for j in pending if j["kind"] == "still" and j["loras"] == job["loras"] and j["negative"] == job["negative"]]
        return same[:max(1, limit)]
    return []


def pick(studio, records, counts, now, served):
    """The batch to serve next: (record, account, jobs), or None. skipped collects why batches wait."""
    s = studio.settings()["scheduler"]
    night, _ = in_window(s["night"], now)
    accounts, skipped, options = {}, {}, []
    for slug in studio.accounts():
        try:
            accounts[slug] = studio.load_account(slug)
        except SetError:
            skipped[slug] = "its config is refused (see: check)"
    stills_met = all(counts.get((slug, "still"), {}).get("day", 0) >= acc["quota"]["stills_per_day"] for slug, acc in accounts.items())
    video_order = list(s.get("video_accounts") or [])
    for record in records:
        slug = record["account"]
        acc = accounts.get(slug)
        if acc is None:
            continue
        if studio.paused(slug):
            skipped[slug] = "paused"
            continue
        jobs = ready_jobs(record, s["slice"])
        if not jobs:
            continue
        cls = batches.job_class(jobs[0])
        made = counts.get((slug, cls), {"day": 0, "week": 0})
        if cls == "still":
            per_day = acc["quota"]["stills_per_day"]
        else:
            if not night:
                skipped[slug] = f"{cls} jobs wait for the night window ({s['night']})"
                continue
            if cls == "clip" and (slug not in video_order or (slug != video_order[0] and not stills_met)):
                skipped[slug] = "video is capped: not a video account yet, or stills quotas are not all met"
                continue
            per_day = acc["quota"]["clips_per_day"] if cls == "clip" else made["day"] + 1
        left = per_day - made["day"]
        if left <= 0:
            skipped[slug] = f"the day's {cls} quota ({per_day}) is met"
            continue
        behind = made["week"] / (per_day * 7) if per_day else 1.0
        key = (record.get("deadline") or "9999-99-99", behind, served.get(slug, 0), record.get("created", ""))
        options.append((key, record, acc, jobs[:left]))
    if not options:
        return None, skipped
    options.sort(key=lambda o: o[0])
    return options[0][1:], skipped


def cool_down(studio, out, temp=None, sleep=time.sleep):
    """Wait while the GPU is at its limit. Returns the seconds waited."""
    s = studio.settings()["scheduler"]
    temp = temp or gpu_temp
    t = temp()
    if t is None or t < s["max_gpu_temp"]:
        return 0
    studio.log("scheduler", event="hot", temp=t, limit=s["max_gpu_temp"])
    out(f"GPU at {t} C (limit {s['max_gpu_temp']}): waiting until it is back at {s['resume_gpu_temp']}")
    waited = 0
    while t is not None and t > s["resume_gpu_temp"]:
        sleep(30)
        waited += 30
        t = temp()
    studio.log("scheduler", event="cooled", temp=t, waited=waited)
    return waited


def output_of(work_dir, name, suffix):
    """The file ComfyUI saved for a job (<name>_00001_.<ext> under work_dir), or None."""
    found = sorted(Path(work_dir).glob(f"{name}_*{suffix}"))
    return found[0] if found else None


def move_output(work_dir, name, target):
    """Move a job's saved file to target. False when it is not there, or ComfyUI still holds it open."""
    src = output_of(work_dir, name, target.suffix)
    if src is None:
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.replace(src, target)
    except PermissionError:
        return False
    except OSError:  # the pipeline folder is on another drive: take the file out of ComfyUI's reach, then copy it
        held = src.with_name(src.name + ".moving")
        try:
            os.replace(src, held)
        except OSError:
            return False
        shutil.move(str(held), str(target))
    return True


def start_picture(studio, record, job):
    """Put the picture a job starts from where ComfyUI's LoadImage finds it; returns LoadImage's name for it."""
    from PIL import Image
    by_id = {j["id"]: j for j in record["jobs"]}
    folder = input_dir(studio.cfg) / "studio-work"
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{record['account']}-{record['batch']}-{job['name']}.png"
    if job["kind"] == "composite":
        figure, place = (Image.open(batches.picture(studio, record, by_id[i])) for i in job["after"])
        pasted = graphs.compose(figure, place, job["place"], (job["width"], job["height"]), job.get("tolerance", 28))
        pasted.save(folder / name)
        keep = studio.stage_dir("raw", record["account"], record["batch"]) / "parts" / f"{job['name']}-pasted.png"
        keep.parent.mkdir(parents=True, exist_ok=True)
        pasted.save(keep)
    elif job["kind"] == "clip":
        shutil.copy2(job["source"], folder / name)
    else:
        shutil.copy2(batches.picture(studio, record, by_id[job["after"]]), folder / name)
    return f"studio-work/{name}"


def run_jobs(studio, server, record, jobs, out=print):
    """Run one turn's jobs in ComfyUI and file each result under raw/. Raises SetError when a job fails."""
    slug, batch = record["account"], record["batch"]
    stack = dict(record["model"], name=record["model"]["stack"])
    prefix = f"studio-work/{slug}/{batch}"
    work_dir = output_dir(studio.cfg) / prefix
    first = jobs[0]
    loras = graphs.sync_loras(studio, slug, first.get("loras") or [])
    if first["kind"] == "still":
        graph = graphs.stills_graph(jobs, stack, loras, prefix)
    elif first["kind"] in ("img2img", "composite"):
        graph = graphs.img2img_graph(first, stack, loras, start_picture(studio, record, first), prefix)
    elif first["kind"] == "clip":
        profile = video.profile_of(studio.cfg, first.get("profile"))
        graph = video.clip_graph({"seed": first["seed"]}, start_picture(studio, record, first), first["prompt"], profile,
                                 f"{prefix}/{first['name']}")
    else:
        raise SetError(f'the worker has no runner for "{first["kind"]}" jobs')
    waiting = {j["id"]: j for j in jobs}
    suffix = {j["id"]: ".mp4" if j["kind"] == "clip" else ".png" for j in jobs}
    for job in jobs:  # a stopped run may have left files of these jobs behind; they are made anew
        old = output_of(work_dir, job["name"], suffix[job["id"]])
        if old is not None:
            old.unlink()
    state, seen = {"last": time.time()}, {}

    def watch():
        """Note when each file appears. It is taken only once the submission has ended: until then ComfyUI may still be writing it."""
        for jid, job in waiting.items():
            if jid not in seen and output_of(work_dir, job["name"], suffix[jid]) is not None:
                now = time.time()
                seen[jid] = round(now - state["last"], 1)
                state["last"] = now
                out(f"  {seen[jid]:6.1f}s  {slug}/{batch}/{job['name']}{suffix[jid]}")

    def collect():
        for jid in list(waiting):
            job = waiting[jid]
            target = batches.picture(studio, record, dict(job, file=job["name"] + suffix[jid]))
            if move_output(work_dir, job["name"], target):
                job.update(state="done", file=target.name, seconds=seen.get(jid))
                job.pop("error", None)
                del waiting[jid]
                studio.log("scheduler", event="job", account=slug, batch=batch, job=job["id"],
                           cls=batches.job_class(job), seconds=job["seconds"])
        batches.save_queued(studio, record)

    try:
        server.run(graph, watch)
    finally:
        watch()
        collect()  # also after a failure: the pictures made before it are finished and kept
    if waiting:
        raise SetError("ComfyUI finished but left no file for: " + ", ".join(j["name"] for j in waiting.values()))


def finalize(studio, record, out=print):
    """A batch with nothing left to make: file its record under raw/ and run the filters."""
    slug, batch = record["account"], record["batch"]
    failed = [j["name"] for j in record["jobs"] if j["state"] != "done"]
    if failed:
        record["state"] = "failed"
        batches.save_queued(studio, record)
        out(f"{slug}/{batch}: {len(failed)} jobs failed ({', '.join(failed[:6])}); run requeue to try them again")
        return None
    record["state"] = "generated"
    write_json(studio.stage_dir("raw", slug, batch) / "batch.json", record)
    studio.queue_file(slug, batch).unlink(missing_ok=True)
    # What the batch left inside ComfyUI's folders: its (now empty) save folder and the starting pictures it loaded.
    shutil.rmtree(output_dir(studio.cfg) / "studio-work" / slug / batch, ignore_errors=True)
    for used in (input_dir(studio.cfg) / "studio-work").glob(f"{slug}-{batch}-*.png"):
        used.unlink(missing_ok=True)
    studio.log("scheduler", event="batch-done", account=slug, batch=batch, jobs=len(record["jobs"]))
    from . import filters
    result = filters.run(studio, slug, batch)
    out(f"{slug}/{batch}: {filters.summary(result)}")
    return result


def work(studio, server, max_jobs=None, hours=None, wait=False, only=None, out=print, sleep=time.sleep):
    """Serve the queues until nothing is left to do (or, with wait, until stopped). Returns {"jobs", "stopped"}."""
    s = studio.settings()["scheduler"]
    rows = studio.read_log("scheduler")
    served, turn, done = {}, 0, 0
    end = time.time() + hours * 3600 if hours else None

    def stop(reason):
        studio.log("scheduler", event="stop", reason=reason, jobs=done)
        out(f"worker stopped: {reason} ({done} jobs this run)")
        return {"jobs": done, "stopped": reason}

    studio.log("scheduler", event="start", only=only)
    while True:
        reason = studio.paused()
        if reason:
            return stop(reason)
        free = free_gb(studio.root)
        if free < s["min_free_gb"]:
            return stop(f"low disk: {free:.1f} GB free, the floor is {s['min_free_gb']} GB")
        if max_jobs is not None and done >= max_jobs:
            return stop(f"the limit of {max_jobs} jobs is reached")
        if end and time.time() >= end:
            return stop(f"the {hours} hours are over")
        cool_down(studio, out, sleep=sleep)
        records = [r for r in batches.queued(studio) if not only or r["account"] == only]
        choice, skipped = pick(studio, records, output_counts(rows, studio.now()), studio.now(), served)
        if choice is None:
            if wait:
                sleep(60)
                continue
            why = "; ".join(f"{slug}: {text}" for slug, text in skipped.items())
            return stop("nothing left to run" + (f" ({why})" if why else ""))
        record, acc, jobs = choice
        if max_jobs is not None:
            jobs = jobs[:max_jobs - done]
        turn += 1
        served[record["account"]] = turn
        out(f"{record['account']}/{record['batch']}: {len(jobs)} {batches.job_class(jobs[0])} job(s)")
        try:
            run_jobs(studio, server, record, jobs, out)
        except (SetError, OSError) as e:
            for job in jobs:
                if job["state"] == "pending":
                    job["attempts"] = job.get("attempts", 0) + 1
                    job["error"] = str(e)[:600]
                    if job["attempts"] > s["retries"]:
                        job["state"] = "failed"
            batches.save_queued(studio, record)
            studio.log("scheduler", event="job-failed", account=record["account"], batch=record["batch"],
                       jobs=[j["id"] for j in jobs if j["state"] != "done"], error=str(e)[:600])
            out(f"  failed: {str(e)[:300]}")
            if not alive(server.url):
                return stop("ComfyUI stopped answering (see its log)")
        finished = [j for j in jobs if j["state"] == "done"]
        done += len(finished)
        rows += [{"event": "job", "time": studio.now().isoformat(), "account": record["account"], "cls": batches.job_class(j)} for j in finished]
        if not ready_jobs(record, 1):  # all made, or what is left waits on a job that failed
            finalize(studio, record, out)
