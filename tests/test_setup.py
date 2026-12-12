"""Tests for the one-click setup: the model catalog and downloads, the look at the computer, the
ComfyUI install pieces, and the page's server. Run: python -m unittest discover -s tests -t ."""
import contextlib
import hashlib
import io
import json
import os
import re
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from comfyavatar import app, cli, core, install, models
from comfyavatar.tasks import Task

ROOT = core.ROOT
CFG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))


class FileServer:
    """A local server for downloads: /resolve/<name> answers like Hugging Face (302 with
    X-Linked-Size and X-Linked-ETag), /cdn/<name> serves bytes with Range support. cut[name] = n
    ends the first n answers for that file a third of the way through."""

    def __init__(self, files):
        self.files, self.cut, self.ranges, self.ignore_range = files, {}, [], False
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_HEAD(self):
                self.answer(False)

            def do_GET(self):
                self.answer(True)

            def answer(self, body):
                name = self.path.rsplit("/", 1)[-1]
                data = outer.files.get(name)
                if data is None:
                    self.send_response(404)
                    self.end_headers()
                    return
                if "/resolve/" in self.path:
                    self.send_response(302)
                    self.send_header("Location", "/cdn/" + name)
                    self.send_header("X-Linked-Size", str(len(data)))
                    self.send_header("X-Linked-ETag", '"%s"' % hashlib.sha256(data).hexdigest())
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                outer.ranges.append(self.headers.get("Range"))
                start = 0
                m = re.fullmatch(r"bytes=(\d+)-", self.headers.get("Range") or "")
                if m and not outer.ignore_range:
                    start = int(m.group(1))
                    if start >= len(data):
                        self.send_response(416)
                        self.send_header("Content-Range", f"bytes */{len(data)}")
                        self.end_headers()
                        return
                    self.send_response(206)
                    self.send_header("Content-Range", f"bytes {start}-{len(data) - 1}/{len(data)}")
                else:
                    self.send_response(200)
                self.send_header("Content-Length", str(len(data) - start))
                self.end_headers()
                if not body:
                    return
                chunk = data[start:]
                if outer.cut.get(name):
                    outer.cut[name] -= 1
                    self.wfile.write(chunk[: len(chunk) // 3])
                    self.wfile.flush()
                    self.connection.close()
                    return
                self.wfile.write(chunk)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class Downloads(unittest.TestCase):
    def setUp(self):
        self.data = os.urandom(3 * models.CHUNK + 12345)
        self.srv = FileServer({"model.safetensors": self.data})
        self.tmp = tempfile.TemporaryDirectory()
        self.dest = Path(self.tmp.name) / "diffusion_models" / "model.safetensors"
        self.addCleanup(self.srv.close)
        self.addCleanup(self.tmp.cleanup)

    def test_probe_reads_size_and_checksum_from_the_redirect(self):
        size, sha = models.probe(self.srv.url + "/org/repo/resolve/main/model.safetensors")
        self.assertEqual(size, len(self.data))
        self.assertEqual(sha, hashlib.sha256(self.data).hexdigest())

    def test_a_plain_download_lands_whole_and_checked(self):
        seen = []
        url = self.srv.url + "/org/repo/resolve/main/model.safetensors"
        size, sha = models.probe(url)
        models.download_file(url, self.dest, on_progress=lambda d, t: seen.append((d, t)), size=size, sha256=sha)
        self.assertEqual(self.dest.read_bytes(), self.data)
        self.assertFalse(self.dest.with_name("model.safetensors.part").exists())
        self.assertEqual(seen[-1], (len(self.data), len(self.data)))

    def test_a_dropped_connection_resumes_where_it_stopped(self):
        self.srv.cut["model.safetensors"] = 2
        with mock.patch("comfyavatar.models.time.sleep"):
            models.download_file(self.srv.url + "/cdn/model.safetensors", self.dest, size=len(self.data),
                                 sha256=hashlib.sha256(self.data).hexdigest())
        self.assertEqual(self.dest.read_bytes(), self.data)
        self.assertIsNone(self.srv.ranges[0])
        self.assertTrue(all(r and r.startswith("bytes=") for r in self.srv.ranges[1:]), self.srv.ranges)

    def test_a_part_from_an_earlier_run_is_continued(self):
        part = self.dest.with_name("model.safetensors.part")
        part.parent.mkdir(parents=True)
        part.write_bytes(self.data[:1000])
        models.download_file(self.srv.url + "/cdn/model.safetensors", self.dest, size=len(self.data),
                             sha256=hashlib.sha256(self.data).hexdigest())
        self.assertEqual(self.dest.read_bytes(), self.data)
        self.assertEqual(self.srv.ranges, ["bytes=1000-"])

    def test_a_server_that_ignores_ranges_gives_a_fresh_start(self):
        part = self.dest.with_name("model.safetensors.part")
        part.parent.mkdir(parents=True)
        part.write_bytes(b"x" * 1000)  # wrong bytes: only a full download repairs them
        self.srv.ignore_range = True
        models.download_file(self.srv.url + "/cdn/model.safetensors", self.dest, size=len(self.data),
                             sha256=hashlib.sha256(self.data).hexdigest())
        self.assertEqual(self.dest.read_bytes(), self.data)

    def test_a_damaged_file_is_refused_and_deleted(self):
        with self.assertRaises(core.SetError):
            models.download_file(self.srv.url + "/cdn/model.safetensors", self.dest, size=len(self.data), sha256="0" * 64)
        self.assertFalse(self.dest.exists())
        self.assertFalse(self.dest.with_name("model.safetensors.part").exists())

    def test_a_missing_file_is_refused_at_once(self):
        with self.assertRaises(core.SetError):
            models.download_file(self.srv.url + "/cdn/nothing.safetensors", self.dest)

    def test_stopping_a_download_keeps_the_part(self):
        stop = threading.Event()

        def progress(done, total):
            stop.set()

        with self.assertRaises(models.Cancelled):
            models.download_file(self.srv.url + "/cdn/model.safetensors", self.dest, on_progress=progress, cancel=stop,
                                 size=len(self.data))
        self.assertTrue(self.dest.with_name("model.safetensors.part").exists())
        self.assertFalse(self.dest.exists())

    def test_hf_endpoint_replaces_the_host(self):
        with mock.patch.dict(os.environ, {"HF_ENDPOINT": "https://hf-mirror.com/"}):
            self.assertTrue(models.source_url("ae.safetensors").startswith("https://hf-mirror.com/Comfy-Org/"))
        with mock.patch.dict(os.environ, {"HF_ENDPOINT": ""}):
            self.assertTrue(models.source_url("ae.safetensors").startswith("https://huggingface.co/Comfy-Org/"))


class Packs(unittest.TestCase):
    def test_every_pack_file_has_a_link_and_a_folder(self):
        for pack in models.PACKS:
            for f in models.pack_files(CFG, pack):
                self.assertTrue(f["url"], f["name"])
                self.assertIn(f["folder"], ("diffusion_models", "text_encoders", "vae", "loras"))
                self.assertIn(f["name"], models.APPROX_GB)

    def test_every_video_profile_is_covered_by_a_pack(self):
        covered = set()
        for pack in models.PACKS:
            covered |= {f["name"] for f in models.pack_files(CFG, pack)}
        for files in models.stage_files(CFG).values():
            for _, name in files:
                self.assertIn(name, covered)

    def test_status_finds_files_also_under_the_old_folder_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = dict(CFG, comfy_dir=tmp)
            m = Path(tmp) / "models"
            (m / "unet").mkdir(parents=True)
            (m / "unet" / CFG["model"]["unet"]).write_bytes(b"x")
            (m / "text_encoders").mkdir()
            (m / "text_encoders" / CFG["model"]["clip"]).write_bytes(b"x")
            (m / "vae").mkdir()
            (m / "vae" / (CFG["model"]["vae"] + ".part")).write_bytes(b"x" * 10)
            stills = next(p for p in models.packs_status(cfg) if p["id"] == "stills")
            self.assertFalse(stills["installed"])
            self.assertEqual([f["installed"] for f in stills["files"]], [True, True, False])
            self.assertEqual(stills["files"][2]["partial"], 10)
            self.assertEqual(stills["missing_bytes"], int(models.APPROX_GB[CFG["model"]["vae"]] * models.GB) - 10)
            (m / "vae" / CFG["model"]["vae"]).write_bytes(b"x")
            self.assertTrue(next(p for p in models.packs_status(cfg) if p["id"] == "stills")["installed"])

    def test_recommendations_follow_the_card(self):
        self.assertEqual(models.recommend(None, 16), ["stills"])
        self.assertEqual(models.recommend({"vram_gb": 6.0}, 16), ["stills", "video-5b"])
        self.assertEqual(models.recommend({"vram_gb": 16.0}, 32), ["stills", "video-14b"])
        self.assertEqual(models.recommend({"vram_gb": 16.0}, 16), ["stills", "video-5b"])  # too little memory for 14B
        pack14 = next(p for p in models.PACKS if p["id"] == "video-14b")
        self.assertIsNone(models.fit_warning(pack14, {"vram_gb": 16.0}, 32))
        self.assertIn("graphics card", models.fit_warning(pack14, {"vram_gb": 8.0}, 32))
        self.assertIn("memory", models.fit_warning(pack14, {"vram_gb": 24.0}, 16))

    def test_the_default_video_profile_is_one_whose_files_are_there(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = dict(CFG, comfy_dir=tmp)
            self.assertIsNone(models.video_profile_for(cfg, {"vram_gb": 16.0}))
            pack5 = next(p for p in models.PACKS if p["id"] == "video-5b")
            for f in models.pack_files(cfg, pack5):
                (Path(tmp) / "models" / f["folder"]).mkdir(parents=True, exist_ok=True)
                (Path(tmp) / "models" / f["folder"] / f["name"]).write_bytes(b"x")
            self.assertEqual(models.video_profile_for(cfg, {"vram_gb": 16.0}), "wan22-5b")


SMI_QUERY = "NVIDIA GeForce RTX 4060 Ti, 16380, 8.9, 581.57\nNVIDIA GeForce GT 1030, 2048, 6.1, 581.57\n"
SMI_HEADER = "| NVIDIA-SMI 581.57    Driver Version: 581.57    CUDA Version: 13.0     |"


class Computer(unittest.TestCase):
    def test_nvidia_smi_output_is_read(self):
        gpus = install.parse_gpus(SMI_QUERY)
        self.assertEqual(gpus[0], {"name": "NVIDIA GeForce RTX 4060 Ti", "vram_gb": 16.0, "driver": "581.57",
                                   "compute_cap": (8, 9)})
        self.assertEqual(install.parse_gpus("RTX 3060 Laptop GPU, 6144, 546.33")[0]["compute_cap"], None)
        self.assertEqual(install.parse_cuda_version(SMI_HEADER), (13, 0))
        self.assertEqual(install.parse_gpus("No devices were found"), [])

    def test_detect_takes_the_card_with_the_most_memory(self):
        answers = {"--query-gpu=name,memory.total,compute_cap,driver_version": SMI_QUERY}
        with mock.patch("comfyavatar.install.nvidia_smi", return_value="nvidia-smi"), \
                mock.patch("comfyavatar.install.quiet", side_effect=lambda cmd: answers.get(cmd[1] if len(cmd) > 1 else None, SMI_HEADER)):
            gpu = install.detect_gpu()
        self.assertEqual(gpu["name"], "NVIDIA GeForce RTX 4060 Ti")
        self.assertEqual(gpu["cuda"], (13, 0))
        with mock.patch("comfyavatar.install.nvidia_smi", return_value=None):
            self.assertIsNone(install.detect_gpu())

    def test_the_pytorch_build_follows_the_card_and_driver(self):
        with mock.patch.dict(os.environ, {"COMFYAVATAR_TORCH_INDEX": ""}):
            new = {"compute_cap": (8, 9), "cuda": (13, 0), "driver": "581"}
            self.assertTrue(install.torch_plan(new, "Windows")["index"].endswith("/cu130"))
            old_card = {"compute_cap": (6, 1), "cuda": (13, 0), "driver": "581"}
            self.assertTrue(install.torch_plan(old_card, "Windows")["index"].endswith("/cu126"))
            old_driver = {"compute_cap": (8, 6), "cuda": (12, 8), "driver": "572"}
            plan = install.torch_plan(old_driver, "Windows")
            self.assertTrue(plan["index"].endswith("/cu126"))
            self.assertIn("driver", plan["note"])
            too_old = install.torch_plan({"compute_cap": (8, 6), "cuda": (12, 2), "driver": "535"}, "Linux")
            self.assertIsNotNone(too_old["blocker"])
            self.assertTrue(install.torch_plan(None, "Windows")["index"].endswith("/cpu"))
            self.assertIsNone(install.torch_plan(None, "Darwin")["index"])
        with mock.patch.dict(os.environ, {"COMFYAVATAR_TORCH_INDEX": "pypi"}):
            self.assertIsNone(install.torch_plan(new, "Windows")["index"])


def fake_comfy(folder, version="0.48.2"):
    folder = Path(folder)
    (folder / "comfy").mkdir(parents=True)
    (folder / "main.py").write_text("")
    (folder / "comfyui_version.py").write_text(f'__version__ = "{version}"\n')
    return folder


class ComfyFolders(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)

    def test_the_portable_build_is_found_from_its_outer_folder(self):
        outer = self.base / "ComfyUI_windows_portable"
        fake_comfy(outer / "ComfyUI")
        (outer / "python_embeded").mkdir()
        (outer / "python_embeded" / "python.exe").write_text("")
        found = install.inspect_existing(str(outer))
        self.assertTrue(found["ok"], found)
        self.assertEqual(Path(found["comfy_dir"]), outer / "ComfyUI")
        self.assertEqual(Path(found["python"]), outer / "python_embeded" / "python.exe")
        self.assertEqual(found["version"], "0.48.2")

    def test_a_folder_without_comfyui_or_its_python_is_refused(self):
        self.assertFalse(install.inspect_existing(str(self.base / "none"))["ok"])
        self.assertFalse(install.inspect_existing(str(self.base))["ok"])
        fake_comfy(self.base / "c")
        found = install.inspect_existing(str(self.base / "c"))
        self.assertFalse(found["ok"])
        self.assertIn("Python", found["message"])

    def test_a_new_comfyui_wants_an_empty_folder(self):
        self.assertTrue(install.inspect_new(str(self.base / "new"))["ok"])
        (self.base / "busy").mkdir()
        (self.base / "busy" / "photo.jpg").write_text("")
        self.assertFalse(install.inspect_new(str(self.base / "busy"))["ok"])
        fake_comfy(self.base / "theirs")
        self.assertIn("Use my ComfyUI", install.inspect_new(str(self.base / "theirs"))["message"])
        ours = fake_comfy(self.base / "ours")
        install.write_marker(ours, "ComfyUI v0.48.2")
        found = install.inspect_new(str(ours))
        self.assertTrue(found["ok"])
        self.assertIn("updated", found["message"])

    def test_unpacking_an_update_keeps_models_pictures_and_python(self):
        target = self.base / "ComfyUI"
        for version, extra in (("0.48.0", "old.py"), ("0.48.2", "new.py")):
            archive = self.base / f"{version}.zip"
            with zipfile.ZipFile(archive, "w") as z:
                prefix = f"ComfyUI-{version}/"
                z.writestr(prefix + "main.py", f"# {version}")
                z.writestr(prefix + "comfy/__init__.py", "")
                z.writestr(prefix + extra, "")
                z.writestr(prefix + "models/vae/put_vae_here", "")
                z.writestr(prefix + "models/loras/put_loras_here", "")
                z.writestr(prefix + "comfyui_version.py", f'__version__ = "{version}"')
            if version == "0.48.0":
                install.unpack_comfy(archive, target)
                (target / "models" / "vae" / "ae.safetensors").write_bytes(b"model")
                (target / "output").mkdir()
                (target / "output" / "picture.png").write_bytes(b"png")
                (target / ".venv").mkdir()
                (target / ".venv" / "marker").write_text("")
                (target / "models" / "loras").rename(target / "models" / "loras-gone")
            else:
                install.unpack_comfy(archive, target)
        self.assertEqual((target / "main.py").read_text(), "# 0.48.2")
        self.assertEqual(install.comfy_version(target), "0.48.2")
        self.assertTrue((target / "new.py").exists())
        self.assertTrue((target / "old.py").exists())  # files the new release lacks are left alone
        self.assertEqual((target / "models" / "vae" / "ae.safetensors").read_bytes(), b"model")
        self.assertTrue((target / "models" / "loras" / "put_loras_here").exists())  # new placeholder folders arrive
        self.assertTrue((target / "output" / "picture.png").exists())
        self.assertTrue((target / ".venv" / "marker").exists())
        self.assertEqual([p.name for p in target.iterdir() if p.name.startswith(".comfyavatar-unpack")], [])

    def test_the_latest_release_is_read_from_githubs_redirect(self):
        class Redirect(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_HEAD(self):
                self.send_response(302)
                self.send_header("Location", "https://github.com/Comfy-Org/ComfyUI/releases/tag/v0.48.2")
                self.end_headers()

        srv = ThreadingHTTPServer(("127.0.0.1", 0), Redirect)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with mock.patch.object(install, "COMFY_REPO", f"http://127.0.0.1:{srv.server_address[1]}"), \
                    mock.patch.dict(os.environ, {"COMFYAVATAR_COMFYUI_ZIP": ""}):
                self.assertEqual(install.latest_comfy_tag(), "v0.48.2")
                url, label = install.comfy_source()
            self.assertTrue(url.endswith("/archive/refs/tags/v0.48.2.zip"), url)
            self.assertEqual(label, "ComfyUI v0.48.2")
        finally:
            srv.shutdown()
            srv.server_close()

    def test_a_zip_without_comfyui_is_refused(self):
        archive = self.base / "x.zip"
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr("something/readme.txt", "")
        with self.assertRaises(core.SetError):
            install.unpack_comfy(archive, self.base / "ComfyUI")

    def test_the_commands_that_build_the_python_environment(self):
        plan = {"index": "https://download.pytorch.org/whl/cu130"}
        cmd = install.torch_command("uv", "/c/.venv/bin/python", plan)
        self.assertEqual(cmd[:6], ["uv", "pip", "install", "--python", "/c/.venv/bin/python", "torch"])
        self.assertEqual(cmd[-2:], ["--index-url", plan["index"]])
        self.assertNotIn("--index-url", install.torch_command("uv", "py", {"index": None}))
        self.assertIn("--upgrade", install.torch_command("uv", "py", plan, upgrade=True))
        self.assertIn("--reinstall-package", install.torch_command("uv", "py", plan, reinstall=True))
        self.assertEqual(install.requirements_command("uv", "py", "/c")[-2:], ["-r", str(Path("/c") / "requirements.txt")])
        self.assertEqual(install.parse_torch_probe(["noise", 'TORCH {"version": "2.9", "cuda": "13.0", "gpu": true, "name": "RTX"}']),
                         {"version": "2.9", "cuda": "13.0", "gpu": True, "name": "RTX"})
        self.assertIsNone(install.parse_torch_probe(["Traceback"]))

    def test_settings_for_this_machine(self):
        with mock.patch.object(install, "LOCAL_CONFIG", self.base / "config.local.json"):
            (self.base / "config.local.json").write_text(json.dumps({"python": "C:/old/python.exe", "port": 9000}))
            comfy = self.base / "ComfyUI"
            updates, remove = install.machine_settings(comfy, install.venv_python(comfy), {"vram_gb": 16.0}, "wan22-14b-fast",
                                                       system="Windows")
            cfg = install.write_local_config(updates, remove)
            self.assertEqual(cfg, {"port": 9000, "comfy_dir": comfy.as_posix(), "chunk": 60,
                                   "video": {"profile": "wan22-14b-fast"}})
            portable = self.base / "p" / "python_embeded" / "python.exe"
            updates, remove = install.machine_settings(self.base / "p" / "ComfyUI", portable, None, system="Linux")
            self.assertEqual(updates["python"], portable.as_posix())
            self.assertEqual(updates["comfy_args"], ["--cpu"])
            loaded = core.merge(CFG, install.write_local_config(updates, remove))
            self.assertEqual(core.comfy_python(loaded), portable.as_posix())


class Page(unittest.TestCase):
    """The page's server: who may talk to it, and the jobs it starts."""

    def setUp(self):
        self.app = app.App()
        self.app.system = {"os": "Linux", "arch": "x86_64", "ram_gb": 32, "gpu": None, "drives": [],
                           "torch": install.torch_plan(None, "Linux")}
        self.server = app.Server(("127.0.0.1", 0), None)
        self.port = self.server.server_address[1]
        self.server.RequestHandlerClass = app.make_handler(self.app, self.port)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def call(self, path, body=None, token=True, host=None):
        head = {"Content-Type": "application/json"}
        if token:
            head["X-Token"] = self.app.token
        if host:
            head["Host"] = host
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, headers=head)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_the_page_carries_its_token(self):
        code, body = self.call("/", token=False)
        self.assertEqual(code, 200)
        self.assertIn(self.app.token.encode(), body)
        self.assertNotIn(b"__TOKEN__", body)

    def test_requests_without_the_token_or_from_another_host_are_refused(self):
        self.assertEqual(self.call("/api/state", token=False)[0], 403)
        self.assertEqual(self.call("/api/stop", {}, token=False)[0], 403)
        self.assertEqual(self.call("/api/state", host=f"evil.example:{self.port}")[0], 403)
        self.assertEqual(self.call("/", token=False, host="evil.example")[0], 403)
        self.assertEqual(self.call("/api/ping", token=False)[0], 200)

    def test_state_lists_packs_and_says_whether_setup_is_done(self):
        code, body = self.call("/api/state")
        self.assertEqual(code, 200)
        state = json.loads(body)
        self.assertIn("ready", state["setup"])
        self.assertEqual([p["id"] for p in state["packs"]], [p["id"] for p in models.PACKS])
        self.assertTrue(next(p for p in state["packs"] if p["id"] == "stills")["recommended"])

    def test_a_folder_is_inspected(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, body = self.call("/api/inspect", {"mode": "new", "path": str(Path(tmp) / "ComfyUI")})
            self.assertEqual(code, 200)
            self.assertTrue(json.loads(body)["ok"])
            code, body = self.call("/api/inspect", {"mode": "existing", "path": tmp})
            self.assertFalse(json.loads(body)["ok"])

    def test_commands_need_a_finished_setup_and_known_sets(self):
        with mock.patch.object(app.App, "setup_state", return_value={"ready": False}):
            code, body = self.call("/api/command", {"action": "plan", "set": "sets/knit-living-room.json"})
            self.assertEqual(code, 400)
        with mock.patch.object(app.App, "setup_state", return_value={"ready": True, "profiles": []}):
            for bad in ({"action": "plan", "set": "../config.json"}, {"action": "rm"},
                        {"action": "run", "set": "sets/knit-living-room.json", "count": "lots"},
                        {"action": "train", "name": "../x"}):
                code, body = self.call("/api/command", bad)
                self.assertEqual(code, 400, bad)
            self.assertIsNone(self.app.task)

    def test_a_command_runs_and_its_output_reaches_the_page(self):
        with mock.patch.object(app.App, "setup_state", return_value={"ready": True, "profiles": []}), \
                mock.patch.object(app, "comfy_python", return_value=os.sys.executable):
            code, body = self.call("/api/command", {"action": "plan", "set": "sets/knit-living-room.json", "count": 2})
            self.assertEqual(code, 200, body)
            task = self.app.task
            for _ in range(200):
                if task.state != "running":
                    break
                threading.Event().wait(0.05)
        self.assertEqual(task.state, "done", task.lines())
        log = json.loads(self.call("/api/task?since=0")[1])["task"]["log"]
        self.assertTrue(any("nothing was generated" in line for line in log), log)

    def test_only_files_of_a_set_are_served(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "output" / "sets" / "knit-living-room"
            folder.mkdir(parents=True)
            (folder / "sheet-01.jpg").write_bytes(b"0123456789")
            with mock.patch.object(app.App, "config", return_value=dict(CFG, comfy_dir=tmp)):
                ok = f"/api/file?set=knit-living-room&f=sheet-01.jpg&t={self.app.token}"
                self.assertEqual(self.call(ok, token=False), (200, b"0123456789"))
                for bad in ("set=..&f=config.json", "set=knit-living-room&f=../../x.jpg", "set=knit-living-room&f=a.json"):
                    self.assertEqual(self.call(f"/api/file?{bad}&t={self.app.token}", token=False)[0], 400, bad)
                head = {"Range": "bytes=2-5"}
                req = urllib.request.Request(f"http://127.0.0.1:{self.port}{ok}", headers=head)
                with urllib.request.urlopen(req, timeout=10) as r:
                    self.assertEqual((r.status, r.read()), (206, b"2345"))

    def test_one_job_at_a_time(self):
        self.app.task = Task("x", "busy")
        with mock.patch.object(app.App, "setup_state", return_value={"ready": True, "profiles": []}):
            code, body = self.call("/api/command", {"action": "check"})
        self.assertEqual(code, 400)
        self.assertIn(b"another job", body)


class Errors(unittest.TestCase):
    def test_comfyui_errors_read_as_the_node_and_its_message(self):
        messages = [["execution_start", {}], ["execution_error", {"node_type": "VAELoader",
                                                                  "exception_message": "Error while deserializing header: header too large\n",
                                                                  "traceback": ["long"]}]]
        self.assertEqual(core.failure_text(messages), "VAELoader stopped: Error while deserializing header: header too large")
        self.assertIn("execution_interrupted", core.failure_text([["execution_interrupted", {}]]))

    def test_common_errors_come_with_what_to_do(self):
        self.assertIn("damaged", app.hint_for("job failed: VAELoader stopped: Error while deserializing header"))
        self.assertIn("memory", app.hint_for("torch.OutOfMemoryError: CUDA out of memory"))
        self.assertIn("missing", app.hint_for("value_not_in_list: unet_name"))
        self.assertIsNone(app.hint_for("something else"))


class Commands(unittest.TestCase):
    def test_the_app_command_exists(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            with self.assertRaises(SystemExit):
                cli.main(["app", "--help"])
        self.assertIn("--no-browser", out.getvalue())


if __name__ == "__main__":
    unittest.main()
