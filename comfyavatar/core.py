"""Shared pieces: refusals, the persona rules, file loading and the ComfyUI client."""
import json
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLIENT_ID = "comfyavatar"
MIN_AGE = 21
# Words that make a persona, outfit, place, pose or motion read as under-age. Text that uses one is refused.
BLOCKED_WORDS = [
    "teen", "teens", "teenage", "teenager", "schoolgirl", "school", "student", "child", "childlike",
    "kid", "loli", "minor", "underage", "girl", "girlish", "baby-faced", "babyface", "jk", "preteen",
]
NAME_RE = r"[a-z0-9][a-z0-9-]*"
# A LoRA under ComfyUI's models/loras: sub-folders allowed, but no "..", no "." folder and no leading "/".
LORA_FILE = r"(?:[A-Za-z0-9_-][A-Za-z0-9._-]*/)*[A-Za-z0-9_-][A-Za-z0-9._-]*\.safetensors"
# The model families a stills profile and a LoRA belong to. A LoRA works only on the family it was trained on.
MODEL_BASES = ("z-image", "moss-image")
ERROR_MARK = "!!! Exception during processing !!!"  # how ComfyUI's log opens a failed job
ANSI = re.compile(r"\x1b\[[0-9;]*m")


class SetError(Exception):
    """A set, persona, library or config file, or a job, that the tool refuses."""


def lora_base(lora):
    """The model family a persona's LoRA was trained on. One that does not say is a Z-Image LoRA."""
    return lora.get("base", MODEL_BASES[0])


def load_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise SetError(f"file not found: {path}")
    except json.JSONDecodeError as e:
        raise SetError(f"{path} is not valid JSON: {e}")


def check_name(label, name):
    if not re.fullmatch(NAME_RE, str(name)):
        raise SetError(f"{label} may hold lower-case letters, digits and hyphens only")
    return name


def chunks(items, size):
    return [items[i:i + size] for i in range(0, len(items), size)]


# ---- the persona rules -------------------------------------------------------------------------

def check_text(label, text):
    """Refuse text that reads as under-age."""
    for word in BLOCKED_WORDS:
        if re.search(rf"(?<![a-z]){re.escape(word)}(?![a-z])", text, re.IGNORECASE):
            raise SetError(f'{label} uses "{word}": every persona is an adult and is written as one')


def validate_persona(persona):
    if persona.get("fictional") is not True:
        raise SetError('persona needs "fictional": true (an invented person, never a real person\'s likeness)')
    age = persona.get("age")
    if not isinstance(age, int) or isinstance(age, bool) or age < MIN_AGE:
        raise SetError(f'persona "age" must be a whole number of {MIN_AGE} or more')
    for key in ("face", "body"):
        if not str(persona.get(key, "")).strip():
            raise SetError(f'persona needs "{key}"')
    for key in ("face", "lips", "body", "trigger"):
        check_text(f"persona {key}", str(persona.get(key, "")))
    if "body_first" in persona and not isinstance(persona["body_first"], bool):
        raise SetError('persona "body_first" is true or false')
    trigger = persona.get("trigger")
    if trigger is not None and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{2,30}", str(trigger)):
        raise SetError('persona "trigger" is one made-up word of 3 to 31 letters, digits, "-" or "_"')
    lora = persona.get("lora")
    if lora is not None:
        if not isinstance(lora, dict) or not re.fullmatch(LORA_FILE, str(lora.get("file", ""))):
            raise SetError('persona "lora" needs "file": a .safetensors name from ComfyUI\'s models/loras')
        strength = lora.get("strength", 1.0)
        if isinstance(strength, bool) or not isinstance(strength, (int, float)):
            raise SetError('persona lora "strength" must be a number')
        if lora_base(lora) not in MODEL_BASES:
            raise SetError(f'persona lora "base" is one of {", ".join(MODEL_BASES)}')
        if not trigger:
            raise SetError('a persona with a "lora" needs the "trigger" word it was trained with')
    body_loras = persona.get("body_loras")
    if body_loras is not None:
        if not isinstance(body_loras, list) or not 1 <= len(body_loras) <= 4:
            raise SetError('persona "body_loras" is a list of 1 to 4 {"file", "strength"}')
        for item in body_loras:
            if not isinstance(item, dict) or not re.fullmatch(LORA_FILE, str(item.get("file", ""))):
                raise SetError('each of "body_loras" needs "file": a .safetensors name from ComfyUI\'s models/loras')
            strength = item.get("strength", 1.0)
            if isinstance(strength, bool) or not isinstance(strength, (int, float)) or not -5 <= strength <= 5:
                raise SetError(f'body lora {item["file"]}: "strength" is a number from -5 to 5')
            if lora_base(item) not in MODEL_BASES:
                raise SetError(f'body lora {item["file"]}: "base" is one of {", ".join(MODEL_BASES)}')
            word = item.get("trigger")
            if word is not None and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{2,30}", str(word)):
                raise SetError(f'body lora {item["file"]}: "trigger" is one word of 3 to 31 letters, digits, "-" or "_"')
            check_text(f"body lora {item['file']}", str(word or ""))


