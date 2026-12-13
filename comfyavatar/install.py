"""The model packs of installer/models.json: what is installed, downloading the rest, and config.local.json.

The one-click installer (Install ComfyAvatar.cmd) runs this with ComfyUI's Python once that exists:

    python -m comfyavatar.install status
    python -m comfyavatar.install get stills figure anime [--reuse D:/old-ComfyUI/models] [--browser]
    python -m comfyavatar.install config --comfy-dir D:/ComfyUI --python D:/ComfyUI/.venv/Scripts/python.exe
    python -m comfyavatar.install torch-index --driver 610.74 --gpu "NVIDIA GeForce RTX 3060"

Every download goes to "<name>.part" first, picks up where it stopped when run again, and is kept
only when its size and sha256 match the catalog.

A file marked "login" (Civitai serves it only to a signed-in account) is never fetched here: no
password or API key passes through this tool. With --browser its page opens in the user's browser,
they sign in and click Download, and the file is taken from their Downloads folder once its size
and sha256 match the catalog.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

from .core import ROOT, SetError, load_json, merge

CATALOG = ROOT / "installer" / "models.json"
LOCAL_CONFIG = ROOT / "config.local.json"
USER_AGENT = "ComfyAvatar-installer/1.0"
BLOCK = 1 << 20
GB = 1024 ** 3
LOGIN_WAIT = 600  # seconds the installer waits for a sign-in download to arrive
# A file's name and folder may not reach outside ComfyUI's models folder (or this folder for "@").
FILE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
FILE_DIR = re.compile(r"@?[A-Za-z0-9_-]+(/[A-Za-z0-9_-]+)*")
SHA256 = re.compile(r"[0-9a-f]{64}")
LOGIN_PAGES = {"civitai": "https://civitai.com/"}


def check_catalog(cat):
    """Refuse a catalog entry that could write outside its folder, skip the checksum or leave https."""
    def need(ok, what):
        if not ok:
            raise SetError(f"installer/models.json: {what}")
    for key in ("comfyui", "uv"):
        if key in cat:
            need(str(cat[key].get("zip", "")).startswith("https://"), f'"{key}" zip is not an https address')
            need(SHA256.fullmatch(str(cat[key].get("sha256", ""))), f'"{key}" has no sha256 (64 lower-case hex digits)')
    for fid, f in cat["files"].items():
        need(FILE_NAME.fullmatch(str(f.get("name", ""))), f'file "{fid}": name must be a plain file name')
        need(FILE_DIR.fullmatch(str(f.get("dir", ""))), f'file "{fid}": dir must be a folder path like models/loras')
        need(str(f.get("url", "")).startswith("https://"), f'file "{fid}": url is not an https address')
        size = f.get("size")
        need(isinstance(size, int) and not isinstance(size, bool) and size > 0, f'file "{fid}": size must be a byte count')
        need(SHA256.fullmatch(str(f.get("sha256", ""))), f'file "{fid}": sha256 must be 64 lower-case hex digits')
        if "login" in f:
            need(f["login"] in LOGIN_PAGES, f'file "{fid}": login must be one of {", ".join(LOGIN_PAGES)}')
            need(str(f.get("page", "")).startswith(LOGIN_PAGES[f["login"]]), f'file "{fid}": page must be on {LOGIN_PAGES[f["login"]]}')
    ids = [p["id"] for p in cat["packs"]]
    need(len(ids) == len(set(ids)), "two packs have the same id")
    for pack in cat["packs"]:
        for fid in pack["files"]:
            if fid not in cat["files"]:
                raise SetError(f'pack "{pack["id"]}" names file "{fid}", which the catalog does not list')
    return cat


def load_catalog(path=CATALOG):
    return check_catalog(load_json(path))


def sources(cat=None):
    """{file name: download address}, for `avatar.py check`."""
    cat = cat or load_catalog()
    return {f["name"]: f["url"] for f in cat["files"].values()}


def pack_of(cat, pack_id):
    for pack in cat["packs"]:
        if pack["id"] == pack_id:
            return pack
    raise SetError(f'no pack "{pack_id}" (there are: {", ".join(p["id"] for p in cat["packs"])})')


def files_of(cat, pack_ids):
    """The file ids of the packs, each once, in pack order."""
    out = []
    for pack_id in pack_ids:
        for fid in pack_of(cat, pack_id)["files"]:
            if fid not in out:
                out.append(fid)
    return out


def target(cat, fid, comfy_dir, app_dir=ROOT):
    """Where a file belongs: under ComfyUI, or under this folder for a dir starting "@"."""
    f = cat["files"][fid]
    if f["dir"].startswith("@"):
        return Path(app_dir) / f["dir"][1:] / f["name"]
    return Path(comfy_dir) / f["dir"] / f["name"]


def present(cat, fid, comfy_dir, app_dir=ROOT):
    """Installed means there with the catalog's size (the sha256 was checked when it arrived)."""
    path = target(cat, fid, comfy_dir, app_dir)
    try:
        return path.stat().st_size == cat["files"][fid]["size"]
    except OSError:
        return False


