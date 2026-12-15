"""Stills stage: one persona, a list of looks, one prompt per picture with its own pose and framing.

Every prompt of a chunk is encoded before the first picture is sampled, so the text encoder
loads once per chunk.
"""
import json
import random
import re
import time
from pathlib import Path

from .core import MODEL_BASES, SetError, check_text, chunks, lora_base, validate_persona

Z_IMAGE = "z-image"  # the profile name of the config's own "model"
MODEL_KEYS = ("base", "unet", "clip", "clip_type", "vae", "shift", "steps", "cfg", "sampler", "scheduler")


def model_names(cfg):
    """The stills profiles of the config: Z-Image, then those under "stills.profiles"."""
    return [Z_IMAGE] + [n for n in (cfg.get("stills") or {}).get("profiles") or {} if n != Z_IMAGE]


def model_of(cfg, name=None):
    """The model the pictures are made with, checked: its files and its sampler settings.
    "z-image" is the config's "model", which the LoRA trainer uses too, whatever the stills run on."""
    section = cfg.get("stills") or {}
    name = name or section.get("profile") or Z_IMAGE
    if name not in model_names(cfg):
        raise SetError(f'stills profile "{name}" is not in the config (there: {", ".join(model_names(cfg))})')
    m = dict(cfg["model"], base=Z_IMAGE) if name == Z_IMAGE else dict(section["profiles"][name])
    missing = [k for k in MODEL_KEYS if k not in m]
    if missing:
        raise SetError(f'stills profile "{name}" lacks: {", ".join(missing)}')
    if m["base"] not in MODEL_BASES:
        raise SetError(f'stills profile "{name}": "base" is one of {", ".join(MODEL_BASES)}')
    m.setdefault("latent", "EmptySD3LatentImage")
    m.setdefault("negative", "")
    return dict(m, profile=name)


def persona_text(persona, masked=False):
    """The fixed description that keeps the face the same. A masked pose drops the lips.
    A persona with a trained LoRA leads with its trigger word. "body_first": true puts the figure
    ahead of the face: what comes first weighs most, and a long face otherwise crowds out the body.
    The trigger words of "body_loras" open the body text."""
    body = ", ".join([b["trigger"] for b in persona.get("body_loras") or [] if b.get("trigger")] + [persona["body"].strip()])
    if persona.get("body_first"):
        who = f"a {persona['age']}-year-old woman with {body}. She is a {persona['face'].strip()}"
    else:
        who = f"a {persona['age']}-year-old {persona['face'].strip()}"
    if persona.get("lora"):
        who = f"{persona['trigger']}, {who}"
    parts = [who]
    if not masked and str(persona.get("lips", "")).strip():
        parts.append(persona["lips"].strip())
    if not persona.get("body_first"):
        parts.append(body)
    return ", ".join(parts)


def persona_loras(persona):
    """The LoRAs the model passes through, in order: the persona's trained one, then its body LoRAs."""
    return ([persona["lora"]] if persona.get("lora") else []) + list(persona.get("body_loras") or [])


def for_base(persona, base):
    """The persona with only the LoRAs trained on this model family, and the files left out. On another
    family a LoRA does nothing or harm. Without her own LoRA the description alone keeps the face."""
    gone = [x["file"] for x in persona_loras(persona) if lora_base(x) != base]
    if not gone:
        return persona, []
    out = {k: v for k, v in persona.items() if k not in ("lora", "body_loras")}
    if persona.get("lora") and lora_base(persona["lora"]) == base:
        out["lora"] = persona["lora"]
    body = [b for b in persona.get("body_loras") or [] if lora_base(b) == base]
    if body:
        out["body_loras"] = body
    return out, gone


