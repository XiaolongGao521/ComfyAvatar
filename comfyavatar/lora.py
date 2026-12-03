"""Character LoRA stage: a training dataset from the persona's own finished pictures, and the training job.

The dataset is plain pictures with a caption file each (the layout ComfyUI's dataset loader,
ai-toolkit and musubi-tuner all read). A caption names the persona by its trigger word and
describes what changes between pictures (shot, outfit, pose, place) but not the face: what the
captions leave out is what the trigger word learns.
"""
import json
import shutil
from pathlib import Path

from .core import SetError, input_dir, loras_dir, output_dir
from .stills import picture_of

TRAIN_DEFAULTS = {
    "steps": 2000, "learning_rate": 0.0001, "rank": 16, "batch_size": 1, "grad_accumulation_steps": 1,
    "optimizer": "AdamW", "loss_function": "MSE", "seed": 1, "training_dtype": "bf16", "lora_dtype": "bf16",
    "quantized_backward": False, "algorithm": "LoRA", "gradient_checkpointing": True, "checkpoint_depth": 1,
    "offloading": False, "bucket_mode": False, "bypass_mode": False,
}
INFO_FILE = "_dataset.json"


def caption_for(row, trigger):
    return f"{row['shot']} of {trigger}, a woman. She wears {row['outfit']} and {row['action']}, in {row['place_text']}."


def dataset_size(cfg):
    size = (cfg.get("lora") or {}).get("dataset_size") or [704, 1056]
    if len(size) != 2 or any(not isinstance(v, int) or v % 16 for v in size):
        raise SetError('config lora "dataset_size" is [width, height], both multiples of 16')
    return size


def fit(image, width, height):
    """Scale to cover the target, then cut the centre: no stretching."""
    from PIL import Image
    scale = max(width / image.width, height / image.height)
    w, h = max(width, round(image.width * scale)), max(height, round(image.height * scale))
    image = image.resize((w, h), Image.LANCZOS)
    left, top = (w - width) // 2, (h - height) // 2
    return image.crop((left, top, left + width, top + height))


def dataset_rows(sources):
    """The pictures worth training on: finished ones, and not the poses that cover the face.
    sources is a list of (set name, set_dir, manifest rows). Returns [(file stem, picture, row)]."""
    out = []
    for set_name, set_dir, rows in sources:
        for row in rows:
            pic = picture_of(set_dir, row)
            if pic is not None and not row.get("masked"):
                out.append((f"{set_name}-{row['name']}", pic, row))
    return out


def export_dataset(cfg, name, persona, sources, replace=False):
    """Write <ComfyUI input>/<name>/: one resized PNG and one caption .txt per picture. Returns (folder, count)."""
    try:
        from PIL import Image
    except ImportError:
        raise SetError("the dataset needs Pillow: run this with ComfyUI's Python")
    trigger = persona.get("trigger")
    if not trigger:
        raise SetError('the persona needs a "trigger": one made-up word the LoRA will answer to (for example "mirae7x")')
    width, height = dataset_size(cfg)
    items = dataset_rows(sources)
    if not items:
        raise SetError("no finished pictures in these sets; run them first")
    folder = input_dir(cfg) / name
    if folder.exists() and any(folder.iterdir()):
        if not replace:
            raise SetError(f"{folder} already holds a dataset; pass --replace to rebuild it")
        for old in list(folder.glob("*.png")) + list(folder.glob("*.txt")) + [folder / INFO_FILE]:
            if old.is_file():
                old.unlink()
    folder.mkdir(parents=True, exist_ok=True)
    for stem, pic, row in items:
        with Image.open(pic) as source:
            fit(source.convert("RGB"), width, height).save(folder / f"{stem}.png")
        (folder / f"{stem}.txt").write_text(caption_for(row, trigger), encoding="utf-8")
    info = {"name": name, "persona": persona.get("name"), "trigger": trigger, "size": [width, height],
            "pictures": len(items), "sets": [s[0] for s in sources]}
    (folder / INFO_FILE).write_text(json.dumps(info, indent=1), encoding="utf-8")
    return folder, len(items)


def dataset_pairs(folder):
    """(picture, caption file) of every picture in a dataset folder; the caption may be missing."""
    folder = Path(folder)
    if not folder.is_dir():
        return []
    pics = sorted(p for p in folder.iterdir() if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"))
    return [(p, p.with_suffix(".txt")) for p in pics]


def train_settings(cfg):
    given = (cfg.get("lora") or {}).get("train") or {}
    if not given.get("unet"):
        raise SetError('config lora.train needs "unet": the model file to train on')
    unknown = sorted(set(given) - set(TRAIN_DEFAULTS) - {"unet"})
    if unknown:
        raise SetError(f"config lora.train has settings the trainer does not take: {', '.join(unknown)}")
    return dict(TRAIN_DEFAULTS, **given)


def train_graph(name, cfg):
    """ComfyUI's own trainer: load the dataset folder, encode it once, train, save the LoRA and a loss chart."""
    m, t = cfg["model"], train_settings(cfg)
    train = {k: v for k, v in t.items() if k != "unet"}
    train.update(model=["unet", 0], latents=["make", 0], positive=["make", 1], existing_lora="[None]")
    return {
        "unet": {"class_type": "UNETLoader", "inputs": {"unet_name": t["unet"], "weight_dtype": "default"}},
        "clip": {"class_type": "CLIPLoader", "inputs": {"clip_name": m["clip"], "type": m["clip_type"], "device": "default"}},
        "vae": {"class_type": "VAELoader", "inputs": {"vae_name": m["vae"]}},
        "data": {"class_type": "LoadImageTextDataSetFromFolder", "inputs": {"folder": name}},
        "make": {"class_type": "MakeTrainingDataset", "inputs": {
            "images": ["data", 0], "vae": ["vae", 0], "clip": ["clip", 0], "texts": ["data", 1]}},
        "train": {"class_type": "TrainLoraNode", "inputs": train},
        "save": {"class_type": "SaveLoRA", "inputs": {"lora": ["train", 0], "prefix": f"loras/{name}", "steps": ["train", 2]}},
        "loss": {"class_type": "LossGraphNode", "inputs": {"loss": ["train", 1], "filename_prefix": f"loras/{name}_loss"}},
    }


def newest_lora(cfg, name):
    """The file the trainer saved last for this name (ComfyUI writes <output>/loras/<name>_<steps>_steps_00001_.safetensors)."""
    found = sorted((output_dir(cfg) / "loras").glob(f"{name}_*_steps_*.safetensors"), key=lambda p: p.stat().st_mtime)
    return found[-1] if found else None


def installed_path(cfg, name):
    return loras_dir(cfg) / f"{name}.safetensors"


def install_lora(cfg, name):
    """Copy the trained file to where ComfyUI loads LoRAs from. Returns the installed path."""
    src = newest_lora(cfg, name)
    if src is None:
        raise SetError(f"training finished but no {name}_*_steps_*.safetensors is in {output_dir(cfg) / 'loras'}")
    dst = installed_path(cfg, name)
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    return dst
