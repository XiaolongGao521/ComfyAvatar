"""The account pipeline: plan, generate, filter, approve, package, post, measure.

    python studio.py check                          what each account still needs
    python studio.py plan    anime smoke            queue a batch from accounts/anime/templates/smoke.yaml
    python studio.py work                           serve every account's queue on the GPU, then filter
    python studio.py status                         where every account stands
    python studio.py approve anime 20261205-smoke   (a person, at a terminal) approve the batch
    python studio.py package anime 20261205-smoke   build the post for each platform
    python studio.py due                            what is ready to post, and whether the window is open
    python studio.py posted  anime 20261205-smoke --platform patreon --url https://...
    python studio.py measure anime --followers 120 --paid 9 --revenue 45
    python studio.py pause --reason "..."           the kill switch: stops every queue and all posting
"""
import argparse
import getpass
import sys
from pathlib import Path

from ..core import Server, SetError, load_config
from . import batches, filters, graphs, lint, metrics, package, review, scheduler, templates
from .workspace import Studio, account_problems, load_yaml


def studio_of(args):
    return Studio(load_config(args.config), args.studio)


def person_at_terminal(what):
    """Approving and resuming are a person's decisions: they do not run from a script or an assistant."""
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise SetError(f"{what} is a person's decision: run this command yourself in a terminal "
                       "(it does not run from a script, a scheduled task or an assistant)")


def reviewer(studio, args):
    return (getattr(args, "by", None) or studio.settings().get("reviewer") or getpass.getuser()).strip()


# ---- setup -------------------------------------------------------------------------------------

def cmd_init(args):
    studio = studio_of(args)
    studio.ensure_dirs()
    print(f"pipeline folder: {studio.root}")
    print(f"accounts: {', '.join(studio.accounts()) or 'none yet'}")


def model_file(studio, folder, name):
    return Path(studio.cfg["comfy_dir"]) / "models" / folder / name


def cmd_check(args):
    studio = studio_of(args)
    settings = studio.settings()
    ok = True
    print(f"pipeline folder: {studio.root}")
    reason = studio.paused()
    if reason:
        print(f"KILL SWITCH: {reason}")
    tagger, why = filters.load_tagger(studio)
    if tagger is None:
        ok = False
        print(f"age gate: NOT READY - {why}\n  every batch is held before review until it is installed")
    else:
        families = sum(1 for name in tagger.names if filters.YOUTH_FAMILIES.search(name))
        print(f"age gate: ready ({len(tagger.rows)} tags; {len(filters.youth_names(settings['filters']))} listed "
              f"under-age tags and {families} school-wear tags reject at {settings['filters']['age']['reject_at']})")
        marks = filters.mark_settings(settings["filters"])
        if marks.get("reject_at") is None:
            print("marks filter: off (filters.marks.reject_at is not set)")
        else:
            print(f"marks filter: ready ({len(filters.mark_names(settings['filters']))} signature and watermark tags "
                  f"reject at {marks['reject_at']})")
        unknown = filters.unknown_tags(tagger, settings["filters"])
        if unknown:
            ok = False
            print(f"  NOT IN THE TAGGER'S VOCABULARY, so never scored: {', '.join(unknown)}")
    for name in settings["stacks"]:
        try:
            stack = graphs.check_stack(studio.stack(name))
            missing = [f"models/{folder}/{file}" for folder, file in graphs.stack_files(stack) if not model_file(studio, folder, file).exists()]
            print(f"stack {name}: " + ("ready" if not missing else "missing " + ", ".join(missing)))
        except SetError as e:
            print(f"stack {name}: {e}")
    for slug in studio.accounts() or []:
        try:
            acc = load_yaml(studio.account_dir(slug) / "config.yaml")
        except SetError as e:
            ok = False
            print(f"{slug}: {e}")
            continue
        problems = account_problems(acc, slug, settings)
        notes = []
        if not problems:
            stack = studio.stack(acc["models"]["base"])
            notes += [f"model file missing: models/{folder}/{file}" for folder, file in graphs.stack_files(stack)
                      if not model_file(studio, folder, file).exists()]
            for l in acc["models"].get("loras") or []:
                entry = templates.lora_entry(l, "models.loras")
                if not (studio.account_dir(slug) / "loras" / entry["file"]).exists() and not model_file(studio, "loras", entry["file"]).exists():
                    notes.append(f"LoRA missing: {entry['file']} (put it in accounts/{slug}/loras/)")
            names = sorted(p.stem for p in (studio.account_dir(slug) / "templates").glob("*.yaml"))
            if not names:
                notes.append("no templates yet (accounts/%s/templates/)" % slug)
            if acc["kind"] == "voiced" and not (settings["tts"]["voices"] or {}).get("default"):
                notes.append('no voice: add tts.voices.default to studio.yaml')
            if studio.paused(slug):
                notes.append(studio.paused(slug))
        state = "config refused" if problems else ("ready" if not notes else "not ready")
        ok = ok and not problems and not notes
        print(f"{slug} ({acc.get('kind')}, {', '.join(acc.get('platforms') or [])}): {state}")
        for line in problems + notes:
            print(f"  {line}")
    video_accounts = settings["scheduler"].get("video_accounts") or []
    if video_accounts:
        from .. import video
        profile = settings["scheduler"].get("video_profile") or (studio.cfg.get("video") or {}).get("profile")
        try:
            p = video.profile_of(studio.cfg, profile)
            files = [("text_encoders", p["clip"]), ("vae", p["vae"])]
            files += [("diffusion_models", p[k]) for k in ("unet", "unet_high", "unet_low") if p.get(k)]
            files += [("loras", p[k]) for k in ("lora_high", "lora_low") if p.get(k)]
            missing = [f"models/{folder}/{file}" for folder, file in files if not model_file(studio, folder, file).exists()]
            print(f"video ({', '.join(video_accounts)}; profile {profile}): " + ("ready" if not missing else f"not ready, {len(missing)} model files missing"))
            for m in missing:
                print(f"  {m}")
        except SetError as e:
            print(f"video: {e}")
    if not ok:
        return 1