def status(cat, comfy_dir, app_dir=ROOT):
    """[(pack, [missing file ids])] for every pack."""
    return [(p, [fid for fid in p["files"] if not present(cat, fid, comfy_dir, app_dir)]) for p in cat["packs"]]


def installed_packs(cat, comfy_dir, app_dir=ROOT):
    return [p["id"] for p, missing in status(cat, comfy_dir, app_dir) if not missing]


def to_fetch(cat, pack_ids, comfy_dir, app_dir=ROOT):
    """The file ids of the packs that are not installed yet, and their total size in bytes."""
    todo = [fid for fid in files_of(cat, pack_ids) if not present(cat, fid, comfy_dir, app_dir)]
    return todo, sum(cat["files"][fid]["size"] for fid in todo)


# ---- downloading -------------------------------------------------------------------------------

def human(n):
    return f"{n / GB:.1f} GB" if n >= GB / 10 else f"{n / 1024 ** 2:.0f} MB"


class Progress:
    """One console line per file, rewritten at most twice a second."""

    def __init__(self, label, total, out=None, every=0.5):
        self.label, self.total, self.out, self.every = label, total, out or sys.stdout, every
        self.start = self.last = time.time()
        self.first = None

    def __call__(self, done, final=False):
        now = time.time()
        if self.first is None:
            self.first = done
        if not final and now - self.last < self.every:
            return
        self.last = now
        rate = (done - self.first) / max(now - self.start, 1e-6)
        pct = 100 * done / self.total if self.total else 100
        left = f", {int((self.total - done) / rate / 60) + 1} min left" if rate > 0 and done < self.total else ""
        line = f"  {pct:5.1f}%  {self.label}  {human(done)} of {human(self.total)}  {rate / 1024 ** 2:.0f} MB/s{left}"
        self.out.write("\r" + line.ljust(100) + ("\n" if final else ""))
        self.out.flush()


def sha256_file(path, progress=None):
    h = hashlib.sha256()
    done = 0
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(BLOCK), b""):
            h.update(block)
            done += len(block)
            if progress:
                progress(done)
    return h, done


class NoDowngrade(urllib.request.HTTPRedirectHandler):
    """Follow a redirect only if it stays on https once the download started there."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if req.full_url.startswith("https://") and not newurl.startswith("https://"):
            raise SetError(f"the server sent the download of {req.full_url} to {newurl}, which is not https; refused")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


OPENER = urllib.request.build_opener(NoDowngrade)


def download(url, dest, size, sha256, progress=None, tries=8, timeout=60, wait=5):
    """Fetch url to dest, resuming a "<dest>.part" left by an earlier run. Kept only if size and sha256 match."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    h, have = (sha256_file(part) if part.exists() else (hashlib.sha256(), 0))
    if have > size:
        part.unlink()
        h, have = hashlib.sha256(), 0
    problem = None
    for attempt in range(tries):
        if have == size:
            break
        headers = {"User-Agent": USER_AGENT}
        if have:
            headers["Range"] = f"bytes={have}-"
        try:
            with OPENER.open(urllib.request.Request(url, headers=headers), timeout=timeout) as r:
                if have and r.status != 206:  # the server sent the whole file: start again
                    h, have = hashlib.sha256(), 0
                with open(part, "ab" if have else "wb") as f:
                    while True:
                        block = r.read(BLOCK)
                        if not block:
                            break
                        f.write(block)
                        h.update(block)
                        have += len(block)
                        if progress:
                            progress(have)
            problem = None if have == size else f"the download stopped at {human(have)} of {human(size)}"
        except urllib.error.HTTPError as e:
            e.close()
            if e.code == 416:  # nothing left to send: what is there is all of it, or wrong
                h, have = sha256_file(part)
                break
            problem = f"the server answered {e.code} {e.reason}"
            if e.code in (401, 403, 404):
                break
        except (urllib.error.URLError, OSError) as e:
            problem = f"the connection failed ({getattr(e, 'reason', e)})"
        if have != size and attempt + 1 < tries:
            time.sleep(wait * (attempt + 1))
    if progress:
        progress(have, final=True)
    if have != size:
        raise SetError(f"could not download {dest.name}: {problem or 'it is not the expected size'}. "
                       f"Run the installer again to go on from {human(have)}.")
    if h.hexdigest() != sha256:
        part.unlink()
        raise SetError(f"{dest.name} arrived damaged or changed on the server (its checksum is wrong); it was deleted. "
                       "Run the installer again to download it once more.")
    os.replace(part, dest)
    return dest


