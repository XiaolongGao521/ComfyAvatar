"""The ComfyAvatar page: setup the first time, a control panel after that.

    python avatar.py app

A small web server on this computer only (127.0.0.1) and a page in the browser. Every request
carries a token that only the page knows, so other sites cannot drive it. One job runs at a time.
"""
import json
import mimetypes
import os
import re
import secrets
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import install, models
from .core import NAME_RE, ROOT, SetError, check_name, comfy_python, input_dir, load_config, load_json, load_set, merge, \
    output_dir, set_dir_of
from .models import Cancelled
from .tasks import Task, run_logged

WEB = Path(__file__).resolve().parent / "web"
SIZES_FILE = install.TOOLS / "sizes.json"
FILE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\.(jpg|png|mp4)")
GB = 1024 ** 3


# What a person can do about the errors that come up most, matched in the error text.
HINTS = [
    (re.compile(r"out of memory|OutOfMemory|allocation on device", re.I),
     "The graphics card ran out of memory. Close other programs that use it (games, other AI tools) and try again; "
     "for video, the lighter video model needs less."),
    (re.compile(r"deserializ|header too large|SafetensorError|incomplete metadata|invalid load key", re.I),
     "A model file looks damaged. Open the models folder (Models tab), delete the file the error names, and "
     "download it again under Models."),
    (re.compile(r"value_not_in_list|not in list|missing models/", re.I),
     "A model file is missing. Open the Models tab and download what is not installed."),
    (re.compile(r"stopped while starting|did not answer within|stopped answering", re.I),
     "ComfyUI did not start or stopped. Choose Setup, then Check the setup; if that fails too, Update ComfyUI."),
]


def hint_for(error):
    return next((text for pattern, text in HINTS if pattern.search(error or "")), None)


