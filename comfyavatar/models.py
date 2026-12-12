"""The model files each stage needs, where they come from, and a download that resumes.

A pack is what the setup page offers as one tick box: the files of one stage. Its file names come
from the config (so a changed config is followed), its links from SOURCES. Downloads go straight
into ComfyUI's models folders as <name>.part and are renamed once complete and checked.
"""
import errno
import hashlib
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .core import SetError

# Where the default model files come from. HF_ENDPOINT (the Hugging Face convention, e.g. a mirror)
# replaces the host.
HF = "https://huggingface.co"
ORG = f"{HF}/Comfy-Org"
SOURCES = {
    "z_image_turbo_int8_convrot.safetensors": f"{ORG}/z_image_turbo/resolve/main/split_files/diffusion_models/z_image_turbo_int8_convrot.safetensors",
    "z_image_turbo_bf16.safetensors": f"{ORG}/z_image_turbo/resolve/main/split_files/diffusion_models/z_image_turbo_bf16.safetensors",
    "qwen_3_4b_fp8_mixed.safetensors": f"{ORG}/z_image_turbo/resolve/main/split_files/text_encoders/qwen_3_4b_fp8_mixed.safetensors",
    "ae.safetensors": f"{ORG}/z_image_turbo/resolve/main/split_files/vae/ae.safetensors",
    "wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors": f"{ORG}/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/diffusion_models/wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors",
    "wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors": f"{ORG}/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/diffusion_models/wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors",
    "wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors": f"{ORG}/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/loras/wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors",
    "wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors": f"{ORG}/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/loras/wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors",
    "wan2.2_ti2v_5B_fp16.safetensors": f"{ORG}/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/diffusion_models/wan2.2_ti2v_5B_fp16.safetensors",
    "umt5_xxl_fp8_e4m3fn_scaled.safetensors": f"{ORG}/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors",
    "wan_2.1_vae.safetensors": f"{ORG}/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/vae/wan_2.1_vae.safetensors",
    "wan2.2_vae.safetensors": f"{ORG}/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/vae/wan2.2_vae.safetensors",
}
# Rough sizes in GB, shown until the real sizes have been asked from the server.
APPROX_GB = {
    "z_image_turbo_int8_convrot.safetensors": 6.2, "z_image_turbo_bf16.safetensors": 11.5,
    "qwen_3_4b_fp8_mixed.safetensors": 4.8, "ae.safetensors": 0.33,
    "wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors": 13.3, "wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors": 13.3,
    "wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors": 1.15,
    "wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors": 1.15,
    "wan2.2_ti2v_5B_fp16.safetensors": 9.3, "umt5_xxl_fp8_e4m3fn_scaled.safetensors": 6.3,
    "wan_2.1_vae.safetensors": 0.24, "wan2.2_vae.safetensors": 1.3,
}
GB = 1024 ** 3
# loader node, its input, and the models folder that input lists
LOADERS = {
    "unet": ("UNETLoader", "unet_name", "diffusion_models"),
    "clip": ("CLIPLoader", "clip_name", "text_encoders"),
    "vae": ("VAELoader", "vae_name", "vae"),
    "lora": ("LoraLoaderModelOnly", "lora_name", "loras"),
}
# ComfyUI also lists the files of these older folder names.
ALIASES = {"diffusion_models": ["unet"], "text_encoders": ["clip"]}

# What the setup page offers. "stage" is a key of stage_files(); "profile" a video profile it serves.
PACKS = [
    {"id": "stills", "stage": "stills", "title": "Photos",
     "about": "Z-Image-Turbo. Makes the photosets; every other stage starts from these pictures.",
     "required": True, "vram": 6},
    {"id": "video-14b", "stage": "video wan22-14b-fast", "profile": "wan22-14b-fast", "title": "Video, best quality",
     "about": "Wan 2.2 14B with the 4-step speed-up. For graphics cards with 16 GB and computers with 32 GB of memory or more.",
     "vram": 15, "ram": 30},
    {"id": "video-5b", "stage": "video wan22-5b", "profile": "wan22-5b", "title": "Video, lighter",
     "about": "Wan 2.2 5B. For graphics cards under 16 GB.", "vram": 6},
    {"id": "train", "stage": "train", "title": "Character LoRA training",
     "about": "The full-precision photo model, for teaching ComfyUI the persona's face. Needs a 16 GB graphics card.",
     "vram": 15},
]
CHUNK = 1 << 20
USER_AGENT = "comfyavatar-setup"


