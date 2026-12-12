"""Setting up a computer: what it has, a ComfyUI of its own, and this machine's settings.

The setup page (app.py) calls these. A new ComfyUI is the latest release of ComfyUI's source, with
its own Python environment made by uv in <ComfyUI>/.venv and PyTorch built for the graphics card.
"""
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

from .core import ROOT, SetError, load_json, merge

TOOLS = ROOT / ".tools"
LOCAL_CONFIG = ROOT / "config.local.json"
COMFY_REPO = "https://github.com/Comfy-Org/ComfyUI"
UV_RELEASES = "https://github.com/astral-sh/uv/releases/latest/download"
PYTHON_VERSION = "3.12"
TORCH_INDEX = "https://download.pytorch.org/whl/"
NVIDIA_DRIVERS = "https://www.nvidia.com/Download/index.aspx"
MARKER = ".comfyavatar.json"  # written into a ComfyUI this tool installed
# What an update of a ComfyUI leaves as it is: the person's files and the Python environment.
KEEP = {"models", "input", "output", "user", "custom_nodes", ".venv", MARKER, "extra_model_paths.yaml"}
PROGRAM_GB = 9  # a new ComfyUI with its Python and PyTorch, roughly
WINDOWS = os.name == "nt"
NO_WINDOW = 0x08000000 if WINDOWS else 0  # subprocess.CREATE_NO_WINDOW
GB = 1024 ** 3


# ---- this computer -----------------------------------------------------------------------------

def quiet(cmd, timeout=30):
    """A command's output, or None when it is missing or fails."""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def nvidia_smi():
    found = shutil.which("nvidia-smi")
    if found or not WINDOWS:
        return found
    for cand in (Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "nvidia-smi.exe",
                 Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "NVIDIA Corporation" / "NVSMI" / "nvidia-smi.exe"):
        if cand.is_file():
            return str(cand)
    return None


def version_tuple(text):
    m = re.match(r"\s*(\d+)(?:\.(\d+))?", str(text or ""))
    return (int(m.group(1)), int(m.group(2) or 0)) if m else None


def parse_gpus(text):
    """The rows of nvidia-smi --query-gpu=name,memory.total[,compute_cap],driver_version (csv, no units)."""
    gpus = []
    for line in (text or "").splitlines():
        cells = [c.strip() for c in line.split(",")]
        if len(cells) < 3 or not cells[1].replace(".", "", 1).isdigit():
            continue
        gpu = {"name": cells[0], "vram_gb": round(float(cells[1]) / 1024, 1), "driver": cells[-1],
               "compute_cap": version_tuple(cells[2]) if len(cells) >= 4 else None}
        gpus.append(gpu)
    return gpus


def parse_cuda_version(text):
    """The newest CUDA the driver supports, from nvidia-smi's header ("CUDA Version: 13.0")."""
    m = re.search(r"CUDA Version\s*:\s*([\d.]+)", text or "")
    return version_tuple(m.group(1)) if m else None


def detect_gpu():
    """The NVIDIA card with the most memory: {name, vram_gb, driver, compute_cap, cuda}, or None."""
    exe = nvidia_smi()
    if not exe:
        return None
    out = quiet([exe, "--query-gpu=name,memory.total,compute_cap,driver_version", "--format=csv,noheader,nounits"])
    if out is None:  # drivers before compute_cap was a query field
        out = quiet([exe, "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader,nounits"])
    gpus = parse_gpus(out)
    if not gpus:
        return None
    best = max(gpus, key=lambda g: g["vram_gb"])
    best["cuda"] = parse_cuda_version(quiet([exe]))
    return best


def ram_gb():
    try:
        if WINDOWS:
            import ctypes

            class Status(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                            ("avail", ctypes.c_ulonglong), ("page_total", ctypes.c_ulonglong),
                            ("page_avail", ctypes.c_ulonglong), ("virtual_total", ctypes.c_ulonglong),
                            ("virtual_avail", ctypes.c_ulonglong), ("extended", ctypes.c_ulonglong)]
            s = Status()
            s.length = ctypes.sizeof(Status)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s))
            return round(s.total / GB, 1)
        if sys.platform == "darwin":
            return round(int(quiet(["sysctl", "-n", "hw.memsize"]) or 0) / GB, 1) or None
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                return round(int(line.split()[1]) * 1024 / GB, 1)
    except (OSError, ValueError, AttributeError):
        pass
    return None