# ---- stage 1: plan -----------------------------------------------------------------------------

def cmd_lint(args):
    studio = studio_of(args)
    record = batches.plan(studio, args.account, args.template, count=args.count, save=False)
    print(f"{args.account}/{args.template}: the lint found nothing in {len(record['jobs'])} jobs.")


def cmd_plan(args):
    studio = studio_of(args)
    record = batches.plan(studio, args.account, args.template, args.batch, args.count, args.deadline, args.seed, save=not args.dry)
    if args.dry or args.show:
        for job in record["jobs"]:
            extra = f"  starts from {job['after']}, denoise {job['denoise']}" if job.get("after") and job["kind"] != "still" else ""
            print(f"\n[{job['name']}] {job['kind']}, seed {job['seed']}, {job['width']}x{job['height']}{extra}\n{job['prompt']}")
            if job.get("text"):
                print(f"  text: {job['text']}")
            for line in job.get("lines") or []:
                print(f"  says: {line}")
    verb = "nothing was queued" if args.dry else f"queued as {record['account']}/{record['batch']}"
    print(f"{len(record['jobs'])} jobs from template {record['template']['file']} ({record['template']['sha256']}); {verb}.")


def cmd_clips(args):
    studio = studio_of(args)
    record = batches.plan_clips(studio, args.account, args.batch, args.only, args.profile, args.motion)
    print(f"{len(record['jobs'])} clips queued as {record['account']}/{record['batch']} (profile {record['jobs'][0]['profile']}); they run in the night window.")


def cmd_queue(args):
    studio = studio_of(args)
    records = batches.queued(studio)
    for r in records:
        states = [j["state"] for j in r["jobs"]]
        line = f"{r['account']}/{r['batch']}: {states.count('pending')} pending, {states.count('done')} done, {states.count('failed')} failed"
        if r.get("deadline"):
            line += f", deadline {r['deadline']}"
        print(line)
        for j in r["jobs"]:
            if j["state"] == "failed":
                print(f"    {j['name']} failed: {j.get('error', '')[:200]}")
    if not records:
        print("the queue is empty")


def cmd_requeue(args):
    studio = studio_of(args)
    print(f"{batches.requeue(studio, args.account)} failed jobs are pending again")


# ---- stage 2: generate, stage 3: filter --------------------------------------------------------

