"""The PowerShell half of setup (Windows only): the models it finds on a PC, and every page of its window."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from comfyavatar.core import ROOT

SETUP = ROOT / "installer"
POWERSHELL = Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"


def powershell(*args, timeout=180):
    return subprocess.run([str(POWERSHELL), "-NoProfile", "-ExecutionPolicy", "Bypass", *args],
                          capture_output=True, timeout=timeout, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)


def run(script):
    """The JSON a PowerShell script prints, with common.ps1 loaded."""
    head = f"$ErrorActionPreference = 'Stop'; [Console]::OutputEncoding = New-Object Text.UTF8Encoding $false; . '{str(SETUP / 'common.ps1').replace(chr(39), chr(39) * 2)}'\n"
    done = powershell("-Command", head + script)
    if done.returncode:
        raise AssertionError(done.stdout + done.stderr)
    return json.loads(done.stdout)


def quoted(path):
    return "'" + str(path).replace("'", "''") + "'"


@unittest.skipUnless(os.name == "nt", "Windows only")
class FindModels(unittest.TestCase):
    def setUp(self):
        # Here and not in the temp folder: AppData can be a private copy of an app's, where Windows does not list hard links.
        (ROOT / "runtime").mkdir(exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(dir=ROOT / "runtime")
        self.root = Path(self.tmp.name).resolve()
        self.models = self.root / "Comfy é" / "models"
        self.catalog = self.root / "models.json"
        self.catalog.write_text(json.dumps({
            "files": {"a": {"name": "a.safetensors", "size": 3}, "b": {"name": "b.safetensors", "size": 2}},
            "packs": [{"id": "one", "title": "One", "files": ["a", "b"]}, {"id": "two", "title": "Two", "files": ["b"]}]}), encoding="utf-8")
        for name, data in {"vae/a.safetensors": b"aaa", "vae/b.safetensors": b"b", "unet/b.safetensors.part": b"b", "loras/mine.safetensors": b"m" * (1 << 20),
                           "loras/small.safetensors": b"m", "readme.txt": b"t" * (1 << 20)}.items():
            path = self.models / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)

    def tearDown(self):
        self.tmp.cleanup()

    def find(self):
        return run(f"""$c = Get-Content -Raw -Encoding UTF8 -LiteralPath {quoted(self.catalog)} | ConvertFrom-Json
ConvertTo-Json -Depth 5 -InputObject @(Find-Models $c {quoted(self.root / 'app')} @({quoted(self.models)}) | ForEach-Object {{ $_ | Add-Member Note (Get-ModelNote $_) -PassThru }})""")

    def test_packs_files_unfinished_downloads_and_other_models_are_told_apart(self):
        found = {m["Name"]: m for m in self.find()}
        self.assertEqual({n: m["Kind"] for n, m in found.items()},
                         {"a.safetensors": "pack", "b.safetensors.part": "unfinished", "mine.safetensors": "other"})  # b has the wrong size, the rest is no model
        self.assertEqual(found["a.safetensors"]["Path"], str(self.models / "vae" / "a.safetensors"))
        self.assertEqual(found["a.safetensors"]["Packs"], ["One"])
        self.assertIn("Used by: One", found["a.safetensors"]["Note"])
        self.assertIn("Not from ComfyAvatar", found["mine.safetensors"]["Note"])

    def test_the_other_places_of_a_linked_file_are_named(self):
        other = self.root / "old.safetensors"
        try:
            os.link(self.models / "vae" / "a.safetensors", other)
        except OSError:
            self.skipTest("this drive has no hard links")
        found = next(m for m in self.find() if m["Name"] == "a.safetensors")
        self.assertEqual([Path(p).name for p in found["Links"]], ["old.safetensors"])
        self.assertIn(str(other), found["Note"])

    def test_looking_changes_nothing(self):
        before = {p: (p.stat().st_size, p.stat().st_mtime_ns) for p in self.root.rglob("*") if p.is_file()}
        self.find()
        self.assertEqual(before, {p: (p.stat().st_size, p.stat().st_mtime_ns) for p in self.root.rglob("*") if p.is_file()})

    def test_the_folders_of_a_comfyui_and_of_its_extra_paths(self):
        extra = self.root / "shared models"
        extra.mkdir()
        (self.models.parent / "extra_model_paths.yaml").write_text(f"mine:\n    base_path: {extra.as_posix()}  # here\n    vae: vae\n", encoding="utf-8")
        found = run(f"ConvertTo-Json -InputObject @(Get-ModelFolders @({quoted(self.models.parent)}, {quoted(self.root / 'nowhere')}))")
        self.assertEqual([Path(p) for p in found[:2]], [self.models, extra])


@unittest.skipUnless(os.name == "nt", "Windows only")
class Scripts(unittest.TestCase):
    def test_every_script_parses(self):
        for path in [*SETUP.glob("*.ps1"), ROOT / "tests" / "window_preview.ps1"]:
            errors = run(f"$e = $null; [void][Management.Automation.Language.Parser]::ParseFile({quoted(path)}, [ref]$null, [ref]$e); ConvertTo-Json -InputObject @($e | ForEach-Object {{ $_.Message }})")
            self.assertEqual(errors, [], path.name)

    def test_nothing_in_setup_deletes_a_model(self):
        """Uninstalling is the user's own act: setup removes only its own small files and a damaged download."""
        allowed = {"$Dest", "$S.SkipFile"}
        for path in SETUP.glob("*.ps1"):
            for line in path.read_text(encoding="utf-8-sig").splitlines():
                if "Remove-Item" in line:
                    self.assertTrue(any(f"-LiteralPath {name} " in line for name in allowed), f"{path.name}: {line.strip()}")
                self.assertNotRegex(line, r"(?i)\[IO\.(File|Directory)\]::Delete|Clear-RecycleBin|Invoke-Expression|\biex\b", path.name)

    def test_every_page_of_the_window_draws(self):
        with tempfile.TemporaryDirectory() as d:
            done = powershell("-STA", "-File", str(SETUP / "install.ps1"), "-Preview", d, "-Theme", "dark")
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            pictures = sorted(p.name for p in Path(d).glob("*.png"))
            self.assertEqual(len(pictures), 12, pictures)
            self.assertTrue(all((Path(d) / name).stat().st_size > 20000 for name in pictures))


if __name__ == "__main__":
    unittest.main()
