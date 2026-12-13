"""The installer's catalog, downloads, reuse of files already on the PC, and config.local.json."""
import hashlib
import http.server
import io
import json
import os
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

from comfyavatar import cli, install, video
from comfyavatar.core import ROOT, SetError, load_config

try:
    import yaml
except ImportError:
    yaml = None

DATA = bytes(range(256)) * 4096  # 1 MiB
SHA = hashlib.sha256(DATA).hexdigest()


class Handler(http.server.BaseHTTPRequestHandler):
    """Serves DATA at /file. The server's flags make it ignore Range, cut off early, or answer 404."""

    def log_message(self, *args):
        pass

    def do_GET(self):
        srv = self.server
        srv.requests.append(self.headers.get("Range"))
        if self.path != "/file" or srv.missing:
            self.send_error(404)
            return
        start = 0
        rng = self.headers.get("Range")
        if rng and not srv.ignore_range:
            start = int(rng.split("=")[1].split("-")[0])
            if start >= len(DATA):
                self.send_response(416)
                self.end_headers()
                return
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{len(DATA) - 1}/{len(DATA)}")
        else:
            self.send_response(200)
        body = DATA[start:]
        if srv.cut_at is not None and srv.cuts_left > 0:
            srv.cuts_left -= 1
            body = body[:max(0, srv.cut_at - start)]
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class Server:
    def __enter__(self):
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.requests, self.httpd.ignore_range, self.httpd.missing = [], False, False
        self.httpd.cut_at, self.httpd.cuts_left = None, 0
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.httpd.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/file"
        return self.httpd

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()


def tiny_catalog():
    files = {
        "a": {"name": "a.safetensors", "dir": "models/diffusion_models", "url": "x", "size": 3, "sha256": hashlib.sha256(b"aaa").hexdigest()},
        "b": {"name": "b.safetensors", "dir": "models/vae", "url": "x", "size": 2, "sha256": hashlib.sha256(b"bb").hexdigest()},
        "t": {"name": "tags.csv", "dir": "@studio/models/tagger", "url": "x", "size": 1, "sha256": hashlib.sha256(b"t").hexdigest()},
    }
    packs = [
        {"id": "one", "files": ["a", "b"]},
        {"id": "two", "files": ["b", "t"], "config": {"video": {"profile": "small"}}},
        {"id": "three", "files": ["a"], "config": {"video": {"profile": "big"}}},
    ]
    return {"files": files, "packs": packs, "torch": {"indexes": []}}