class Cancelled(Exception):
    """The person stopped the job."""


def stage_files(cfg):
    """{stage: [(loader kind, file name)]} for the stills, every video profile and the trainer."""
    from . import video
    m = cfg["model"]
    out = {"stills": [("unet", m["unet"]), ("clip", m["clip"]), ("vae", m["vae"])]}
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


def source_url(name):
    url = SOURCES.get(name)
    endpoint = os.environ.get("HF_ENDPOINT", "").rstrip("/")
    if url and endpoint:
        url = endpoint + url[len(HF):]
    return url


def models_dir(cfg):
    return Path(cfg.get("models_dir") or Path(cfg["comfy_dir"]) / "models")


def find_model(models, folder, name):
    """The installed file, under the folder or an older name of it, or None."""
    for sub in [folder] + ALIASES.get(folder, []):
        path = Path(models) / sub / name
        if path.is_file():
            return path
    return None


def pack_files(cfg, pack):
    """[{name, folder, url}] of one pack, from the config."""
    files = stage_files(cfg).get(pack["stage"])
    if files is None:
        raise SetError(f'the config has no stage "{pack["stage"]}" for the {pack["title"]} pack')
    return [{"name": name, "folder": LOADERS[kind][2], "url": source_url(name)} for kind, name in files]


def size_of(name, sizes):
    """Bytes of a file: the size the server gave, or the rough one."""
    if name in sizes:
        return sizes[name]
    return int(APPROX_GB.get(name, 0) * GB) or None


def packs_status(cfg, sizes=None):
    """Every pack with its files, what is on disk and what is still to download."""
    sizes = sizes or {}
    models = models_dir(cfg)
    out = []
    for pack in PACKS:
        try:
            files = pack_files(cfg, pack)
        except SetError:
            continue
        rows, missing = [], 0
        for f in files:
            have = find_model(models, f["folder"], f["name"])
            part = Path(models) / f["folder"] / (f["name"] + ".part")
            size = size_of(f["name"], sizes)
            row = dict(f, installed=have is not None, size=size, exact=f["name"] in sizes,
                       partial=part.stat().st_size if have is None and part.is_file() else 0)
            if not row["installed"]:
                missing += max(0, (size or 0) - row["partial"])
            rows.append(row)
        out.append(dict(pack, files=rows, installed=all(r["installed"] for r in rows), missing_bytes=missing))
    return out


def recommend(gpu, ram_gb):
    """The packs to tick for this computer. gpu is {"vram_gb": ...} or None."""
    vram = (gpu or {}).get("vram_gb") or 0
    chosen = ["stills"]
    if vram >= 15 and (ram_gb or 0) >= 30:
        chosen.append("video-14b")
    elif vram:
        chosen.append("video-5b")
    return chosen


def fit_warning(pack, gpu, ram_gb):
    """Why a pack may not run well here, or None."""
    if not gpu:
        return None  # the page says this once, not on every pack
    vram = gpu.get("vram_gb") or 0
    if vram < pack.get("vram", 0):
        return f"Your graphics card has {vram:.0f} GB; this wants {pack['vram'] + 1} GB or more."
    if ram_gb and ram_gb < pack.get("ram", 0):
        return f"Your computer has {ram_gb:.0f} GB of memory; this wants 32 GB or more."
    return None


def video_profile_for(cfg, gpu=None):
    """The video profile to make the default: the best one whose files are all installed, or None."""
    status = {p["id"]: p for p in packs_status(cfg)}
    vram = (gpu or {}).get("vram_gb") or 0
    order = ["video-14b", "video-5b"] if vram >= 15 or not gpu else ["video-5b", "video-14b"]
    for pid in order:
        if pid in status and status[pid]["installed"]:
            return status[pid]["profile"]
    return None


