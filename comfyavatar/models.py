"""Which models the pictures, the clips and the accounts are made with, and choosing others after the install.

    python avatar.py models                                        what is used, and what else is here
    python avatar.py use photos moody-moss                         another model for the pictures
    python avatar.py use photos --file model=my-z-image.safetensors --steps 12
    python avatar.py use accounts anima-turbo --file model=anima-turbo-v1.2b.safetensors
    python avatar.py use photos z-image --reset                    its standard files and settings again

A choice goes into config.local.json, over config.json and studio/studio.yaml, which stay as they are.
The setup window's page "Models in use" runs this same module:

    python -m comfyavatar.models show                              everything above as JSON
    python -m comfyavatar.models set photos=z-image photos/z-image/unet=my-z-image.safetensors

Only .safetensors files in ComfyUI's own model folders can be chosen: they hold numbers and no code.
Their headers say which model family they belong to, so a file of another family is refused.
"""
import argparse
import json
import math
import os
import re
import struct
import sys
from pathlib import Path

from . import install, stills, video
from .core import ROOT, SetError, load_json, merge

LOCAL_CONFIG = ROOT / "config.local.json"
CHOSEN = "chosen"  # config.local.json: the sections whose profile the user picked; the installer leaves those alone
FILE_TYPES = (".safetensors", ".sft")
# ComfyUI's folders under "models" for each kind of file, as its folder_paths.py has them.
FOLDERS = {
    "unet": ("diffusion_models", "unet"), "clip": ("text_encoders", "clip"), "vae": ("vae",),
    "checkpoint": ("checkpoints",), "lora": ("loras",),
}
# The files a model can have: config key -> (kind, the name on the command line, the name in the window)
SLOTS = {
    "checkpoint": ("checkpoint", "checkpoint", "Checkpoint"),
    "unet": ("unet", "model", "Model"),
    "unet_high": ("unet", "model-high", "High-noise model"),
    "unet_low": ("unet", "model-low", "Low-noise model"),
    "lora_high": ("lora", "lora-high", "High-noise LoRA"),
    "lora_low": ("lora", "lora-low", "Low-noise LoRA"),
    "clip": ("clip", "text-encoder", "Text encoder"),
    "vae": ("vae", "vae", "VAE"),
}
LIMITS = {"steps": (1, 200), "cfg": (0, 30)}
ROLES = {
    "photos": ("Photos", "avatar.py: photosets and the test picture"),
    "clips": ("Video clips", "avatar.py video, and the clips of studio.py"),
    "accounts": ("Illustrated accounts", "studio.py: batches planned from now on"),
}
SECTION = {"photos": "stills", "clips": "video"}  # where a role's chosen profile is kept
TITLES = {
    "z-image": ("Z-Image-Turbo", "Quick: 8 steps. Takes the figure sliders and the LoRAs trained here."),
    "moody-moss": ("Moody Moss Mix", "Newer: 25 steps, for 16 GB cards. Works without those LoRAs."),
    "wan22-14b-fast": ("Wan 2.2 14B, fast", "4 steps with the speed-up LoRAs, for 16 GB cards."),
    "wan22-14b": ("Wan 2.2 14B", "20 steps: slower, follows the prompt more closely. For 16 GB cards."),
    "wan22-5b": ("Wan 2.2 5B", "The smaller model, for cards under 12 GB."),
    "anima-turbo": ("Anima Turbo", "The illustrated model every account runs on."),
}


# ---- the files in ComfyUI ----------------------------------------------------------------------

def model_folders(comfy_dir, kind):
    """The folders ComfyUI looks in for this kind of file: its own, then those of extra_model_paths.yaml."""
    comfy_dir = Path(comfy_dir)
    out = [comfy_dir / "models" / name for name in FOLDERS[kind]]
    extra = comfy_dir / "extra_model_paths.yaml"
    data = None
    if extra.exists():
        from .studio.workspace import load_yaml
        try:
            data = load_yaml(extra)
        except SetError:
            pass  # ComfyUI could not read it either
    for conf in (data.values() if isinstance(data, dict) else ()):
        if not isinstance(conf, dict):
            continue
        base = Path(os.path.expandvars(os.path.expanduser(str(conf.get("base_path") or ""))))
        for name in FOLDERS[kind]:
            for line in str(conf.get(name) or "").splitlines():
                if line.strip():
                    out.append(comfy_dir / base / line.strip())
    return out