def existing_parent(path):
    p = Path(path)
    while not p.exists() and p.parent != p:
        p = p.parent
    return p


def free_bytes(path):
    try:
        return shutil.disk_usage(existing_parent(path)).free
    except OSError:
        return None


def drives():
    """[{path, free_gb}] of the drives a ComfyUI could go on (Windows), with the most room first."""
    if not WINDOWS:
        return []
    out = []
    for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ":
        root = f"{letter}:\\"
        if os.path.exists(root):
            try:
                usage = shutil.disk_usage(root)
            except OSError:
                continue
            out.append({"path": root, "free_gb": round(usage.free / GB, 1)})
    return sorted(out, key=lambda d: -d["free_gb"])


def torch_plan(gpu, system=None):
    """Which PyTorch build to install: {index, label, note, blocker}. index None means PyPI's own.
    COMFYAVATAR_TORCH_INDEX overrides the choice ("pypi" for PyPI)."""
    system = system or platform.system()
    override = os.environ.get("COMFYAVATAR_TORCH_INDEX")
    if override:
        return {"index": None if override == "pypi" else override, "label": "set by COMFYAVATAR_TORCH_INDEX",
                "note": None, "blocker": None}
    if system == "Darwin":
        return {"index": None, "label": "Apple Metal", "blocker": None,
                "note": "ComfyAvatar was made for NVIDIA cards; on a Mac it has not been tried."}
    if gpu is None:
        return {"index": TORCH_INDEX + "cpu", "label": "no graphics card (CPU only)", "blocker": None,
                "note": "No NVIDIA graphics card was found. ComfyUI will install, but these models are far too "
                        "slow without one."}
    cap, cuda = gpu.get("compute_cap"), gpu.get("cuda")
    if cap is not None and cap < (7, 5):
        return {"index": TORCH_INDEX + "cu126", "label": "CUDA 12.6 (older cards)", "blocker": None,
                "note": "Cards older than the RTX 20 series take ComfyUI's CUDA 12.6 build; they are slow for these models."}
    if cuda is None or cuda >= (13, 0):
        return {"index": TORCH_INDEX + "cu130", "label": "CUDA 13.0", "note": None, "blocker": None}
    if cuda >= (12, 6):
        return {"index": TORCH_INDEX + "cu126", "label": "CUDA 12.6", "blocker": None,
                "note": f"Your NVIDIA driver ({gpu.get('driver')}) is older than ComfyUI recommends. It will work; "
                        f"for the best speed update it ({NVIDIA_DRIVERS}) and later choose Update ComfyUI."}
    return {"index": None, "label": None, "note": None,
            "blocker": f"Your NVIDIA driver ({gpu.get('driver')}) is too old. Install the latest driver from "
                       f"{NVIDIA_DRIVERS}, restart the computer, and start ComfyAvatar again."}


def system_info():
    gpu = detect_gpu()
    names = {"Windows": "Windows", "Linux": "Linux", "Darwin": "macOS"}
    return {"os": names.get(platform.system(), platform.system()), "arch": platform.machine(), "ram_gb": ram_gb(),
            "gpu": gpu, "torch": torch_plan(gpu), "drives": drives()}


# ---- a ComfyUI folder --------------------------------------------------------------------------

def full_path(text):
    return Path(os.path.abspath(os.path.expanduser(str(text).strip().strip('"'))))


def venv_python(comfy_dir):
    venv = Path(comfy_dir) / ".venv"
    return venv / "Scripts" / "python.exe" if WINDOWS else venv / "bin" / "python"


def python_of(comfy_dir):
    """The Python a ComfyUI runs with: its .venv or venv, or the portable build's python_embeded."""
    c = Path(comfy_dir)
    for cand in (c / ".venv" / "Scripts" / "python.exe", c / ".venv" / "bin" / "python",
                 c / "venv" / "Scripts" / "python.exe", c / "venv" / "bin" / "python",
                 c.parent / "python_embeded" / "python.exe"):
        if cand.is_file():
            return cand
    return None


def comfy_version(comfy_dir):
    try:
        m = re.search(r'__version__\s*=\s*"([^"]+)"', (Path(comfy_dir) / "comfyui_version.py").read_text(encoding="utf-8"))
        return m.group(1) if m else None
    except OSError:
        return None


def is_comfy(folder):
    return (Path(folder) / "main.py").is_file() and (Path(folder) / "comfy").is_dir()