def without_missing_body_loras(persona, have):
    """The persona with only the body LoRAs ComfyUI lists in have, and the files left out. A body LoRA
    shapes the figure only, so the pictures can be made without one that is not installed (the
    persona's own LoRA keeps the face: that one is never dropped)."""
    have = {str(name).replace("\\", "/") for name in have}
    body = persona.get("body_loras") or []
    gone = [b["file"] for b in body if b["file"].replace("\\", "/") not in have]
    if not gone:
        return persona, []
    kept = [b for b in body if b["file"] not in gone]
    out = {k: v for k, v in persona.items() if k != "body_loras"}
    if kept:
        out["body_loras"] = kept
    return out, gone


def build_prompt(persona, outfit, place_text, pose, style):
    """Shot type first: it is what the model follows for framing."""
    who = persona_text(persona, masked=bool(pose.get("masked")))
    return f"{pose['shot'].strip()} of {who}. She wears {outfit.strip()} and {pose['action'].strip()}, in {place_text.strip()}. {style.strip()}"


def resolve_place(look, library):
    place = look.get("place")
    if isinstance(place, str):
        if place not in library.get("places", {}):
            raise SetError(f'place "{place}" is not in library.json')
        place = dict(library["places"][place], id=place)
    if not isinstance(place, dict) or not str(place.get("text", "")).strip():
        raise SetError("a look needs a place: a key of library.json places, or {\"text\": ...}")
    return place


def split_count(count, parts):
    base, extra = divmod(count, parts)
    return [base + (1 if i < extra else 0) for i in range(parts)]


def plan_jobs(spec, library, allow_repeats=False):
    """Turn a set file into the list of pictures. Returns (jobs, warnings). Deterministic for a seed."""
    persona = spec["persona_data"]
    validate_persona(persona)
    looks = spec.get("looks") or []
    if not looks:
        raise SetError("a set needs at least one look")
    count = spec.get("count")
    if not isinstance(count, int) or count < 1:
        raise SetError('"count" must be a whole number of 1 or more')
    seed = int(spec.get("seed", 1))
    style = spec.get("style") or library.get("style", "")
    rng = random.Random(seed)
    jobs, warnings = [], []
    for look, wanted in zip(looks, split_count(count, len(looks))):
        outfit = str(look.get("outfit", "")).strip()
        if not outfit:
            raise SetError("a look needs an outfit")
        place = resolve_place(look, library)
        look_style = str(look.get("style") or style)  # a look may bring its own lighting and film look
        check_text("outfit", outfit)
        check_text("place", place["text"])
        check_text("style", look_style)
        poses = list(library.get("poses", [])) + list(place.get("poses", []))
        only = look.get("pose_ids")
        if only:
            poses = [p for p in poses if p["id"] in only]
        if not poses:
            raise SetError(f"no poses for the look in {place['text']}")
        for p in poses:
            check_text(f"pose {p['id']}", " ".join([p["shot"], p["action"], p.get("motion", "")]))
        order = poses[:]
        rng.shuffle(order)
        if wanted > len(order) and not allow_repeats:
            warnings.append(
                f'look "{outfit[:40]}": {wanted} pictures asked, {len(order)} distinct poses; made {len(order)} '
                "(a repeated prompt gives a near-copy; add poses or pass --allow-repeats)"
            )
            wanted = len(order)
        for k in range(wanted):
            pose = order[k % len(order)]
            idx = len(jobs) + 1
            jobs.append({
                "index": idx,
                "name": f"{idx:03d}-{pose['id']}",
                "pose": pose["id"],
                "outfit": outfit,
                "place": place.get("id") or place["text"][:40],
                "seed": seed + idx,
                "prompt": build_prompt(persona, outfit, place["text"], pose, look_style),
                # What the later stages need: the caption parts for training, the motion for video.
                "shot": pose["shot"].strip(),
                "action": pose["action"].strip(),
                "place_text": place["text"].strip(),
                "masked": bool(pose.get("masked")),
                "motion": str(pose.get("motion", "")).strip(),
            })
    return jobs, warnings


