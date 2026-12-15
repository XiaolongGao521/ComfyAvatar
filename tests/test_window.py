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


def functions(script, *names):
    """Only these functions of a script, to call them without running the script itself."""
    return f"""$tree = [Management.Automation.Language.Parser]::ParseFile({quoted(SETUP / script)}, [ref]$null, [ref]$null)
$tree.FindAll({{ $args[0] -is [Management.Automation.Language.FunctionDefinitionAst] }}, $true) | Where-Object {{ {" -or ".join(f"$_.Name -eq '{n}'" for n in names)} }} | ForEach-Object {{ . ([scriptblock]::Create($_.Extent.Text)) }}
"""


@unittest.skipUnless(os.name == "nt", "Windows only")
class Foolproof(unittest.TestCase):
    """What the guide tells somebody who has never done this before."""

    def test_a_launcher_started_from_inside_the_zip_says_so(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ("Install ComfyAvatar.cmd", "ComfyAvatar.cmd"):
                alone = Path(d) / name
                alone.write_bytes((ROOT / name).read_bytes())
                self.assertNotIn(b"\n", alone.read_bytes().replace(b"\r\n", b""))
                done = subprocess.run(f'cmd.exe /d /s /c ""{alone}""', capture_output=True, encoding="oem", errors="replace", timeout=60, stdin=subprocess.DEVNULL)
                self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                self.assertIn("Extract All", done.stdout)

    def test_a_folder_windows_empties_or_uploads_is_not_a_home(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "runtime") as d:
            found = run(functions("install.ps1", "Get-FolderProblem") + rf"""$Runtime = {quoted(Path(d) / "runtime")}; $env:OneDrive = {quoted(Path(d) / "One Drive")}; $env:OneDriveConsumer = ''; $env:OneDriveCommercial = ''
$out = @{{}}; $temp = [IO.Path]::GetTempPath()
foreach ($pair in @(@('temp', (Join-Path $temp 'x\ComfyAvatar')), @('cloud', (Join-Path $env:OneDrive 'ComfyAvatar')), @('beside', "$($env:OneDrive)2\ComfyAvatar"), @('long', ('C:\' + 'a' * 120)))) {{ $p = Get-FolderProblem $pair[1]; $out[$pair[0]] = @("$($p.Kind)", "$($p.Text)") }}
$file = {quoted(Path(d) / "file")}; [IO.File]::WriteAllText($file, ''); $Runtime = Join-Path $file 'runtime'; $out.locked = @((Get-FolderProblem 'C:\ok').Kind, '')
$out.left = @(Get-ChildItem -LiteralPath {quoted(Path(d) / "runtime")}).Count
ConvertTo-Json -InputObject $out""")
        self.assertEqual({k: v[0] for k, v in found.items() if k != "left"}, {"temp": "bad", "cloud": "warn", "beside": "", "long": "warn", "locked": "bad"})
        self.assertIn("temporary", found["temp"][1])
        self.assertIn("OneDrive", found["cloud"][1])
        self.assertEqual(found["left"], 0)  # the file it tries with is gone again

    def test_an_old_driver_is_noticed_before_anything_is_downloaded(self):
        from comfyavatar import install
        cat = install.load_catalog()
        cases = [(driver, gpu) for driver in (472.12, 559.9, 560.0, 579.9, 580.0, 610.74) for gpu in ("NVIDIA GeForce RTX 4060 Ti", "NVIDIA GeForce RTX 5070")]
        asked = ", ".join(f"[pscustomobject]@{{ Driver = [double]{d}; Name = '{g}' }}" for d, g in cases)
        said = run(functions("install.ps1", "Get-DriverProblem") + f"""$Catalog = Get-Content -Raw -Encoding UTF8 -LiteralPath {quoted(SETUP / "models.json")} | ConvertFrom-Json
ConvertTo-Json -InputObject @({asked} | ForEach-Object {{ [bool](Get-DriverProblem $_) }})""")
        self.assertEqual(said, [install.torch_index(cat, d, g) is None for d, g in cases])  # the window and the worker agree

    def test_the_window_lists_the_files_in_the_workers_order(self):
        from comfyavatar import install
        cat = install.load_catalog()
        with tempfile.TemporaryDirectory() as d:
            for packs in (["stills", "moss", "figure", "anime"], ["moss"], ["stills", "figure"], ["video-small", "video", "training"]):
                todo, _ = install.to_fetch(cat, packs, d, Path(d) / "app")
                want = sorted(todo, key=lambda fid: install.turn_of(cat, fid, packs, todo))
                got = run(functions("window.ps1", "Get-Turn") + f"""$Catalog = Get-Content -Raw -Encoding UTF8 -LiteralPath {quoted(SETUP / "models.json")} | ConvertFrom-Json
$packs = @({", ".join(quoted(p) for p in packs)}); $todo = @($Catalog.packs | Where-Object {{ $packs -contains $_.id }} | ForEach-Object {{ $_.files }} | Select-Object -Unique)
ConvertTo-Json -InputObject @(foreach ($turn in 0, 1, 2) {{ foreach ($id in $todo) {{ if ((Get-Turn $id $packs $todo) -eq $turn) {{ $id }} }} }})""")
                self.assertEqual(got, want)

    def test_a_failure_says_what_to_do(self):
        cases = {"torch.OutOfMemoryError: Allocation on device": "graphics card ran out of memory", "[Errno 28] No space left on device": "drive is full",
                 "could not download x: the connection failed (timed out)": "download server could not be reached", "[WinError 5] Access is denied": "virus scanner",
                 "UNETLoader: Value not in list (unet_name: 'x' not in ['y'])": "file is missing", "file not found: D:/x/library.json": "file is missing", "lossless pictures only": "Lossless pictures only"}
        said = run("$S = @{ Lines = @('torch.OutOfMemoryError') }\n" + functions("guide.ps1", "Get-Advice") +
                   f"$one = @({', '.join(quoted(c) for c in cases)} | ForEach-Object {{ $S.Lines = @(); Get-Advice $_ }}); $S.Lines = @('old line', 'torch.OutOfMemoryError'); "
                   "ConvertTo-Json -InputObject ($one + (Get-Advice 'it ended') + (Get-Advice 'the connection failed'))")
        for text, want in zip(said, cases.values()):
            self.assertIn(want, text)
        self.assertIn("graphics card ran out", said[-2])  # the reason says nothing: the last lines do
        self.assertIn("server could not be reached", said[-1])  # the reason comes first

    def test_the_guide_hears_why_no_picture_was_made(self):
        for line, want in (("refused: file not found: D:/x/library.json", "file not found: D:/x/library.json"), ("stopped: no ComfyUI", "no ComfyUI"),
                           ("  30.1s  001-a_00001_.png", ""), ("set \"a\": 4 pictures, 4 already there, 0 to make -> D:/x", "")):
            out = run(functions("guide.ps1", "Read-MakingLine") + "function Set-MakingText {}; function Get-MakingBar { @{} }; function Show-Picture {}\n"
                      "$S = @{ Lines = [Collections.ArrayList]@(); Making = @{ Step = 'first'; Made = 0; Todo = 1; Error = ''; Folder = ''; FirstAt = $null } }; "
                      f"Read-MakingLine {quoted(line)}; ConvertTo-Json -InputObject @($S.Making.Error, $S.Making.Made)")
            self.assertEqual(out, [want, 1 if ".png" in line else 0], line)

    def test_the_menu_makes_only_sets_of_its_own_folder(self):
        for name in ("..\\config", "nowhere", "a b", "day-out;calc"):
            out = run(functions("menu.ps1", "Start-Set") + f"$App = {quoted(ROOT)}; function Invoke-Avatar {{ throw 'it ran' }}; ConvertTo-Json -InputObject @(Start-Set {quoted(name)} 4 6>$null)")
            self.assertEqual(out, [False], name)

    def test_every_set_has_a_name_for_people(self):
        for path in (ROOT / "sets").glob("*.json"):
            self.assertTrue(json.loads(path.read_text(encoding="utf-8")).get("title"), path.name)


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
            self.assertEqual(len(pictures), 20, pictures)
            self.assertTrue(all((Path(d) / name).stat().st_size > 20000 for name in pictures))


if __name__ == "__main__":
    unittest.main()