def installed_by_us(comfy_dir):
    return (Path(comfy_dir) / MARKER).is_file()


def inspect_existing(text):
    """Whether a folder the person names is a ComfyUI this tool can use."""
    p = full_path(text)
    if not p.is_dir():
        return {"ok": False, "message": "There is no folder there."}
    found = next((c for c in (p, p / "ComfyUI") if is_comfy(c)), None)
    if found is None:
        return {"ok": False, "message": "That folder holds no ComfyUI. Pick the folder with main.py in it "
                                        "(for the portable build, the ComfyUI_windows_portable folder)."}
    python = python_of(found)
    version = comfy_version(found)
    if python is None:
        return {"ok": False, "comfy_dir": str(found), "version": version,
                "message": "Found ComfyUI, but not the Python it runs with. Let ComfyAvatar install its own ComfyUI "
                           "instead, or see 'Setting up on another machine' in README.md."}
    return {"ok": True, "comfy_dir": str(found), "python": str(python), "version": version,
            "free_bytes": free_bytes(found), "message": f"ComfyUI {version or ''} found.".replace("  ", " ")}


def inspect_new(text):
    """Whether a new ComfyUI can go into a folder."""
    p = full_path(text)
    if p.exists() and not p.is_dir():
        return {"ok": False, "message": "That is a file, not a folder."}
    result = {"ok": True, "comfy_dir": str(p), "free_bytes": free_bytes(p), "message": ""}
    if p.is_dir() and any(p.iterdir()):
        if installed_by_us(p):
            result["message"] = "ComfyAvatar installed ComfyUI here before: it is updated, models and pictures are kept."
        elif is_comfy(p):
            return {"ok": False, "message": "A ComfyUI is already in this folder: choose 'Use my ComfyUI' for it, "
                                            "or pick another folder."}
        else:
            return {"ok": False, "message": "This folder is not empty. Pick a new or empty folder."}
    if WINDOWS and len(str(p)) > 120:
        return {"ok": False, "message": "This path is very long, which Windows handles badly. Pick a shorter one, "
                                        "for example C:\\ComfyUI."}
    return result


# ---- tools -------------------------------------------------------------------------------------

def uv_env():
    """The environment uv runs in: its Python and cache inside this folder, so all of it is in one place."""
    env = dict(os.environ)
    env.setdefault("UV_PYTHON_INSTALL_DIR", str(TOOLS / "python"))
    env.setdefault("UV_CACHE_DIR", str(TOOLS / "uv-cache"))
    env.setdefault("UV_PYTHON_PREFERENCE", "only-managed")
    env.setdefault("UV_LINK_MODE", "copy")
    env["PYTHONUTF8"] = "1"
    return env


def uv_asset():
    machine = platform.machine().lower()
    arch = "aarch64" if machine in ("arm64", "aarch64") else "x86_64"
    if WINDOWS:
        return f"uv-{arch}-pc-windows-msvc.zip"
    if sys.platform == "darwin":
        return f"uv-{arch}-apple-darwin.tar.gz"
    return f"uv-{arch}-unknown-linux-gnu.tar.gz"


def find_uv():
    given = os.environ.get("COMFYAVATAR_UV")
    for cand in ([given] if given else []) + [str(TOOLS / "uv" / ("uv.exe" if WINDOWS else "uv"))]:
        if cand and Path(cand).is_file():
            return cand
    return shutil.which("uv")


def ensure_uv(download):
    """uv, fetched into .tools/uv when this computer has none. download(url, dest) does the transfer."""
    found = find_uv()
    if found:
        return found
    asset = uv_asset()
    folder = TOOLS / "download"
    folder.mkdir(parents=True, exist_ok=True)
    archive = folder / asset
    download(f"{UV_RELEASES}/{asset}", archive)
    with urllib.request.urlopen(f"{UV_RELEASES}/{asset}.sha256", timeout=60) as r:
        want = r.read().decode().split()[0].lower()
    if hashlib.sha256(archive.read_bytes()).hexdigest() != want:
        archive.unlink()
        raise SetError("the download of uv was damaged; start again")
    target = TOOLS / "uv"
    target.mkdir(parents=True, exist_ok=True)
    names = ("uv.exe", "uvx.exe", "uvw.exe", "uv", "uvx")
    if asset.endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            for info in z.infolist():
                if Path(info.filename).name in names:
                    (target / Path(info.filename).name).write_bytes(z.read(info))
    else:
        with tarfile.open(archive) as t:
            for member in t.getmembers():
                if member.isfile() and Path(member.name).name in names:
                    out = target / Path(member.name).name
                    out.write_bytes(t.extractfile(member).read())
                    out.chmod(0o755)
    archive.unlink()
    return find_uv()


