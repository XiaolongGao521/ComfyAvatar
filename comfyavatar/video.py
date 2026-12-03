"""Video stage: one image-to-video clip per chosen picture of a finished set, joined into one MP4.

A clip starts on the still, so the face, outfit and place come from the picture; the prompt
only says how she and the camera move. One clip is one ComfyUI job, so a stopped run resumes
at the first clip that is missing.
"""
import json
import os
import time
from fractions import Fraction
from pathlib import Path

from .core import SetError, check_text
from .stills import picture_of

# The frame width and height must be a multiple of this (the model's latent grid).
KINDS = {"wan22-14b": 16, "wan22-5b": 32}


def frames_for(seconds, fps):
    """Wan makes 4k+1 frames: 5 s at 16 fps is 81."""
    return max(1, int(seconds * fps) // 4) * 4 + 1


def profile_of(cfg, name=None):
    """One video profile of the config, checked, with its frame count and negative prompt filled in."""
    video = cfg.get("video") or {}
    name = name or video.get("profile")
    profiles = video.get("profiles") or {}
    if name not in profiles:
        raise SetError(f'video profile "{name}" is not in the config (there: {", ".join(profiles) or "none"})')
    p = dict(profiles[name], name=name)
    kind = p.get("kind")
    if kind not in KINDS:
        raise SetError(f'video profile "{name}" needs "kind": one of {", ".join(KINDS)}')
    need = ["clip", "vae", "width", "height", "seconds", "fps", "shift", "steps", "cfg", "sampler", "scheduler"]
    need += ["unet_high", "unet_low", "split_step"] if kind == "wan22-14b" else ["unet"]
    missing = [k for k in need if k not in p]
    if missing:
        raise SetError(f'video profile "{name}" lacks: {", ".join(missing)}')
    if p["width"] % KINDS[kind] or p["height"] % KINDS[kind]:
        raise SetError(f'video profile "{name}": width and height must be multiples of {KINDS[kind]}')
    if kind == "wan22-14b":
        if not 0 < p["split_step"] < p["steps"]:
            raise SetError(f'video profile "{name}": split_step must lie between 0 and steps')
        if bool(p.get("lora_high")) != bool(p.get("lora_low")):
            raise SetError(f'video profile "{name}": give both lora_high and lora_low, or neither')
    p["frames"] = frames_for(p["seconds"], p["fps"])
    p["negative"] = p.get("negative") or video.get("negative", "")
    return p


def motion_prompt(row, library):
    """What moves in the clip: the pose's motion (or the library default), then the shared motion style."""
    motion = row.get("motion") or library.get("motion_default", "")
    if not motion:
        raise SetError(f'pose "{row.get("pose")}" has no "motion" and library.json has no "motion_default"')
    text = f"{motion} {library.get('motion_style', '')}".strip()
    check_text(f"motion of {row.get('pose')}", text)
    return text


def pick_clips(rows, set_dir, count=None, only=None):
    """The pictures that become clips: the finished ones, narrowed by --only or spread evenly to --clips."""
    done = [r for r in rows if picture_of(set_dir, r) is not None]
    if only:
        wanted = {w.strip() for w in only.split(",") if w.strip()}
        chosen = [r for r in done if {str(r["index"]), r["name"], r["pose"]} & wanted]
        known = {x for r in done for x in (str(r["index"]), r["name"], r["pose"])}
        unknown = sorted(wanted - known)
        if unknown:
            raise SetError(f"--only names no finished picture: {', '.join(unknown)}")
        return chosen
    if count and count < len(done):
        return [done[int(i * len(done) / count)] for i in range(count)]
    return done


def clip_of(set_dir, row):
    found = sorted((Path(set_dir) / "clips").glob(f"{row['name']}_*.mp4"))
    return found[0] if found else None


def clip_graph(row, picture_ref, prompt, profile, prefix):
    """The ComfyUI API graph of one clip. picture_ref is LoadImage's name for the still."""
    p = profile
    g = {
        "clip": {"class_type": "CLIPLoader", "inputs": {"clip_name": p["clip"], "type": "wan", "device": "default"}},
        "vae": {"class_type": "VAELoader", "inputs": {"vae_name": p["vae"]}},
        "pos": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["clip", 0], "text": prompt}},
        "neg": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["clip", 0], "text": p["negative"]}},
        "image": {"class_type": "LoadImage", "inputs": {"image": picture_ref}},
    }
    size = {"width": p["width"], "height": p["height"], "length": p["frames"], "batch_size": 1}
    sampling = {"steps": p["steps"], "cfg": p["cfg"], "sampler_name": p["sampler"], "scheduler": p["scheduler"]}
    if p["kind"] == "wan22-14b":
        # Two models share the steps: the high-noise one lays out the motion, the low-noise one finishes the detail.
        for part in ("high", "low"):
            g[f"unet_{part}"] = {"class_type": "UNETLoader", "inputs": {"unet_name": p[f"unet_{part}"], "weight_dtype": "default"}}
            model = f"unet_{part}"
            if p.get(f"lora_{part}"):
                g[f"lora_{part}"] = {"class_type": "LoraLoaderModelOnly", "inputs": {
                    "model": [model, 0], "lora_name": p[f"lora_{part}"], "strength_model": 1.0}}
                model = f"lora_{part}"
            g[f"shift_{part}"] = {"class_type": "ModelSamplingSD3", "inputs": {"model": [model, 0], "shift": p["shift"]}}
        g["i2v"] = {"class_type": "WanImageToVideo", "inputs": dict(
            size, positive=["pos", 0], negative=["neg", 0], vae=["vae", 0], start_image=["image", 0])}
        g["ks_high"] = {"class_type": "KSamplerAdvanced", "inputs": dict(
            sampling, model=["shift_high", 0], positive=["i2v", 0], negative=["i2v", 1], latent_image=["i2v", 2],
            add_noise="enable", noise_seed=row["seed"], start_at_step=0, end_at_step=p["split_step"],
            return_with_leftover_noise="enable")}
        g["ks_low"] = {"class_type": "KSamplerAdvanced", "inputs": dict(
            sampling, model=["shift_low", 0], positive=["i2v", 0], negative=["i2v", 1], latent_image=["ks_high", 0],
            add_noise="disable", noise_seed=0, start_at_step=p["split_step"], end_at_step=10000,
            return_with_leftover_noise="disable")}
        samples = "ks_low"
    else:
        g["unet"] = {"class_type": "UNETLoader", "inputs": {"unet_name": p["unet"], "weight_dtype": "default"}}
        g["shift"] = {"class_type": "ModelSamplingSD3", "inputs": {"model": ["unet", 0], "shift": p["shift"]}}
        g["i2v"] = {"class_type": "Wan22ImageToVideoLatent", "inputs": dict(size, vae=["vae", 0], start_image=["image", 0])}
        g["ks"] = {"class_type": "KSampler", "inputs": dict(
            sampling, model=["shift", 0], positive=["pos", 0], negative=["neg", 0], latent_image=["i2v", 0],
            seed=row["seed"], denoise=1)}
        samples = "ks"
    g["dec"] = {"class_type": "VAEDecode", "inputs": {"samples": [samples, 0], "vae": ["vae", 0]}}
    g["video"] = {"class_type": "CreateVideo", "inputs": {"images": ["dec", 0], "fps": p["fps"]}}
    g["save"] = save_node(["video", 0], prefix)
    return g


