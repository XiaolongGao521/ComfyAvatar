"""The pipeline folder and what every stage shares: paths, account configs, the logs and the kill switch.

    accounts/<slug>/config.yaml      one account
    accounts/<slug>/templates/       the operator's prompt and caption templates
    accounts/<slug>/loras/           the account's character LoRAs
    queue/<slug>/<batch>.json        pending GPU jobs
    raw/<slug>/<batch>/              unfiltered output
    rejected/<slug>/<batch>/         failed a filter or the review
    approved/<slug>/<batch>/         passed, with an approval record
    packaged/<slug>/<post>/          sets, captions, labels, metadata
    posted/<slug>/<post>.json        platform, URL, time, batch id, approval id
    metrics/metrics.csv              date, account, followers, paid, revenue
    logs/                            scheduler, filters, approvals, posting
"""
import hashlib
import json
import os
import re
from datetime import datetime
from pathlib import Path

from ..core import ROOT, SetError, check_name, merge

try:
    import yaml
except ImportError:  # the system Python may lack it; ComfyUI's Python has it
    yaml = None

KINDS = ("set", "story", "sequence", "composite", "voiced")
# Platforms this plan posts to, and what each one adds to the rules.
PLATFORMS = {
    "patreon": {"illustrated_only": True},
    "subscribestar": {},
    "dlsite": {"illustrated_only": True, "monthly_limit": 2},
    "pixiv": {},
    "x": {},
    "fanvue": {},
    # Public video platforms: they get the public cut only, never the paid files.
    "youtube": {},
    "instagram": {},
    "tiktok": {},
}
# Platforms whose rules shut this content out. A config that names one is refused.
REFUSED_PLATFORMS = {
    "onlyfans": "verified humans only, so a fictional persona breaks its rules",
    "fansly": "lifelike AI people are banned and the plan does not use it",
    "fanbox": "AI works are banned on pixiv FANBOX",
    "fantia": "AI works are banned on Fantia",
    "ci-en": "AI works are paused on Ci-en",
    "gumroad": "sexually explicit art is prohibited on Gumroad",
}
DEFAULT_SETTINGS = {
    "reviewer": "",
    "scheduler": {
        "slice": 8, "night": "22:00-07:00", "max_gpu_temp": 85, "resume_gpu_temp": 72,
        "min_free_gb": 15, "video_accounts": [], "retries": 2, "video_profile": None,
    },
    "stacks": {},
    "filters": {
        "duplicate_distance": 0.06, "blank_spread": 6.0,
        "age": {"reject_at": 0.2}, "character": {"reject_at": 0.5}, "marks": {"reject_at": 0.15},
        "tagger": {"model": "models/tagger/model.onnx", "tags": "models/tagger/selected_tags.csv"},
    },
    "tts": {"voices": {}},
}
WINDOW_RE = re.compile(r"(\d{1,2}):(\d{2})-(\d{1,2}):(\d{2})(?:\s+(\S+))?")


def load_yaml(path):
    if yaml is None:
        raise SetError("the pipeline reads YAML: run it with ComfyUI's Python, which has PyYAML")
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise SetError(f"file not found: {path}")
    except yaml.YAMLError as e:
        raise SetError(f"{path} is not valid YAML: {e}")
    if not isinstance(data, dict):
        raise SetError(f"{path} must hold a mapping of keys to values")
    return data


