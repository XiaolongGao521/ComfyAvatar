"""The ComfyUI graphs the pipeline submits: pictures from text, a picture from a picture, and video clips.

A stack (studio.yaml, "stacks") names the model files and sampler settings. Two layouts:

    split        a diffusion model, a text encoder and a VAE as separate files (Anima, Z-Image)
    checkpoint   one checkpoint file with all three (SDXL: Illustrious, NoobAI)
"""
import os
import shutil
from pathlib import Path

from ..core import SetError, loras_dir

LAYOUTS = ("split", "checkpoint")
NEEDS = {"split": ("unet", "clip", "clip_type", "vae"), "checkpoint": ("checkpoint",)}
SAMPLING = ("steps", "cfg", "sampler", "scheduler")
# The models folder each file of a stack belongs in.
FOLDERS = {"unet": "diffusion_models", "clip": "text_encoders", "vae": "vae", "checkpoint": "checkpoints"}


def check_stack(stack):
    layout = stack.get("layout")
    if layout not in LAYOUTS:
        raise SetError(f'stack "{stack.get("name")}" needs "layout": split or checkpoint')
    missing = [k for k in NEEDS[layout] + SAMPLING if k not in stack]
    if missing:
        raise SetError(f'stack "{stack.get("name")}" lacks: {", ".join(missing)}')
    if stack.get("look") not in ("illustrated", "photoreal"):
        raise SetError(f'stack "{stack.get("name")}" needs "look": illustrated or photoreal')
    return stack


def stack_files(stack):
    """[(models folder, file name)] a stack loads."""
    return [(FOLDERS[k], stack[k]) for k in ("unet", "clip", "vae", "checkpoint") if stack.get(k)]


def sync_loras(studio, slug, loras):
    """Make an account's own LoRA files loadable and return the names ComfyUI knows them by.
    A file in accounts/<slug>/loras/ is linked into <ComfyUI>/models/loras/studio/<slug>/;
    any other name is taken as a file already in models/loras."""
    out = []
    own = studio.account_dir(slug) / "loras"
    for lora in loras:
        src = own / lora["file"]
        if not src.exists():
            out.append(lora)
            continue
        dst = loras_dir(studio.cfg) / "studio" / slug / lora["file"]
        if not dst.exists() or dst.stat().st_size != src.stat().st_size:
            dst.parent.mkdir(parents=True, exist_ok=True)
            if dst.exists():
                dst.unlink()
            try:
                os.link(src, dst)
            except OSError:  # another drive: copy instead
                shutil.copy2(src, dst)
        out.append({"file": str(Path("studio") / slug / lora["file"]), "strength": lora["strength"]})
    return out