# ---- installing ComfyUI ------------------------------------------------------------------------

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def latest_comfy_tag(timeout=20):
    """The tag of ComfyUI's latest release (from the redirect of /releases/latest), or None."""
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        opener.open(urllib.request.Request(f"{COMFY_REPO}/releases/latest", method="HEAD",
                                           headers={"User-Agent": "comfyavatar-setup"}), timeout=timeout)
    except urllib.error.HTTPError as e:
        m = re.search(r"/releases/tag/([^/?#]+)$", e.headers.get("Location") or "")
        if m:
            return urllib.parse.unquote(m.group(1))
    except (urllib.error.URLError, OSError, ValueError):
        pass
    try:
        api = COMFY_REPO.replace("https://github.com/", "https://api.github.com/repos/") + "/releases/latest"
        with urllib.request.urlopen(urllib.request.Request(api, headers={"User-Agent": "comfyavatar-setup"}), timeout=timeout) as r:
            return json.loads(r.read().decode()).get("tag_name")
    except (urllib.error.URLError, OSError, ValueError):
        return None


def comfy_source():
    """(where the ComfyUI source zip is, what to call it). COMFYAVATAR_COMFYUI_ZIP names another zip
    (a link or a file)."""
    given = os.environ.get("COMFYAVATAR_COMFYUI_ZIP")
    if given:
        return given, "ComfyUI (from COMFYAVATAR_COMFYUI_ZIP)"
    tag = latest_comfy_tag()
    if tag:
        return f"{COMFY_REPO}/archive/refs/tags/{tag}.zip", f"ComfyUI {tag}"
    return f"{COMFY_REPO}/archive/refs/heads/master.zip", "ComfyUI (latest code)"


def unpack_comfy(archive, comfy_dir):
    """Put the ComfyUI of a source zip into comfy_dir. An earlier install there is updated: its code
    is replaced; models, pictures, settings, custom nodes and the Python environment stay."""
    comfy_dir = Path(comfy_dir)
    comfy_dir.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=".comfyavatar-unpack-", dir=comfy_dir))  # same drive, and surely writable
    try:
        with zipfile.ZipFile(archive) as z:
            z.extractall(tmp)
        tops = list(tmp.iterdir())
        src = tops[0] if len(tops) == 1 and tops[0].is_dir() else tmp
        if not is_comfy(src):
            raise SetError("the ComfyUI download holds no ComfyUI (no main.py)")
        for item in list(src.iterdir()):
            dst = comfy_dir / item.name
            if dst.exists() or dst.is_symlink():
                if item.name in KEEP:
                    if item.is_dir() and dst.is_dir():
                        _add_missing(item, dst)
                    continue
                if dst.is_dir() and not dst.is_symlink():
                    shutil.rmtree(dst)
                else:
                    dst.unlink()
            shutil.move(str(item), str(dst))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _add_missing(src, dst):
    """Copy what src has and dst lacks (the new placeholder folders under models/), overwriting nothing."""
    for item in src.iterdir():
        target = dst / item.name
        if not target.exists():
            shutil.move(str(item), str(target))
        elif item.is_dir() and target.is_dir():
            _add_missing(item, target)


def venv_command(uv, comfy_dir):
    return [uv, "venv", "--python", PYTHON_VERSION, "--seed", str(Path(comfy_dir) / ".venv")]


def torch_command(uv, python, plan, reinstall=False, upgrade=False):
    cmd = [uv, "pip", "install", "--python", str(python), "torch", "torchvision", "torchaudio"]
    if plan.get("index"):
        cmd += ["--index-url", plan["index"]]
    if upgrade:
        cmd.append("--upgrade")
    if reinstall:
        cmd += ["--reinstall-package", "torch", "--reinstall-package", "torchvision", "--reinstall-package", "torchaudio"]
    return cmd


def own_cache(env):
    """Whether uv's cache is the one inside this folder (so emptying it touches nothing else)."""
    try:
        return Path(env.get("UV_CACHE_DIR", "")).resolve().is_relative_to(TOOLS.resolve())
    except (OSError, ValueError):
        return False