def files_in(comfy_dir, kind):
    """{the name ComfyUI lists a file by: its path}, for the files of this kind that can be chosen."""
    out = {}
    for folder in model_folders(comfy_dir, kind):
        if not folder.is_dir():
            continue
        for path in sorted(folder.rglob("*")):
            if path.suffix.lower() in FILE_TYPES and path.is_file():
                out.setdefault(str(path.relative_to(folder)), path)
    return out


def header(path):
    """{tensor name: shape} of a .safetensors file, from its first bytes; {} for a file that is not one."""
    try:
        with open(path, "rb") as f:
            size = struct.unpack("<Q", f.read(8))[0]
            if not 2 <= size <= 100_000_000:
                return {}
            data = json.loads(f.read(size))
        return {k: v["shape"] for k, v in data.items() if k != "__metadata__"}
    except (OSError, ValueError, struct.error, KeyError, TypeError, AttributeError):
        return {}


def family(kind, shapes):
    """Which model family a file belongs to, by the marks ComfyUI itself goes by; None if it has none of them."""
    for prefix in ("model.diffusion_model.", "diffusion_model.", "net.", "model."):
        if kind == "unet" and any(k.startswith(prefix) for k in shapes):
            shapes = {k[len(prefix):]: v for k, v in shapes.items() if k.startswith(prefix)}
            break

    def at(name, axis=0):
        shape = shapes.get(name) or []
        return shape[axis] if len(shape) > axis else None

    if kind == "unet":
        if "noise_refiner.0.attention.k_norm.weight" in shapes:
            return "z-image" if at("cap_embedder.1.weight") == 3840 else "lumina-2"
        if "shared_block_modulation.weight" in shapes and "layers.0.proj.ffn_up_gate.weight" in shapes:
            return "moss-image"
        if "head.modulation" in shapes and "patch_embedding.weight" in shapes:
            if at("head.head.weight") == 192:
                return "wan22-5b"
            return "wan22-14b" if at("patch_embedding.weight", 1) == 36 and at("head.modulation", 2) == 5120 else "another-wan"
        if "blocks.0.mlp.layer1.weight" in shapes:
            return "anima" if "llm_adapter.blocks.0.cross_attn.q_proj.weight" in shapes else "cosmos"
    if kind == "clip":
        if at("encoder.block.23.layer.1.DenseReluDense.wi_1.weight") == 10240:
            return "umt5-xxl" if at("shared.weight") == 256384 else "t5-xxl"
        if "model.language_model.layers.0.linear_attn.A_log" in shapes:
            return f"qwen3.5 {at('model.language_model.layers.0.input_layernorm.weight')}"
        if "model.layers.0.self_attn.q_norm.weight" in shapes:
            return f"qwen3 {at('model.layers.0.post_attention_layernorm.weight')}"
    if kind == "vae":
        for name in ("decoder.conv_in.weight", "decoder.conv1.weight"):
            if at(name, 1):
                return f"{'image' if 'conv_in' in name else 'video'} vae {at(name, 1)}"
    if kind == "lora":
        if any("layers.0.attention." in k for k in shapes):
            return "z-image lora"
        for name, shape in shapes.items():
            if re.search(r"blocks\.0\.cross_attn\.k\.(lora_down|lora_A)\b.*weight$", name) and len(shape) == 2:
                return {5120: "wan22-14b lora", 3072: "wan22-5b lora"}.get(shape[1])
    return None


# What each slot of the models this tool knows takes. A model the user adds to the config takes any file.
WANTS = {
    "z-image": {"unet": "z-image", "clip": "qwen3 2560", "vae": "image vae 16"},
    "moss-image": {"unet": "moss-image", "clip": "qwen3.5 4096", "vae": "image vae 32"},
    "wan22-14b": {"unet_high": "wan22-14b", "unet_low": "wan22-14b", "lora_high": "wan22-14b lora", "lora_low": "wan22-14b lora",
                  "clip": "umt5-xxl", "vae": "video vae 16"},
    "wan22-5b": {"unet": "wan22-5b", "clip": "umt5-xxl", "vae": "video vae 48"},
    "anima": {"unet": "anima", "clip": "qwen3 1024", "vae": "video vae 16"},
}


# ---- what can be chosen ------------------------------------------------------------------------