# ---- files -------------------------------------------------------------------------------------

def merge(base, extra):
    """extra over base, key by key; a dict merges into a dict, anything else replaces."""
    out = dict(base)
    for key, value in extra.items():
        out[key] = merge(out[key], value) if isinstance(value, dict) and isinstance(out.get(key), dict) else value
    return out


def load_config(path=None):
    """config.json, with config.local.json (this machine's own paths, not in git) laid over it."""
    if path:
        cfg = load_json(path)
    else:
        cfg = load_json(ROOT / "config.json")
        local = ROOT / "config.local.json"
        if local.exists():
            cfg = merge(cfg, load_json(local))
    for key in ("comfy_dir", "port", "model", "width", "height"):
        if key not in cfg:
            raise SetError(f'config needs "{key}"')
    cfg.setdefault("chunk", 20)
    return cfg


def load_library():
    return load_json(ROOT / "library.json")


def load_set(path):
    path = Path(path)
    spec = load_json(path)
    spec["name"] = check_name('set "name"', spec.get("name") or path.stem)
    persona_ref = spec.get("persona")
    if not persona_ref:
        raise SetError('a set needs "persona": a file under personas/')
    persona = load_json(ROOT / persona_ref)
    persona.setdefault("name", Path(persona_ref).stem)
    spec["persona_data"] = persona
    return spec


def output_dir(cfg):
    return Path(cfg.get("output_dir") or Path(cfg["comfy_dir"]) / "output")


def input_dir(cfg):
    return Path(cfg.get("input_dir") or Path(cfg["comfy_dir"]) / "input")


def loras_dir(cfg):
    return Path(cfg.get("loras_dir") or Path(cfg["comfy_dir"]) / "models" / "loras")


def set_dir_of(cfg, spec):
    return output_dir(cfg) / "sets" / spec["name"]


# ---- ComfyUI -----------------------------------------------------------------------------------

def call(url, path, payload=None, timeout=60):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url + path, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def alive(url):
    try:
        call(url, "/system_stats", timeout=5)
        return True
    except (urllib.error.URLError, ConnectionError, OSError, ValueError):
        return False


def port_open(url):
    """Whether anything still listens at the server's address."""
    parts = urllib.parse.urlsplit(url)
    try:
        with socket.create_connection((parts.hostname, parts.port or 80), timeout=1):
            return True
    except (OSError, ValueError):
        return False


def comfy_python(cfg):
    if cfg.get("python"):
        return cfg["python"]
    root = Path(cfg["comfy_dir"])
    for cand in (root / ".venv" / "Scripts" / "python.exe", root / ".venv" / "bin" / "python"):
        if cand.exists():
            return str(cand)
    return sys.executable


def server_command(cfg):
    """How this tool starts ComfyUI; "comfy_args" of the config adds flags (for example ["--disable-dynamic-vram"])."""
    extra = cfg.get("comfy_args") or []
    if not isinstance(extra, list) or any(not isinstance(a, str) for a in extra):
        raise SetError('config "comfy_args" is a list of flags, for example ["--disable-dynamic-vram"]')
    return [comfy_python(cfg), "main.py", "--listen", "127.0.0.1", "--port", str(cfg["port"]), *extra]


def ensure_server(cfg, url, log_path):
    """Use a running server, or start ComfyUI. Returns the process it started, or None."""
    if alive(url):
        print(f"using the ComfyUI already running at {url}", flush=True)
        return None
    command = server_command(cfg)
    Path(log_path).parent.mkdir(parents=True, exist_ok=True)
    log = open(log_path, "w", encoding="utf-8", errors="replace")
    proc = subprocess.Popen(command, cwd=cfg["comfy_dir"], stdout=log, stderr=subprocess.STDOUT)
    print(f"starting ComfyUI on port {cfg['port']} (log: {log_path})", flush=True)
    for _ in range(100):
        if alive(url):
            return proc
        if proc.poll() is not None:
            raise SetError(f"ComfyUI stopped while starting; see {log_path}")
        time.sleep(3)
    proc.terminate()
    raise SetError(f"ComfyUI did not answer within 5 minutes; see {log_path}")


