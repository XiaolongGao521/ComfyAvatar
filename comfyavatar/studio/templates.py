"""Templates: the operator's prompts, captions and story text, turned into the jobs of one batch.

A template is a YAML file under accounts/<slug>/templates/. Its "kind" says how it is read:

    set        count pictures; each draws one value from every list under "vary"
    story      "panels": pictures in reading order, each with its story text
    sequence   "steps": the first is drawn from text, each later one starts from the picture before it
    composite  "scenes": a figure and a place are drawn apart, the figure is set into the place at a
               chosen size, and a last pass blends the two
    voiced     "scenes": a picture and the lines spoken while it shows (the voice track is made at packaging)

An entry (or the template) may carry "motion": how the picture moves if it later becomes a video clip.

{style} and every character's name are placeholders in prompts; a character's name is replaced by
its "prompt" and brings its LoRA along. Everything written here passes the lint before it is queued.
"""
import hashlib
import random
import re

from ..core import MIN_AGE, SetError, check_name
from . import lint
from .workspace import KINDS, load_yaml

PLACEHOLDER = re.compile(r"\{([a-z0-9_]+)\}")
LORA_FILE = re.compile(r"[A-Za-z0-9._-]+\.safetensors")


def fill(text, values, label):
    def sub(m):
        if m.group(1) not in values:
            raise SetError(f'{label}: nothing fills "{{{m.group(1)}}}" (there: {", ".join(sorted(values)) or "nothing"})')
        return str(values[m.group(1)])
    return PLACEHOLDER.sub(sub, str(text)).strip()


def lora_entry(value, label):
    """A LoRA as {"file", "strength"}; a bare name means <name>.safetensors at strength 1."""
    if isinstance(value, str):
        value = {"file": value if value.endswith(".safetensors") else f"{value}.safetensors"}
    if not isinstance(value, dict) or not LORA_FILE.fullmatch(str(value.get("file", ""))):
        raise SetError(f'{label}: a LoRA is a name, or {{file: <name>.safetensors, strength: <number>}}')
    strength = value.get("strength", 1.0)
    if isinstance(strength, bool) or not isinstance(strength, (int, float)):
        raise SetError(f"{label}: LoRA strength must be a number")
    return {"file": value["file"], "strength": strength}


def load_characters(tpl):
    """The template's characters, checked: each is the operator's own and an adult."""
    chars = tpl.get("characters") or {}
    if not isinstance(chars, dict):
        raise SetError('"characters" is a mapping of name to {age, original, prompt}')
    out = {}
    for name, c in chars.items():
        check_name("a character name", name.replace("_", "-"))
        if not isinstance(c, dict) or c.get("original") is not True:
            raise SetError(f'character "{name}" needs "original: true": the accounts use the operator\'s own characters only')
        age = c.get("age")
        if not isinstance(age, int) or isinstance(age, bool) or age < MIN_AGE:
            raise SetError(f'character "{name}": "age" must be a whole number of {MIN_AGE} or more')
        if not str(c.get("prompt", "")).strip():
            raise SetError(f'character "{name}" needs a "prompt": how the character is drawn')
        out[name] = {"age": age, "prompt": str(c["prompt"]).strip(),
                     "lora": lora_entry(c["lora"], f'character "{name}"') if c.get("lora") else None}
    return out


def size_of(tpl, stack):
    size = tpl.get("size") or stack.get("size") or [896, 1152]
    if not isinstance(size, list) or len(size) != 2 or any(not isinstance(v, int) or v % 16 or v < 256 for v in size):
        raise SetError('"size" is [width, height], both multiples of 16')
    return size