def layers(root=ROOT, local=None):
    """The shared config, config.local.json and the stacks of studio.yaml, each on its own."""
    root = Path(root)
    local = Path(local or root / "config.local.json")
    base = load_json(root / "config.json")
    mine = load_json(local) if local.exists() else {}
    studio = Path(merge(base, mine).get("studio_dir") or root / "studio") / "studio.yaml"
    stacks = {}
    if studio.exists():
        from .studio.workspace import load_yaml
        try:
            stacks = load_yaml(studio).get("stacks") or {}
        except SetError:
            pass  # studio.py names what is wrong with it; the pictures and clips can be chosen all the same
    return base, mine, stacks


def place(role, name):
    """The keys that lead to a model's files in the config."""
    if role == "photos":
        return ("model",) if name == stills.Z_IMAGE else ("stills", "profiles", name)
    return ("video", "profiles", name) if role == "clips" else ("studio", "stacks", name)


def dig(cfg, keys):
    for key in keys:
        cfg = cfg.get(key) if isinstance(cfg, dict) else None
    return cfg if isinstance(cfg, dict) else {}


def wants(role, name, model):
    """{slot: the family of file it takes} for a model this tool knows, else {}."""
    if role == "photos":
        base = "z-image" if name == stills.Z_IMAGE else model.get("base")
    else:
        base = model.get("kind") if role == "clips" else ("anima" if name.startswith("anima") else None)
    return WANTS.get(base, {})


