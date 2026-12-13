"""The account pipeline. Run with ComfyUI's Python (PyYAML, Pillow, PyAV):
    python -m unittest discover -s tests -t ."""
import csv
import json
import math
import random
import shutil
import struct
import tempfile
import unittest
import wave
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:
    import yaml
    from PIL import Image
except ImportError:
    yaml = None

from comfyavatar.core import SetError

if yaml is not None:
    from comfyavatar.studio import batches, cli, filters, graphs, lint, metrics, package, review, scheduler, templates, voice
    from comfyavatar.studio.workspace import Studio, in_window

STACKS = {
    "test": {"layout": "split", "look": "illustrated", "unet": "u.safetensors", "clip": "c.safetensors",
             "clip_type": "stable_diffusion", "vae": "v.safetensors", "steps": 8, "cfg": 1, "sampler": "er_sde",
             "scheduler": "simple", "size": [256, 256]},
    "sdxl": {"layout": "checkpoint", "look": "illustrated", "checkpoint": "x.safetensors", "steps": 28, "cfg": 5.5,
             "sampler": "euler_ancestral", "scheduler": "normal", "clip_skip": 2, "size": [256, 256]},
}
ACCOUNT = {
    "kind": "set", "look": "illustrated", "platforms": ["patreon", "x"], "cadence": {"sets_per_week": 1},
    "quota": {"stills_per_day": 10, "clips_per_day": 2}, "models": {"base": "test", "loras": []},
    "characters": "original_only", "age_rule": "adult_appearance_only",
    "labels": {"patreon": "AI-generated", "x": "AI-generated"}, "posting_windows": ["00:00-24:00"],
    "approval_required": True,
}
SET_TEMPLATE = {
    "kind": "set", "title": "Test set", "style": "anime", "count": 4, "seed": 10,
    "characters": {"mira": {"age": 28, "original": True, "prompt": "an adult woman"}},
    "prompt": "{style}, {character}, {outfit}, {place}", "caption": "{title} is here",
    "vary": {"character": ["mira"], "outfit": ["a suit", "a coat"], "place": ["an office", "a street", "a park"]},
    "previews": [1],
}
NOON = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)


INSTALLED_TAGS = Path(__file__).resolve().parent.parent / "studio" / "models" / "tagger" / "selected_tags.csv"

class FakeTagger:
    def __init__(self, general=None, character=None):
        self.general, self.character = general or {}, character or {}

    def tags(self, image):
        return {"general": dict(self.general), "character": dict(self.character), "rating": {"general": 0.9}}


class FakeServer:
    """Stands in for ComfyUI: writes a picture for every SaveImage node of a submitted graph."""
    url = "http://127.0.0.1:1"

    def __init__(self, out_dir, fail=False):
        self.out_dir, self.fail, self.graphs = Path(out_dir), fail, []

    def run(self, graph, tick=None, poll=2):
        self.graphs.append(graph)
        if self.fail:
            raise SetError("job failed: out of memory")
        for node in graph.values():
            if node["class_type"] == "SaveImage":
                path = self.out_dir / (node["inputs"]["filename_prefix"] + "_00001_.png")
                path.parent.mkdir(parents=True, exist_ok=True)
                noise(256, 256, seed=len(str(path)) + len(self.graphs) * 7 + hash(path.name) % 1000).save(path)
        if tick:
            tick()


def noise(w, h, seed):
    rng = random.Random(seed)
    small = Image.new("RGB", (8, 8))
    small.putdata([(rng.randrange(256), rng.randrange(256), rng.randrange(256)) for _ in range(64)])
    return small.resize((w, h), Image.NEAREST)