class Server:
    """The ComfyUI a command talks to: the one already running, or one it starts and stops again."""

    def __init__(self, cfg, url=None, log_path=None, keep=False):
        self.cfg = cfg
        self.url = url or f"http://127.0.0.1:{cfg['port']}"
        self.log_path = log_path or output_dir(cfg) / "comfyavatar.log"
        self.keep = keep
        self.proc = None

    def __enter__(self):
        self.proc = ensure_server(self.cfg, self.url, self.log_path)
        return self

    def __exit__(self, *exc):
        if self.proc is not None and not self.keep:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                self.proc.kill()
            # A venv's python.exe is a launcher: the real interpreter dies a moment after it. Wait for
            # the port, so a command run straight after this one does not meet a server that is going away.
            for _ in range(40):
                if not port_open(self.url):
                    break
                time.sleep(0.5)
            print("stopped the ComfyUI this run started", flush=True)
        return False

    def log_mark(self):
        """Where the log of the ComfyUI this run started ends now; None for a server it did not start."""
        if self.proc is None:
            return None
        try:
            return Path(self.log_path).stat().st_size
        except OSError:
            return None

    def log_problem(self, mark):
        """The first error ComfyUI logged after mark, or None."""
        if mark is None:
            return None
        try:
            with open(self.log_path, "rb") as f:
                f.seek(mark)
                text = f.read().decode("utf-8", errors="replace")
        except OSError:
            return None
        at = text.find(ERROR_MARK)
        if at < 0:
            return None
        line = (text[at + len(ERROR_MARK):].splitlines() or [""])[0]
        return ANSI.sub("", line).strip() or "an error"

    def run(self, graph, tick=None, poll=2):
        """Submit one job and wait for it."""
        mark = self.log_mark()
        return wait_prompt(self.url, submit(self.url, graph), tick, poll, problem=lambda: self.log_problem(mark))


def refusal_text(body):
    """ComfyUI's answer to a graph it will not run, as short lines."""
    try:
        data = json.loads(body)
    except ValueError:
        return body[:2000]
    lines = []
    for node in (data.get("node_errors") or {}).values():
        for err in node.get("errors", []):
            lines.append(f"{node.get('class_type')}: {err.get('message')} ({err.get('details')})"[:400])
    if not lines:
        lines.append(json.dumps(data.get("error", data), ensure_ascii=False)[:1500])
    return "\n  " + "\n  ".join(lines)


def submit(url, graph):
    try:
        return call(url, "/prompt", {"prompt": graph, "client_id": CLIENT_ID})["prompt_id"]
    except urllib.error.HTTPError as e:
        raise SetError(f"ComfyUI refused the job ({e.code}):{refusal_text(e.read().decode(errors='replace'))}")


def failure_text(messages):
    """What went wrong in a job, from ComfyUI's status messages: the node and its error."""
    for message in reversed(messages or []):
        if isinstance(message, list) and len(message) == 2 and message[0] == "execution_error" and isinstance(message[1], dict):
            data = message[1]
            text = str(data.get("exception_message") or data.get("exception_type") or "an error").strip()
            return f"{data.get('node_type') or 'a node'} stopped: {text}"[:2000]
    return json.dumps((messages or [])[-2:], ensure_ascii=False)[:2000]


def wait_prompt(url, prompt_id, tick=None, poll=2, problem=None):
    """Wait until ComfyUI has finished a job. tick() is called on every poll, and once more at the end.
    problem() returns an error ComfyUI logged since the job began, or None: after some errors (running
    out of memory while training is one) ComfyUI drops the job without recording that it failed."""
    failures = strikes = 0
    while True:
        time.sleep(poll)
        if tick:
            tick()
        try:
            hist = call(url, f"/history/{prompt_id}")
            failures = 0
        except (urllib.error.URLError, ConnectionError, OSError):
            failures += 1
            if failures >= 10:
                raise SetError("ComfyUI stopped answering during the job (it may have crashed or run out of memory: see its log)")
            continue
        if prompt_id in hist:
            status = hist[prompt_id].get("status", {})
            if status.get("status_str") != "success":
                raise SetError("job failed: " + failure_text(status.get("messages", [])))
            if tick:
                tick()
            return hist[prompt_id]
        message = problem() if problem else None
        if message:
            # A failed job normally shows up in the history within a poll or two; give it that long.
            strikes += 1
            if strikes >= 3:
                raise SetError(f"ComfyUI hit an error and dropped the job: {message}")


def installed(url, node, field):
    """The file names ComfyUI offers for one input of a loader node (what is installed)."""
    try:
        inputs = call(url, f"/object_info/{node}", timeout=120)[node]["input"]
    except (KeyError, urllib.error.HTTPError):
        return None
    spec = (inputs.get("required") or {}).get(field) or (inputs.get("optional") or {}).get(field)
    if not spec:
        return None
    if isinstance(spec[0], list):
        return spec[0]
    return (spec[1] if len(spec) > 1 else {}).get("options", [])