class Choices:
    """What is chosen now, what else is there, and writing another choice down."""

    def __init__(self, root=ROOT, local=None):
        self.root = Path(root)
        self.local = Path(local or self.root / "config.local.json")
        self.base, self.mine, stacks = layers(self.root, self.local)
        self.base = merge(self.base, {"studio": {"stacks": stacks}})
        self.cfg = merge(self.base, self.mine)
        self.comfy = Path(self.cfg["comfy_dir"])
        self.catalog = install.load_catalog(self.root / "installer" / "models.json")
        self._files, self._family = {}, {}

    def files(self, kind):
        if kind not in self._files:
            self._files[kind] = files_in(self.comfy, kind)
        return self._files[kind]

    def family(self, kind, path):
        if path not in self._family:
            self._family[path] = family(kind, header(path))
        return self._family[path]

    def names(self, role):
        if role == "photos":
            return stills.model_names(self.cfg)
        return list(dig(self.cfg, ("video", "profiles") if role == "clips" else ("studio", "stacks")))

    def current(self, role):
        """The profile a role uses. Each account names its own stack in its config.yaml, so accounts have none."""
        if role not in SECTION:
            return None
        return dig(self.cfg, (SECTION[role],)).get("profile") or (stills.Z_IMAGE if role == "photos" else None)

    def model(self, role, name):
        return dig(self.cfg, place(role, name))

    def slots(self, role, name):
        return [key for key in SLOTS if self.model(role, name).get(key)]

    def missing(self, role, name):
        """The slots of a model whose file ComfyUI does not have."""
        return [key for key in self.slots(role, name) if native(self.model(role, name)[key]) not in self.files(SLOTS[key][0])]

    def fits(self, role, name, key, path):
        """True or False where both the slot and the file are known, else None."""
        want = wants(role, name, self.model(role, name)).get(key)
        have = self.family(SLOTS[key][0], path) if want else None
        return want == have if want and have else None

    def pack(self, role, name):
        """The title of the installer's pack that brings the model's standard files, or None."""
        files = {dig(self.base, place(role, name)).get(key) for key in self.slots(role, name)} - {None}
        for pack in self.catalog["packs"]:
            if files and files <= {self.catalog["files"][fid]["name"] for fid in pack["files"]}:
                return pack["title"]
        return None

    def describe(self):
        """Everything above as plain data, for the window and for `avatar.py models`."""
        roles = []
        for role, (title, text) in ROLES.items():
            profiles = []
            for name in self.names(role):
                model, standard = self.model(role, name), dig(self.base, place(role, name))
                gone = self.missing(role, name)
                slots = []
                for key in self.slots(role, name):
                    kind, word, label = SLOTS[key]
                    options = []
                    for file, path in self.files(kind).items():
                        fit = self.fits(role, name, key, path)
                        if fit is not False or file == native(model[key]):
                            options.append({"name": file, "size": path.stat().st_size, "known": fit is True})
                    slots.append({"key": key, "word": word, "label": label, "file": native(model[key]),
                                  "standard": native(standard.get(key) or model[key]), "present": key not in gone, "options": options})
                known = TITLES.get(name, (name, ""))
                profiles.append({
                    "id": name, "title": known[0], "text": known[1], "ready": not gone, "pack": self.pack(role, name), "slots": slots,
                    "settings": {} if role == "clips" else {k: model[k] for k in LIMITS if k in model},
                    "standard_settings": {} if role == "clips" else {k: standard.get(k, model[k]) for k in LIMITS if k in model},
                })
            if profiles:
                roles.append({"id": role, "title": title, "text": text, "profile": self.current(role), "profiles": profiles})
        return {"comfy_dir": str(self.comfy), "roles": roles}

    # ---- writing a choice ----

    def put(self, keys, value):
        """Set a value in config.local.json, or take it out where it is what the shared files say anyway."""
        if dig(self.base, keys[:-1]).get(keys[-1]) != value:
            node = self.mine
            for key in keys[:-1]:
                if not isinstance(node.get(key), dict):
                    node[key] = {}
                node = node[key]
            node[keys[-1]] = value
        else:
            remove(self.mine, keys)
        self.cfg = merge(self.base, self.mine)

    def need_role(self, role):
        if role not in ROLES:
            raise SetError(f'"{role}" is not one of {", ".join(ROLES)}')

    def need_name(self, role, name):
        self.need_role(role)
        if name not in self.names(role):
            raise SetError(f'there is no {role} model "{name}" (there are: {", ".join(self.names(role)) or "none"})')

    def set_file(self, role, name, key, file, anyway=False):
        self.need_name(role, name)
        if key not in self.slots(role, name):
            raise SetError(f'{name} has no file "{key}" (it has: {", ".join(SLOTS[k][1] for k in self.slots(role, name))})')
        kind = SLOTS[key][0]
        file = native(file)
        if not file.lower().endswith(FILE_TYPES) or Path(file).is_absolute() or ".." in Path(file).parts:
            raise SetError(f"{file}: choose a .safetensors file by its name in ComfyUI's models/{FOLDERS[kind][0]} folder")
        path = self.files(kind).get(file)
        if not path and not anyway and file != native(dig(self.base, place(role, name)).get(key) or ""):
            raise SetError(f"{file} is not in ComfyUI's models/{FOLDERS[kind][0]} folder ({self.comfy}): put it there first")
        if path and not anyway and self.fits(role, name, key, path) is False:
            raise SetError(f"{file} is made for another model ({self.family(kind, path)}); {name} needs {wants(role, name, self.model(role, name))[key]} there. "
                           "To use it all the same, add --anyway")
        standard = dig(self.base, place(role, name)).get(key)
        self.put((*place(role, name), key), standard if native(standard or "") == file else file)

    def set_number(self, role, name, key, text):
        self.need_name(role, name)
        if key not in LIMITS or role == "clips" or key not in self.model(role, name):
            raise SetError(f'{name} has no setting "{key}" to change here')
        low, high = LIMITS[key]
        try:
            value = int(text) if key == "steps" else float(text)
        except (TypeError, ValueError):
            raise SetError(f'"{key}" must be a {"whole " if key == "steps" else ""}number, not "{text}"')
        if not math.isfinite(value) or not low <= value <= high:
            raise SetError(f'"{key}" must lie between {low} and {high}')
        self.put((*place(role, name), key), int(value) if value == int(value) else value)

    def set_profile(self, role, name, anyway=False):
        self.need_name(role, name)
        if role not in SECTION:
            raise SetError('each account names its own model: "models: {base: ...}" in studio/accounts/<account>/config.yaml')
        gone = [] if anyway else self.missing(role, name)
        if gone:
            pack = self.pack(role, name)
            raise SetError(f"{name} is not complete: {', '.join(self.model(role, name)[k] for k in gone)} is missing. "
                           + (f'Run Install ComfyAvatar and tick "{pack}"' if pack else "Put it in ComfyUI's models folder") + ", or choose other files for it")
        section = SECTION[role]
        self.mine[section] = dict(self.mine.get(section) or {}, profile=name)  # written even where it is the standard: it is a choice
        self.mine[CHOSEN] = sorted(set(self.mine.get(CHOSEN) or []) | {section})
        self.cfg = merge(self.base, self.mine)

    def reset(self, role, name):
        """The standard files and settings of a model again."""
        self.need_name(role, name)
        for key in (*SLOTS, *LIMITS):
            if key in dig(self.base, place(role, name)):
                remove(self.mine, (*place(role, name), key))
        self.cfg = merge(self.base, self.mine)

    def save(self):
        tmp = self.local.with_name(self.local.name + ".tmp")
        tmp.write_text(json.dumps(self.mine, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(tmp, self.local)


def native(name):
    """A file name with this system's slashes, as ComfyUI lists it."""
    return str(name).replace("\\", "/").replace("/", os.sep)


def remove(cfg, keys):
    """Take a key out, and the mappings that are empty without it."""
    node = cfg.get(keys[0])
    if len(keys) == 1:
        cfg.pop(keys[0], None)
    elif isinstance(node, dict):
        remove(node, keys[1:])
        if not node:
            del cfg[keys[0]]


def apply(choices, changes, anyway=False):
    """Make changes of the form role=profile, role/profile/key=value or role/profile=standard, then save: all of them or none.
    Files and numbers come first, so a profile can be chosen together with the files that complete it."""
    profiles = []
    for change in changes:
        target, eq, value = change.partition("=")
        parts = target.split("/")
        if not eq or not value or len(parts) > 3:
            raise SetError(f'"{change}" is not a change like photos=z-image or photos/z-image/unet=<file>')
        choices.need_role(parts[0])
        if len(parts) == 1:
            profiles.append((parts[0], value))
        elif len(parts) == 2:
            if value != "standard":
                raise SetError(f'"{change}": only "standard" can be set here')
            choices.reset(*parts)
        elif parts[2] in LIMITS:
            choices.set_number(*parts, value)
        else:
            choices.set_file(*parts, value, anyway)
    for role, name in profiles:
        choices.set_profile(role, name, anyway)
    choices.save()


# ---- command line ------------------------------------------------------------------------------

def print_choices(choices):
    data = choices.describe()
    print(f"ComfyUI: {data['comfy_dir']}")
    for role in data["roles"]:
        print(f"\n{role['title']} ({role['id']}): {role['text']}")
        for p in role["profiles"]:
            mark = "*" if p["id"] == role["profile"] else " "
            state = "" if p["ready"] else "  not installed" + (f': tick "{p["pack"]}" in Install ComfyAvatar' if p["pack"] else "")
            print(f" {mark} {p['id']:15} {p['title']}{state}")
            for s in p["slots"] if p["ready"] or p["id"] == role["profile"] else ():
                print(f"       {s['word']:13} {s['file']}{'' if s['present'] else '  MISSING'}")
                for o in s["options"]:
                    if o["name"] != s["file"]:
                        print(f"       {'':13}   or {o['name']}  ({install.human(o['size'])}{'' if o['known'] else ', not recognised'})")
            if p["ready"] and p["settings"]:
                print(f"       {'settings':13} " + ", ".join(f"{k} {v}" for k, v in p["settings"].items()))
    print("\n* = in use. To change: avatar.py use <photos|clips|accounts> <model> [--file model=<file>] [--steps N] [--cfg N] [--reset]")


def cmd_models(args):
    print_choices(Choices())


def cmd_use(args):
    choices = Choices()
    choices.need_role(args.role)
    name = args.model or choices.current(args.role)
    if not name:
        raise SetError(f"name the model to change: {', '.join(choices.names(args.role))}")
    words = {SLOTS[key][1]: key for key in SLOTS}
    changes = [f"{args.role}/{name}=standard"] if args.reset else []
    for item in args.file or []:
        word, eq, file = item.partition("=")
        if not eq or word not in words:
            raise SetError(f'--file takes <which>=<file>, with which one of {", ".join(words)}')
        changes.append(f"{args.role}/{name}/{words[word]}={file}")
    changes += [f"{args.role}/{name}/{key}={getattr(args, key)}" for key in LIMITS if getattr(args, key) is not None]
    if args.model and args.role in SECTION:
        changes.append(f"{args.role}={name}")
    if not changes:
        raise SetError("nothing to change: name a model, or give --file, --steps, --cfg or --reset")
    apply(choices, changes, args.anyway)
    print(f"saved in {choices.local.name}:")
    print_choices(Choices())


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m comfyavatar.models", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("show", help="the choices as JSON")
    sub.add_parser("set", help="make changes like photos=z-image").add_argument("changes", nargs="+")
    args = ap.parse_args(argv)
    try:
        choices = Choices()
        if args.cmd == "set":
            apply(choices, args.changes)
            choices = Choices()
        print(json.dumps(choices.describe()))
    except SetError as e:
        print("stopped:", e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
