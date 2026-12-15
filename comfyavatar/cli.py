"""ComfyAvatar: photosets, video and a character LoRA of one fictional adult persona, through ComfyUI.

    python avatar.py check
    python avatar.py plan    sets/knit-living-room.json
    python avatar.py run     sets/knit-living-room.json
    python avatar.py video   sets/knit-living-room.json --clips 8
    python avatar.py dataset example sets/knit-living-room.json sets/day-out.json
    python avatar.py train   example
    python avatar.py models
    python avatar.py use     photos moody-moss
"""
import argparse
import json
import sys
import time
from pathlib import Path

from . import install, lora, models, stills, video
from .core import (
    Server, SetError, call, check_name, chunks, input_dir, installed, load_config, load_library, load_set,
    output_dir, set_dir_of, validate_persona,
)

# Where the default model files come from, for `check`: the installer's catalog (installer/models.json).
SOURCES = install.sources()
# loader node, its input, and the models folder that input lists
LOADERS = {
    "unet": ("UNETLoader", "unet_name", "diffusion_models"),
    "clip": ("CLIPLoader", "clip_name", "text_encoders"),
    "vae": ("VAELoader", "vae_name", "vae"),
    "lora": ("LoraLoaderModelOnly", "lora_name", "loras"),
}
NODES = {
    "stills": ["UNETLoader", "CLIPLoader", "VAELoader", "ModelSamplingAuraFlow", "ConditioningAverage", "KSampler", "SaveImage"],
    "video": ["WanImageToVideo", "Wan22ImageToVideoLatent", "KSamplerAdvanced", "ModelSamplingSD3", "CreateVideo", "SaveVideo", "LoadImage"],
    "train": ["LoadImageTextDataSetFromFolder", "MakeTrainingDataset", "TrainLoraNode", "SaveLoRA", "LossGraphNode"],
}


def set_and_rows(args, cfg):
    """A set file and the pictures its last run made."""
    spec = load_set(args.set_file)
    validate_persona(spec["persona_data"])
    set_dir = set_dir_of(cfg, spec)
    return spec, set_dir, stills.read_manifest(set_dir)


# ---- stills ------------------------------------------------------------------------------------

def prepare(args):
    cfg = load_config(args.config)
    if getattr(args, "profile", None):
        cfg["stills"] = dict(cfg.get("stills") or {}, profile=args.profile)
    model = stills.model_of(cfg)
    spec = load_set(args.set_file)
    validate_persona(spec["persona_data"])
    spec["persona_data"], other = stills.for_base(spec["persona_data"], model["base"])
    if other:
        print(f"note: {', '.join(other)}: made for another model than {model['profile']}, so the pictures are made without", flush=True)
    if args.count:
        spec["count"] = args.count
    jobs, warnings = stills.plan_jobs(spec, load_library(), allow_repeats=args.allow_repeats)
    for w in warnings:
        print("note:", w, flush=True)
    return cfg, spec, jobs


def cmd_plan(args):
    cfg, spec, jobs = prepare(args)
    for j in jobs:
        print(f"\n[{j['name']}] seed {j['seed']}\n{j['prompt']}")
    print(f"\n{len(jobs)} pictures for set \"{spec['name']}\" at {cfg['width']}x{cfg['height']}; nothing was generated.")


def one_model(set_dir, model, again):
    """A set is made with one model. Where its folder holds pictures of another one, they are put aside under
    another name when the user wants that (--again, or a yes to the question), else the run is refused."""
    before = stills.made_with(set_dir)
    if before is None or not any(set_dir.glob("*.png")):
        return
    profile, file = before
    if profile == model["profile"] and file in (None, model["unet"]):
        return
    old, new = (profile, model["profile"]) if profile != model["profile"] else (file, model["unet"])
    print(f"{set_dir} holds pictures made with {old}, and this run would use {new}. One set is made with one model.", flush=True)
    if not again and sys.stdin and sys.stdin.isatty():
        again = input("Keep those pictures in a folder of their own and make the set again? (y/n) ").strip().lower() in ("y", "yes")
    if not again:
        back = f"--profile {profile}" if profile != model["profile"] else f"\"avatar.py use photos {profile} --file model={file}\""
        raise SetError(f"nothing was made. Add --again to keep those pictures in a folder of their own and make the set with {new}, "
                       f"or go on with {old}: {back}")
    print(f"the pictures made with {old} are now in {stills.set_aside(set_dir, profile if profile != model['profile'] else Path(file).stem)}", flush=True)