def loaders(stack, loras):
    """The nodes that load the model. Returns (graph, model, clip, vae) with the last three as node outputs."""
    check_stack(stack)
    g = {}
    if stack["layout"] == "checkpoint":
        g["ckpt"] = {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": stack["checkpoint"]}}
        model, clip, vae = ["ckpt", 0], ["ckpt", 1], ["ckpt", 2]
        for i, lora in enumerate(loras):
            g[f"lora{i}"] = {"class_type": "LoraLoader", "inputs": {
                "model": model, "clip": clip, "lora_name": lora["file"],
                "strength_model": lora["strength"], "strength_clip": lora["strength"]}}
            model, clip = [f"lora{i}", 0], [f"lora{i}", 1]
        if stack.get("clip_skip"):
            g["skip"] = {"class_type": "CLIPSetLastLayer", "inputs": {"clip": clip, "stop_at_clip_layer": -abs(int(stack["clip_skip"]))}}
            clip = ["skip", 0]
        if stack.get("prediction") == "v":
            g["vpred"] = {"class_type": "ModelSamplingDiscrete", "inputs": {"model": model, "sampling": "v_prediction", "zsnr": True}}
            model = ["vpred", 0]
    else:
        g["unet"] = {"class_type": "UNETLoader", "inputs": {"unet_name": stack["unet"], "weight_dtype": "default"}}
        g["clip"] = {"class_type": "CLIPLoader", "inputs": {"clip_name": stack["clip"], "type": stack["clip_type"], "device": "default"}}
        g["vae"] = {"class_type": "VAELoader", "inputs": {"vae_name": stack["vae"]}}
        model, clip, vae = ["unet", 0], ["clip", 0], ["vae", 0]
        for i, lora in enumerate(loras):
            g[f"lora{i}"] = {"class_type": "LoraLoaderModelOnly", "inputs": {
                "model": model, "lora_name": lora["file"], "strength_model": lora["strength"]}}
            model = [f"lora{i}", 0]
        if stack.get("shift") is not None:
            g["shift"] = {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": model, "shift": stack["shift"]}}
            model = ["shift", 0]
    return g, model, clip, vae


def sampler(stack, model, positive, negative, latent, seed, denoise=1):
    return {"class_type": "KSampler", "inputs": {
        "model": model, "positive": positive, "negative": negative, "latent_image": latent, "seed": seed,
        "steps": stack["steps"], "cfg": stack["cfg"], "sampler_name": stack["sampler"],
        "scheduler": stack["scheduler"], "denoise": denoise}}


def stills_graph(jobs, stack, loras, prefix):
    """One graph for several pictures from text. The jobs share their LoRAs and their negative prompt.
    Every prompt is encoded before the first picture is sampled, so the text encoder loads once."""
    g, model, clip, vae = loaders(stack, loras)
    for n, job in enumerate(jobs):
        g[f"enc{n}"] = {"class_type": "CLIPTextEncode", "inputs": {"clip": clip, "text": job["prompt"]}}
    if stack["cfg"] == 1:
        # At CFG 1 the negative is not used: a zeroed copy of all prompts stands in, which also makes every encode come first.
        prev = "enc0"
        for n in range(1, len(jobs)):
            g[f"comb{n}"] = {"class_type": "ConditioningCombine", "inputs": {"conditioning_1": [prev, 0], "conditioning_2": [f"enc{n}", 0]}}
            prev = f"comb{n}"
        g["neg"] = {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": [prev, 0]}}
    else:
        g["neg"] = {"class_type": "CLIPTextEncode", "inputs": {"clip": clip, "text": jobs[0]["negative"]}}
    latent_node = stack.get("latent", "EmptyLatentImage")
    for n, job in enumerate(jobs):
        size = f"latent{job['width']}x{job['height']}"
        g.setdefault(size, {"class_type": latent_node, "inputs": {"width": job["width"], "height": job["height"], "batch_size": 1}})
        g[f"ks{n}"] = sampler(stack, model, [f"enc{n}", 0], ["neg", 0], [size, 0], job["seed"])
        g[f"dec{n}"] = {"class_type": "VAEDecode", "inputs": {"samples": [f"ks{n}", 0], "vae": vae}}
        g[f"save{n}"] = {"class_type": "SaveImage", "inputs": {"images": [f"dec{n}", 0], "filename_prefix": f"{prefix}/{job['name']}"}}
    return g


def img2img_graph(job, stack, loras, source, prefix):
    """One picture that starts from another. source is LoadImage's name for the starting picture."""
    g, model, clip, vae = loaders(stack, loras)
    g["pos"] = {"class_type": "CLIPTextEncode", "inputs": {"clip": clip, "text": job["prompt"]}}
    if stack["cfg"] == 1:
        g["neg"] = {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["pos", 0]}}
    else:
        g["neg"] = {"class_type": "CLIPTextEncode", "inputs": {"clip": clip, "text": job["negative"]}}
    g["image"] = {"class_type": "LoadImage", "inputs": {"image": source}}
    g["fit"] = {"class_type": "ImageScale", "inputs": {
        "image": ["image", 0], "upscale_method": "lanczos", "width": job["width"], "height": job["height"], "crop": "center"}}
    g["start"] = {"class_type": "VAEEncode", "inputs": {"pixels": ["fit", 0], "vae": vae}}
    g["ks"] = sampler(stack, model, ["pos", 0], ["neg", 0], ["start", 0], job["seed"], job["denoise"])
    g["dec"] = {"class_type": "VAEDecode", "inputs": {"samples": ["ks", 0], "vae": vae}}
    g["save"] = {"class_type": "SaveImage", "inputs": {"images": ["dec", 0], "filename_prefix": f"{prefix}/{job['name']}"}}
    return g


def cut_out(image, tolerance=28):
    """Make the plain background of a figure picture transparent: everything connected to the
    border whose colour stays within tolerance of the corner colour. Returns an RGBA image."""
    from PIL import Image, ImageChops, ImageDraw, ImageFilter
    rgb = image.convert("RGB")
    w, h = rgb.size
    marker = (255, 0, 255)
    work = rgb.copy()
    step = max(1, min(w, h) // 40)
    seeds = [(x, y) for x in range(0, w, step) for y in (0, h - 1)] + [(x, y) for y in range(0, h, step) for x in (0, w - 1)]
    corner = rgb.getpixel((0, 0))
    for seed in seeds:
        pixel = work.getpixel(seed)
        if pixel != marker and max(abs(a - b) for a, b in zip(pixel, corner)) <= tolerance * 2:
            ImageDraw.floodfill(work, seed, marker, thresh=tolerance)
    r, g, b = work.split()
    is_marker = ImageChops.multiply(ImageChops.multiply(r.point(lambda v: 255 if v == 255 else 0), g.point(lambda v: 255 if v == 0 else 0)),
                                    b.point(lambda v: 255 if v == 255 else 0))
    alpha = ImageChops.invert(is_marker).filter(ImageFilter.MinFilter(3)).filter(ImageFilter.GaussianBlur(1.2))
    out = rgb.convert("RGBA")
    out.putalpha(alpha)
    return out


def compose(figure, place, where, size, tolerance=28):
    """Set the cut-out figure into the place picture. where is {"scale", "x", "y"}: the figure's height
    as a share of the picture's, and the point (shares of width and height) where its feet stand."""
    from PIL import Image
    width, height = size
    canvas = place.convert("RGB").resize((width, height), Image.LANCZOS)
    cut = cut_out(figure, tolerance)
    box = cut.getchannel("A").point(lambda v: 255 if v > 24 else 0).getbbox()
    if box is None:
        raise SetError("the figure picture has no plain background to cut away (ask for a simple white background)")
    cut = cut.crop(box)
    new_h = max(8, round(height * where["scale"]))
    new_w = max(8, round(cut.width * new_h / cut.height))
    cut = cut.resize((new_w, new_h), Image.LANCZOS)
    left = round(width * where["x"] - new_w / 2)
    top = round(height * where["y"] - new_h)
    canvas.paste(cut, (left, top), cut)
    return canvas