def find_copy(name, size, folders, depth=4):
    """A file of this name and size under one of the folders (looked into a few levels deep), or None."""
    for folder in folders:
        folder = Path(folder)
        if not folder.is_dir():
            continue
        base = len(folder.parts)
        for here, dirs, files in os.walk(folder):
            if len(Path(here).parts) - base >= depth:
                dirs[:] = []
            if name in files:
                cand = Path(here) / name
                try:
                    if cand.stat().st_size == size:
                        return cand
                except OSError:
                    pass
    return None


def reuse(source, dest, sha256, progress=None):
    """Hard-link (same drive) or copy a file already on this PC, and keep it only if its sha256 matches."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    if part.exists():
        part.unlink()
    try:
        os.link(source, part)
        how = "linked"
    except OSError:
        shutil.copyfile(source, part)
        how = "copied"
    h, _ = sha256_file(part, progress)
    if progress:
        progress(part.stat().st_size, final=True)
    if h.hexdigest() != sha256:
        part.unlink()
        return None
    os.replace(part, dest)
    return how


def downloads_folder():
    """The user's Downloads folder, wherever Windows keeps it (it can be moved), else ~/Downloads."""
    if os.name == "nt":
        try:
            import ctypes
            import uuid
            guid = (ctypes.c_char * 16).from_buffer_copy(uuid.UUID("374DE290-123F-4565-9164-39C4925E467B").bytes_le)
            path = ctypes.c_wchar_p()
            if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(path)) == 0:
                try:
                    return Path(path.value)
                finally:
                    ctypes.windll.ole32.CoTaskMemFree(path)
        except (OSError, AttributeError, ValueError):
            pass
    return Path.home() / "Downloads"


def take_download(f, dest, folder, out, label, refused=None):
    """Link or copy a browser download of the file from folder (a browser may have named it "x (1)"),
    keeping it only if its sha256 matches. Returns the file taken, or None. refused collects the
    (path, size, mtime) of files already found wrong, so they are hashed once."""
    folder = Path(folder)
    stem, suffix = Path(f["name"]).stem, Path(f["name"]).suffix
    try:
        cands = [p for p in folder.iterdir() if p.suffix == suffix and p.name.startswith(stem) and p.is_file()]
    except OSError:
        return None
    for cand in sorted(cands, key=lambda p: p.name != f["name"]):
        try:
            st = cand.stat()
        except OSError:
            continue
        key = (str(cand), st.st_size, st.st_mtime)
        if st.st_size != f["size"] or (refused is not None and key in refused):
            continue
        if reuse(cand, dest, f["sha256"], Progress(label + " (checking the download)", f["size"], out)):
            return cand
        out.write(f"  {cand} is not the expected file (its checksum differs); it was left alone\n")
        if refused is not None:
            refused.add(key)
    return None


def enter_pressed():
    """Whether Enter was pressed in this console (Windows); never on other systems."""
    try:
        import msvcrt
    except ImportError:
        return False
    while msvcrt.kbhit():
        if msvcrt.getwch() in "\r\n":
            return True
    return False


def get_login_file(f, dest, out, label, folder, browser=False, wait=LOGIN_WAIT,
                   open_page=webbrowser.open, sleep=time.sleep, clock=time.monotonic, skip=enter_pressed):
    """A file Civitai gives only to a signed-in account: take it from the Downloads folder, or (with
    browser) open its page and wait there for the user's download. Returns True when it is installed."""
    refused = set()
    if take_download(f, dest, folder, out, label, refused):
        out.write(f"  taken from {folder}\n")
        return True
    out.write(f"  {f['name']} needs a free Civitai account, so setup cannot download it for you.\n")
    if not browser:
        out.write(f"  Open {f['page']}, sign in, click Download, then run the installer again:\n"
                  f"  it takes the file from {folder}.\n")
        return False
    out.write(f"  Your browser opens its page now: sign in (or make a free account) and click Download.\n"
              f"  Setup waits up to {wait // 60} minutes for it to arrive in {folder}. Press Enter to skip it.\n")
    out.flush()
    open_page(f["page"])
    end = clock() + wait
    while clock() < end:
        sleep(2)
        if take_download(f, dest, folder, out, label, refused):
            out.write(f"  taken from {folder}\n")
            return True
        if skip():
            break
    out.write(f"  skipped {f['name']}: run the installer again once it is in {folder}.\n")
    return False