def build_graph(jobs, cfg, prefix, loras=None):
    """One ComfyUI API graph for a chunk. Every sampler's negative depends on all the prompts, so each
    prompt is encoded before any sampling and the text encoder loads once. At CFG 1 the negative is
    unused: a zeroed copy of the prompts. Above it, it is the model's negative text, passed through one
    ConditioningAverage per prompt at strength 1.0, which leaves the text's own encoding unchanged.
    loras is a list of {"file", "strength"} (or one of them), as persona_loras gives it: the model
    passes through each in turn."""
    if isinstance(loras, dict):
        loras = [loras]
    m = model_of(cfg)
    g = {
        "unet": {"class_type": "UNETLoader", "inputs": {"unet_name": m["unet"], "weight_dtype": "default"}},
        "clip": {"class_type": "CLIPLoader", "inputs": {"clip_name": m["clip"], "type": m["clip_type"], "device": "default"}},
        "vae": {"class_type": "VAELoader", "inputs": {"vae_name": m["vae"]}},
        "latent": {"class_type": m["latent"], "inputs": {"width": cfg["width"], "height": cfg["height"], "batch_size": 1}},
    }
    model = "unet"
    for n, lora in enumerate(loras or []):
        node = "lora" if n == 0 else f"lora{n}"
        g[node] = {"class_type": "LoraLoaderModelOnly", "inputs": {
            "model": [model, 0], "lora_name": lora["file"], "strength_model": lora.get("strength", 1.0)}}
        model = node
    g["shift"] = {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": [model, 0], "shift": m["shift"]}}
    for n, job in enumerate(jobs):
        g[f"enc{n}"] = {"class_type": "CLIPTextEncode", "inputs": {"clip": ["clip", 0], "text": job["prompt"]}}
    if m["cfg"] == 1:
        prev = "enc0"
        for n in range(1, len(jobs)):
            g[f"comb{n}"] = {"class_type": "ConditioningCombine", "inputs": {"conditioning_1": [prev, 0], "conditioning_2": [f"enc{n}", 0]}}
            prev = f"comb{n}"
        g["neg"] = {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": [prev, 0]}}
    else:
        g["negtext"] = {"class_type": "CLIPTextEncode", "inputs": {"clip": ["clip", 0], "text": m["negative"]}}
        prev = "negtext"
        for n in range(len(jobs)):
            node = "neg" if n == len(jobs) - 1 else f"after{n}"
            g[node] = {"class_type": "ConditioningAverage", "inputs": {
                "conditioning_to": [prev, 0], "conditioning_from": [f"enc{n}", 0], "conditioning_to_strength": 1.0}}
            prev = node
    for n, job in enumerate(jobs):
        g[f"ks{n}"] = {
            "class_type": "KSampler",
            "inputs": {
                "model": ["shift", 0], "positive": [f"enc{n}", 0], "negative": ["neg", 0], "latent_image": ["latent", 0],
                "seed": job["seed"], "steps": m["steps"], "cfg": m["cfg"], "sampler_name": m["sampler"],
                "scheduler": m["scheduler"], "denoise": 1,
            },
        }
        g[f"dec{n}"] = {"class_type": "VAEDecode", "inputs": {"samples": [f"ks{n}", 0], "vae": ["vae", 0]}}
        g[f"save{n}"] = {"class_type": "SaveImage", "inputs": {"images": [f"dec{n}", 0], "filename_prefix": f"{prefix}/{job['name']}"}}
    return g


def picture_of(set_dir, job):
    """The saved picture of a job, or None. ComfyUI names it <name>_00001_.png."""
    found = sorted(Path(set_dir).glob(f"{job['name']}_*.png"))
    return found[0] if found else None


def pending_jobs(set_dir, jobs):
    return [j for j in jobs if picture_of(set_dir, j) is None]


def run_chunk(server, jobs, cfg, prefix, set_dir, times, loras=None):
    state = {"last": time.time()}
    waiting = {j["name"]: j for j in jobs}

    def tick():
        for name in list(waiting):
            pic = picture_of(set_dir, waiting[name])
            if pic is not None:
                now = time.time()
                times[name] = round(now - state["last"], 1)
                state["last"] = now
                print(f"  {times[name]:6.1f}s  {pic.name}", flush=True)
                del waiting[name]

    server.run(build_graph(jobs, cfg, prefix, loras), tick)


def write_manifest(set_dir, spec, cfg, jobs, times):
    rows = []
    for j in jobs:
        pic = picture_of(set_dir, j)
        rows.append(dict(j, file=pic.name if pic else None, seconds=times.get(j["name"])))
    manifest = {
        "set": spec["name"], "persona": spec.get("persona"), "seed": spec.get("seed", 1),
        "model": model_of(cfg), "lora": spec["persona_data"].get("lora"),
        "body_loras": spec["persona_data"].get("body_loras"),
        "width": cfg["width"], "height": cfg["height"], "pictures": rows,
    }
    (Path(set_dir) / "manifest.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False), encoding="utf-8")


def made_with(set_dir):
    """The model the set's pictures were made with, as its manifest records it: (profile, model file), or None.
    A manifest from before there were profiles is Z-Image's; the file is None where it does not say."""
    try:
        data = json.loads((Path(set_dir) / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    model = data.get("model") or {}
    return model.get("profile", Z_IMAGE), model.get("unet")


def set_aside(set_dir, label):
    """Rename a set's folder, so the set can be made again beside it. Returns where the pictures are now."""
    set_dir = Path(set_dir)
    label = re.sub(r"[^A-Za-z0-9._-]+", "-", label).strip("-.")
    for n in range(1, 1000):
        new = set_dir.with_name(f"{set_dir.name}-{label}" + (f"-{n}" if n > 1 else ""))
        if not new.exists():
            break
    try:
        set_dir.rename(new)
    except OSError as e:
        raise SetError(f"{set_dir} could not be renamed ({e.strerror}): close what has it open, such as a picture or ComfyUI")
    return new


def read_manifest(set_dir):
    """The pictures a run made, as the video and training stages take them."""
    path = Path(set_dir) / "manifest.json"
    if not path.exists():
        raise SetError(f"no manifest in {set_dir}: run the set first")
    rows = json.loads(path.read_text(encoding="utf-8")).get("pictures", [])
    if any("shot" not in r or "motion" not in r for r in rows):
        raise SetError("this set was made by an older version: run the set once more (finished pictures are kept, the manifest is rewritten)")
    return rows


def make_sheets(set_dir, jobs, cols=6, per_sheet=30):
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        raise SetError("the contact sheet needs Pillow: run this with ComfyUI's Python")
    done = [(j, picture_of(set_dir, j)) for j in jobs]
    done = [(j, p) for j, p in done if p is not None]
    out = []
    cell_w, cell_h, pad = 256, 384, 6
    for s, group in enumerate(chunks(done, per_sheet), start=1):
        rows = (len(group) + cols - 1) // cols
        canvas = Image.new("RGB", (cols * (cell_w + pad) + pad, rows * (cell_h + pad) + pad), (24, 24, 24))
        draw = ImageDraw.Draw(canvas)
        for i, (job, pic) in enumerate(group):
            x = pad + (i % cols) * (cell_w + pad)
            y = pad + (i // cols) * (cell_h + pad)
            canvas.paste(Image.open(pic).convert("RGB").resize((cell_w, cell_h), Image.LANCZOS), (x, y))
            label = job["name"][:30]
            draw.rectangle([x, y, x + 8 + 7 * len(label), y + 16], fill=(0, 0, 0))
            draw.text((x + 4, y + 2), label, fill=(255, 255, 255))
        path = Path(set_dir) / f"sheet-{s:02d}.jpg"
        canvas.save(path, quality=88)
        out.append(path)
    return out