# ---- downloads ---------------------------------------------------------------------------------

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def probe(url, timeout=20):
    """(size, sha256 or None) of a file on the server, without downloading it. Hugging Face names
    both on its redirect (X-Linked-Size, X-Linked-ETag); elsewhere the size is the Content-Length."""
    head = {"User-Agent": USER_AGENT}
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        r = opener.open(urllib.request.Request(url, headers=head, method="HEAD"), timeout=timeout)
        headers, location = r.headers, None
        r.close()
    except urllib.error.HTTPError as e:
        if e.code not in (301, 302, 303, 307, 308):
            raise
        headers, location = e.headers, e.headers.get("Location")
    size = headers.get("X-Linked-Size")
    etag = (headers.get("X-Linked-ETag") or "").removeprefix("W/").strip('"')
    sha = etag if re.fullmatch(r"[0-9a-f]{64}", etag) else None
    if size is None and location:
        with urllib.request.urlopen(urllib.request.Request(urllib.parse.urljoin(url, location), headers=head, method="HEAD"),
                                    timeout=timeout) as r:
            size = r.headers.get("Content-Length")
    elif size is None:
        size = headers.get("Content-Length")
    return (int(size) if size else None), sha


def probe_all(names, timeout=20):
    """{name: (size, sha256)} for the files that answered; the others are left out."""
    out = {}
    for name in names:
        url = source_url(name)
        if not url:
            continue
        try:
            size, sha = probe(url, timeout)
        except (urllib.error.URLError, OSError, ValueError):
            continue
        if size:
            out[name] = (size, sha)
    return out


def _hash_file(path, digest, cancel=None, on_progress=None):
    done = 0
    with open(path, "rb") as f:
        while True:
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            block = f.read(16 * CHUNK)
            if not block:
                return
            digest.update(block)
            done += len(block)
            if on_progress:
                on_progress(done, None)


def _content_range_total(headers):
    m = re.search(r"/(\d+)\s*$", headers.get("Content-Range") or "")
    return int(m.group(1)) if m else None


def download_file(url, dest, on_progress=None, cancel=None, size=None, sha256=None, attempts=8, on_check=None):
    """Download url to dest through dest.part, resuming a part left by an earlier run and after
    dropped connections. Checks the size, and the SHA-256 when given. on_progress(done, total)."""
    dest = Path(dest)
    part = dest.with_name(dest.name + ".part")
    dest.parent.mkdir(parents=True, exist_ok=True)
    done = part.stat().st_size if part.exists() else 0
    if size is not None and done > size:
        part.unlink()
        done = 0
    digest = hashlib.sha256() if sha256 else None
    if digest is not None and done:
        _hash_file(part, digest, cancel, on_check)
    total, failures = size, 0
    while total is None or done < total:
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        head = {"User-Agent": USER_AGENT}
        if done:
            head["Range"] = f"bytes={done}-"
        before, problem = done, None
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=head), timeout=60) as r:
                if done and r.status != 206:
                    done = before = 0  # the server sent the whole file: start over
                    digest = hashlib.sha256() if sha256 else None
                length = r.headers.get("Content-Length")
                if total is None:
                    total = _content_range_total(r.headers) or (done + int(length) if length else None)
                with open(part, "ab" if done else "wb") as f:
                    while True:
                        if cancel is not None and cancel.is_set():
                            raise Cancelled()
                        block = r.read(CHUNK)
                        if not block:
                            break
                        f.write(block)
                        if digest is not None:
                            digest.update(block)
                        done += len(block)
                        if on_progress:
                            on_progress(done, total)
            if total is None:
                break  # no length given: the server closing the connection is the end
            if done == before:
                problem = "the connection closed before any data came"
        except urllib.error.HTTPError as e:
            if e.code == 416 and done and _content_range_total(e.headers) == done:
                total = done
                break
            if e.code in (401, 403, 404, 410):
                raise SetError(f"the server refused {url} ({e.code} {e.reason})")
            problem = f"{e.code} {e.reason}"
        except (urllib.error.URLError, OSError, ValueError) as e:
            if getattr(e, "errno", None) == errno.ENOSPC:
                raise SetError(f"the disk is full while downloading {dest.name}: free some space and run it again")
            problem = str(getattr(e, "reason", e))
        if done > before:
            failures = 0
        if problem is None or (done > before and done < (total or 0)):
            continue
        failures += 1
        if failures >= attempts:
            raise SetError(f"the download of {dest.name} kept failing ({problem}); run it again later and it resumes")
        for _ in range(min(60, 2 ** failures)):
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            time.sleep(1)
    if size is not None and done != size:
        raise SetError(f"{dest.name}: got {done} bytes, expected {size}; run it again and it resumes")
    if digest is not None and digest.hexdigest() != sha256:
        part.unlink()
        raise SetError(f"{dest.name} arrived damaged (checksum mismatch) and was deleted; run it again")
    os.replace(part, dest)
    return dest