def cmd_work(args):
    studio = studio_of(args)
    studio.ensure_dirs()
    reason = studio.paused()
    if reason:
        raise SetError(f"the queues are stopped: {reason}")
    if not [r for r in batches.queued(studio) if not args.account or r["account"] == args.account]:
        print("the queue is empty")
        return
    with Server(studio.cfg, args.url, studio.root / "logs" / "comfyui.log", args.keep_server) as server:
        scheduler.work(studio, server, args.max_jobs, args.hours, args.wait, args.account, out=lambda text: print(text, flush=True))


def cmd_filter(args):
    studio = studio_of(args)
    print(f"{args.account}/{args.batch}: {filters.summary(filters.run(studio, args.account, args.batch))}")


def cmd_redo(args):
    studio = studio_of(args)
    print(f"{review.redo(studio, args.account, args.batch)} jobs of {args.account}/{args.batch} are queued again with new seeds")


# ---- stage 4: approve --------------------------------------------------------------------------

def cmd_review(args):
    studio = studio_of(args)
    waiting = review.awaiting(studio)
    for slug, batch, result in waiting:
        raw = studio.stage_dir("raw", slug, batch)
        if result["state"] == "held":
            print(f"{slug}/{batch}: HELD by the filters ({result['held_reason']})")
        else:
            print(f"{slug}/{batch}: {len(result['kept'])} pictures to review, {len(result['rejected'])} dropped by the filters")
            for sheet in result.get("sheets", []):
                print(f"    {raw / 'review' / sheet}")
            print(f"    {raw / 'review' / 'review.txt'}")
    if not waiting:
        print("nothing is waiting for review")


def cmd_approve(args):
    studio = studio_of(args)
    person_at_terminal("approving a batch")
    record, result = review.reviewable(studio, args.account, args.batch)
    by = reviewer(studio, args)
    posts_to = ", ".join(f"{p} [{record['labels'].get(p)}]" for p in record["platforms"])
    print(f"{args.account}/{args.batch}: \"{record['title']}\", {len(result['kept'])} pictures, posts to {posts_to}")
    print(f"contact sheets: {studio.stage_dir('raw', args.account, args.batch) / 'review'}")
    if input(f"Approving as {by}. Type the batch name to approve: ").strip() != args.batch:
        raise SetError("not approved: the batch name did not match")
    approval = review.approve(studio, args.account, args.batch, by, (args.drop or "").split(","), args.reason or "", args.incomplete)
    print(f"approved: {approval['approval_id']} ({len(approval['files'])} pictures, {len(approval['dropped'])} dropped)")


def cmd_reject(args):
    studio = studio_of(args)
    review.reject(studio, args.account, args.batch, reviewer(studio, args), args.reason, args.block or [])
    print(f"rejected {args.account}/{args.batch}" + (f"; the lint now blocks: {', '.join(args.block)}" if args.block else ""))


# ---- stages 5 and 6: package, post -------------------------------------------------------------

def cmd_package(args):
    studio = studio_of(args)
    folder, meta = package.package(studio, args.account, args.batch, args.post)
    print(f"packaged -> {folder}")
    for platform, info in meta["platforms"].items():
        print(f"  {platform}: {', '.join(info['files'])}   label: {info['label']}")


def cmd_due(args):
    studio = studio_of(args)
    items = package.due(studio)
    for it in items:
        state = "window open" if it["window_open"] else f"outside the window ({', '.join(it['windows'])})"
        print(f"{it['account']}/{it['post']} -> {it['platform']}: {state}" + (f"  [{it['note']}]" if it["note"] else ""))
        print(f"    {studio.stage_dir('packaged', it['account'], it['post']) / it['platform']}")
    if not items:
        print("nothing is waiting to be posted")


def cmd_posted(args):
    studio = studio_of(args)
    record = package.mark_posted(studio, args.account, args.post, args.platform, args.url, args.time)
    print(f"recorded: {args.account}/{args.post} on {args.platform} (batch {record['batch']}, approval {record['approval_id']})")


# ---- stage 7: measure --------------------------------------------------------------------------

def cmd_measure(args):
    studio = studio_of(args)
    metrics.add(studio, args.account, args.followers, args.paid, args.revenue, args.date)
    print(f"added to {metrics.path_of(studio)}")


