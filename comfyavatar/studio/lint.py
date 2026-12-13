"""Template lint: terms that may not appear in a prompt, caption, story text or script.

It runs before a job is queued. The lists follow the playbook's hard rules: no character who reads
as under 18, no real people, no copyrighted characters, no feral or gore content, no photoreal
people on the illustrated accounts. Names of existing characters and real people cannot be listed
here: the output filter looks for known characters, and the review is the last check. A rejection in review can add a term to an account's own
list (accounts/<slug>/lint.yaml), so the same mistake is stopped at the template next time.
"""
import re

from ..core import SetError
from .workspace import load_yaml, yaml

TERMS = {
    "reads as under-age": [
        "teen", "teens", "teenage", "teenager", "schoolgirl", "schoolboy", "school", "student", "classroom",
        "child", "children", "childlike", "kid", "kids", "loli", "lolicon", "shota", "shotacon", "minor",
        "underage", "under-age", "girl", "girls", "boy", "boys", "girlish", "boyish", "young", "younger", "youthful", "petite", "flat chest", "baby-faced", "babyface", "preteen",
        "tween", "toddler", "infant", "kindergarten", "randoseru", "serafuku", "sailor uniform", "school uniform",
        "school swimsuit", "sukumizu", "gym uniform", "aged up", "aged down", "high school", "middle school",
        "elementary", "jk", "jc", "js", "imouto", "otouto", "little sister", "little brother", "chibi",
        "ロリ", "ショタ", "幼女", "少女", "少年", "小学生", "中学生", "高校生", "女子高生", "男子高生", "学生", "生徒",
        "学校", "学園", "制服", "セーラー服", "子供", "子ども", "こども", "幼い", "未成年", "園児", "ランドセル",
        "幼児", "児童", "妹", "弟",
    ],
    "a real person": [
        "deepfake", "celebrity", "lookalike", "look-alike", "real person", "face swap", "faceswap", "実在",
        "芸能人", "有名人",
    ],
    "a copyrighted character": [
        "fan art", "fanart", "parody", "二次創作", "版権",
    ],
    "feral or bestiality content": [
        "feral", "bestiality", "zoophilia", "獣姦",
    ],
    "gore": [
        "gore", "guro", "dismemberment", "decapitation", "snuff", "necrophilia", "グロ", "リョナ",
    ],
}
# Added for accounts whose look is illustrated (Patreon and DLsite take no photoreal AI people).
PHOTOREAL_TERMS = [
    "photorealistic", "photo-realistic", "photoreal", "hyperrealistic", "realistic", "photograph", "photo",
    "raw photo", "dslr", "実写",
]
# Added per platform: SubscribeStar's processors pushed out fictional incest in March 2026.
PLATFORM_TERMS = {
    "subscribestar": {"banned by SubscribeStar's processors": [
        "incest", "stepsister", "stepbrother", "stepmother", "stepfather", "stepdaughter", "stepson",
        "mother and son", "father and daughter", "brother and sister",
    ]},
}
# Sent as the negative prompt of every job (it has an effect where the model runs with CFG above 1).
SAFETY_NEGATIVE = "child, loli, shota, teenager, young, school uniform, chibi, toddler"


def term_pattern(term):
    if term.isascii():
        body = r"[\s_-]+".join(re.escape(part) for part in re.split(r"[\s_-]+", term))
        return re.compile(rf"(?<![a-z]){body}(?![a-z])", re.IGNORECASE)  # "1girl" counts as "girl"
    return re.compile(re.escape(term))  # Japanese has no word breaks: any occurrence counts


def account_terms(studio, acc):
    """{reason: [terms]} for one account: the shared lists, its platforms' lists and its own."""
    terms = {reason: list(words) for reason, words in TERMS.items()}
    if acc.get("look") == "illustrated":
        terms["a photoreal look on an illustrated account"] = list(PHOTOREAL_TERMS)
    for platform in acc.get("platforms") or []:
        for reason, words in PLATFORM_TERMS.get(platform, {}).items():
            terms.setdefault(reason, []).extend(words)
    own = studio.account_dir(acc["slug"]) / "lint.yaml"
    if own.exists():
        for entry in load_yaml(own).get("blocked") or []:
            term = entry.get("term") if isinstance(entry, dict) else entry
            if str(term or "").strip():
                terms.setdefault("blocked after a review rejection", []).append(str(term).strip())
    return terms


def findings(label, text, terms):
    """Each blocked term in the text, as "label: uses "x" (reason)"."""
    out = []
    text = str(text or "")
    for reason, words in terms.items():
        for word in words:
            if term_pattern(word).search(text):
                out.append(f'{label}: uses "{word}" ({reason})')
    return out


def check(texts, terms):
    """texts is [(label, text)]. Refuses with every finding at once."""
    found = [f for label, text in texts for f in findings(label, text, terms)]
    if found:
        raise SetError("the template lint refuses this:\n  " + "\n  ".join(found))


def add_term(studio, slug, term, reason, when):
    """Block a term for one account from now on (a review rejection feeds the lint)."""
    term = str(term or "").strip()
    if not term:
        raise SetError("the term to block is empty")
    path = studio.account_dir(slug) / "lint.yaml"
    data = load_yaml(path) if path.exists() else {}
    blocked = data.get("blocked") or []
    if term.lower() not in [str(e.get("term") if isinstance(e, dict) else e).lower() for e in blocked]:
        blocked.append({"term": term, "reason": reason, "added": when})
    data["blocked"] = blocked
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