def cmd_run(args):
    cfg, spec, jobs = prepare(args)
    set_dir = set_dir_of(cfg, spec)
    one_model(set_dir, stills.model_of(cfg), args.again)
    set_dir.mkdir(parents=True, exist_ok=True)
    todo = stills.pending_jobs(set_dir, jobs)
    print(f"set \"{spec['name']}\": {len(jobs)} pictures, {len(jobs) - len(todo)} already there, {len(todo)} to make -> {set_dir}", flush=True)
    times = {}
    t0 = time.time()
    try:
        if todo:
            with Server(cfg, args.url, set_dir / "comfyui.log", args.keep_server) as server:
                have = installed(server.url, *LOADERS["lora"][:2])
                persona, gone = stills.without_missing_body_loras(spec["persona_data"], have) if have is not None else (None, [])
                if gone:
                    print(f"note: {', '.join(gone)} is not installed, so the pictures are made without it "
                          "(run Install ComfyAvatar to add the figure sliders)", flush=True)
                    spec["persona_data"] = persona  # the manifest records what was used
                    jobs, _ = stills.plan_jobs(spec, load_library(), allow_repeats=args.allow_repeats)
                    todo = stills.pending_jobs(set_dir, jobs)
                for n, group in enumerate(chunks(todo, args.chunk or cfg["chunk"]), start=1):
                    print(f"chunk {n}: {len(group)} pictures", flush=True)
                    stills.run_chunk(server, group, cfg, f"sets/{spec['name']}", set_dir, times, stills.persona_loras(spec["persona_data"]))
    finally:
        stills.write_manifest(set_dir, spec, cfg, jobs, times)
    missing = stills.pending_jobs(set_dir, jobs)
    if todo:
        print(f"made {len(todo) - len(missing)} pictures in {time.time() - t0:.0f}s", flush=True)
    if not args.no_sheet:
        for path in stills.make_sheets(set_dir, jobs):
            print("sheet:", path, flush=True)
    if missing:
        raise SetError(f"{len(missing)} pictures are missing; run the same command again to make them")


def cmd_sheet(args):
    cfg, spec, jobs = prepare(args)
    for path in stills.make_sheets(set_dir_of(cfg, spec), jobs):
        print("sheet:", path)


# ---- video -------------------------------------------------------------------------------------

def join_set(set_dir, set_name, rows, crf):
    clips = [c for c in (video.clip_of(set_dir, r) for r in rows) if c is not None]
    out = Path(set_dir) / f"{set_name}.mp4"
    frames, seconds = video.join_clips(clips, out, crf)
    print(f"video: {out}  ({len(clips)} clips, {frames} frames, {seconds:.1f}s)", flush=True)


def cmd_video(args):
    cfg = load_config(args.config)
    spec, set_dir, rows = set_and_rows(args, cfg)
    library = load_library()
    profile = video.profile_of(cfg, args.profile)
    chosen = video.pick_clips(rows, set_dir, args.clips, args.only)
    if not chosen:
        raise SetError("this set has no finished pictures to animate; run it first")
    prompts = {r["name"]: video.motion_prompt(r, library) for r in chosen}
    if abs(profile["width"] / profile["height"] - cfg["width"] / cfg["height"]) > 0.02:
        print(f"note: the clips are {profile['width']}x{profile['height']}, another shape than the pictures; the sides are cut to fit", flush=True)
    size = f"{profile['width']}x{profile['height']}, {profile['frames']} frames at {profile['fps']} fps"
    if args.plan:
        for r in chosen:
            print(f"\n[{r['name']}] seed {r['seed']}  <- {r.get('file')}\n{prompts[r['name']]}")
        print(f"\n{len(chosen)} clips for set \"{spec['name']}\" with profile {profile['name']} ({size}); nothing was generated.")
        return
    todo = [r for r in chosen if video.clip_of(set_dir, r) is None]
    print(f"set \"{spec['name']}\": {len(chosen)} clips ({size}, profile {profile['name']}), "
          f"{len(chosen) - len(todo)} already there, {len(todo)} to make -> {set_dir / 'clips'}", flush=True)
    times = {}
    try:
        if todo:
            with Server(cfg, args.url, set_dir / "comfyui.log", args.keep_server) as server:
                video.make_clips(server, spec["name"], todo, set_dir, profile, library, times)
    finally:
        video.write_manifest(set_dir, spec["name"], profile, chosen, times)
    if not args.no_join:
        join_set(set_dir, spec["name"], chosen, args.crf)