@unittest.skipIf(yaml is None, "needs PyYAML and Pillow: run with ComfyUI's Python")
class StudioCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        cfg = {"comfy_dir": str(self.tmp / "comfy"), "port": 1, "model": {}, "width": 64, "height": 64}
        self.studio = Studio(cfg, self.tmp / "studio")
        self.studio.clock = lambda: NOON
        self.studio.ensure_dirs()
        self.write(self.studio.root / "studio.yaml", {"stacks": STACKS, "scheduler": {"video_accounts": ["trial"], "min_free_gb": 0},
                                                       "tts": {"voices": {"default": {"backend": "sapi"}}}})
        self.account("trial")
        self.template("trial", "one", SET_TEMPLATE)

    def write(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")

    def account(self, slug, **changes):
        self.write(self.studio.account_dir(slug) / "config.yaml", dict(ACCOUNT, slug=slug, **changes))

    def template(self, slug, name, data):
        self.write(self.studio.account_dir(slug) / "templates" / f"{name}.yaml", data)

    def generated(self, slug="trial", template="one", pictures=None, **plan):
        """A planned batch whose pictures exist under raw/, as the worker leaves it before the filters."""
        record = batches.plan(self.studio, slug, template, **plan)
        for n, job in enumerate(record["jobs"]):
            job.update(state="done", file=f"{job['name']}.png")
            path = batches.picture(self.studio, record, job)
            path.parent.mkdir(parents=True, exist_ok=True)
            (pictures[n] if pictures else noise(job["width"], job["height"], n + 1)).save(path)
        record["state"] = "generated"
        (self.studio.stage_dir("raw", slug, record["batch"]) / "batch.json").write_text(json.dumps(record), encoding="utf-8")
        self.studio.queue_file(slug, record["batch"]).unlink()
        return record

    def approved(self, **kw):
        record = self.generated(**kw)
        filters.run(self.studio, record["account"], record["batch"], tagger=FakeTagger())
        return record, review.approve(self.studio, record["account"], record["batch"], "tester")


class AccountRules(StudioCase):
    def refused(self, text, **changes):
        self.account("trial", **changes)
        with self.assertRaises(SetError) as e:
            self.studio.load_account("trial")
        self.assertIn(text, str(e.exception))

    def test_a_good_config_loads(self):
        self.assertEqual(self.studio.load_account("trial")["slug"], "trial")

    def test_approval_cannot_be_switched_off(self):
        self.refused("approval_required", approval_required=False)
        self.refused("approval_required", approval_required="yes")

    def test_banned_platforms_are_refused(self):
        self.refused("AI works are banned on Fantia", platforms=["fantia"], labels={"fantia": "AI"})
        self.refused("verified humans", platforms=["onlyfans"], labels={"onlyfans": "AI"})

    def test_every_platform_needs_its_ai_label(self):
        self.refused("AI label text for x", labels={"patreon": "AI-generated"})

    def test_photoreal_cannot_post_to_patreon(self):
        self.write(self.studio.root / "studio.yaml", {"stacks": {"test": dict(STACKS["test"], look="photoreal")}})
        self.studio._settings = None
        self.refused("illustrated AI work only", look="photoreal")

    def test_characters_and_age_rule_are_fixed(self):
        self.refused("original_only", characters="any")
        self.refused("adult_appearance_only", age_rule="none")

    def test_time_windows(self):
        self.assertTrue(in_window("11:00-13:00", NOON)[0])
        self.assertFalse(in_window("13:00-14:00", NOON)[0])
        self.assertTrue(in_window("22:00-13:00", NOON)[0])  # over midnight
        self.assertFalse(in_window("22:00-07:00", NOON)[0])
        with self.assertRaises(SetError):
            in_window("tonight", NOON)


class Lint(StudioCase):
    def refused(self, text, **changes):
        self.template("trial", "bad", dict(SET_TEMPLATE, **changes))
        with self.assertRaises(SetError) as e:
            batches.plan(self.studio, "trial", "bad")
        self.assertIn(text, str(e.exception))
        self.assertEqual(batches.queued(self.studio), [])

    def test_under_age_wording_is_refused_everywhere(self):
        self.refused('"schoolgirl"', prompt="{style}, {character}, a schoolgirl, {outfit}, {place}")
        self.refused('"1girl"'.replace("1", ""), prompt="1girl, {character}, {outfit}, {place}")
        self.refused('"teen"', caption="a teen story")
        self.refused('"女子高生"', caption="女子高生の物語")
        self.refused('"petite"', vary={"character": ["mira"], "outfit": ["a suit on a petite frame"], "place": ["a park"]})

    def test_other_hard_rules(self):
        self.refused("a real person", caption="a celebrity lookalike")
        self.refused("a copyrighted character", caption="fan art of a famous series")
        self.refused("gore", prompt="{character}, {outfit}, {place}, gore")
        self.refused("photoreal look", prompt="photorealistic, {character}, {outfit}, {place}")

    def test_ordinary_words_pass(self):
        self.template("trial", "fine", dict(SET_TEMPLATE, prompt="{style}, {character}, {outfit}, {place}, cowboy shot, eighteen candles"))
        self.assertEqual(len(batches.plan(self.studio, "trial", "fine")["jobs"]), 4)

    def test_platform_terms(self):
        self.account("trial", platforms=["subscribestar"], labels={"subscribestar": "AI-generated"})
        self.refused("SubscribeStar", caption="a stepsister story")

    def test_a_rejection_can_block_a_term(self):
        record = self.generated()
        filters.run(self.studio, "trial", record["batch"], tagger=FakeTagger())
        review.reject(self.studio, "trial", record["batch"], "tester", "the park reads wrong", block=["a park"])
        with self.assertRaises(SetError) as e:
            batches.plan(self.studio, "trial", "one")
        self.assertIn("blocked after a review rejection", str(e.exception))
        self.assertTrue((self.studio.stage_dir("rejected", "trial", record["batch"]) / "rejections.json").exists())


class Templates(StudioCase):
    def test_a_set_draws_from_every_list(self):
        record = batches.plan(self.studio, "trial", "one")
        self.assertEqual([j["name"] for j in record["jobs"]], ["001", "002", "003", "004"])
        self.assertTrue(all("an adult woman" in j["prompt"] and j["kind"] == "still" for j in record["jobs"]))
        self.assertEqual(len({j["prompt"] for j in record["jobs"]}), 4)
        self.assertEqual(len({j["seed"] for j in record["jobs"]}), 4)
        self.assertEqual(record["captions"]["patreon"], "Test set is here")
        self.assertEqual(len(record["template"]["sha256"]), 16)
        self.assertEqual(record["model"]["stack"], "test")
        self.assertIn("loli", record["jobs"][0]["negative"])

    def test_characters_are_original_adults(self):
        for changes, text in (({"age": 19}, "21 or more"), ({"original": False}, "original: true"), ({"prompt": ""}, "prompt")):
            self.template("trial", "c", dict(SET_TEMPLATE, characters={"mira": dict(SET_TEMPLATE["characters"]["mira"], **changes)}))
            with self.assertRaises(SetError) as e:
                batches.plan(self.studio, "trial", "c")
            self.assertIn(text, str(e.exception))

    def test_an_unknown_placeholder_is_refused(self):
        self.template("trial", "p", dict(SET_TEMPLATE, prompt="{character}, {hat}"))
        with self.assertRaises(SetError) as e:
            batches.plan(self.studio, "trial", "p")
        self.assertIn("{hat}", str(e.exception))

    def test_a_character_brings_its_lora(self):
        chars = {"mira": dict(SET_TEMPLATE["characters"]["mira"], lora={"file": "mira.safetensors", "strength": 0.8})}
        self.template("trial", "l", dict(SET_TEMPLATE, characters=chars))
        self.assertEqual(batches.plan(self.studio, "trial", "l")["jobs"][0]["loras"], [{"file": "mira.safetensors", "strength": 0.8}])

    def test_story_sequence_composite_voiced(self):
        base = {"style": "anime", "characters": SET_TEMPLATE["characters"]}
        self.account("st", kind="story")
        self.template("st", "s", dict(base, kind="story", panels=[{"prompt": "{mira}, one", "text": "a"}, {"prompt": "{mira}, two", "text": "b"}]))
        self.assertEqual([j["text"] for j in batches.plan(self.studio, "st", "s")["jobs"]], ["a", "b"])
        self.account("sq", kind="sequence")
        self.template("sq", "s", dict(base, kind="sequence", steps=[{"prompt": "{mira}, one"}, {"prompt": "{mira}, two", "denoise": 0.4}, {"prompt": "{mira}, three"}]))
        jobs = batches.plan(self.studio, "sq", "s")["jobs"]
        self.assertEqual([(j["kind"], j.get("after"), j.get("denoise")) for j in jobs], [("still", None, None), ("img2img", "001", 0.4), ("img2img", "002", 0.55)])
        self.account("co", kind="composite")
        self.template("co", "s", dict(base, kind="composite", scenes=[{"figure": "{mira}, white background", "scene": "a city", "blend": "{mira} in a city", "place": {"scale": 0.9}}]))
        jobs = batches.plan(self.studio, "co", "s")["jobs"]
        self.assertEqual([(j["name"], j["kind"], bool(j.get("part"))) for j in jobs], [("001a-figure", "still", True), ("001b-place", "still", True), ("001", "composite", False)])
        self.assertEqual(jobs[2]["after"], ["001", "002"])
        self.account("vo", kind="voiced", platforms=["dlsite"], labels={"dlsite": "AI-generated"})
        self.template("vo", "s", dict(base, kind="voiced", scenes=[{"prompt": "{mira}", "lines": ["こんにちは", "さようなら"]}]))
        record = batches.plan(self.studio, "vo", "s")
        self.assertEqual(record["jobs"][0]["lines"], ["こんにちは", "さようなら"])
        self.assertEqual(record["voice"], "default")
        self.template("vo", "bad", dict(base, kind="voiced", scenes=[{"prompt": "{mira}", "lines": ["学校で会いましょう"]}]))
        with self.assertRaises(SetError):
            batches.plan(self.studio, "vo", "bad")

    def test_a_template_must_fit_the_account(self):
        self.template("trial", "v", {"kind": "voiced", "scenes": [{"prompt": "x", "lines": ["y"]}]})
        with self.assertRaises(SetError) as e:
            batches.plan(self.studio, "trial", "v")
        self.assertIn("takes set", str(e.exception))


class Scheduling(StudioCase):
    def setUp(self):
        super().setUp()
        self.account("bara")
        self.template("bara", "one", SET_TEMPLATE)

    def pick(self, counts=None, now=NOON, served=None):
        choice, skipped = scheduler.pick(self.studio, batches.queued(self.studio), counts or {}, now, served or {})
        return (choice[0]["account"], len(choice[2])) if choice else None, skipped

    def test_a_deadline_goes_first(self):
        batches.plan(self.studio, "trial", "one")
        batches.plan(self.studio, "bara", "one", deadline="2026-12-20")
        self.assertEqual(self.pick()[0], ("bara", 4))

    def test_the_account_behind_its_week_goes_first(self):
        batches.plan(self.studio, "trial", "one")
        batches.plan(self.studio, "bara", "one")
        self.assertEqual(self.pick({("trial", "still"): {"day": 0, "week": 30}})[0][0], "bara")
        self.assertEqual(self.pick({("bara", "still"): {"day": 0, "week": 30}})[0][0], "trial")
        self.assertEqual(self.pick(served={"trial": 5, "bara": 2})[0][0], "bara")  # equal: the one served longest ago

    def test_the_daily_quota_caps_a_turn_and_then_stops_it(self):
        batches.plan(self.studio, "trial", "one")
        self.assertEqual(self.pick({("trial", "still"): {"day": 8, "week": 8}})[0], ("trial", 2))
        choice, skipped = self.pick({("trial", "still"): {"day": 10, "week": 10}})
        self.assertIsNone(choice)
        self.assertIn("quota", skipped["trial"])

    def test_a_paused_account_waits(self):
        batches.plan(self.studio, "trial", "one")
        self.studio.pause("platform warning", "trial")
        choice, skipped = self.pick()
        self.assertIsNone(choice)
        self.assertEqual(skipped["trial"], "paused")

    def clip_batch(self, slug):
        record = batches.plan(self.studio, slug, "one", count=1)
        record["jobs"][0].update(kind="clip", source="x.png", profile="p")
        batches.save_queued(self.studio, record)

    def test_clips_wait_for_the_night_and_the_video_cap(self):
        self.clip_batch("trial")
        self.clip_batch("bara")
        night = NOON.replace(hour=23)
        self.assertIn("night window", self.pick()[1]["trial"])
        choice, skipped = self.pick(now=night)
        self.assertEqual(choice, ("trial", 1))          # the first video account
        self.assertIn("capped", skipped["bara"])      # bara is not a video account here

    def test_ready_jobs_respect_order_and_slice(self):
        record = {"jobs": [
            {"id": "001", "kind": "still", "state": "done", "loras": [], "negative": ""},
            {"id": "002", "kind": "img2img", "state": "pending", "after": "001", "loras": [], "negative": ""},
            {"id": "003", "kind": "img2img", "state": "pending", "after": "002", "loras": [], "negative": ""}]}
        self.assertEqual([j["id"] for j in scheduler.ready_jobs(record, 8)], ["002"])
        record["jobs"][0]["state"] = "failed"
        self.assertEqual(scheduler.ready_jobs(record, 8), [])
        stills = batches.plan(self.studio, "trial", "one")
        self.assertEqual(len(scheduler.ready_jobs(stills, 3)), 3)

    def test_output_counts_by_day_and_week(self):
        rows = [{"event": "job", "time": (NOON - timedelta(days=d)).isoformat(), "account": "trial", "cls": "still"} for d in (0, 0, 3, 9)]
        self.assertEqual(scheduler.output_counts(rows, NOON)[("trial", "still")], {"day": 2, "week": 3})


class Worker(StudioCase):
    def work(self, server, **kw):
        lines = []
        result = scheduler.work(self.studio, server, out=lines.append, sleep=lambda s: None, **kw)
        return result, lines

    def setUp(self):
        super().setUp()
        self.patch(scheduler, "gpu_temp", lambda: 50)
        self.patch(scheduler, "alive", lambda url: True)

    def patch(self, obj, name, value):
        old = getattr(obj, name)
        setattr(obj, name, value)
        self.addCleanup(setattr, obj, name, old)

    def test_a_batch_is_made_filed_and_held_at_the_age_gate(self):
        record = batches.plan(self.studio, "trial", "one")
        server = FakeServer(self.tmp / "comfy" / "output")
        result, lines = self.work(server)
        self.assertEqual(result["jobs"], 4)
        raw = self.studio.stage_dir("raw", "trial", record["batch"])
        self.assertEqual(sorted(p.name for p in raw.glob("*.png")), ["001.png", "002.png", "003.png", "004.png"])
        self.assertFalse(self.studio.queue_file("trial", record["batch"]).exists())
        state = json.loads((raw / "filter.json").read_text(encoding="utf-8"))
        self.assertEqual(state["state"], "held")          # no tagger installed: nothing reaches review
        self.assertFalse((raw / "review").exists())
        self.assertEqual(len(server.graphs), 1)           # one submission for the whole slice
        self.assertEqual(scheduler.output_counts(self.studio.read_log("scheduler"), NOON)[("trial", "still")]["day"], 4)

    def test_the_kill_switch_stops_the_worker(self):
        batches.plan(self.studio, "trial", "one")
        self.studio.pause("takedown notice")
        result, _ = self.work(FakeServer(self.tmp / "out"))
        self.assertEqual(result["jobs"], 0)
        self.assertIn("takedown notice", result["stopped"])

    def test_low_disk_stops_the_worker(self):
        batches.plan(self.studio, "trial", "one")
        self.patch(scheduler, "free_gb", lambda path: 1.0)
        self.studio.settings()["scheduler"]["min_free_gb"] = 15
        self.assertIn("low disk", self.work(FakeServer(self.tmp / "out"))[0]["stopped"])

    def test_a_hot_gpu_makes_the_worker_wait(self):
        temps = iter([90, 88, 70])
        waits = []
        self.assertEqual(scheduler.cool_down(self.studio, lambda s: None, temp=lambda: next(temps), sleep=waits.append), 60)
        self.assertEqual([r["event"] for r in self.studio.read_log("scheduler")], ["hot", "cooled"])

    def test_failed_jobs_wait_for_requeue(self):
        record = batches.plan(self.studio, "trial", "one")
        result, lines = self.work(FakeServer(self.tmp / "out", fail=True))
        left = batches.queued(self.studio)[0]
        self.assertEqual({j["state"] for j in left["jobs"]}, {"failed"})
        self.assertEqual(left["state"], "failed")
        self.assertIn("out of memory", left["jobs"][0]["error"])
        self.assertEqual(batches.requeue(self.studio), 4)
        self.assertEqual({j["state"] for j in batches.queued(self.studio)[0]["jobs"]}, {"pending"})

    def test_a_file_comfyui_still_writes_is_left_alone(self):
        work = self.tmp / "work"
        work.mkdir()
        noise(64, 64, 1).save(work / "001_00001_.png")
        def busy(src, dst):
            raise PermissionError("in use")
        self.patch(scheduler.os, "replace", busy)
        self.assertFalse(scheduler.move_output(work, "001", self.tmp / "raw" / "001.png"))
        self.assertTrue((work / "001_00001_.png").exists())

    def test_pictures_made_before_a_failure_are_kept(self):
        record = batches.plan(self.studio, "trial", "one")
        server = FakeServer(self.tmp / "comfy" / "output")
        run = server.run
        def half(graph, tick=None, poll=2):
            for key in [k for k in graph if k.startswith("save")][2:]:
                del graph[key]
            run(graph, tick)
            raise SetError("job failed: out of memory")
        server.run = half
        self.studio.settings()["scheduler"]["retries"] = 0
        self.work(server)
        left = batches.queued(self.studio)[0]
        self.assertEqual([j["state"] for j in left["jobs"]], ["done", "done", "failed", "failed"])

    def test_a_sequence_runs_step_by_step_from_the_picture_before(self):
        self.account("sq", kind="sequence")
        self.template("sq", "s", {"kind": "sequence", "steps": [{"prompt": "one"}, {"prompt": "two"}, {"prompt": "three"}]})
        record = batches.plan(self.studio, "sq", "s")
        server = FakeServer(self.tmp / "comfy" / "output")
        self.work(server, only="sq")
        self.assertEqual(len(server.graphs), 3)
        self.assertEqual(server.graphs[1]["image"]["inputs"]["image"], f"studio-work/sq-{record['batch']}-002.png")
        work = self.tmp / "comfy" / "input" / "studio-work"
        self.assertTrue(work.is_dir())
        self.assertEqual(list(work.iterdir()), [])   # the starting pictures are cleared once the batch is filed
        self.assertFalse((self.tmp / "comfy" / "output" / "studio-work" / "sq" / record["batch"]).exists())


class Filters(StudioCase):
    def run_filters(self, record, **tagger):
        return filters.run(self.studio, record["account"], record["batch"], tagger=FakeTagger(**tagger))

    def test_blank_and_near_copies_are_dropped(self):
        same = noise(256, 256, 5)
        record = self.generated(pictures=[same, same.copy(), Image.new("RGB", (256, 256), (30, 30, 30)), noise(256, 256, 6)])
        result = self.run_filters(record)
        self.assertEqual(result["kept"], ["001", "004"])
        self.assertEqual([r["reason"].split(":")[0] for r in result["rejected"]], ["duplicate", "defect"])
        self.assertFalse(result["complete"])
        rejected = self.studio.stage_dir("rejected", "trial", record["batch"])
        self.assertEqual(sorted(p.name for p in rejected.glob("*.png")), ["002.png", "003.png"])

    def test_the_age_gate_rejects_borderline_pictures(self):
        record = self.generated()
        result = self.run_filters(record, general={"loli": 0.21, "smile": 0.9})
        self.assertEqual((result["state"], result["kept"]), ("empty", []))
        self.assertIn("age gate", result["rejected"][0]["reason"])

    def test_known_characters_are_rejected(self):
        record = self.generated()
        result = self.run_filters(record, character={"some_heroine_(some_series)": 0.8})
        self.assertIn("existing series", result["rejected"][0]["reason"])

    def test_without_a_tagger_the_batch_is_held(self):
        record = self.generated()
        result = filters.run(self.studio, "trial", record["batch"])
        self.assertEqual(result["state"], "held")
        self.assertIn("no image tagger", result["held_reason"])
        with self.assertRaises(SetError) as e:
            review.approve(self.studio, "trial", record["batch"], "tester")
        self.assertIn("held by the filters", str(e.exception))

    def test_a_passed_batch_gets_contact_sheets(self):
        record = self.generated()
        result = self.run_filters(record, general={"loli": 0.01})
        self.assertEqual(result["state"], "passed")
        folder = self.studio.stage_dir("raw", "trial", record["batch"]) / "review"
        self.assertTrue((folder / "sheet-01.jpg").exists())
        text = (folder / "review.txt").read_text(encoding="utf-8")
        self.assertIn("[patreon] label: AI-generated", text)
        self.assertIn("Test set is here", text)

    def test_redo_queues_rejected_pictures_with_new_seeds(self):
        same = noise(256, 256, 5)
        record = self.generated(pictures=[same, same.copy(), noise(256, 256, 7), noise(256, 256, 8)])
        self.run_filters(record)
        self.assertEqual(review.redo(self.studio, "trial", record["batch"]), 1)
        again = batches.queued(self.studio)[0]
        self.assertEqual([j["state"] for j in again["jobs"]], ["done", "pending", "done", "done"])
        self.assertEqual(again["jobs"][1]["seed"], record["jobs"][1]["seed"] + 1000)

    def tagger_files(self, names, scores, outputs=None):
        class Session:
            def get_inputs(self):
                return [type("In", (), {"name": "input", "shape": [1, 448, 448, 3]})()]

            def get_outputs(self):
                return [type("Out", (), {"name": "output", "shape": ["batch", outputs or len(scores)]})()]

            def run(self, _, feed):
                self.shape = feed["input"].shape
                return [[scores]]
        tags = self.tmp / "tags.csv"
        with open(tags, "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerows([["tag_id", "name", "category", "count"]] + [[i, n, c, 0] for i, (n, c) in enumerate(names)])
        return tags, Session()

    def test_the_tagger_reads_a_model(self):
        names = [("general", 9), ("loli", 0), ("smile", 0), ("someone", 4), ("shota", 0), ("child", 0)]
        tags, session = self.tagger_files(names, [0.9, 0.1, 0.7, 0.3, 0.0, 0.0])
        out = filters.Tagger(None, tags, session).tags(noise(300, 200, 1))
        self.assertEqual(session.shape, (1, 448, 448, 3))
        self.assertEqual((out["rating"], out["character"]), ({"general": 0.9}, {"someone": 0.3}))
        self.assertEqual(out["general"], {"loli": 0.1, "smile": 0.7, "shota": 0.0, "child": 0.0})

    def test_a_tag_list_of_another_model_is_refused(self):
        names = [("general", 9), ("loli", 0), ("shota", 0), ("child", 0)]
        tags, session = self.tagger_files(names, [0.0] * 4, outputs=9)
        with self.assertRaises(ValueError) as e:
            filters.Tagger(None, tags, session)
        self.assertIn("do not belong together", str(e.exception))
        tags, session = self.tagger_files([("general", 9), ("cat", 0), ("dog", 0)], [0.0] * 3)
        with self.assertRaises(ValueError) as e:
            filters.Tagger(None, tags, session)
        self.assertIn("lacks loli, shota, child", str(e.exception))

    def test_a_tagger_that_does_not_load_holds_the_batch(self):
        folder = self.studio.root / "models" / "tagger"
        folder.mkdir(parents=True)
        (folder / "model.onnx").write_bytes(b"not a model")
        (folder / "selected_tags.csv").write_text("tag_id,name,category,count\n1,cat,0,0\n", encoding="utf-8")
        record = self.generated()
        result = filters.run(self.studio, "trial", record["batch"])
        self.assertEqual(result["state"], "held")
        self.assertTrue(result["held_reason"])

    def test_school_wear_of_any_series_is_caught(self):
        record = self.generated()
        result = self.run_filters(record, general={"some_academy_school_uniform": 0.3, "smile": 0.9})
        self.assertEqual(result["state"], "empty")
        self.assertIn("some_academy_school_uniform 0.30", result["rejected"][0]["reason"])

    def test_a_signed_or_watermarked_picture_is_rejected(self):
        record = self.generated()
        result = self.run_filters(record, general={"signature": 0.6, "artist_name": 0.2, "smile": 0.9})
        self.assertEqual(result["state"], "empty")
        self.assertIn("mark: reads as carrying a signature or watermark (signature 0.60, limit 0.15)", result["rejected"][0]["reason"])
        notes = json.loads((self.studio.stage_dir("rejected", "trial", record["batch"]) / "rejections.json").read_text(encoding="utf-8"))
        self.assertEqual(notes[0]["stage"], "filter")

    def test_a_faint_mark_score_is_kept_and_recorded(self):
        record = self.generated()
        result = self.run_filters(record, general={"artist_name": 0.1, "signature": 0.04, "smile": 0.9})
        self.assertEqual(result["state"], "passed")
        scores = result["scores"][result["kept"][0]]
        self.assertEqual((scores["mark_tag"], scores["mark"]), ("artist_name", 0.1))

    def test_the_age_gate_is_named_before_a_mark(self):
        record = self.generated()
        result = self.run_filters(record, general={"child": 0.5, "watermark": 0.9})
        self.assertIn("age gate", result["rejected"][0]["reason"])

    def test_more_mark_tags_can_be_listed(self):
        settings = {"marks": {"reject_at": 0.15, "tags": ["stamp"]}}
        self.assertEqual(filters.strongest_mark({"signature": 0.1, "stamp": 0.4, "smile": 0.9}, settings), ("stamp", 0.4))
        self.assertEqual(filters.strongest_mark({"smile": 0.9}, settings), ("none", 0.0))

    def test_the_marks_filter_can_be_turned_off(self):
        self.write(self.studio.root / "studio.yaml", {"stacks": STACKS, "scheduler": {"min_free_gb": 0},
                                                       "filters": {"marks": {"reject_at": None}}})
        self.studio._settings = None
        record = self.generated()
        result = self.run_filters(record, general={"watermark": 0.9})
        self.assertEqual(result["state"], "passed")
        self.assertEqual(result["scores"][result["kept"][0]]["mark_tag"], "watermark")

    def test_tags_the_tagger_does_not_know_are_reported(self):
        names = [("general", 9)] + [(t, 0) for t in filters.YOUTH_TAGS + filters.MARK_TAGS]
        tags, session = self.tagger_files(names, [0.0] * len(names))
        tagger = filters.Tagger(None, tags, session)
        settings = {"age": {"reject_at": 0.2, "tags": ["made_up_tag"]}, "marks": {"tags": ["made_up_mark"]}}
        self.assertEqual(filters.unknown_tags(tagger, settings), ["made_up_mark", "made_up_tag"])

    @unittest.skipUnless(INSTALLED_TAGS.exists(), "no tagger is installed in this checkout")
    def test_every_listed_tag_is_in_the_installed_vocabulary(self):
        with open(INSTALLED_TAGS, encoding="utf-8", newline="") as f:
            names = {r["name"] for r in csv.DictReader(f)}
        listed = filters.YOUTH_TAGS + list(filters.CORE_TAGS) + filters.MARK_TAGS
        self.assertEqual([t for t in listed if t not in names], [])
        self.assertGreater(sum(1 for n in names if filters.YOUTH_FAMILIES.search(n)), 50)


class Approval(StudioCase):
    def test_an_approval_writes_its_record_and_moves_the_pictures(self):
        record, approval = self.approved()
        folder = self.studio.stage_dir("approved", "trial", record["batch"])
        saved = json.loads((folder / "approval.json").read_text(encoding="utf-8"))
        self.assertEqual((saved["approved_by"], saved["batch"], len(saved["files"])), ("tester", record["batch"], 4))
        self.assertTrue(saved["approval_id"].startswith("apr-20261205-"))
        self.assertEqual(len(saved["files"][0]["sha256"]), 64)
        self.assertEqual(sorted(p.name for p in folder.glob("*.png")), ["001.png", "002.png", "003.png", "004.png"])
        self.assertFalse(self.studio.stage_dir("raw", "trial", record["batch"]).exists())
        self.assertEqual(self.studio.read_log("approvals")[-1]["approval_id"], saved["approval_id"])

    def test_dropping_pictures_needs_a_reason(self):
        record = self.generated()
        filters.run(self.studio, "trial", record["batch"], tagger=FakeTagger())
        with self.assertRaises(SetError):
            review.approve(self.studio, "trial", record["batch"], "tester", drop=["2"])
        approval = review.approve(self.studio, "trial", record["batch"], "tester", drop=["2"], reason="hands")
        self.assertEqual((approval["dropped"], len(approval["files"]), approval["complete"]), (["002"], 3, False))

    def test_a_story_with_missing_pictures_needs_a_decision(self):
        self.account("st", kind="story")
        self.template("st", "s", {"kind": "story", "panels": [{"prompt": "one"}, {"prompt": "two"}, {"prompt": "three"}]})
        record = self.generated("st", "s", pictures=[noise(256, 256, 1), Image.new("RGB", (256, 256)), noise(256, 256, 3)])
        filters.run(self.studio, "st", record["batch"], tagger=FakeTagger())
        with self.assertRaises(SetError) as e:
            review.approve(self.studio, "st", record["batch"], "tester")
        self.assertIn("redo", str(e.exception))
        self.assertFalse(review.approve(self.studio, "st", record["batch"], "tester", incomplete=True)["complete"])

    def test_approving_and_resuming_need_a_person_at_a_terminal(self):
        record = self.generated()
        filters.run(self.studio, "trial", record["batch"], tagger=FakeTagger())
        common = ["--studio", str(self.studio.root), "--config", str(self.config_file())]
        self.assertEqual(cli.main(["approve", "trial", record["batch"]] + common), 1)
        self.assertFalse(self.studio.stage_dir("approved", "trial", record["batch"]).exists())
        self.studio.pause("test")
        self.assertEqual(cli.main(["resume"] + common), 1)
        self.assertIsNotNone(self.studio.paused())

    def config_file(self):
        path = self.tmp / "config.json"
        path.write_text(json.dumps(self.studio.cfg), encoding="utf-8")
        return path


class Packaging(StudioCase):
    def test_only_an_approved_batch_is_packaged(self):
        record = self.generated()
        filters.run(self.studio, "trial", record["batch"], tagger=FakeTagger())
        with self.assertRaises(SetError) as e:
            package.package(self.studio, "trial", record["batch"])
        self.assertIn("no approval record", str(e.exception))

    def test_a_file_changed_after_approval_is_refused(self):
        record, _ = self.approved()
        noise(256, 256, 99).save(self.studio.stage_dir("approved", "trial", record["batch"]) / "002.png")
        with self.assertRaises(SetError) as e:
            package.package(self.studio, "trial", record["batch"])
        self.assertIn("no longer the file that was approved", str(e.exception))

    def test_a_package_carries_labels_and_its_trail(self):
        record, approval = self.approved()
        folder, meta = package.package(self.studio, "trial", record["batch"])
        self.assertEqual((folder / "patreon" / "caption.txt").read_text(encoding="utf-8"), "Test set is here\n\nAI-generated\n")
        self.assertTrue((folder / "patreon" / f"{record['batch']}.zip").exists())
        self.assertTrue((folder / "x" / "preview-01.jpg").exists())
        self.assertFalse((folder / "x" / f"{record['batch']}.zip").exists())   # the full set goes to the paid platform only
        self.assertIn("sensitive", (folder / "x" / "checklist.txt").read_text(encoding="utf-8"))
        self.assertEqual((meta["approval_id"], meta["batch"]), (approval["approval_id"], record["batch"]))
        self.assertEqual((meta["template"], meta["model"]["stack"]), (record["template"], "test"))
        self.assertEqual(sorted(p.name for p in (folder / "images").iterdir()), ["01.png", "02.png", "03.png", "04.png"])

    def test_the_kill_switch_stops_packaging_and_posting(self):
        record, _ = self.approved()
        self.studio.pause("processor notice")
        with self.assertRaises(SetError):
            package.package(self.studio, "trial", record["batch"])
        with self.assertRaises(SetError):
            package.due(self.studio)

    def test_posted_records_and_what_is_due(self):
        record, approval = self.approved()
        package.package(self.studio, "trial", record["batch"])
        self.assertEqual([(d["platform"], d["window_open"]) for d in package.due(self.studio)], [("patreon", True), ("x", True)])
        with self.assertRaises(SetError):
            package.mark_posted(self.studio, "trial", record["batch"], "pixiv", "https://example.com/1")
        with self.assertRaises(SetError):
            package.mark_posted(self.studio, "trial", "no-such-post", "x", "https://example.com/1")
        posted = package.mark_posted(self.studio, "trial", record["batch"], "x", "https://example.com/1")
        self.assertEqual((posted["approval_id"], posted["batch"], posted["posts"][0]["label"]), (approval["approval_id"], record["batch"], "AI-generated"))
        self.assertEqual([d["platform"] for d in package.due(self.studio)], ["patreon"])
        with self.assertRaises(SetError):
            package.mark_posted(self.studio, "trial", record["batch"], "x", "https://example.com/2")

    def test_dlsite_takes_two_ai_works_a_month(self):
        self.account("dl", platforms=["dlsite"], labels={"dlsite": "AI-generated"})
        self.template("dl", "one", SET_TEMPLATE)
        for n in range(3):
            record, _ = self.approved(slug="dl", batch=f"work-{n}", seed=100 * n)
            package.package(self.studio, "dl", record["batch"])
        for n in range(2):
            package.mark_posted(self.studio, "dl", f"work-{n}", "dlsite", f"https://example.com/{n}")
        with self.assertRaises(SetError) as e:
            package.mark_posted(self.studio, "dl", "work-2", "dlsite", "https://example.com/2")
        self.assertIn("2 fully-AI works", str(e.exception))


class Metrics(StudioCase):
    def test_the_five_figures(self):
        metrics.add(self.studio, "trial", 1000, 40, 150.0, "2026-11-01")
        metrics.add(self.studio, "trial", 1500, 70, 260.0, "2026-11-28")
        metrics.add(self.studio, "trial", 2000, 100, 400.0, "2026-12-05")
        m = metrics.summary(self.studio)["trial"]
        self.assertEqual((m["followers"], m["paid"], m["conversion"], m["revenue_per_paid"]), (2000, 100, 0.05, 4.0))
        self.assertEqual((m["paid_change_30d"], m["paid_change_7d"]), (60, 30))
        with self.assertRaises(SetError):
            metrics.add(self.studio, "nobody", 1, 1, 1.0)


class Graphs(StudioCase):
    JOBS = [{"name": "001", "prompt": "a", "negative": "n", "seed": 1, "width": 256, "height": 256},
            {"name": "002", "prompt": "b", "negative": "n", "seed": 2, "width": 256, "height": 256}]

    def test_split_stack(self):
        g = graphs.stills_graph(self.JOBS, dict(STACKS["test"], name="test"), [{"file": "l.safetensors", "strength": 0.7}], "p")
        self.assertEqual(g["unet"]["inputs"]["unet_name"], "u.safetensors")
        self.assertEqual(g["lora0"]["class_type"], "LoraLoaderModelOnly")
        self.assertEqual(g["neg"]["class_type"], "ConditioningZeroOut")
        self.assertEqual(g["ks1"]["inputs"]["model"], ["lora0", 0])
        self.assertEqual(g["save1"]["inputs"]["filename_prefix"], "p/002")

    def test_checkpoint_stack(self):
        g = graphs.stills_graph(self.JOBS, dict(STACKS["sdxl"], name="sdxl"), [{"file": "l.safetensors", "strength": 0.7}], "p")
        self.assertEqual(g["lora0"]["class_type"], "LoraLoader")
        self.assertEqual(g["skip"]["inputs"]["stop_at_clip_layer"], -2)
        self.assertEqual((g["neg"]["class_type"], g["neg"]["inputs"]["text"]), ("CLIPTextEncode", "n"))
        self.assertEqual(g["enc0"]["inputs"]["clip"], ["skip", 0])
        self.assertEqual(g["dec0"]["inputs"]["vae"], ["ckpt", 2])

    def test_picture_from_picture(self):
        g = graphs.img2img_graph(dict(self.JOBS[0], denoise=0.5), dict(STACKS["test"], name="test"), [], "studio-work/x.png", "p")
        self.assertEqual(g["image"]["inputs"]["image"], "studio-work/x.png")
        self.assertEqual((g["ks"]["inputs"]["denoise"], g["ks"]["inputs"]["latent_image"]), (0.5, ["start", 0]))

    def test_a_figure_is_cut_out_and_set_into_a_place(self):
        figure = Image.new("RGB", (200, 300), (255, 255, 255))
        for x in range(70, 130):
            for y in range(50, 250):
                figure.putpixel((x, y), (200, 30, 30))
        cut = graphs.cut_out(figure)
        self.assertEqual((cut.getpixel((5, 5))[3], cut.getpixel((100, 150))[3]), (0, 255))
        out = graphs.compose(figure, Image.new("RGB", (256, 256), (20, 40, 200)), {"scale": 0.5, "x": 0.5, "y": 1.0}, (256, 256))
        self.assertEqual(out.getpixel((128, 200)), (200, 30, 30))   # the figure stands at the bottom centre, half the height
        self.assertEqual(out.getpixel((128, 60)), (20, 40, 200))    # above it the place shows
        self.assertEqual(out.getpixel((20, 200)), (20, 40, 200))


class Voice(StudioCase):
    def tone(self, path, seconds, hz):
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(22050)
            w.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * hz * i / 22050))) for i in range(int(22050 * seconds))))
        return path

    def test_pictures_and_speech_become_one_video(self):
        try:
            import av
        except ImportError:
            self.skipTest("needs PyAV")
        pics = []
        for n in range(2):
            pics.append(self.tmp / f"{n}.png")
            noise(256, 320, n).save(pics[-1])
        a, b = self.tone(self.tmp / "a.wav", 1.0, 440), self.tone(self.tmp / "b.wav", 0.5, 660)
        seconds = voice.assemble([(pics[0], [a, b]), (pics[1], [])], self.tmp / "work.mp4", fps=10, gap=0.25, still_seconds=1.0)
        self.assertAlmostEqual(seconds, 1.0 + 0.25 + 0.5 + 0.25 + 1.0, places=1)
        with av.open(str(self.tmp / "work.mp4")) as f:
            self.assertEqual((len(f.streams.video), len(f.streams.audio)), (1, 1))
            self.assertEqual((f.streams.video[0].codec_context.width, f.streams.video[0].codec_context.height), (256, 320))
            self.assertAlmostEqual(float(f.duration) / av.time_base, 3.0, delta=0.3)
            self.assertEqual(sum(1 for _ in f.decode(video=0)), 30)

    def test_a_voiced_work_is_packaged_as_one_video(self):
        try:
            import av  # noqa: F401
        except ImportError:
            self.skipTest("needs PyAV")
        self.account("vo", kind="voiced", platforms=["dlsite", "x"], labels={"dlsite": "AI-generated", "x": "AI-generated"})
        self.template("vo", "s", {"kind": "voiced", "scenes": [{"prompt": "one", "lines": ["hello", "again"]}, {"prompt": "two", "lines": ["bye"]}]})
        spoken = []
        old = voice.speak
        voice.speak = lambda text, out, v: (spoken.append(text), Path(out).parent.mkdir(parents=True, exist_ok=True), self.tone(out, 0.3, 500))[2]
        self.addCleanup(setattr, voice, "speak", old)
        record, _ = self.approved(slug="vo", template="s")
        folder, meta = package.package(self.studio, "vo", record["batch"])
        self.assertEqual(spoken, ["hello", "again", "bye"])
        self.assertTrue((folder / "dlsite" / "work.mp4").exists())
        self.assertIn("AI section", (folder / "dlsite" / "checklist.txt").read_text(encoding="utf-8"))
        self.assertEqual(meta["files"][-1]["file"], "work.mp4")