def save_node(video, prefix):
    return {"class_type": "SaveVideo", "inputs": {"video": video, "filename_prefix": prefix, "format": "mp4", "format.codec": "h264"}}


def make_clips(server, set_name, rows, set_dir, profile, library, times):
    for n, row in enumerate(rows, start=1):
        pic = picture_of(set_dir, row)
        t0 = time.time()
        graph = clip_graph(row, f"sets/{set_name}/{pic.name} [output]", motion_prompt(row, library), profile,
                           f"sets/{set_name}/clips/{row['name']}")
        server.run(graph, poll=3)
        clip = clip_of(set_dir, row)
        if clip is None:
            raise SetError(f"ComfyUI finished clip {row['name']} but no file is in {Path(set_dir) / 'clips'}")
        times[row["name"]] = round(time.time() - t0, 1)
        print(f"  {times[row['name']]:7.1f}s  clip {n}/{len(rows)}  {clip.name}", flush=True)


def join_clips(paths, out_path, crf=17):
    """Join clips into one H.264 MP4, re-encoded so clips of any codec join. Returns (frames, seconds)."""
    try:
        import av
    except ImportError:
        raise SetError("joining clips needs PyAV: run this with ComfyUI's Python")
    paths = [str(p) for p in paths]
    if not paths:
        raise SetError("no clips to join")
    with av.open(paths[0]) as first:
        stream = first.streams.video[0]
        rate = Fraction(stream.average_rate)
        width, height = stream.codec_context.width, stream.codec_context.height
    part = Path(out_path).with_name(Path(out_path).stem + ".part.mp4")
    frames = 0
    with av.open(str(part), "w") as out:
        target = out.add_stream("libx264", rate=rate)
        target.width, target.height, target.pix_fmt = width, height, "yuv420p"
        target.options = {"crf": str(crf), "preset": "medium"}
        for path in paths:
            with av.open(path) as clip:
                for frame in clip.decode(video=0):
                    frame = frame.reformat(width=width, height=height, format="yuv420p")
                    frame.pts = frames
                    frame.time_base = 1 / rate
                    try:
                        frame.pict_type = 0  # let the encoder choose the frame types anew
                    except (TypeError, ValueError, AttributeError):
                        pass
                    frames += 1
                    out.mux(target.encode(frame))
        out.mux(target.encode(None))
    os.replace(part, out_path)
    return frames, float(frames / rate)


def write_manifest(set_dir, set_name, profile, rows, times):
    clips = []
    for r in rows:
        clip = clip_of(set_dir, r)
        clips.append({"name": r["name"], "picture": r.get("file"), "clip": clip.name if clip else None,
                      "seed": r["seed"], "seconds_to_make": times.get(r["name"])})
    manifest = {"set": set_name, "profile": {k: v for k, v in profile.items() if k != "negative"}, "clips": clips}
    (Path(set_dir) / "video.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False), encoding="utf-8")