def write_json(path, data):
    """Write through a temporary file, so a stopped run never leaves half a record."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        if default is not None:
            return default
        raise SetError(f"file not found: {path}")
    except json.JSONDecodeError as e:
        raise SetError(f"{path} is not valid JSON: {e}")


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def parse_window(text):
    """"19:00-23:00 America/New_York" -> (start minute, end minute, zone or None)."""
    m = WINDOW_RE.fullmatch(str(text).strip())
    if not m:
        raise SetError(f'a time window reads "HH:MM-HH:MM" with an optional time zone name; got "{text}"')
    h1, m1, h2, m2 = (int(m.group(i)) for i in range(1, 5))
    if h1 > 24 or h2 > 24 or m1 > 59 or m2 > 59:
        raise SetError(f'time window "{text}" has an hour over 24 or a minute over 59')
    return h1 * 60 + m1, h2 * 60 + m2, m.group(5)


def in_window(text, now):
    """Whether now (an aware datetime) falls inside the window. Returns (inside, note)."""
    start, end, zone = parse_window(text)
    note = None
    if zone:
        try:
            from zoneinfo import ZoneInfo
            now = now.astimezone(ZoneInfo(zone))
        except Exception:  # no time zone data on this machine (Windows: pip install tzdata)
            note = f'no time zone data for "{zone}": read as local time'
    minute = now.hour * 60 + now.minute
    inside = start <= minute < end if start <= end else (minute >= start or minute < end)
    return inside, note


def account_problems(acc, slug, settings):
    """Everything wrong with an account config, as sentences. Empty when it may run."""
    out = []
    if acc.get("slug") != slug:
        out.append(f'"slug" must be "{slug}", the name of its folder')
    if acc.get("kind") not in KINDS:
        out.append(f'"kind" must be one of {", ".join(KINDS)}')
    # The gate itself: there is no setting that lets a batch through without a person.
    if acc.get("approval_required") is not True:
        out.append('"approval_required" must be true: nothing posts without a person\'s approval')
    if acc.get("characters") != "original_only":
        out.append('"characters" must be original_only: no fan, copyrighted or real-person characters')
    if acc.get("age_rule") != "adult_appearance_only":
        out.append('"age_rule" must be adult_appearance_only')
    look = acc.get("look")
    if look not in ("illustrated", "photoreal"):
        out.append('"look" must be illustrated or photoreal')
    platforms = acc.get("platforms")
    if not isinstance(platforms, list) or not platforms:
        out.append('"platforms" must list at least one platform')
        platforms = []
    labels = acc.get("labels") if isinstance(acc.get("labels"), dict) else {}
    for p in platforms:
        if p in REFUSED_PLATFORMS:
            out.append(f'platform "{p}" is refused: {REFUSED_PLATFORMS[p]}')
        elif p not in PLATFORMS:
            out.append(f'platform "{p}" is not one the pipeline knows ({", ".join(PLATFORMS)})')
        elif look == "photoreal" and PLATFORMS[p].get("illustrated_only"):
            out.append(f'{p} takes illustrated AI work only: a photoreal account cannot post there')
        if not str(labels.get(p, "")).strip():
            out.append(f'"labels" needs the AI label text for {p}: every post carries it')
    quota = acc.get("quota") if isinstance(acc.get("quota"), dict) else {}
    for key in ("stills_per_day", "clips_per_day"):
        v = quota.get(key)
        if not isinstance(v, int) or isinstance(v, bool) or v < 0:
            out.append(f'"quota.{key}" must be a whole number of 0 or more')
    if not isinstance(acc.get("cadence"), dict):
        out.append('"cadence" must be a mapping, for example {sets_per_week: 1}')
    models = acc.get("models") if isinstance(acc.get("models"), dict) else {}
    stack = (settings.get("stacks") or {}).get(models.get("base"))
    if stack is None:
        out.append(f'"models.base" must name a stack of studio.yaml ({", ".join(settings.get("stacks") or {}) or "none defined"})')
    elif stack.get("look") != look:
        out.append(f'stack "{models.get("base")}" is {stack.get("look")}, the account is {look}')
    if not isinstance(models.get("loras", []), list):
        out.append('"models.loras" must be a list')
    windows = acc.get("posting_windows")
    if not isinstance(windows, list) or not windows:
        out.append('"posting_windows" must list at least one window, for example "19:00-23:00 America/New_York"')
    else:
        for w in windows:
            try:
                parse_window(w)
            except SetError as e:
                out.append(str(e))
    return out


class Studio:
    """One pipeline folder."""

    def __init__(self, cfg, root=None):
        self.cfg = cfg
        self.root = Path(root or cfg.get("studio_dir") or ROOT / "studio")
        self.clock = lambda: datetime.now().astimezone()
        self._settings = None

    def now(self):
        return self.clock()

    # ---- paths ----
    def account_dir(self, slug):
        return self.root / "accounts" / check_name("an account name", slug)

    def stage_dir(self, stage, slug, name=None):
        base = self.root / stage / check_name("an account name", slug)
        return base / check_name("a batch name", name) if name else base

    def queue_file(self, slug, batch):
        return self.stage_dir("queue", slug) / f"{check_name('a batch name', batch)}.json"

    # ---- settings and accounts ----
    def settings(self):
        if self._settings is None:
            path = self.root / "studio.yaml"
            given = load_yaml(path) if path.exists() else {}
            self._settings = merge(DEFAULT_SETTINGS, given)
            # The files chosen for a stack on this PC ("avatar.py use accounts ...", in config.local.json).
            mine = (self.cfg.get("studio") or {}).get("stacks") or {}
            stacks = self._settings.get("stacks") or {}
            self._settings["stacks"] = {name: merge(stack, mine.get(name) or {}) for name, stack in stacks.items()}
        return self._settings

    def stack(self, name):
        stacks = self.settings().get("stacks") or {}
        if name not in stacks:
            raise SetError(f'stack "{name}" is not in studio.yaml (there: {", ".join(stacks) or "none"})')
        return dict(stacks[name], name=name)

    def accounts(self):
        base = self.root / "accounts"
        if not base.is_dir():
            return []
        return sorted(p.name for p in base.iterdir() if (p / "config.yaml").exists())

    def load_account(self, slug):
        path = self.account_dir(slug) / "config.yaml"
        acc = load_yaml(path)
        problems = account_problems(acc, slug, self.settings())
        if problems:
            raise SetError(f"{path}:\n  " + "\n  ".join(problems))
        return acc

    # ---- log ----
    def log(self, name, **row):
        """One line in logs/<name>.jsonl."""
        path = self.root / "logs" / f"{name}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        row = dict(time=self.now().isoformat(timespec="seconds"), **row)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        return row

    def read_log(self, name):
        path = self.root / "logs" / f"{name}.jsonl"
        if not path.exists():
            return []
        rows = []
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue
        return rows

    # ---- the kill switch ----
    def pause_file(self, slug=None):
        return self.account_dir(slug) / "PAUSED.json" if slug else self.root / "PAUSED.json"

    def paused(self, slug=None):
        """Why posting and the queues stand still: the whole pipeline's reason first, then the account's. None when running."""
        for path in ([self.pause_file()] + ([self.pause_file(slug)] if slug else [])):
            if path.exists():
                info = read_json(path, {})
                scope = "everything" if path == self.pause_file() else f"account {slug}"
                return f"{scope} paused {info.get('time', '?')}: {info.get('reason', 'no reason given')}"
        return None

    def pause(self, reason, slug=None, by=""):
        if not str(reason or "").strip():
            raise SetError("a pause needs a reason: it is logged and shown while the pause holds")
        if slug:
            self.load_account(slug)
        write_json(self.pause_file(slug), {"reason": reason, "by": by, "time": self.now().isoformat(timespec="seconds")})
        self.log("posting", event="pause", account=slug or "*", reason=reason, by=by)

    def resume(self, slug=None, by=""):
        path = self.pause_file(slug)
        if not path.exists():
            raise SetError("nothing is paused there")
        path.unlink()
        self.log("posting", event="resume", account=slug or "*", by=by)

    def ensure_dirs(self):
        for name in ("accounts", "queue", "raw", "rejected", "approved", "packaged", "posted", "metrics", "logs"):
            (self.root / name).mkdir(parents=True, exist_ok=True)