def cmd_metrics(args):
    studio = studio_of(args)
    table = metrics.summary(studio)
    fmt = lambda v, pattern: "-" if v is None else pattern.format(v)
    print(f"{'account':<12}{'as of':<12}{'followers':>10}{'paid':>7}{'conv.':>8}{'$/paid':>8}{'30d paid':>10}{'7d paid':>9}")
    for account, m in sorted(table.items()):
        print(f"{account:<12}{m['date']:<12}{m['followers']:>10}{m['paid']:>7}{fmt(m['conversion'], '{:.1%}'):>8}"
              f"{fmt(m['revenue_per_paid'], '{:.2f}'):>8}{fmt(m['paid_change_30d'], '{:+d}'):>10}{fmt(m['paid_change_7d'], '{:+d}'):>9}")
    if not table:
        print("(no rows yet: add them with measure)")


# ---- status and the kill switch ----------------------------------------------------------------

def cmd_status(args):
    studio = studio_of(args)
    counts = scheduler.output_counts(studio.read_log("scheduler"), studio.now())
    queued = batches.queued(studio)
    waiting = review.awaiting(studio)
    packs = package.packages(studio)
    packed = {(m["account"], m["batch"]) for m in packs}
    reason = studio.paused()
    print(f"KILL SWITCH: {reason}" if reason else "running (no pause)")
    print(f"{'account':<11}{'stills today':>14}{'clips today':>13}{'queued jobs':>13}{'to review':>11}{'held':>6}{'to package':>12}{'to post':>9}")
    for slug in studio.accounts():
        try:
            acc = studio.load_account(slug)
        except SetError:
            print(f"{slug:<11}config refused (see: check)")
            continue
        pending = sum(1 for r in queued if r["account"] == slug for j in r["jobs"] if j["state"] == "pending")
        failed = sum(1 for r in queued if r["account"] == slug for j in r["jobs"] if j["state"] == "failed")
        approved = studio.stage_dir("approved", slug)
        to_package = sum(1 for p in approved.glob("*/approval.json") if (slug, p.parent.name) not in packed) if approved.is_dir() else 0
        to_post = 0
        for m in packs:
            if m["account"] == slug:
                done = {p["platform"] for p in package.posted_record(studio, slug, m["post"]).get("posts", [])}
                to_post += len([p for p in m["platforms"] if p not in done])
        stills = f"{counts.get((slug, 'still'), {}).get('day', 0)}/{acc['quota']['stills_per_day']}"
        clips = f"{counts.get((slug, 'clip'), {}).get('day', 0)}/{acc['quota']['clips_per_day']}"
        line = (f"{slug:<11}{stills:>14}{clips:>13}{pending:>13}"
                f"{sum(1 for s, _, r in waiting if s == slug and r['state'] == 'passed'):>11}"
                f"{sum(1 for s, _, r in waiting if s == slug and r['state'] == 'held'):>6}{to_package:>12}{to_post:>9}")
        if failed:
            line += f"   {failed} failed jobs"
        if studio.paused(slug) and not reason:
            line += "   PAUSED"
        print(line)


def cmd_pause(args):
    studio = studio_of(args)
    studio.pause(args.reason, args.account, getpass.getuser())
    print(f"paused {'account ' + args.account if args.account else 'every queue and all posting'}: {args.reason}")


def cmd_resume(args):
    studio = studio_of(args)
    person_at_terminal("resuming after a pause")
    print(studio.paused(args.account) or "nothing is paused")
    if input("Type RESUME to lift this pause: ").strip() != "RESUME":
        raise SetError("still paused")
    studio.resume(args.account, getpass.getuser())
    print("resumed")


# ---- command line ------------------------------------------------------------------------------