def cmd_join(args):
    cfg = load_config(args.config)
    spec, set_dir, rows = set_and_rows(args, cfg)
    chosen = video.pick_clips(rows, set_dir, None, args.only)
    if not any(video.clip_of(set_dir, r) for r in chosen):
        raise SetError("this set has no clips yet; run the video command first")
    join_set(set_dir, spec["name"], chosen, args.crf)


# ---- character LoRA ----------------------------------------------------------------------------

def cmd_dataset(args):
    cfg = load_config(args.config)
    name = check_name("the dataset name", args.name)
    sources, persona, persona_ref = [], None, None
    for set_file in args.set_files:
        args.set_file = set_file
        spec, set_dir, rows = set_and_rows(args, cfg)
        if persona_ref not in (None, spec["persona"]):
            raise SetError("a dataset holds one persona: these sets use different persona files")
        persona, persona_ref = spec["persona_data"], spec["persona"]
        sources.append((spec["name"], set_dir, rows))
    folder, count = lora.export_dataset(cfg, name, persona, sources, replace=args.replace)
    print(f"dataset \"{name}\": {count} pictures with captions -> {folder}")
    print(f"trigger word: {persona['trigger']}")
    if count < 15:
        print("note: fewer than 15 pictures; a character LoRA usually wants 20 to 40 that differ in shot, outfit and place")
    print("Look through the folder and delete any picture (and its .txt) whose face is off, then run: train " + name)


def cmd_train(args):
    cfg = load_config(args.config)
    name = check_name("the LoRA name", args.name)
    settings = lora.train_settings(cfg)
    folder = input_dir(cfg) / name
    pairs = lora.dataset_pairs(folder)
    if not pairs:
        raise SetError(f'no dataset at {folder}; run "dataset {name} <set file>" first')
    uncaptioned = [p.name for p, txt in pairs if not txt.exists()]
    if uncaptioned:
        raise SetError(f"pictures without a caption file: {', '.join(uncaptioned[:5])}")
    target = lora.installed_path(cfg, name)
    if target.exists() and not args.replace:
        raise SetError(f"{target} exists; pass --replace to train again and overwrite it")
    print(f"LoRA \"{name}\": {len(pairs)} pictures, {settings['steps']} steps, rank {settings['rank']}, "
          f"learning rate {settings['learning_rate']}, on {settings['unet']}", flush=True)
    if args.plan:
        print(json.dumps({k: v for k, v in settings.items()}, indent=1))
        print("nothing was trained.")
        return
    t0 = time.time()
    state = {"next": 60}

    def tick():
        if time.time() - t0 >= state["next"]:
            print(f"  training... {int((time.time() - t0) / 60)} min", flush=True)
            state["next"] += 300

    with Server(cfg, args.url, output_dir(cfg) / "comfyavatar-train.log", args.keep_server) as server:
        server.run(lora.train_graph(name, cfg), tick, poll=5)
    path = lora.install_lora(cfg, name)
    info_file = folder / lora.INFO_FILE
    trigger = json.loads(info_file.read_text(encoding="utf-8")).get("trigger") if info_file.exists() else "<trigger>"
    print(f"trained in {(time.time() - t0) / 60:.0f} min -> {path}")
    print(f"loss chart: {output_dir(cfg) / 'loras'} ({name}_loss_*.png)")
    print("To use it, add to the persona file:")
    print(f'  "trigger": "{trigger}", "lora": {{"file": "{path.name}", "strength": 1.0}}')