class Builder:
    """Collects the jobs of one batch."""

    def __init__(self, tpl, acc, stack, seed=None):
        self.tpl, self.stack = tpl, stack
        self.chars = load_characters(tpl)
        self.values = {"style": str(tpl.get("style", "")).strip()}
        self.values.update({name: c["prompt"] for name, c in self.chars.items()})
        self.width, self.height = size_of(tpl, stack)
        self.seed = int(tpl.get("seed", 1) if seed is None else seed)
        negative = [str(tpl.get("negative") or stack.get("negative") or "").strip(), lint.SAFETY_NEGATIVE]
        self.negative = ", ".join(p for p in negative if p)
        self.base_loras = [lora_entry(l, "models.loras") for l in (acc.get("models") or {}).get("loras") or []]
        self.jobs, self.texts = [], []

    def prompt(self, raw, label, extra=None, who=()):
        """A filled prompt and the LoRAs it needs (the account's, then each character it names)."""
        values = dict(self.values, **(extra or {}))
        loras = list(self.base_loras)
        for name in list(PLACEHOLDER.findall(str(raw))) + list(who):
            lora = (self.chars.get(name) or {}).get("lora")
            if lora and lora not in loras:
                loras.append(lora)
        text = fill(raw, values, label)
        if not text:
            raise SetError(f"{label}: the prompt is empty")
        self.texts.append((label, text))
        return text, loras

    def words(self, raw, label, extra=None):
        """Story text, a caption or a spoken line: filled and put before the lint."""
        text = fill(raw or "", dict(self.values, **(extra or {})), label)
        if text:
            self.texts.append((label, text))
        return text

    def motion(self, row, label, extra=None):
        """How the picture moves if it becomes a video clip: the entry's "motion", or the template's."""
        return self.words(row.get("motion") or self.tpl.get("motion"), f"motion of {label}", extra)

    def add(self, name, kind, prompt, loras, **extra):
        n = len(self.jobs) + 1
        job = {"id": f"{n:03d}", "name": name, "kind": kind, "prompt": prompt, "negative": self.negative,
               "seed": self.seed + n, "width": self.width, "height": self.height, "loras": loras,
               "text": "", "state": "pending"}
        job.update(extra)
        self.jobs.append(job)
        return job


def items(tpl, key, kind):
    rows = tpl.get(key)
    if not isinstance(rows, list) or not rows or any(not isinstance(r, dict) for r in rows):
        raise SetError(f'a {kind} template needs "{key}": a list of entries')
    return rows


def denoise_of(row, tpl, label):
    value = row.get("denoise", tpl.get("denoise", 0.55))
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value <= 1:
        raise SetError(f'{label}: "denoise" lies between 0 and 1 (how far the picture may move from the one before)')
    return value


def expand_set(b, count):
    tpl = b.tpl
    count = count or tpl.get("count")
    if not isinstance(count, int) or isinstance(count, bool) or count < 1:
        raise SetError('a set template needs "count": a whole number of 1 or more')
    vary = tpl.get("vary") or {}
    if not isinstance(vary, dict) or any(not isinstance(v, list) or not v for v in vary.values()):
        raise SetError('"vary" maps a placeholder name to a list of values')
    for name in vary.get("character", []):
        if name not in b.chars:
            raise SetError(f'"vary.character" names "{name}", which is not under "characters"')
    rng = random.Random(b.seed)
    order = {}
    for key, values in vary.items():
        order[key] = list(values)
        rng.shuffle(order[key])
    raw = tpl.get("prompt") or ""
    for i in range(count):
        picked = {key: values[i % len(values)] for key, values in order.items()}
        who = [picked["character"]] if "character" in picked else []
        extra = dict(picked, n=i + 1)
        if who:
            extra["character"] = b.chars[who[0]]["prompt"]
        prompt, loras = b.prompt(raw, f"picture {i + 1}", extra, who)
        b.add(f"{i + 1:03d}", "still", prompt, loras, text=b.words(tpl.get("text"), f"text of picture {i + 1}", extra),
              motion=b.motion({}, f"picture {i + 1}", extra), picked={k: str(v) for k, v in picked.items()})


def expand_story(b):
    for i, row in enumerate(items(b.tpl, "panels", "story"), start=1):
        prompt, loras = b.prompt(row.get("prompt"), f"panel {i}")
        b.add(f"{i:03d}", "still", prompt, loras, text=b.words(row.get("text"), f"text of panel {i}"), motion=b.motion(row, f"panel {i}"))


def expand_sequence(b):
    previous = None
    for i, row in enumerate(items(b.tpl, "steps", "sequence"), start=1):
        prompt, loras = b.prompt(row.get("prompt"), f"step {i}")
        text = b.words(row.get("text"), f"text of step {i}")
        if previous is None:
            previous = b.add(f"{i:03d}", "still", prompt, loras, text=text, motion=b.motion(row, f"step {i}"))
        else:
            previous = b.add(f"{i:03d}", "img2img", prompt, loras, text=text, after=previous["id"],
                             denoise=denoise_of(row, b.tpl, f"step {i}"), motion=b.motion(row, f"step {i}"))