class App:
    def __init__(self):
        self.token = secrets.token_urlsafe(24)
        self.task = None
        self.lock = threading.Lock()
        self.system = None
        self.sizes = self._load_sizes()

    # ---- background facts ----------------------------------------------------------------------

    def _load_sizes(self):
        try:
            return {k: tuple(v) for k, v in load_json(SIZES_FILE).items()}
        except SetError:
            return {}

    def detect(self):
        """Look at the computer, then ask the server for the real size of every model file."""
        self.system = install.system_info()
        todo = [n for n in models.SOURCES if n not in self.sizes]
        found = models.probe_all(todo)
        if found:
            self.sizes.update(found)
            try:
                SIZES_FILE.parent.mkdir(parents=True, exist_ok=True)
                SIZES_FILE.write_text(json.dumps(self.sizes, indent=1), encoding="utf-8")
            except OSError:
                pass

    def system_info(self):
        if self.system is None:
            self.system = install.system_info()
        return self.system

    # ---- state ---------------------------------------------------------------------------------

    def config(self, comfy_dir=None):
        cfg = load_config()
        return merge(cfg, {"comfy_dir": str(comfy_dir)}) if comfy_dir else cfg

    def setup_state(self):
        try:
            cfg = self.config()
        except SetError as e:
            return {"ready": False, "problem": str(e)}
        comfy_dir = Path(cfg["comfy_dir"])
        python = Path(cfg["python"]) if cfg.get("python") else install.python_of(comfy_dir)
        ready = install.is_comfy(comfy_dir) and python is not None and python.is_file()
        return {"ready": ready, "comfy_dir": str(comfy_dir), "python": str(python) if python else None,
                "version": install.comfy_version(comfy_dir), "ours": install.installed_by_us(comfy_dir),
                "output_dir": str(output_dir(cfg)), "profile": (cfg.get("video") or {}).get("profile"),
                "profiles": list(((cfg.get("video") or {}).get("profiles") or {}))}

    def packs(self, comfy_dir=None):
        system = self.system or {}
        gpu, ram = system.get("gpu"), system.get("ram_gb")
        sizes = {k: v[0] for k, v in self.sizes.items()}
        out = models.packs_status(self.config(comfy_dir), sizes)
        chosen = models.recommend(gpu, ram) if self.system else ["stills"]
        for p in out:
            p["recommended"] = p["id"] in chosen
            p["warning"] = models.fit_warning(p, gpu, ram) if self.system else None
        return out

    def sets(self):
        cfg = self.config()
        out = []
        for path in sorted((ROOT / "sets").glob("*.json")):
            entry = {"file": f"sets/{path.name}", "name": path.stem}
            try:
                spec = load_set(path)
            except SetError as e:
                out.append(dict(entry, error=str(e)))
                continue
            folder = set_dir_of(cfg, spec)
            clips = list((folder / "clips").glob("*.mp4")) if folder.is_dir() else []
            entry.update(name=spec["name"], persona=spec.get("persona"), count=spec.get("count"),
                         looks=[f"{look.get('outfit', '')} | {look.get('place') if isinstance(look.get('place'), str) else 'own place'}"
                                for look in spec.get("looks", [])],
                         pictures=len(list(folder.glob("*.png"))) if folder.is_dir() else 0,
                         sheets=sorted(p.name for p in folder.glob("sheet-*.jpg")) if folder.is_dir() else [],
                         clips=len(clips), video=f"{spec['name']}.mp4" if (folder / f"{spec['name']}.mp4").is_file() else None,
                         folder=str(folder))
            out.append(entry)
        return out

    def state(self):
        setup = self.setup_state()
        data = {"setup": setup, "system": self.system, "task": self.task.as_json(10 ** 9) if self.task else None,
                "default_dir": str(ROOT / "ComfyUI"), "program_gb": install.PROGRAM_GB}
        try:
            data["packs"] = self.packs()
        except SetError as e:
            data["packs"], data["packs_problem"] = [], str(e)
        if setup.get("ready"):
            data["sets"] = self.sets()
        return data

    # ---- jobs ----------------------------------------------------------------------------------

    def start(self, kind, title, work):
        with self.lock:
            if self.task is not None and self.task.state == "running":
                raise SetError("another job is still running: wait for it or stop it first")
            task = Task(kind, title)
            work(task, prepare=True)  # lists the steps; a refusal here starts nothing
            self.task = task

        def run():
            try:
                work(task)
                if task.state == "running":
                    task.finish("done")
            except Cancelled:
                task.write("Stopped.")
                task.finish("cancelled")
            except SetError as e:
                task.write(f"Problem: {e}")
                task.result["hint"] = hint_for(str(e) + "\n" + "\n".join(task.lines()[-200:]))
                task.finish("failed", str(e))
            except Exception as e:  # keep the page alive; say what happened
                task.write(f"Unexpected problem: {e!r}")
                task.finish("failed", f"unexpected problem: {e}")

        threading.Thread(target=run, daemon=True).start()
        return task

    def stop(self):
        if self.task is not None and self.task.state == "running":
            self.task.stop()

    # -- pieces of setup --

    def _download(self, task, sid, url, dest, size=None, sha256=None):
        task.update(sid, state="running")
        models.download_file(url, dest, on_progress=task.progress(sid), cancel=task.cancel, size=size, sha256=sha256,
                             on_check=lambda done, _: task.update(sid, detail=f"checking what is there: {done / GB:.1f} GB"))
        task.update(sid, state="done", detail="")

    def _model_steps(self, task, comfy_dir, pack_ids, prepare):
        """Add (prepare) or run one download step per missing file of the chosen packs."""
        status = {p["id"]: p for p in self.packs(comfy_dir)}
        unknown = [p for p in pack_ids if p not in status]
        if unknown:
            raise SetError(f"no such model pack: {', '.join(unknown)}")
        files, seen = [], set()
        for pid in pack_ids:
            for f in status[pid]["files"]:
                if not f["installed"] and f["name"] not in seen:
                    seen.add(f["name"])
                    files.append(f)
        if prepare:
            for f in files:
                task.add_step("model:" + f["name"], f"Download {f['name']}", "")
            return files
        models_root = models.models_dir(self.config(comfy_dir))
        need = sum(max(0, (f["size"] or 0) - f["partial"]) for f in files)
        free = install.free_bytes(models_root)
        if free is not None and need + GB > free:
            raise SetError(f"the models need {need / GB:.0f} GB more and the drive of {models_root} has "
                           f"{free / GB:.0f} GB free: make room, or pick fewer models")
        for f in files:
            sid = "model:" + f["name"]
            if not f["url"]:
                task.update(sid, state="failed", detail="no download link known: put it in models/" + f["folder"])
                continue
            size, sha = self.sizes.get(f["name"], (None, None))
            if size is None:
                try:
                    size, sha = models.probe(f["url"])
                except (urllib.error.URLError, OSError, ValueError):
                    pass
            task.write(f"Downloading {f['name']} into models/{f['folder']}")
            self._download(task, sid, f["url"], models_root / f["folder"] / f["name"], size, sha)
        return files

    def _program_steps(self, task, comfy_dir, plan, prepare, update=False):
        """Add (prepare) or run the steps that put a ComfyUI with its Python into comfy_dir."""
        if prepare:
            task.add_step("uv", "Get the installer tool (uv)")
            task.add_step("comfyui", "Download ComfyUI")
            task.add_step("python", "Make ComfyUI's Python environment")
            task.add_step("torch", "Install PyTorch for your graphics card", "the biggest step: 2-3 GB, often 5-15 minutes")
            task.add_step("packages", "Install ComfyUI's other parts")
            task.add_step("verify", "Check that PyTorch sees the graphics card" if self.system_info().get("gpu")
                          else "Check that PyTorch works")
            return
        comfy_dir = Path(comfy_dir)
        if plan.get("blocker"):
            raise SetError(plan["blocker"])
        free = install.free_bytes(comfy_dir)
        if not update and free is not None and free < install.PROGRAM_GB * GB:
            raise SetError(f"ComfyUI and its Python need about {install.PROGRAM_GB} GB; the drive has {free / GB:.0f} GB free")
        env = install.uv_env()

        task.update("uv", state="running")
        uv = install.ensure_uv(lambda url, dest: models.download_file(url, dest, cancel=task.cancel))
        if not uv:
            raise SetError("could not get uv")
        task.update("uv", state="done")

        url, label = install.comfy_source()
        task.update("comfyui", state="running", label=f"Download {label}")
        archive = install.TOOLS / "download" / "comfyui.zip"
        if archive.exists():
            archive.unlink()
        if Path(url).is_file():
            archive = Path(url)
        else:
            self._download(task, "comfyui", url, archive)
        task.update("comfyui", state="running", detail="unpacking")
        install.unpack_comfy(archive, comfy_dir)
        install.write_marker(comfy_dir, label)
        if archive.parent == install.TOOLS / "download":
            archive.unlink()
        task.update("comfyui", state="done", detail=f"in {comfy_dir}")

        python = install.venv_python(comfy_dir)
        task.update("python", state="running")
        if python.is_file():
            task.update("python", state="done", detail="already there")
        else:
            self._run(task, "python", install.venv_command(uv, comfy_dir), env)
        task.update("torch", state="running", detail=plan.get("label") or "")
        self._run(task, "torch", install.torch_command(uv, python, plan, upgrade=update), env)
        task.update("packages", state="running")
        self._run(task, "packages", install.requirements_command(uv, python, comfy_dir), env)

        task.update("verify", state="running")
        code, lines = run_logged(task, [python, "-c", install.TORCH_PROBE], env=env)
        found = install.parse_torch_probe(lines)
        gpu = self.system_info().get("gpu")
        if found and gpu and not found.get("gpu") and plan.get("index"):
            task.write("PyTorch does not see the graphics card; installing it once more.")
            self._run(task, "verify", install.torch_command(uv, python, plan, reinstall=True), env)
            code, lines = run_logged(task, [python, "-c", install.TORCH_PROBE], env=env)
            found = install.parse_torch_probe(lines)
        if code != 0 or not found:
            raise SetError("PyTorch did not load in ComfyUI's Python (see the log)")
        if gpu and not found.get("gpu"):
            task.update("verify", state="failed", detail="PyTorch does not see the graphics card; update the NVIDIA driver")
            task.result.setdefault("warnings", []).append(
                "PyTorch does not see the graphics card. Update the NVIDIA driver, restart, and choose Update ComfyUI.")
        else:
            task.update("verify", state="done", detail=found.get("name") or f"PyTorch {found.get('version')}")
        if install.own_cache(env):
            run_logged(task, [uv, "cache", "clean"], env=env)  # the downloaded wheels are installed now

    def _run(self, task, sid, cmd, env):
        code, _ = run_logged(task, cmd, env=env)
        if code != 0:
            task.update(sid, state="failed")
            raise SetError(f"this step failed (exit code {code}); the log above says why")
        task.update(sid, state="done", detail="")

    def _finish_steps(self, task, comfy_dir, python, shortcuts, prepare, check=True):
        if prepare:
            task.add_step("settings", "Save the settings")
            if shortcuts:
                task.add_step("shortcuts", "Make a desktop shortcut")
            if check:
                task.add_step("check", "Start ComfyUI once and check every stage", "about a minute")
            return
        gpu = self.system_info().get("gpu")
        task.update("settings", state="running")
        cfg = self.config(comfy_dir)
        profile = models.video_profile_for(cfg, gpu)
        updates, remove = install.machine_settings(comfy_dir, python, gpu, profile)
        install.write_local_config(updates, remove)
        task.update("settings", state="done", detail=str(install.LOCAL_CONFIG.name))
        if shortcuts:
            task.update("shortcuts", state="running")
            try:
                made = install.make_shortcuts()
                task.update("shortcuts", state="done", detail=", ".join(made) or "not on this system")
            except SetError as e:
                task.update("shortcuts", state="failed", detail=str(e))
        if check:
            self._check(task)

    def _check(self, task, sid="check"):
        task.update(sid, state="running")
        code, lines = run_logged(task, self.cli_command(["check"]), cwd=ROOT, env=self.cli_env())
        ready = [line.split(":")[0] for line in lines if line.endswith(": ready")]
        if code == 0 and "stills" in ready:
            task.update(sid, state="done", detail="ready: " + ", ".join(ready))
        else:
            task.update(sid, state="failed", detail="see the log")
            task.result.setdefault("warnings", []).append("The check found something missing; the log says what.")

    # -- the jobs the page starts --

    def setup(self, body):
        mode, packs, shortcuts = body.get("mode"), list(body.get("packs") or []), bool(body.get("shortcuts", True))
        if mode == "new":
            found = install.inspect_new(body.get("path", ""))
        elif mode == "existing":
            found = install.inspect_existing(body.get("path", ""))
        else:
            raise SetError('mode is "new" or "existing"')
        if not found["ok"]:
            raise SetError(found["message"])
        comfy_dir = Path(found["comfy_dir"])
        if "stills" not in packs:
            packs.insert(0, "stills")
        plan = self.system_info()["torch"]

        def work(task, prepare=False):
            if mode == "new":
                self._program_steps(task, comfy_dir, plan, prepare)
            python = Path(found["python"]) if mode == "existing" else install.venv_python(comfy_dir)
            if prepare:
                self._model_steps(task, comfy_dir, packs, prepare)
                self._finish_steps(task, comfy_dir, python, shortcuts, prepare)
                return
            # Save the place of ComfyUI first: a stopped download then resumes from the panel.
            gpu = self.system_info().get("gpu")
            install.write_local_config(*install.machine_settings(comfy_dir, python, gpu))
            self._model_steps(task, comfy_dir, packs, prepare)
            self._finish_steps(task, comfy_dir, python, shortcuts, prepare)

        return self.start("setup", "Setting up ComfyAvatar", work)

    def download(self, body):
        packs = list(body.get("packs") or [])
        if not packs:
            raise SetError("no models chosen")
        setup = self.setup_state()
        if not setup["ready"]:
            raise SetError("set up ComfyUI first")

        def work(task, prepare=False):
            self._model_steps(task, setup["comfy_dir"], packs, prepare)
            self._finish_steps(task, setup["comfy_dir"], setup["python"], False, prepare, check=False)

        return self.start("models", "Downloading models", work)

    def update_comfy(self, body):
        setup = self.setup_state()
        if not (setup["ready"] and setup["ours"]):
            raise SetError("only a ComfyUI that ComfyAvatar installed can be updated here")
        plan = self.system_info()["torch"]

        def work(task, prepare=False):
            self._program_steps(task, setup["comfy_dir"], plan, prepare, update=True)
            if prepare:
                task.add_step("check", "Start ComfyUI once and check every stage", "about a minute")
            else:
                self._check(task)

        return self.start("update", "Updating ComfyUI", work)

    # -- commands of avatar.py --

    def cli_command(self, args):
        return [comfy_python(self.config()), "-u", str(ROOT / "avatar.py"), *args]

    def cli_env(self):
        return dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8", PYTHONUTF8="1")

    def set_file(self, given):
        files = {f"sets/{p.name}": p for p in (ROOT / "sets").glob("*.json")}
        if given not in files:
            raise SetError(f"no set file {given}")
        return str(files[given])

    def command(self, body):
        """Run one command of avatar.py for the page."""
        if not self.setup_state()["ready"]:
            raise SetError("set up ComfyUI first")
        action = body.get("action")

        def number(key, low, high):
            value = body.get(key)
            if value in (None, ""):
                return None
            try:
                value = int(value)
            except (TypeError, ValueError):
                raise SetError(f"{key} must be a whole number")
            if not low <= value <= high:
                raise SetError(f"{key} must lie between {low} and {high}")
            return str(value)

        if action == "check":
            args, title = ["check"], "Checking the setup"
        elif action in ("plan", "run", "video", "join"):
            set_file = self.set_file(body.get("set"))
            args = [action, set_file]
            name = Path(set_file).stem
            if action in ("plan", "run") and number("count", 1, 500):
                args += ["--count", number("count", 1, 500)]
            if action == "video":
                if number("clips", 1, 500):
                    args += ["--clips", number("clips", 1, 500)]
                profile = body.get("profile")
                if profile:
                    if profile not in self.setup_state()["profiles"]:
                        raise SetError(f"no video profile {profile}")
                    args += ["--profile", profile]
            title = {"plan": "Preview of", "run": "Making the pictures of", "video": "Making the video of",
                     "join": "Joining the clips of"}[action] + f" {name}"
        elif action == "dataset":
            name = check_name("the LoRA name", str(body.get("name", "")))
            sets = [self.set_file(s) for s in body.get("sets") or []]
            if not sets:
                raise SetError("pick at least one set")
            args, title = ["dataset", name, *sets] + (["--replace"] if body.get("replace") else []), f"Training pictures for {name}"
        elif action == "train":
            name = check_name("the LoRA name", str(body.get("name", "")))
            args, title = ["train", name] + (["--replace"] if body.get("replace") else []), f"Training the LoRA {name}"
        else:
            raise SetError(f"unknown action {action}")

        def work(task, prepare=False):
            if prepare:
                task.add_step("run", title)
                return
            task.update("run", state="running")
            code, lines = run_logged(task, self.cli_command(args), cwd=ROOT, env=self.cli_env())
            if code != 0:
                refused = [line[len("refused: "):] for line in lines if line.startswith("refused: ")]
                task.update("run", state="failed")
                raise SetError(refused[-1] if refused else f"the command stopped with exit code {code}; the log says why")
            task.update("run", state="done")

        return self.start("command", title, work)

    def open(self, body):
        what = body.get("what")
        cfg = self.config()
        if what == "set":
            spec = load_set(self.set_file(body.get("set")))
            path = set_dir_of(cfg, spec)
        elif what == "dataset":
            path = input_dir(cfg) / check_name("the LoRA name", str(body.get("name", "")))
        elif what in ("output", "comfy", "models", "app"):
            path = {"output": output_dir(cfg), "comfy": Path(cfg["comfy_dir"]),
                    "models": models.models_dir(cfg), "app": ROOT}[what]
        else:
            raise SetError("unknown folder")
        install.open_folder(path)
        return {"opened": str(path)}

    def file_path(self, set_name, name):
        if not re.fullmatch(NAME_RE, set_name or "") or not FILE_RE.fullmatch(name or ""):
            raise SetError("no such file")
        folder = output_dir(self.config()) / "sets" / set_name
        path = folder / name
        if not path.is_file():
            raise SetError("no such file")
        return path