# ---- check -------------------------------------------------------------------------------------

def stage_files(cfg):
    """{stage: [(loader kind, file name)]} for every stills profile, every video profile and the trainer."""
    out = {}
    for name in stills.model_names(cfg):
        m = stills.model_of(cfg, name)
        out[f"stills {name}"] = [(kind, m[kind]) for kind in ("unet", "clip", "vae")]
    m = cfg["model"]  # the trainer trains Z-Image, whatever the stills are made with
    for name in (cfg.get("video") or {}).get("profiles") or {}:
        p = video.profile_of(cfg, name)
        files = [("clip", p["clip"]), ("vae", p["vae"])]
        files += [("unet", p[k]) for k in ("unet", "unet_high", "unet_low") if p.get(k)]
        files += [("lora", p[k]) for k in ("lora_high", "lora_low") if p.get(k)]
        out[f"video {name}"] = files
    train_unet = ((cfg.get("lora") or {}).get("train") or {}).get("unet")
    if train_unet:
        out["train"] = [("unet", train_unet), ("clip", m["clip"]), ("vae", m["vae"])]
    return out


def missing_files(files, have):
    """The (kind, file) pairs ComfyUI does not list. have maps a loader kind to its installed names."""
    return [(kind, name) for kind, name in files if name not in (have.get(kind) or [])]


def update_needed(cfg, stage, nodes, clip_types):
    """What this ComfyUI is too old for, as lines: the nodes of a stage, and a stills model's text encoder type."""
    kind, _, name = stage.partition(" ")
    wanted = list(NODES[kind])
    out = []
    if kind == "stills":
        m = stills.model_of(cfg, name)
        wanted.append(m["latent"])
        if clip_types and m["clip_type"] not in clip_types:
            out.append(f"no text encoder type {m['clip_type']}")
    return [f"no node {n}" for n in wanted if n not in nodes] + out


def cmd_check(args):
    cfg = load_config(args.config)
    defaults = {f"stills {stills.model_of(cfg)['profile']}", f"video {(cfg.get('video') or {}).get('profile')}"}
    with Server(cfg, args.url, keep=args.keep_server) as server:
        stats = call(server.url, "/system_stats")
        have = {kind: installed(server.url, node, field) for kind, (node, field, _) in LOADERS.items()}
        nodes = set(call(server.url, "/object_info", timeout=180))
        clip_types = installed(server.url, "CLIPLoader", "type")
    system = stats.get("system", {})
    gb = 1024 ** 3
    print(f"ComfyUI {system.get('comfyui_version', '?')} at {server.url}, memory {system.get('ram_total', 0) / gb:.1f} GB")
    for dev in stats.get("devices", []):
        print(f"  {dev.get('name')}: {dev.get('vram_total', 0) / gb:.1f} GB")
    ok = True
    for stage, files in stage_files(cfg).items():
        label = stage + (" (default)" if stage in defaults else "")
        gone = missing_files(files, have)
        lacking = update_needed(cfg, stage, nodes, clip_types)
        if not gone and not lacking:
            print(f"{label}: ready")
            continue
        if stage in defaults or stage == "train":
            ok = False
        print(f"{label}: not ready")
        for what in lacking:
            print(f"  this ComfyUI has {what}: update ComfyUI")
        for kind, name in gone:
            print(f"  missing models/{LOADERS[kind][2]}/{name}")
            if name in SOURCES:
                print(f"    {SOURCES[name]}")
    if not ok:
        print("Run Install ComfyAvatar again and tick the pack that holds them, or download the missing files into "
              "the folders shown (under ComfyUI's models folder); then run check again.")


# ---- command line ------------------------------------------------------------------------------