def expand_composite(b):
    for i, row in enumerate(items(b.tpl, "scenes", "composite"), start=1):
        place = row.get("place") or {}
        scale, x, y = (place.get(k, d) for k, d in (("scale", 0.8), ("x", 0.5), ("y", 1.0)))
        for key, v in (("scale", scale), ("x", x), ("y", y)):
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= (4 if key == "scale" else 1) or (key == "scale" and v == 0):
                raise SetError(f'scene {i}: "place.{key}" is a share of the picture (scale: the figure\'s height over the picture\'s; x, y: where its feet stand)')
        figure, loras_f = b.prompt(row.get("figure"), f"figure of scene {i}")
        scene, loras_s = b.prompt(row.get("scene"), f"place of scene {i}")
        blend, loras_b = b.prompt(row.get("blend"), f"blend of scene {i}")
        a = b.add(f"{i:03d}a-figure", "still", figure, loras_f, part=True)
        s = b.add(f"{i:03d}b-place", "still", scene, loras_s, part=True)
        b.add(f"{i:03d}", "composite", blend, loras_b, text=b.words(row.get("text"), f"text of scene {i}"),
              after=[a["id"], s["id"]], place={"scale": scale, "x": x, "y": y},
              denoise=denoise_of(row, b.tpl, f"scene {i}"), tolerance=int(row.get("tolerance", 28)),
              motion=b.motion(row, f"scene {i}"))


def expand_voiced(b):
    for i, row in enumerate(items(b.tpl, "scenes", "voiced"), start=1):
        lines = row.get("lines") or []
        if not isinstance(lines, list) or any(not str(l).strip() for l in lines):
            raise SetError(f'scene {i}: "lines" is the list of sentences spoken while the picture shows')
        prompt, loras = b.prompt(row.get("prompt"), f"scene {i}")
        b.add(f"{i:03d}", "still", prompt, loras, text=b.words(row.get("text"), f"text of scene {i}"), motion="",
              lines=[b.words(l, f"line {n} of scene {i}") for n, l in enumerate(lines, start=1)])


def template_path(studio, slug, name):
    return studio.account_dir(slug) / "templates" / f"{check_name('a template name', name)}.yaml"


def build(studio, acc, name, count=None, seed=None):
    """Read a template and return (record fields, jobs). Refuses anything the lint finds."""
    path = template_path(studio, acc["slug"], name)
    tpl = load_yaml(path)
    kind = tpl.get("kind")
    if kind not in KINDS:
        raise SetError(f'{path.name}: "kind" must be one of {", ".join(KINDS)}')
    if kind not in (acc["kind"], "set"):
        raise SetError(f'{path.name} is a {kind} template; account {acc["slug"]} takes {acc["kind"]} and set templates')
    stack = studio.stack(acc["models"]["base"])
    b = Builder(tpl, acc, stack, seed)
    if kind == "set":
        expand_set(b, count)
    else:
        {"story": expand_story, "sequence": expand_sequence, "composite": expand_composite, "voiced": expand_voiced}[kind](b)
    title = b.words(tpl.get("title") or name, "title")
    captions = tpl.get("caption") or ""
    if not isinstance(captions, dict):
        captions = {p: captions for p in acc["platforms"]}
    captions = {p: b.words(captions.get(p, ""), f"caption for {p}", {"title": title}) for p in acc["platforms"]}
    previews = tpl.get("previews") or []
    if not isinstance(previews, list) or any(not isinstance(n, int) or isinstance(n, bool) for n in previews):
        raise SetError('"previews" lists picture numbers')
    lint.check(b.texts, lint.account_terms(studio, acc))
    fields = {
        "kind": kind, "title": title, "captions": captions, "previews": previews,
        "template": {"file": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()[:16]},
        "model": {"stack": stack["name"], **{k: v for k, v in stack.items() if k not in ("name", "negative", "size")}},
    }
    if kind == "voiced":
        fields["voice"] = str(tpl.get("voice") or "default")
        fields["language"] = str(tpl.get("language") or "ja")
    return fields, b.jobs