# ---- HTTP --------------------------------------------------------------------------------------

def make_handler(app, port):
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    class Handler(BaseHTTPRequestHandler):
        server_version = "ComfyAvatar"

        def log_message(self, *args):
            pass

        def send_json(self, data, code=200):
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def allowed(self, query):
            """Only this computer's page: the right Host (no DNS rebinding) and the page's token."""
            if self.headers.get("Host") not in hosts:
                return False
            token = self.headers.get("X-Token") or (query.get("t") or [None])[0]
            return token is not None and secrets.compare_digest(token, app.token)

        def do_GET(self):
            url = urllib.parse.urlsplit(self.path)
            query = urllib.parse.parse_qs(url.query)
            if url.path in ("/", "/index.html"):
                if self.headers.get("Host") not in hosts:
                    return self.send_json({"error": "forbidden"}, 403)
                page = (WEB / "index.html").read_text(encoding="utf-8").replace("__TOKEN__", app.token)
                body = page.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                return self.wfile.write(body)
            if url.path == "/api/ping":
                return self.send_json({"app": "comfyavatar"})
            if not self.allowed(query):
                return self.send_json({"error": "forbidden"}, 403)
            try:
                if url.path == "/api/state":
                    return self.send_json(app.state())
                if url.path == "/api/task":
                    since = int((query.get("since") or ["0"])[0])
                    return self.send_json({"task": app.task.as_json(since) if app.task else None})
                if url.path == "/api/packs":
                    comfy_dir = (query.get("comfy_dir") or [None])[0]
                    return self.send_json({"packs": app.packs(comfy_dir)})
                if url.path == "/api/file":
                    path = app.file_path((query.get("set") or [""])[0], (query.get("f") or [""])[0])
                    return self.send_file(path)
            except SetError as e:
                return self.send_json({"error": str(e)}, 400)
            self.send_json({"error": "not found"}, 404)

        def do_POST(self):
            url = urllib.parse.urlsplit(self.path)
            if not self.allowed({}):
                return self.send_json({"error": "forbidden"}, 403)
            try:
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length).decode("utf-8") or "{}") if length else {}
                if not isinstance(body, dict):
                    raise SetError("bad request")
                routes = {
                    "/api/inspect": lambda: (install.inspect_new if body.get("mode") == "new" else install.inspect_existing)(
                        body.get("path", "")),
                    "/api/setup": lambda: app.setup(body).as_json(),
                    "/api/download": lambda: app.download(body).as_json(),
                    "/api/update": lambda: app.update_comfy(body).as_json(),
                    "/api/command": lambda: app.command(body).as_json(),
                    "/api/stop": lambda: app.stop() or {"stopped": True},
                    "/api/open": lambda: app.open(body),
                }
                if url.path not in routes:
                    return self.send_json({"error": "not found"}, 404)
                return self.send_json(routes[url.path]())
            except (SetError, ValueError) as e:
                return self.send_json({"error": str(e)}, 400)

        def send_file(self, path):
            size = path.stat().st_size
            start, end = 0, size - 1
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range") or "")
            if m and (m.group(1) or m.group(2)):
                if m.group(1):
                    start = int(m.group(1))
                    end = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
                else:
                    start = max(0, size - int(m.group(2)))
                if start > end:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.end_headers()
                    return
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            else:
                self.send_response(200)
            self.send_header("Content-Type", mimetypes.guess_type(path.name)[0] or "application/octet-stream")
            self.send_header("Content-Length", str(end - start + 1))
            self.send_header("Accept-Ranges", "bytes")
            self.end_headers()
            with open(path, "rb") as f:
                f.seek(start)
                left = end - start + 1
                while left > 0:
                    block = f.read(min(left, 1 << 20))
                    if not block:
                        break
                    try:
                        self.wfile.write(block)
                    except (BrokenPipeError, ConnectionResetError):
                        return
                    left -= len(block)

    return Handler


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"  # on Windows it would let two programs share the port


def running_elsewhere(port):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=3) as r:
            return json.loads(r.read().decode()).get("app") == "comfyavatar"
    except (urllib.error.URLError, OSError, ValueError):
        return False


def serve(port=8190, open_browser=True):
    if running_elsewhere(port):
        url = f"http://127.0.0.1:{port}/"
        print(f"ComfyAvatar is already running: {url}")
        if open_browser:
            webbrowser.open(url)
        return
    app = App()
    try:
        server = Server(("127.0.0.1", port), None)
    except OSError:
        server = Server(("127.0.0.1", 0), None)
    port = server.server_address[1]
    server.RequestHandlerClass = make_handler(app, port)
    threading.Thread(target=app.detect, daemon=True).start()
    url = f"http://127.0.0.1:{port}/"
    print("", "ComfyAvatar is running. Its page:", f"    {url}", "",
          "Keep this window open while you use it. Close it (or press Ctrl+C) to quit.", "", sep="\n", flush=True)
    if open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.stop()
        server.server_close()
        print("ComfyAvatar stopped.", flush=True)


if __name__ == "__main__":
    serve(open_browser="--no-browser" not in sys.argv)