def main(argv=None):
    ap = argparse.ArgumentParser(prog="avatar.py", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    def command(name, fn, text, server=False):
        p = sub.add_parser(name, help=text)
        p.add_argument("--config", help="another config file (default: config.json, with config.local.json over it)")
        if server:
            p.add_argument("--url", help="a ComfyUI server to use (default: http://127.0.0.1:<port of config>)")
            p.add_argument("--keep-server", action="store_true", help="leave a ComfyUI this run started running")
        p.set_defaults(fn=fn)
        return p

    for name, fn, text in (
        ("plan", cmd_plan, "print every prompt of the set; generates nothing"),
        ("run", cmd_run, "generate the pictures that are not there yet, then the contact sheets"),
        ("sheet", cmd_sheet, "rebuild the contact sheets"),
    ):
        p = command(name, fn, text, server=name == "run")
        p.add_argument("set_file")
        p.add_argument("--count", type=int, help="override the set's picture count")
        p.add_argument("--allow-repeats", action="store_true", help="reuse poses when the count exceeds the distinct poses")
        if name != "sheet":
            p.add_argument("--profile", help="the model to use: a stills profile of the config (default: config stills.profile)")
        if name == "run":
            p.add_argument("--chunk", type=int, help="pictures per submission (default: config chunk)")
            p.add_argument("--no-sheet", action="store_true", help="skip the contact sheets")
            p.add_argument("--again", action="store_true",
                           help="where the set holds pictures of another model, keep them in a folder of their own and make the set again")

    p = command("video", cmd_video, "animate the set's pictures into clips and join them into one MP4", server=True)
    p.add_argument("set_file")
    p.add_argument("--profile", help="a video profile of the config (default: config video.profile)")
    p.add_argument("--clips", type=int, help="how many pictures to animate, spread evenly over the set (default: all)")
    p.add_argument("--only", help="comma list of picture numbers, names or pose ids to animate")
    p.add_argument("--plan", action="store_true", help="print the motion prompt of every clip; generates nothing")
    p.add_argument("--no-join", action="store_true", help="make the clips but not the joined video")
    p.add_argument("--crf", type=int, default=17, help="quality of the joined video, lower is better (default 17)")

    p = command("join", cmd_join, "join the set's finished clips into one MP4 again")
    p.add_argument("set_file")
    p.add_argument("--only", help="comma list of picture numbers, names or pose ids to keep")
    p.add_argument("--crf", type=int, default=17, help="quality of the joined video, lower is better (default 17)")

    p = command("dataset", cmd_dataset, "export finished sets of one persona as a LoRA training dataset")
    p.add_argument("name", help="the dataset and LoRA name")
    p.add_argument("set_files", nargs="+")
    p.add_argument("--replace", action="store_true", help="rebuild a dataset folder that already exists")

    p = command("train", cmd_train, "train the character LoRA from a dataset and install it", server=True)
    p.add_argument("name", help="the dataset and LoRA name")
    p.add_argument("--plan", action="store_true", help="print the training settings; trains nothing")
    p.add_argument("--replace", action="store_true", help="overwrite a LoRA of this name that is already installed")

    command("check", cmd_check, "say which model files each stage still needs", server=True)

    p = sub.add_parser("models", help="which models are in use, and which others are here to use")
    p.set_defaults(fn=models.cmd_models)
    p = sub.add_parser("use", help="make the pictures, clips or accounts with another model or other files")
    p.add_argument("role", help="photos, clips or accounts")
    p.add_argument("model", nargs="?", help="the model (default: the one in use)")
    p.add_argument("--file", action="append", metavar="WHICH=FILE", help="another file for it, for example model=my-model.safetensors")
    p.add_argument("--steps", help="sampling steps (photos, accounts)")
    p.add_argument("--cfg", help="how closely the prompt is followed (photos, accounts)")
    p.add_argument("--reset", action="store_true", help="its standard files and settings again")
    p.add_argument("--anyway", action="store_true", help="also a file that is missing or looks made for another model")
    p.set_defaults(fn=models.cmd_use)

    args = ap.parse_args(argv)
    try:
        args.fn(args)
    except SetError as e:
        print("refused:", e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