def requirements_command(uv, python, comfy_dir):
    return [uv, "pip", "install", "--python", str(python), "-r", str(Path(comfy_dir) / "requirements.txt")]


TORCH_PROBE = ("import json, torch; ok = torch.cuda.is_available(); print('TORCH ' + json.dumps({'version': torch.__version__, "
               "'cuda': torch.version.cuda, 'gpu': ok, 'name': torch.cuda.get_device_name(0) if ok else None}))")


def parse_torch_probe(lines):
    for line in reversed(lines):
        if line.startswith("TORCH "):
            try:
                return json.loads(line[6:])
            except ValueError:
                return None
    return None


def write_marker(comfy_dir, source_label):
    (Path(comfy_dir) / MARKER).write_text(json.dumps({"installed_by": "ComfyAvatar", "source": source_label}, indent=1),
                                          encoding="utf-8")


# ---- this machine's settings -------------------------------------------------------------------

def read_local_config():
    return load_json(LOCAL_CONFIG) if LOCAL_CONFIG.exists() else {}


def write_local_config(updates, remove=()):
    """Lay updates over config.local.json (this machine's own settings), dropping the keys in remove."""
    cfg = merge(read_local_config(), updates)
    for key in remove:
        cfg.pop(key, None)
    LOCAL_CONFIG.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return cfg


def machine_settings(comfy_dir, python, gpu, profile=None, system=None):
    """(updates, keys to remove) for config.local.json after a setup."""
    system = system or platform.system()
    current = read_local_config()
    updates = {"comfy_dir": Path(comfy_dir).as_posix()}
    remove = []
    if python is None or Path(python).parent.parent == Path(comfy_dir) / ".venv":
        remove.append("python")  # core.comfy_python finds a .venv by itself
    else:
        updates["python"] = Path(python).as_posix()
    if gpu and gpu.get("vram_gb", 0) >= 15 and "chunk" not in current:
        updates["chunk"] = 60
    if gpu is None and system != "Darwin" and "comfy_args" not in current:
        updates["comfy_args"] = ["--cpu"]
    if profile:
        updates["video"] = {"profile": profile}
    return updates, remove


# ---- desktop -----------------------------------------------------------------------------------

def make_shortcuts():
    """Shortcuts that start ComfyAvatar: on the desktop and in the start menu. Returns where they went."""
    if WINDOWS:
        script = (
            "$ErrorActionPreference='Stop'; $shell = New-Object -ComObject WScript.Shell; $made = @();"
            "foreach ($dir in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {"
            "  if ($dir) { $p = Join-Path $dir 'ComfyAvatar.lnk'; $s = $shell.CreateShortcut($p);"
            "  $s.TargetPath = $env:CA_TARGET; $s.WorkingDirectory = $env:CA_DIR;"
            "  $s.Description = 'Start ComfyAvatar'; $s.Save(); $made += $p } }; $made -join [Environment]::NewLine")
        env = dict(os.environ, CA_TARGET=str(ROOT / "Start ComfyAvatar.bat"), CA_DIR=str(ROOT))
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
                               capture_output=True, text=True, env=env, timeout=60, creationflags=NO_WINDOW)
        except (OSError, subprocess.SubprocessError) as e:
            raise SetError(f"could not make the shortcuts: {e}")
        if r.returncode != 0:
            raise SetError(f"could not make the shortcuts: {(r.stderr or r.stdout).strip()[:300]}")
        return [line for line in r.stdout.splitlines() if line.strip()]
    if sys.platform == "darwin":
        return []
    entry = "\n".join([
        "[Desktop Entry]", "Type=Application", "Name=ComfyAvatar", "Comment=Start ComfyAvatar",
        f'Exec="{ROOT / "start.sh"}"', f"Path={ROOT}", "Terminal=true", "Categories=Graphics;", ""])
    made = []
    for folder in (Path.home() / ".local" / "share" / "applications", Path.home() / "Desktop"):
        if folder.name == "Desktop" and not folder.is_dir():
            continue
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "comfyavatar.desktop"
        path.write_text(entry, encoding="utf-8")
        path.chmod(0o755)
        made.append(str(path))
    return made


def open_folder(path):
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    if WINDOWS:
        os.startfile(str(path))  # noqa: S606 - a folder of this tool, in the file explorer
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