class TestCatalog(unittest.TestCase):
    def setUp(self):
        self.cat = install.load_catalog()

    def test_entries_are_complete(self):
        for fid, f in self.cat["files"].items():
            self.assertTrue(f["url"].startswith("https://"), fid)
            self.assertRegex(f["sha256"], r"^[0-9a-f]{64}$", fid)
            self.assertIsInstance(f["size"], int, fid)
            self.assertGreater(f["size"], 0, fid)
        ids = [p["id"] for p in self.cat["packs"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertRegex(self.cat["uv"]["sha256"], r"^[0-9a-f]{64}$")
        self.assertRegex(self.cat["comfyui"]["sha256"], r"^[0-9a-f]{64}$")

    def test_the_figure_sliders_are_a_pack_and_only_the_waist_needs_a_sign_in(self):
        pack = install.pack_of(self.cat, "figure")
        self.assertTrue(pack["default"])
        login = {fid for fid in pack["files"] if self.cat["files"][fid].get("login")}
        self.assertEqual(login, {"waist-slider"})
        self.assertTrue(self.cat["files"]["waist-slider"]["page"].startswith("https://civitai.com/models/"))

    def test_bad_entries_are_refused(self):
        def cat_with(**change):
            cat = tiny_catalog()
            for f in cat["files"].values():
                f["url"] = "https://example.org/f"
            cat["files"]["a"].update(change)
            return cat
        install.check_catalog(cat_with())
        for change in ({"name": "../a.safetensors"}, {"name": "sub/a.safetensors"}, {"name": "a\\b.safetensors"},
                       {"dir": "models/../../Windows"}, {"dir": "C:/models"}, {"dir": "/models"}, {"dir": "models\\loras"},
                       {"url": "http://example.org/f"}, {"url": "file:///C:/x"}, {"sha256": "abc"},
                       {"sha256": "A" * 64}, {"size": True}, {"size": 0}, {"size": "3"},
                       {"login": "elsewhere", "page": "https://civitai.com/models/1"},
                       {"login": "civitai", "page": "https://civitai.com.evil.example/models/1"},
                       {"login": "civitai"}):
            with self.assertRaises(SetError, msg=change):
                install.check_catalog(cat_with(**change))
        cat = cat_with()
        cat["comfyui"] = {"zip": "https://github.com/x.zip"}  # no checksum
        with self.assertRaisesRegex(SetError, "sha256"):
            install.check_catalog(cat)
        cat["comfyui"] = {"zip": "http://github.com/x.zip", "sha256": "0" * 64}
        with self.assertRaisesRegex(SetError, "https"):
            install.check_catalog(cat)

    def test_a_redirect_away_from_https_is_refused(self):
        handler = install.NoDowngrade()
        req = urllib.request.Request("https://civitai.com/api/download/models/1")
        with self.assertRaisesRegex(SetError, "not https"):
            handler.redirect_request(req, None, 307, "Temporary Redirect", {}, "http://cdn.example/f")
        self.assertIsNotNone(handler.redirect_request(req, None, 307, "Temporary Redirect", {}, "https://cdn.example/f"))
        local = urllib.request.Request("http://127.0.0.1:9/f")
        self.assertIsNotNone(handler.redirect_request(local, None, 302, "Found", {}, "http://127.0.0.1:9/g"))

    def test_every_model_the_tools_name_is_in_a_pack(self):
        names = {self.cat["files"][fid]["name"] for p in self.cat["packs"] for fid in p["files"]}
        for stage, files in cli.stage_files(load_config(ROOT / "config.json")).items():
            for _, name in files:
                self.assertIn(name, names, stage)
                self.assertIn(name, cli.SOURCES, stage)

    def test_the_body_loras_of_the_shipped_personas_are_in_a_pack(self):
        loras = {self.cat["files"][fid]["name"] for p in self.cat["packs"] for fid in p["files"]
                 if self.cat["files"][fid]["dir"] == "models/loras"}
        for path in sorted((ROOT / "personas").glob("*.json")):
            for item in json.loads(path.read_text(encoding="utf-8")).get("body_loras") or []:
                self.assertIn(item["file"], loras, path.name)

    @unittest.skipIf(yaml is None, "needs PyYAML (ComfyUI's Python has it)")
    def test_the_studio_stacks_and_tagger_are_in_a_pack(self):
        from comfyavatar.studio import graphs
        from comfyavatar.studio.workspace import Studio
        studio = Studio(load_config(ROOT / "config.json"), ROOT / "studio")
        names = {self.cat["files"][fid]["name"] for p in self.cat["packs"] for fid in p["files"]}
        for name in studio.settings()["stacks"]:
            for _, file in graphs.stack_files(graphs.check_stack(studio.stack(name))):
                self.assertIn(file, names, name)
        model, tags = (Path(studio.settings()["filters"]["tagger"][k]) for k in ("model", "tags"))
        targets = {install.target(self.cat, fid, "C:/comfy", ROOT) for p in self.cat["packs"] for fid in p["files"]}
        self.assertIn(ROOT / "studio" / model, targets)
        self.assertIn(ROOT / "studio" / tags, targets)

    def test_pack_settings_name_real_video_profiles(self):
        cfg = load_config(ROOT / "config.json")
        for pack in self.cat["packs"]:
            profile = (pack.get("config") or {}).get("video", {}).get("profile")
            if profile:
                p = video.profile_of(cfg, profile)
                needed = {p[k] for k in ("unet", "unet_high", "unet_low", "lora_high", "lora_low", "clip", "vae") if p.get(k)}
                have = {self.cat["files"][fid]["name"] for fid in pack["files"]}
                self.assertLessEqual(needed, have, pack["id"])

    def test_torch_index_follows_the_driver(self):
        self.assertTrue(install.torch_index(self.cat, 610.74, "NVIDIA GeForce RTX 3060").endswith("cu130"))
        self.assertTrue(install.torch_index(self.cat, 575.0, "NVIDIA GeForce RTX 4060 Ti").endswith("cu126"))
        self.assertIsNone(install.torch_index(self.cat, 575.0, "NVIDIA GeForce RTX 5070"))
        self.assertTrue(install.torch_index(self.cat, 590.0, "NVIDIA GeForce RTX 5070").endswith("cu130"))
        self.assertIsNone(install.torch_index(self.cat, 551.0, "NVIDIA GeForce RTX 3060"))


class TestPacks(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.comfy = Path(self.tmp.name) / "comfy"
        self.app = Path(self.tmp.name) / "app"
        self.cat = tiny_catalog()

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, fid, data):
        path = install.target(self.cat, fid, self.comfy, self.app)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def test_targets(self):
        self.assertEqual(install.target(self.cat, "a", self.comfy, self.app), self.comfy / "models/diffusion_models/a.safetensors")
        self.assertEqual(install.target(self.cat, "t", self.comfy, self.app), self.app / "studio/models/tagger/tags.csv")

    def test_shared_files_count_once_and_present_ones_not_at_all(self):
        self.assertEqual(install.files_of(self.cat, ["one", "two"]), ["a", "b", "t"])
        self.assertEqual(install.to_fetch(self.cat, ["one", "two"], self.comfy, self.app), (["a", "b", "t"], 6))
        self.put("b", b"bb")
        self.put("a", b"a")  # the wrong size: not installed
        self.assertEqual(install.to_fetch(self.cat, ["one", "two"], self.comfy, self.app), (["a", "t"], 4))
        self.put("t", b"t")
        self.assertEqual(install.installed_packs(self.cat, self.comfy, self.app), ["two"])

    def test_a_later_pack_wins_the_settings(self):
        self.assertEqual(install.pack_config(self.cat, ["two"]), {"video": {"profile": "small"}})
        self.assertEqual(install.pack_config(self.cat, ["three", "two"]), {"video": {"profile": "big"}})
        self.assertEqual(install.pack_config(self.cat, ["one"]), {})

    def test_local_config_keeps_its_own_keys(self):
        path = Path(self.tmp.name) / "config.local.json"
        path.write_text(json.dumps({"port": 8200, "chunk": 60, "video": {"seconds": 3}}), encoding="utf-8")
        install.write_local_config("D:\\ComfyUI", "D:\\ComfyUI\\.venv\\Scripts\\python.exe", {"video": {"profile": "wan22-5b"}}, path)
        cfg = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(cfg["port"], 8200)
        self.assertEqual(cfg["chunk"], 60)
        self.assertEqual(cfg["comfy_dir"], "D:/ComfyUI")
        self.assertEqual(cfg["python"], "D:/ComfyUI/.venv/Scripts/python.exe")
        self.assertEqual(cfg["video"], {"seconds": 3, "profile": "wan22-5b"})


class TestDownload(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dest = Path(self.tmp.name) / "sub" / "m.safetensors"
        self.part = self.dest.with_name(self.dest.name + ".part")

    def tearDown(self):
        self.tmp.cleanup()

    def get(self, url, sha=SHA, **kw):
        out = io.StringIO()
        kw.setdefault("wait", 0)
        install.download(url, self.dest, len(DATA), sha, install.Progress("m", len(DATA), out), **kw)
        return out.getvalue()

    def test_whole_file(self):
        with Server() as srv:
            text = self.get(srv.url)
        self.assertEqual(self.dest.read_bytes(), DATA)
        self.assertFalse(self.part.exists())
        self.assertIn("100.0%", text)
        self.assertEqual(srv.requests, [None])

    def test_goes_on_from_an_earlier_part(self):
        self.part.parent.mkdir(parents=True)
        self.part.write_bytes(DATA[:300000])
        with Server() as srv:
            self.get(srv.url)
        self.assertEqual(srv.requests, ["bytes=300000-"])
        self.assertEqual(self.dest.read_bytes(), DATA)

    def test_resumes_when_the_connection_drops(self):
        with Server() as srv:
            srv.cut_at, srv.cuts_left = 400000, 1
            self.get(srv.url)
        self.assertEqual(srv.requests, [None, "bytes=400000-"])
        self.assertEqual(self.dest.read_bytes(), DATA)

    def test_starts_again_when_the_server_ignores_range(self):
        self.part.parent.mkdir(parents=True)
        self.part.write_bytes(DATA[:300000])
        with Server() as srv:
            srv.ignore_range = True
            self.get(srv.url)
        self.assertEqual(self.dest.read_bytes(), DATA)

    def test_a_finished_part_is_only_checked(self):
        self.part.parent.mkdir(parents=True)
        self.part.write_bytes(DATA)
        self.get("http://127.0.0.1:9/never")  # nothing is fetched, so no server is needed
        self.assertEqual(self.dest.read_bytes(), DATA)

    def test_a_wrong_checksum_deletes_the_file(self):
        with Server() as srv:
            with self.assertRaisesRegex(SetError, "checksum"):
                self.get(srv.url, sha="0" * 64)
        self.assertFalse(self.dest.exists())
        self.assertFalse(self.part.exists())

    def test_a_missing_file_stops_at_once(self):
        with Server() as srv:
            srv.missing = True
            with self.assertRaisesRegex(SetError, "404"):
                self.get(srv.url)
        self.assertEqual(len(srv.requests), 1)

    def test_a_server_that_keeps_dropping_leaves_the_part(self):
        with Server() as srv:
            srv.cut_at, srv.cuts_left = 100000, 99
            with self.assertRaisesRegex(SetError, "again to go on"):
                self.get(srv.url, tries=2)
        self.assertEqual(self.part.stat().st_size, 100000)


class TestReuse(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.cat = tiny_catalog()
        old = self.root / "old" / "ComfyUI" / "models" / "vae"
        old.mkdir(parents=True)
        (old / "b.safetensors").write_bytes(b"bb")
        (self.root / "old" / "a.safetensors").write_bytes(b"xyz")  # right name and size, wrong content

    def tearDown(self):
        self.tmp.cleanup()

    def test_finds_by_name_and_size(self):
        found = install.find_copy("b.safetensors", 2, [self.root / "old"])
        self.assertEqual(found.name, "b.safetensors")
        self.assertIsNone(install.find_copy("b.safetensors", 3, [self.root / "old"]))
        self.assertIsNone(install.find_copy("b.safetensors", 2, [self.root / "nowhere"]))

    def test_get_links_good_copies_and_downloads_the_rest(self):
        comfy, app = self.root / "comfy", self.root / "app"
        fetched = []

        def fake_download(url, dest, size, sha, progress=None):
            fetched.append(Path(dest).name)
            data = {"a.safetensors": b"aaa", "tags.csv": b"t"}[Path(dest).name]
            Path(dest).parent.mkdir(parents=True, exist_ok=True)
            Path(dest).write_bytes(data)

        out = io.StringIO()
        real = install.download
        install.download = fake_download
        try:
            n = install.get(self.cat, ["one", "two"], comfy, [self.root / "old"], app, out)
        finally:
            install.download = real
        self.assertEqual(n, 3)
        self.assertEqual(fetched, ["a.safetensors", "tags.csv"])  # the wrong copy of a was not kept
        self.assertEqual((comfy / "models/vae/b.safetensors").read_bytes(), b"bb")
        self.assertIn("not the right file", out.getvalue())
        self.assertEqual(install.installed_packs(self.cat, comfy, app), ["one", "two", "three"])
        self.assertEqual(install.get(self.cat, ["one", "two"], comfy, (), app, io.StringIO()), 0)


class TestSignInFile(unittest.TestCase):
    """A file Civitai gives only to a signed-in account: taken from Downloads, never fetched here."""

    WAIST = b"wwww"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.comfy, self.app, self.downloads = self.root / "comfy", self.root / "app", self.root / "Downloads"
        self.downloads.mkdir()
        self.cat = tiny_catalog()
        self.cat["files"]["w"] = {
            "name": "w.safetensors", "dir": "models/loras", "url": "https://civitai.com/api/download/models/1",
            "page": "https://civitai.com/models/1", "login": "civitai",
            "size": len(self.WAIST), "sha256": hashlib.sha256(self.WAIST).hexdigest()}
        self.cat["packs"].append({"id": "figure", "files": ["w", "b"]})
        self.dest = self.comfy / "models/loras/w.safetensors"
        self.opened = []
        self.real = install.download
        install.download = self.fake_download

    def tearDown(self):
        install.download = self.real
        self.tmp.cleanup()

    def fake_download(self, url, dest, size, sha, progress=None):
        if "civitai.com/api" in url:
            raise AssertionError("a sign-in file must not be downloaded by the tool")
        Path(dest).parent.mkdir(parents=True, exist_ok=True)
        Path(dest).write_bytes(b"bb")

    def get(self, browser=False, **login):
        out = io.StringIO()
        login.setdefault("open_page", self.opened.append)
        login.setdefault("sleep", lambda s: None)
        n = install.get(self.cat, ["figure"], self.comfy, (), self.app, out, browser=browser, downloads=self.downloads, **login)
        return n, out.getvalue()

    def test_a_browser_download_is_taken_even_under_another_name(self):
        (self.downloads / "w (1).safetensors").write_bytes(self.WAIST)
        n, text = self.get()
        self.assertEqual(n, 2)
        self.assertEqual(self.dest.read_bytes(), self.WAIST)
        self.assertTrue((self.downloads / "w (1).safetensors").exists())  # the user's own copy stays
        self.assertEqual(self.opened, [])

    def test_a_wrong_file_of_the_same_size_is_left_alone(self):
        (self.downloads / "w.safetensors").write_bytes(b"xxxx")
        n, text = self.get()
        self.assertEqual(n, 1)  # b came; w did not, and that does not stop the install
        self.assertFalse(self.dest.exists())
        self.assertEqual((self.downloads / "w.safetensors").read_bytes(), b"xxxx")
        self.assertIn("checksum differs", text)
        self.assertIn("Not installed yet: w.safetensors", text)
        self.assertIn("https://civitai.com/models/1", text)

    def test_without_a_window_it_says_what_to_do_and_goes_on(self):
        n, text = self.get(browser=False)
        self.assertEqual(n, 1)
        self.assertEqual(self.opened, [])
        self.assertIn("sign in, click Download", text)

    def test_with_a_window_it_opens_the_page_and_waits_for_the_download(self):
        def user_downloads(page):
            self.opened.append(page)
            (self.downloads / "w.safetensors").write_bytes(self.WAIST)
        n, text = self.get(browser=True, open_page=user_downloads)
        self.assertEqual(n, 2)
        self.assertEqual(self.opened, ["https://civitai.com/models/1"])
        self.assertEqual(self.dest.read_bytes(), self.WAIST)

    def test_enter_skips_the_wait(self):
        n, text = self.get(browser=True, skip=lambda: True)
        self.assertEqual(n, 1)
        self.assertEqual(self.opened, ["https://civitai.com/models/1"])
        self.assertIn("skipped w.safetensors", text)

    def test_the_wait_ends(self):
        ticks = iter(range(0, 10000, 100))
        n, text = self.get(browser=True, wait=300, clock=lambda: next(ticks), skip=lambda: False)
        self.assertEqual(n, 1)
        self.assertIn("skipped", text)


if __name__ == "__main__":
    unittest.main()