def get(cat, pack_ids, comfy_dir, reuse_dirs=(), app_dir=ROOT, out=None, browser=False, downloads=None, **login):
    """Install the packs' missing files. Returns the number of files installed. A sign-in file that
    does not arrive is reported and left out; it does not stop the other files."""
    out = out or sys.stdout
    todo, total = to_fetch(cat, pack_ids, comfy_dir, app_dir)
    if not todo:
        out.write("All model files of these packs are installed.\n")
        return 0
    out.write(f"{len(todo)} model files to get, {human(total)}.\n")
    left_out = []
    for n, fid in enumerate(todo, start=1):
        f = cat["files"][fid]
        dest = target(cat, fid, comfy_dir, app_dir)
        label = f"[{n}/{len(todo)}] {f['name']}"
        found = find_copy(f["name"], f["size"], reuse_dirs) if reuse_dirs else None
        if found and Path(found).resolve() != dest.resolve():
            how = reuse(found, dest, f["sha256"], Progress(label + " (checking the copy on this PC)", f["size"], out))
            if how:
                out.write(f"  {how} from {found}\n")
                continue
            out.write(f"  the copy at {found} is not the right file; downloading instead\n")
        if f.get("login"):
            out.write(f"{label}\n")
            if not get_login_file(f, dest, out, label, downloads or downloads_folder(), browser, **login):
                left_out.append(f["name"])
            continue
        download(f["url"], dest, f["size"], f["sha256"], Progress(label, f["size"], out))
    if left_out:
        out.write(f"Not installed yet: {', '.join(left_out)}. Everything else is; the pictures are made without it.\n")
    return len(todo) - len(left_out)


# ---- config.local.json -------------------------------------------------------------------------

def pack_config(cat, pack_ids):
    """The settings the installed packs bring (catalog order: a later pack wins)."""
    cfg = {}
    for pack in cat["packs"]:
        if pack["id"] in pack_ids and pack.get("config"):
            cfg = merge(cfg, pack["config"])
    return cfg


def write_local_config(comfy_dir, python=None, extra=None, path=LOCAL_CONFIG):
    """Lay this machine's ComfyUI, its Python and the pack settings over config.local.json's own keys."""
    path = Path(path)
    cfg = load_json(path) if path.exists() else {}
    cfg["comfy_dir"] = Path(comfy_dir).as_posix()
    if python:
        cfg["python"] = Path(python).as_posix()
    if extra:
        cfg = merge(cfg, extra)
    path.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return cfg


def torch_index(cat, driver, gpu=""):
    """The PyTorch download index for this NVIDIA driver version, or None when the driver is too old."""
    for entry in cat["torch"]["indexes"]:
        if driver >= entry["min_driver"] and not any(s.lower() in gpu.lower() for s in entry.get("not_for", [])):
            return entry["index"]
    return None


# ---- command line ------------------------------------------------------------------------------

def comfy_dir_of(args):
    if args.comfy_dir:
        return Path(args.comfy_dir)
    from .core import load_config
    return Path(load_config()["comfy_dir"])


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m comfyavatar.install", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("status", help="which packs are installed")
    p.add_argument("--comfy-dir")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("get", help="download the packs' missing files")
    p.add_argument("packs", nargs="+")
    p.add_argument("--comfy-dir")
    p.add_argument("--reuse", action="append", default=[], help="a folder with model files already on this PC")
    p.add_argument("--browser", action="store_true",
                   help="open the page of a file that needs a Civitai sign-in, and wait for it in the Downloads folder")
    p = sub.add_parser("config", help="write config.local.json for this ComfyUI and the installed packs")
    p.add_argument("--comfy-dir", required=True)
    p.add_argument("--python")
    p = sub.add_parser("torch-index", help="the PyTorch index for an NVIDIA driver version")
    p.add_argument("--driver", type=float, required=True)
    p.add_argument("--gpu", default="")
    args = ap.parse_args(argv)
    try:
        cat = load_catalog()
        if args.cmd == "torch-index":
            index = torch_index(cat, args.driver, args.gpu)
            if not index:
                raise SetError("the NVIDIA driver is too old")
            print(index)
        elif args.cmd == "status":
            comfy = comfy_dir_of(args)
            rows = status(cat, comfy)
            if args.json:
                print(json.dumps({p["id"]: missing for p, missing in rows}))
            for p, missing in ([] if args.json else rows):
                size = sum(cat["files"][fid]["size"] for fid in missing)
                print(f"{p['id']:12} {'installed' if not missing else 'not installed, ' + human(size) + ' to download'}  ({p['title']})")
        elif args.cmd == "get":
            get(cat, args.packs, comfy_dir_of(args), [Path(d) for d in args.reuse], browser=args.browser)
        elif args.cmd == "config":
            packs = installed_packs(cat, args.comfy_dir)
            cfg = write_local_config(args.comfy_dir, args.python, pack_config(cat, packs))
            print(f"wrote {LOCAL_CONFIG.name}: ComfyUI {cfg['comfy_dir']}" + (f", video profile {cfg['video']['profile']}" if cfg.get("video") else ""))
    except SetError as e:
        print("stopped:", e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