EPISODE = {
    "kind": "story", "title": "Episode", "style": "anime", "previews": [1, 3], "caption": "{title} is out",
    "characters": {"mira": {"age": 28, "original": True, "prompt": "an adult woman"}},
    "panels": [{"prompt": "{style}, {mira}, at a door", "text": "First.", "motion": "she opens the door"},
               {"prompt": "{style}, {mira}, at a desk", "motion": "she writes"},
               {"prompt": "{style}, {mira}, at a window", "text": "Third.", "motion": "she looks out"}],
}
PROFILE = {"kind": "wan22-5b", "unet": "u.safetensors", "clip": "c.safetensors", "vae": "v.safetensors", "width": 64, "height": 96,
           "seconds": 1, "fps": 8, "shift": 5, "steps": 4, "cfg": 1, "sampler": "euler", "scheduler": "simple"}


class Serial(StudioCase):
    """A video serial: a story's pictures become clips, and the approved clips become one episode."""

    def setUp(self):
        super().setUp()
        self.studio.cfg["video"] = {"profile": "p", "profiles": {"p": PROFILE}}
        labels = {"patreon": "AI-generated", "youtube": "AI-generated"}
        self.account("ser", kind="story", platforms=["patreon", "youtube"], labels=labels)
        self.template("ser", "ep", EPISODE)

    def clip(self, path, seed, frames=8, fps=8, size=(64, 96)):
        import av
        with av.open(str(path), "w") as out:
            stream = out.add_stream("libx264", rate=fps)
            stream.width, stream.height, stream.pix_fmt = size[0], size[1], "yuv420p"
            for n in range(frames):
                frame = av.VideoFrame.from_image(noise(size[0], size[1], seed * 100 + n)).reformat(format="yuv420p")
                frame.pts = n
                out.mux(stream.encode(frame))
            out.mux(stream.encode(None))
        return path

    def frames(self, path):
        import av
        with av.open(str(path)) as f:
            v = f.streams.video[0]
            return sum(1 for _ in f.decode(video=0)), (v.codec_context.width, v.codec_context.height)

    def approved_clips(self, **kw):
        """An approved clip batch of the test story, with stand-in clips of one second each."""
        record, _ = self.approved(slug="ser", template="ep")
        clips = batches.plan_clips(self.studio, "ser", record["batch"], **kw)
        for n, job in enumerate(clips["jobs"]):
            job.update(state="done", file=f"{job['name']}.mp4")
            path = batches.picture(self.studio, clips, job)
            path.parent.mkdir(parents=True, exist_ok=True)
            self.clip(path, n + 1)
        clips["state"] = "generated"
        (self.studio.stage_dir("raw", "ser", clips["batch"]) / "batch.json").write_text(json.dumps(clips), encoding="utf-8")
        self.studio.queue_file("ser", clips["batch"]).unlink()
        filters.run(self.studio, "ser", clips["batch"], tagger=FakeTagger())
        review.approve(self.studio, "ser", clips["batch"], "tester")
        return clips

    def test_the_public_video_platforms_are_known(self):
        labels = {p: "AI-generated" for p in ("patreon", "youtube", "instagram", "tiktok")}
        self.account("ser", kind="story", platforms=list(labels), labels=labels)
        self.assertEqual(self.studio.load_account("ser")["platforms"], ["patreon", "youtube", "instagram", "tiktok"])
        self.account("ser", kind="story", platforms=list(labels), labels=dict(labels, youtube=""))
        with self.assertRaises(SetError) as e:
            self.studio.load_account("ser")
        self.assertIn("AI label text for youtube", str(e.exception))

    def test_a_public_platform_gets_previews_and_never_the_paid_set(self):
        record, _ = self.approved(slug="ser", template="ep")
        folder, meta = package.package(self.studio, "ser", record["batch"])
        self.assertTrue((folder / "patreon" / f"{record['batch']}.zip").exists())
        self.assertEqual(meta["platforms"]["youtube"]["files"], ["caption.txt", "checklist.txt", "preview-01.jpg", "preview-03.jpg"])
        self.assertEqual(sorted(p.name for p in (folder / "youtube").iterdir()), ["caption.txt", "checklist.txt", "preview-01.jpg", "preview-03.jpg"])
        checklist = (folder / "youtube" / "checklist.txt").read_text(encoding="utf-8")
        self.assertIn("public cut only", checklist)
        self.assertIn("link no adult page", checklist)

    def test_clips_keep_the_kind_and_the_public_scenes_of_their_story(self):
        record, _ = self.approved(slug="ser", template="ep")
        clips = batches.plan_clips(self.studio, "ser", record["batch"])
        self.assertEqual((clips["kind"], clips["from_kind"], clips["previews"]), ("clips", "story", [1, 3]))
        self.assertEqual([(j["name"], j["prompt"], j["text"]) for j in clips["jobs"]],
                         [("001-clip", "she opens the door", "First."), ("002-clip", "she writes", ""), ("003-clip", "she looks out", "Third.")])
        some = batches.plan_clips(self.studio, "ser", record["batch"], only="2,3")
        self.assertEqual(([j["name"] for j in some["jobs"]], some["previews"]), (["002-clip", "003-clip"], [2]))

    def test_clips_are_joined_in_order_at_the_first_clips_size(self):
        try:
            import av  # noqa: F401
        except ImportError:
            self.skipTest("needs PyAV")
        from comfyavatar.studio import episode
        a = self.clip(self.tmp / "a.mp4", 1, frames=8)
        b = self.clip(self.tmp / "b.mp4", 2, frames=4, size=(96, 64))
        lengths = episode.join([a, b], self.tmp / "joined.mp4")
        self.assertEqual(lengths, [1.0, 0.5])
        self.assertEqual(self.frames(self.tmp / "joined.mp4"), (12, (64, 96)))
        self.assertFalse((self.tmp / "joined.part.mp4").exists())
        (self.tmp / "not-a-clip.mp4").write_text("text", encoding="utf-8")
        with self.assertRaises(SetError) as e:
            episode.join([a, self.tmp / "not-a-clip.mp4"], self.tmp / "bad.mp4")
        self.assertIn("not-a-clip.mp4", str(e.exception))
        self.assertFalse((self.tmp / "bad.mp4").exists() or (self.tmp / "bad.part.mp4").exists())

    def test_subtitles_follow_the_clips(self):
        from comfyavatar.studio import episode
        self.assertEqual(episode.subtitles(["First.", "", "Third."], [1.0, 2.5, 61.25]),
                         "1\n00:00:00,000 --> 00:00:01,000\nFirst.\n\n2\n00:00:03,500 --> 00:01:04,750\nThird.\n")
        self.assertEqual(episode.subtitles(["", None], [1.0, 1.0]), "")

    def test_the_clips_of_a_story_are_packaged_as_one_episode(self):
        try:
            import av  # noqa: F401
        except ImportError:
            self.skipTest("needs PyAV")
        clips = self.approved_clips()
        folder, meta = package.package(self.studio, "ser", clips["batch"])
        self.assertEqual(meta["platforms"]["patreon"]["files"], ["caption.txt", "checklist.txt", "episode.mp4", "episode.srt"])
        self.assertEqual(meta["platforms"]["youtube"]["files"], ["caption.txt", "checklist.txt", "public.mp4", "public.srt"])
        self.assertEqual(self.frames(folder / "patreon" / "episode.mp4"), (24, (64, 96)))   # all three clips
        self.assertEqual(self.frames(folder / "youtube" / "public.mp4"), (16, (64, 96)))    # scenes 1 and 3 only
        self.assertFalse((folder / "youtube" / "episode.mp4").exists())
        self.assertEqual((folder / "patreon" / "episode.srt").read_text(encoding="utf-8"),
                         "1\n00:00:00,000 --> 00:00:01,000\nFirst.\n\n2\n00:00:02,000 --> 00:00:03,000\nThird.\n")
        self.assertEqual((folder / "youtube" / "public.srt").read_text(encoding="utf-8"),
                         "1\n00:00:00,000 --> 00:00:01,000\nFirst.\n\n2\n00:00:01,000 --> 00:00:02,000\nThird.\n")
        made = {f["file"]: f for f in meta["files"]}
        self.assertEqual((made["episode.mp4"]["seconds"], made["episode.mp4"]["clips"]), (3.0, [1, 2, 3]))
        self.assertEqual((made["public.mp4"]["seconds"], made["public.mp4"]["clips"]), (2.0, [1, 3]))
        self.assertEqual(meta["kind"], "clips")

    def test_loose_clips_of_a_set_are_not_joined(self):
        try:
            import av  # noqa: F401
        except ImportError:
            self.skipTest("needs PyAV")
        clips = self.approved_clips()
        approved = self.studio.stage_dir("approved", "ser", clips["batch"]) / "batch.json"
        record = json.loads(approved.read_text(encoding="utf-8"))
        record["from_kind"] = "set"
        approved.write_text(json.dumps(record), encoding="utf-8")
        folder, meta = package.package(self.studio, "ser", clips["batch"])
        self.assertEqual(meta["platforms"]["patreon"]["files"], ["caption.txt", "checklist.txt", f"{clips['batch']}.zip"])
        self.assertEqual(meta["platforms"]["youtube"]["files"], ["caption.txt", "checklist.txt"])
        self.assertFalse((folder / "episode.mp4").exists())


if __name__ == "__main__":
    unittest.main()