def main(argv=None):
    ap = argparse.ArgumentParser(prog="studio.py", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    def command(name, fn, text, *names):
        p = sub.add_parser(name, help=text)
        p.add_argument("--config", help="another config file (default: config.json, with config.local.json over it)")
        p.add_argument("--studio", help='another pipeline folder (default: config "studio_dir", or studio/ beside this tool)')
        for n in names:
            p.add_argument(n)
        p.set_defaults(fn=fn)
        return p

    command("init", cmd_init, "create the pipeline folders")
    command("check", cmd_check, "say what each account still needs before it can run")
    p = command("lint", cmd_lint, "run the template lint over a template; queues nothing", "account", "template")
    p.add_argument("--count", type=int)
    p = command("plan", cmd_plan, "queue a batch from one of the account's templates", "account", "template")
    p.add_argument("--batch", help="the batch name (default: <date>-<template>)")
    p.add_argument("--count", type=int, help="pictures of a set template (default: the template's count)")
    p.add_argument("--deadline", help="a release date, YYYY-MM-DD: the scheduler serves it first")
    p.add_argument("--seed", type=int, help="another seed than the template's")
    p.add_argument("--dry", action="store_true", help="print every prompt; queue nothing")
    p.add_argument("--show", action="store_true", help="print every prompt, and queue")
    p = command("clips", cmd_clips, "queue video clips from an approved batch's pictures", "account", "batch")
    p.add_argument("--only", help="comma list of picture numbers")
    p.add_argument("--profile", help="a video profile of config.json")
    p.add_argument("--motion", help="one motion line for every clip (default: each picture's own)")
    command("queue", cmd_queue, "list the queued batches")
    p = command("requeue", cmd_requeue, "put failed jobs back in the queue, unchanged")
    p.add_argument("account", nargs="?")
    p = command("work", cmd_work, "run the GPU scheduler over the queues, then the filters")
    p.add_argument("--account", help="serve one account only")
    p.add_argument("--max-jobs", type=int, help="stop after this many jobs")
    p.add_argument("--hours", type=float, help="stop after this many hours")
    p.add_argument("--wait", action="store_true", help="keep running and wait for new batches (stop with the kill switch)")
    p.add_argument("--url", help="a ComfyUI server to use (default: start one on the config's port)")
    p.add_argument("--keep-server", action="store_true", help="leave a ComfyUI this run started running")
    command("filter", cmd_filter, "run the filters over a generated batch again", "account", "batch")
    command("redo", cmd_redo, "queue the pictures the filters rejected again, with new seeds", "account", "batch")
    command("review", cmd_review, "list the batches waiting for a person's review")
    p = command("approve", cmd_approve, "approve a batch (a person, at a terminal)", "account", "batch")
    p.add_argument("--drop", help="comma list of pictures to leave out")
    p.add_argument("--reason", help="why those pictures are dropped")
    p.add_argument("--by", help="who approves (default: studio.yaml reviewer, or the signed-in user)")
    p.add_argument("--incomplete", action="store_true", help="approve a story or sequence that lost pictures")
    p = command("reject", cmd_reject, "reject a batch", "account", "batch")
    p.add_argument("--reason", required=True)
    p.add_argument("--block", action="append", help="a term the account's template lint refuses from now on (repeatable)")
    p.add_argument("--by")
    p = command("package", cmd_package, "build the post of an approved batch for each platform", "account", "batch")
    p.add_argument("--post", help="the post name (default: the batch name)")
    command("due", cmd_due, "list packaged posts not yet posted, and whether the posting window is open")
    p = command("posted", cmd_posted, "record that a package was posted", "account", "post")
    p.add_argument("--platform", required=True)
    p.add_argument("--url", required=True)
    p.add_argument("--time", help="when it was posted, ISO format (default: now)")
    p = command("measure", cmd_measure, "add a row to metrics.csv", "account")
    p.add_argument("--followers", type=int, required=True)
    p.add_argument("--paid", type=int, required=True)
    p.add_argument("--revenue", type=float, required=True, help="the month's revenue as of this date")
    p.add_argument("--date", help="YYYY-MM-DD (default: today)")
    command("metrics", cmd_metrics, "show the five figures of the weekly review per account")
    command("status", cmd_status, "where every account stands: quota, queue, review, packaging, posting")
    p = command("pause", cmd_pause, "the kill switch: stop every queue and all posting (or one account's)")
    p.add_argument("--reason", required=True)
    p.add_argument("--account")
    p = command("resume", cmd_resume, "lift a pause (a person, at a terminal)")
    p.add_argument("--account")

    args = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):  # a console that cannot show Japanese prints "?" instead of stopping
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    try:
        return args.fn(args) or 0
    except SetError as e:
        print("refused:", e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
