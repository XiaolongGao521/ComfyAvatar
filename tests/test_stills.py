"""Tests for the persona rules and the stills stage. Run: python -m unittest discover -s tests -t ."""
import argparse
import contextlib
import copy
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from comfyavatar import cli, core, stills

ROOT = core.ROOT
LIBRARY = json.loads((ROOT / "library.json").read_text(encoding="utf-8"))
PERSONA = json.loads((ROOT / "personas" / "example.json").read_text(encoding="utf-8"))
CFG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))


def spec(count=10, looks=None, seed=7, persona=None):
    return {
        "name": "t", "count": count, "seed": seed,
        "persona_data": copy.deepcopy(persona or PERSONA),
        "looks": looks or [{"outfit": "a white knit dress", "place": "living-room"}],
    }


def links_resolve(graph):
    """Every [node, output] link of an API graph points at a node of that graph."""
    return all(v[0] in graph for node in graph.values() for v in node["inputs"].values()
               if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str))


class PersonaRules(unittest.TestCase):
    def test_age_and_description_are_written_out(self):
        text = stills.persona_text(PERSONA)
        self.assertTrue(text.startswith("a 28-year-old Korean woman"))
        self.assertIn("coral lipstick", text)

    def test_body_first_puts_the_figure_ahead_of_the_face(self):
        text = stills.persona_text(dict(PERSONA, body_first=True))
        self.assertTrue(text.startswith("a 28-year-old woman with smooth fair skin"))
        self.assertLess(text.index("tall slim adult figure"), text.index("Korean woman"))
        self.assertIn(". She is a Korean woman", text)
        self.assertEqual(text.count("tall slim adult figure"), 1)
        self.assertIn("coral lipstick", text)
        self.assertNotIn("lips", stills.persona_text(dict(PERSONA, body_first=True), masked=True))
        # without it, the prompt is what it always was
        self.assertEqual(stills.persona_text(PERSONA), stills.persona_text(dict(PERSONA, body_first=False)))
        with self.assertRaises(core.SetError):
            stills.plan_jobs(spec(persona=dict(PERSONA, body_first="yes")), LIBRARY)

    def test_masked_pose_drops_the_lips(self):
        self.assertNotIn("lips", stills.persona_text(PERSONA, masked=True))
        jobs, _ = stills.plan_jobs(spec(count=30, looks=[{"outfit": "a black top", "place": "studio-grey", "pose_ids": ["mask-closeup"]}]), LIBRARY)
        self.assertEqual(len(jobs), 1)
        self.assertNotIn("lipstick", jobs[0]["prompt"])
        self.assertIn("face mask", jobs[0]["prompt"])
        self.assertTrue(jobs[0]["masked"])

    def test_age_below_the_floor_is_refused(self):
        for age in (20, 17, "28", None, True):
            with self.assertRaises(core.SetError, msg=repr(age)):
                stills.plan_jobs(spec(persona=dict(PERSONA, age=age)), LIBRARY)

    def test_persona_must_be_marked_fictional(self):
        for value in (False, None, "yes"):
            with self.assertRaises(core.SetError):
                stills.plan_jobs(spec(persona=dict(PERSONA, fictional=value)), LIBRARY)

    def test_underage_wording_is_refused_everywhere(self):
        with self.assertRaises(core.SetError):
            stills.plan_jobs(spec(persona=dict(PERSONA, face="Korean girl with long hair")), LIBRARY)
        with self.assertRaises(core.SetError):
            stills.plan_jobs(spec(looks=[{"outfit": "a school uniform", "place": "living-room"}]), LIBRARY)
        with self.assertRaises(core.SetError):
            stills.plan_jobs(spec(looks=[{"outfit": "a dress", "place": {"text": "a Teen bedroom"}}]), LIBRARY)
        place = {"text": "a studio", "poses": [{"id": "p", "shot": "Close-up,", "action": "smiles", "motion": "She waves like a schoolgirl."}]}
        with self.assertRaises(core.SetError):
            stills.plan_jobs(spec(looks=[{"outfit": "a dress", "place": place}]), LIBRARY)

    def test_ordinary_words_that_contain_a_blocked_word_pass(self):
        # "kid" in "kidney", "minor" in "minority", "teen" in "eighteenth": only whole words are refused.
        core.check_text("x", "a kidney-shaped pool on the eighteenth floor, a minority report poster")

    def test_a_trained_lora_needs_its_trigger_and_a_plain_file_name(self):
        lora = {"file": "example.safetensors", "strength": 0.9}
        core.validate_persona(dict(PERSONA, lora=lora))
        with self.assertRaises(core.SetError):
            core.validate_persona({k: v for k, v in dict(PERSONA, lora=lora).items() if k != "trigger"})
        for bad in ({"file": "example.ckpt"}, {"file": "..\\x.safetensors"}, {"file": "a.safetensors", "strength": "1"}, "a.safetensors"):
            with self.assertRaises(core.SetError, msg=repr(bad)):
                core.validate_persona(dict(PERSONA, lora=bad))
        with self.assertRaises(core.SetError):
            core.validate_persona(dict(PERSONA, trigger="two words"))


class Planning(unittest.TestCase):
    def test_the_shot_type_leads_every_prompt(self):
        jobs, _ = stills.plan_jobs(spec(count=26), LIBRARY)
        shots = {p["shot"].strip() for p in LIBRARY["poses"] + LIBRARY["places"]["living-room"]["poses"]}
        for j in jobs:
            self.assertTrue(any(j["prompt"].startswith(s) for s in shots), j["prompt"][:80])
            self.assertIn("She wears a white knit dress and ", j["prompt"])
            self.assertTrue(j["prompt"].endswith(LIBRARY["style"]))

    def test_a_look_can_bring_its_own_style(self):
        flash = "Night flash photograph with a film look."
        looks = [{"outfit": "a white knit dress", "place": "living-room"},
                 {"outfit": "a denim mini skirt", "place": "cafe", "style": flash}]
        jobs, _ = stills.plan_jobs(spec(count=4, looks=looks), LIBRARY)
        self.assertEqual([j["prompt"].endswith(flash) for j in jobs], [False, False, True, True])
        self.assertTrue(all(j["prompt"].endswith(LIBRARY["style"]) for j in jobs[:2]))
        with self.assertRaises(core.SetError):  # a style line passes the same word check as the rest
            stills.plan_jobs(spec(count=2, looks=[dict(looks[1], style="Photograph of a schoolgirl.")]), LIBRARY)

    def test_same_seed_same_plan_other_seed_other_order(self):
        a, _ = stills.plan_jobs(spec(count=12, seed=5), LIBRARY)
        b, _ = stills.plan_jobs(spec(count=12, seed=5), LIBRARY)
        c, _ = stills.plan_jobs(spec(count=12, seed=6), LIBRARY)
        self.assertEqual(a, b)
        self.assertNotEqual([j["pose"] for j in a], [j["pose"] for j in c])

    def test_no_pose_repeats_inside_a_look_and_the_count_is_capped(self):
        distinct = len(LIBRARY["poses"]) + len(LIBRARY["places"]["living-room"]["poses"])
        jobs, warnings = stills.plan_jobs(spec(count=distinct + 9), LIBRARY)
        self.assertEqual(len(jobs), distinct)
        self.assertEqual(len({j["pose"] for j in jobs}), distinct)
        self.assertEqual(len(warnings), 1)
        jobs, warnings = stills.plan_jobs(spec(count=distinct + 9), LIBRARY, allow_repeats=True)
        self.assertEqual(len(jobs), distinct + 9)
        self.assertEqual(warnings, [])

    def test_pictures_are_shared_out_across_looks_in_order(self):
        looks = [{"outfit": "a dress", "place": "courtyard"}, {"outfit": "a suit", "place": "office"}, {"outfit": "a coat", "place": "cafe"}]
        jobs, _ = stills.plan_jobs(spec(count=10, looks=looks), LIBRARY)
        self.assertEqual([j["place"] for j in jobs], ["courtyard"] * 4 + ["office"] * 3 + ["cafe"] * 3)
        self.assertEqual([j["index"] for j in jobs], list(range(1, 11)))
        self.assertEqual(len({j["seed"] for j in jobs}), 10)
        self.assertEqual(len({j["name"] for j in jobs}), 10)

    def test_unknown_place_and_empty_set_are_refused(self):
        with self.assertRaises(core.SetError):
            stills.plan_jobs(spec(looks=[{"outfit": "a dress", "place": "moon-base"}]), LIBRARY)
        with self.assertRaises(core.SetError):
            stills.plan_jobs(dict(spec(), looks=[]), LIBRARY)
        with self.assertRaises(core.SetError):
            stills.plan_jobs(spec(count=0), LIBRARY)

    def test_a_job_carries_what_the_later_stages_need(self):
        jobs, _ = stills.plan_jobs(spec(count=3), LIBRARY)
        for j in jobs:
            for key in ("shot", "action", "place_text", "motion", "masked"):
                self.assertIn(key, j)
            self.assertTrue(j["motion"])


class GraphAndResume(unittest.TestCase):
    def test_every_prompt_is_encoded_before_any_sampler_runs(self):
        jobs, _ = stills.plan_jobs(spec(count=5), LIBRARY)
        g = stills.build_graph(jobs, CFG, "sets/t")
        # Walk back from the shared negative: it must reach all five encodes.
        reached, stack = set(), ["neg"]
        while stack:
            node = stack.pop()
            for v in g[node]["inputs"].values():
                if isinstance(v, list) and v[0] not in reached:
                    reached.add(v[0])
                    stack.append(v[0])
        self.assertTrue({f"enc{n}" for n in range(5)} <= reached)
        for n, job in enumerate(jobs):
            ks = g[f"ks{n}"]["inputs"]
            self.assertEqual(ks["negative"], ["neg", 0])
            self.assertEqual(ks["positive"], [f"enc{n}", 0])
            self.assertEqual(ks["seed"], job["seed"])
            self.assertEqual(g[f"enc{n}"]["inputs"]["text"], job["prompt"])
            self.assertEqual(g[f"save{n}"]["inputs"]["filename_prefix"], f"sets/t/{job['name']}")
        self.assertEqual(g["latent"]["inputs"]["width"], CFG["width"])
        self.assertEqual(g["latent"]["inputs"]["height"], CFG["height"])
        self.assertEqual(g["shift"]["inputs"]["model"], ["unet", 0])
        self.assertNotIn("lora", g)
        self.assertTrue(links_resolve(g))

    def test_a_single_picture_graph_is_valid(self):
        jobs, _ = stills.plan_jobs(spec(count=1), LIBRARY)
        g = stills.build_graph(jobs, CFG, "sets/t")
        self.assertEqual(g["neg"]["inputs"]["conditioning"], ["enc0", 0])
        self.assertNotIn("comb1", g)

    def test_a_persona_lora_sits_between_the_model_and_the_sampler_and_names_its_trigger(self):
        persona = dict(PERSONA, lora={"file": "example.safetensors", "strength": 0.8})
        jobs, _ = stills.plan_jobs(spec(count=2, persona=persona), LIBRARY)
        for j in jobs:
            self.assertIn(f"of {PERSONA['trigger']}, a 28-year-old Korean woman", j["prompt"])
        g = stills.build_graph(jobs, CFG, "sets/t", persona["lora"])
        self.assertEqual(g["lora"]["inputs"], {"model": ["unet", 0], "lora_name": "example.safetensors", "strength_model": 0.8})
        self.assertEqual(g["shift"]["inputs"]["model"], ["lora", 0])
        self.assertTrue(links_resolve(g))
        plain, _ = stills.plan_jobs(spec(count=2), LIBRARY)
        self.assertNotIn(PERSONA["trigger"], plain[0]["prompt"])

    def test_body_loras_chain_after_the_persona_lora_and_lead_the_body_with_their_words(self):
        body = [{"file": "waist.safetensors", "strength": 1.2, "trigger": "tinywaist"},
                {"file": "hips.safetensors", "strength": -2}]
        persona = dict(PERSONA, lora={"file": "face.safetensors", "strength": 0.8}, body_loras=body)
        chain = stills.persona_loras(persona)
        self.assertEqual([x["file"] for x in chain], ["face.safetensors", "waist.safetensors", "hips.safetensors"])
        jobs, _ = stills.plan_jobs(spec(count=1, persona=persona), LIBRARY)
        g = stills.build_graph(jobs, CFG, "sets/t", chain)
        self.assertEqual(g["lora"]["inputs"]["model"], ["unet", 0])
        self.assertEqual(g["lora1"]["inputs"], {"model": ["lora", 0], "lora_name": "waist.safetensors", "strength_model": 1.2})
        self.assertEqual(g["lora2"]["inputs"], {"model": ["lora1", 0], "lora_name": "hips.safetensors", "strength_model": -2})
        self.assertEqual(g["shift"]["inputs"]["model"], ["lora2", 0])
        self.assertTrue(links_resolve(g))
        # without a trained LoRA the first body LoRA takes the model straight from the loader
        g = stills.build_graph(jobs, CFG, "sets/t", stills.persona_loras(dict(PERSONA, body_loras=body)))
        self.assertEqual(g["lora"]["inputs"]["lora_name"], "waist.safetensors")
        self.assertEqual(g["lora"]["inputs"]["model"], ["unet", 0])
        # the trigger opens the body text, in both orders
        for first in (False, True):
            text = stills.persona_text(dict(PERSONA, body_loras=body, body_first=first))
            self.assertIn("tinywaist, " + PERSONA["body"].strip(), text)
            self.assertEqual(text.count("tinywaist"), 1)
        self.assertEqual(stills.persona_loras(PERSONA), [])

    def test_body_loras_are_checked(self):
        good = {"file": "waist.safetensors", "strength": 1.0}
        core.validate_persona(dict(PERSONA, body_loras=[good]))
        core.validate_persona(dict(PERSONA, body_loras=[dict(good, file="sliders/Z-Hip-Slider.safetensors")]))
        for bad in ([], [good] * 5, good, [{"file": "../x.ckpt"}], [dict(good, strength=9)], [dict(good, strength=True)],
                    [dict(good, trigger="two words")], [dict(good, trigger="schoolgirl")],
                    [dict(good, file="../x.safetensors")], [dict(good, file="a/../../x.safetensors")],
                    [dict(good, file="/x.safetensors")], [dict(good, file="./x.safetensors")],
                    [dict(good, file="C:/x.safetensors")], [dict(good, file="a\\x.safetensors")]):
            with self.assertRaises(core.SetError, msg=repr(bad)):
                core.validate_persona(dict(PERSONA, body_loras=bad))
        with self.assertRaises(core.SetError):
            core.validate_persona(dict(PERSONA, lora={"file": "../face.safetensors"}, trigger="facex"))

    def test_a_body_lora_comfyui_does_not_have_is_left_out(self):
        waist = {"file": "waist.safetensors", "strength": -1.5, "trigger": "tinywaist"}
        hip = {"file": "hip.safetensors", "strength": 1.5}
        persona = dict(PERSONA, body_loras=[waist, hip])
        same, gone = stills.without_missing_body_loras(persona, ["hip.safetensors", "waist.safetensors"])
        self.assertIs(same, persona)
        self.assertEqual(gone, [])
        fewer, gone = stills.without_missing_body_loras(persona, ["hip.safetensors"])
        self.assertEqual(gone, ["waist.safetensors"])
        self.assertEqual(fewer["body_loras"], [hip])
        self.assertNotIn("tinywaist", stills.persona_text(fewer))  # its trigger goes too
        self.assertEqual(persona["body_loras"], [waist, hip])  # the persona itself is not changed
        none, gone = stills.without_missing_body_loras(persona, [])
        self.assertNotIn("body_loras", none)
        self.assertEqual(len(gone), 2)
        nested = dict(PERSONA, body_loras=[dict(hip, file="sliders/hip.safetensors")])
        self.assertEqual(stills.without_missing_body_loras(nested, ["sliders\\hip.safetensors"])[1], [])

    def run_test_picture(self, have):
        """cmd_run on sets/first-picture.json against a stand-in ComfyUI that lists the LoRAs in have."""
        used = []

        class FakeServer:
            def __init__(self, *a, **k):
                self.url = "http://127.0.0.1:9"

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        def fake_chunk(server, group, cfg, prefix, set_dir, times, loras=None):
            used.append([lo["file"] for lo in loras or []])
            for j in group:
                (Path(set_dir) / f"{j['name']}_00001_.png").write_bytes(b"x")

        with tempfile.TemporaryDirectory() as d:
            cfg = dict(core.load_config(ROOT / "config.json"), comfy_dir=d, output_dir=d)
            args = argparse.Namespace(config=None, set_file=str(ROOT / "sets" / "first-picture.json"), count=None,
                                      allow_repeats=False, url=None, keep_server=False, again=False, chunk=None, no_sheet=True)
            out = io.StringIO()
            with mock.patch.object(cli, "load_config", lambda path=None: cfg), mock.patch.object(cli, "Server", FakeServer), \
                    mock.patch.object(cli, "installed", lambda url, node, field: have), \
                    mock.patch.object(stills, "run_chunk", fake_chunk), contextlib.redirect_stdout(out):
                cli.cmd_run(args)
            manifest = json.loads((Path(d) / "sets" / "first-picture" / "manifest.json").read_text(encoding="utf-8"))
        return used, out.getvalue(), [b["file"] for b in manifest.get("body_loras") or []]

    def test_the_test_picture_is_made_without_a_slider_that_is_not_installed(self):
        sliders = ["adazwsr_v1_110.safetensors", "bust_slider.safetensors", "Z-Hip-Slider.safetensors"]
        used, text, recorded = self.run_test_picture(sliders)
        self.assertEqual(used, [sliders])
        self.assertNotIn("not installed", text)
        used, text, recorded = self.run_test_picture(sliders[1:])
        self.assertEqual(used, [sliders[1:]])
        self.assertEqual(recorded, sliders[1:])  # the manifest says what the pictures were made with
        self.assertIn("adazwsr_v1_110.safetensors is not installed", text)

    def test_a_rerun_skips_the_pictures_that_exist(self):
        jobs, _ = stills.plan_jobs(spec(count=4), LIBRARY)
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(len(stills.pending_jobs(d, jobs)), 4)
            (Path(d) / f"{jobs[1]['name']}_00001_.png").write_bytes(b"x")
            (Path(d) / f"{jobs[3]['name']}_00001_.png").write_bytes(b"x")
            self.assertEqual([j["name"] for j in stills.pending_jobs(d, jobs)], [jobs[0]["name"], jobs[2]["name"]])

    def test_chunks_cover_everything_once(self):
        self.assertEqual(core.chunks(list(range(7)), 3), [[0, 1, 2], [3, 4, 5], [6]])
        self.assertEqual(core.chunks([], 3), [])

    def test_the_manifest_round_trips_and_an_old_one_is_refused(self):
        jobs, _ = stills.plan_jobs(spec(count=3), LIBRARY)
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(core.SetError):
                stills.read_manifest(d)
            (Path(d) / f"{jobs[0]['name']}_00001_.png").write_bytes(b"x")
            stills.write_manifest(d, dict(spec(), persona="personas/example.json"), CFG, jobs, {jobs[0]["name"]: 20.5})
            rows = stills.read_manifest(d)
            self.assertEqual([r["name"] for r in rows], [j["name"] for j in jobs])
            self.assertEqual(rows[0]["file"], f"{jobs[0]['name']}_00001_.png")
            self.assertIsNone(rows[1]["file"])
            old = {"pictures": [{"index": 1, "name": "001-spin", "pose": "spin", "prompt": "x"}]}
            (Path(d) / "manifest.json").write_text(json.dumps(old), encoding="utf-8")
            with self.assertRaises(core.SetError):
                stills.read_manifest(d)


class Profiles(unittest.TestCase):
    """The stills can be made with more than one model: Z-Image, or a profile under "stills.profiles"."""

    MOSS = dict(CFG, stills=dict(CFG["stills"], profile="moody-moss"))

    def test_the_default_is_z_image_and_the_config_picks_another(self):
        self.assertEqual(stills.model_of(CFG)["profile"], "z-image")
        self.assertEqual(stills.model_of(CFG)["unet"], CFG["model"]["unet"])
        m = stills.model_of(self.MOSS)
        self.assertEqual((m["profile"], m["base"], m["latent"], m["clip_type"]), ("moody-moss", "moss-image", "EmptyFlux2LatentImage", "moss_image"))
        self.assertEqual(stills.model_of(self.MOSS, "z-image")["unet"], CFG["model"]["unet"])

    def test_a_profile_that_is_unknown_or_incomplete_is_refused(self):
        with self.assertRaisesRegex(core.SetError, "not in the config"):
            stills.model_of(CFG, "nothing")
        whole = CFG["stills"]["profiles"]["moody-moss"]
        for broken, why in (({k: v for k, v in whole.items() if k != "vae"}, "lacks: vae"), (dict(whole, base="sdxl"), '"base"')):
            cfg = dict(CFG, stills={"profile": "x", "profiles": {"x": broken}})
            with self.assertRaisesRegex(core.SetError, why):
                stills.model_of(cfg)

    def test_above_cfg_1_the_negative_is_its_own_text_and_still_waits_for_every_prompt(self):
        for count in (1, 3):
            jobs, _ = stills.plan_jobs(spec(count=count, persona=stills.for_base(PERSONA, "moss-image")[0]), LIBRARY)
            g = stills.build_graph(jobs, self.MOSS, "sets/t")
            self.assertTrue(links_resolve(g))
            self.assertEqual(g["latent"]["class_type"], "EmptyFlux2LatentImage")
            self.assertEqual(g["clip"]["inputs"]["type"], "moss_image")
            waits, node = set(), "neg"
            while node != "negtext":  # back along the negative: one prompt per step, then the negative text
                step = g[node]
                self.assertEqual((step["class_type"], step["inputs"]["conditioning_to_strength"]), ("ConditioningAverage", 1.0))
                waits.add(step["inputs"]["conditioning_from"][0])
                node = step["inputs"]["conditioning_to"][0]
            self.assertEqual(waits, {f"enc{n}" for n in range(count)})
            self.assertEqual(g["negtext"]["inputs"]["text"], stills.model_of(self.MOSS)["negative"])
            self.assertEqual({g[f"ks{n}"]["inputs"]["negative"][0] for n in range(count)}, {"neg"})
            self.assertEqual((g["ks0"]["inputs"]["steps"], g["ks0"]["inputs"]["cfg"]), (25, 3))

    def test_a_lora_stays_with_the_model_family_it_was_trained_on(self):
        persona = dict(PERSONA, lora={"file": "face.safetensors", "strength": 1.0}, trigger="lnxia", body_loras=[
            {"file": "waist.safetensors", "strength": 1.0}, {"file": "moss-hips.safetensors", "strength": 1.0, "base": "moss-image"}])
        same, gone = stills.for_base(persona, "z-image")
        self.assertEqual((same["lora"]["file"], gone), ("face.safetensors", ["moss-hips.safetensors"]))
        other, gone = stills.for_base(persona, "moss-image")
        self.assertNotIn("lora", other)
        self.assertEqual([b["file"] for b in other["body_loras"]], ["moss-hips.safetensors"])
        self.assertEqual(gone, ["face.safetensors", "waist.safetensors"])
        self.assertIn("lora", persona)  # the caller's own stays whole
        with self.assertRaisesRegex(core.SetError, '"base"'):
            core.validate_persona(dict(persona, lora={"file": "face.safetensors", "strength": 1.0, "base": "sdxl"}))

    def test_a_set_folder_says_which_model_made_it(self):
        jobs, _ = stills.plan_jobs(spec(count=1), LIBRARY)
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(stills.made_with(d))
            stills.write_manifest(d, dict(spec(), persona="personas/example.json"), self.MOSS, jobs, {})
            self.assertEqual(stills.made_with(d), ("moody-moss", self.MOSS["stills"]["profiles"]["moody-moss"]["unet"]))
            (Path(d) / "manifest.json").write_text(json.dumps({"model": CFG["model"]}), encoding="utf-8")
            self.assertEqual(stills.made_with(d), ("z-image", CFG["model"]["unet"]))  # from before there were profiles

    def test_one_set_is_not_made_with_two_models(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = dict(CFG, output_dir=d)
            folder = Path(d) / "sets" / "knit-living-room"
            folder.mkdir(parents=True)
            jobs, _ = stills.plan_jobs(spec(count=1), LIBRARY)
            stills.write_manifest(folder, dict(spec(), persona="personas/example.json"), cfg, jobs, {})
            (folder / f"{jobs[0]['name']}_00001_.png").write_bytes(b"png")
            with mock.patch.object(cli, "load_config", return_value=cfg), \
                    mock.patch.object(cli.sys, "stdin", None), \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err:
                code = cli.main(["run", str(ROOT / "sets" / "knit-living-room.json"), "--count", "2", "--profile", "moody-moss"])
            self.assertEqual(code, 1)
            self.assertIn("--again", err.getvalue())
            self.assertEqual(len(list(folder.glob("*.png"))), 1)

    def test_an_old_comfyui_is_told_what_it_lacks(self):
        nodes = set(cli.NODES["stills"]) | {"EmptySD3LatentImage"}
        self.assertEqual(cli.update_needed(CFG, "stills z-image", nodes, ["lumina2"]), [])
        self.assertEqual(cli.update_needed(CFG, "stills moody-moss", nodes, ["lumina2"]),
                         ["no node EmptyFlux2LatentImage", "no text encoder type moss_image"])

    def test_the_comfyui_workflow_matches_the_profile(self):
        flow = json.loads((ROOT / "workflows" / "moody-moss-mix.json").read_text(encoding="utf-8"))
        m = CFG["stills"]["profiles"]["moody-moss"]
        values = {n["type"]: n.get("widgets_values") for n in flow["nodes"]}
        self.assertEqual(values["UNETLoader"][0], m["unet"])
        self.assertEqual(values["CLIPLoader"][:2], [m["clip"], m["clip_type"]])
        self.assertEqual(values["VAELoader"][0], m["vae"])
        self.assertEqual(values["ModelSamplingAuraFlow"][0], m["shift"])
        self.assertIn(m["latent"], values)
        for wanted in (m["steps"], m["cfg"], m["sampler"], m["scheduler"]):
            self.assertIn(wanted, values["KSampler"])


class Jobs(unittest.TestCase):
    """Waiting on a ComfyUI job, with the server's answers faked."""

    def test_comfyui_errors_read_as_the_node_and_its_message(self):
        messages = [["execution_start", {}], ["execution_error", {"node_type": "VAELoader",
                                                                  "exception_message": "Error while deserializing header: header too large\n",
                                                                  "traceback": ["long"]}]]
        self.assertEqual(core.failure_text(messages), "VAELoader stopped: Error while deserializing header: header too large")
        self.assertIn("execution_interrupted", core.failure_text([["execution_interrupted", {}]]))

    def wait(self, answers, problem=None):
        answers = iter(answers)
        with mock.patch.object(core, "call", lambda url, path, **kw: next(answers)):
            return core.wait_prompt("http://x", "p1", poll=0, problem=problem)

    def test_a_finished_job_returns_and_a_failed_one_is_refused(self):
        done = {"p1": {"status": {"status_str": "success"}, "outputs": {"save": {}}}}
        self.assertEqual(self.wait([{}, {}, done]), done["p1"])
        failed = {"p1": {"status": {"status_str": "error", "messages": [["execution_error", {"exception_message": "boom"}]]}}}
        with self.assertRaises(core.SetError) as caught:
            self.wait([{}, failed])
        self.assertIn("boom", str(caught.exception))

    def test_a_job_comfyui_dropped_after_an_error_is_refused_instead_of_waited_on_forever(self):
        with self.assertRaises(core.SetError) as caught:
            self.wait([{}] * 50, problem=lambda: "Allocation on device 0 would exceed allowed memory. (out of memory)")
        self.assertIn("out of memory", str(caught.exception))
        # An error that the history then reports is told the usual way, with ComfyUI's own message.
        failed = {"p1": {"status": {"status_str": "error", "messages": [["execution_error", {"exception_message": "bad size"}]]}}}
        with self.assertRaises(core.SetError) as caught:
            self.wait([{}, failed], problem=lambda: "bad size")
        self.assertIn("job failed", str(caught.exception))

    def test_the_log_of_a_started_comfyui_is_read_for_errors_after_the_job_began(self):
        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "comfyui.log"
            log.write_text("\x1b[31m[ERROR]\x1b[0m !!! Exception during processing !!! an older job\n", encoding="utf-8")
            server = core.Server(dict(CFG), log_path=log)
            self.assertIsNone(server.log_mark())  # a server this run did not start has no log to read
            self.assertIsNone(server.log_problem(None))
            server.proc = object()
            mark = server.log_mark()
            self.assertIsNone(server.log_problem(mark))
            with open(log, "a", encoding="utf-8") as f:
                f.write("Training LoRA:   0%|\n\x1b[1m\x1b[31m[ERROR]\x1b[0m !!! Exception during processing !!! Allocation on device 0 (out of memory)\n\x1b[31m[ERROR]\x1b[0m Traceback\n")
            self.assertEqual(server.log_problem(mark), "Allocation on device 0 (out of memory)")


class ConfigAndShippedFiles(unittest.TestCase):
    def test_a_local_config_overrides_key_by_key(self):
        merged = core.merge({"comfy_dir": "a", "model": {"unet": "x", "steps": 8}, "port": 1}, {"comfy_dir": "b", "model": {"steps": 9}})
        self.assertEqual(merged, {"comfy_dir": "b", "model": {"unet": "x", "steps": 9}, "port": 1})

    def test_extra_comfyui_flags_come_from_the_config(self):
        cfg = dict(CFG, python="py.exe", port=8200)
        self.assertEqual(core.server_command(cfg), ["py.exe", "main.py", "--listen", "127.0.0.1", "--port", "8200"])
        self.assertEqual(core.server_command(dict(cfg, comfy_args=["--disable-dynamic-vram"]))[-1], "--disable-dynamic-vram")
        with self.assertRaises(core.SetError):
            core.server_command(dict(cfg, comfy_args="--lowvram"))

    def test_a_word_the_console_cannot_show_does_not_stop_the_tool(self):
        """On a Windows console (cp1252) "áo yếm" used to raise UnicodeEncodeError and stop avatar.py."""
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "accents.json"
            path.write_text(json.dumps({
                "persona": "personas/demo.json", "count": 1, "seed": 1,
                "looks": [{"outfit": "a red silk áo yếm with a black silk skirt", "place": "beach"}],
            }, ensure_ascii=False), encoding="utf-8")
            env = dict(os.environ, PYTHONIOENCODING="cp1252", PYTHONUTF8="0")
            done = subprocess.run([sys.executable, str(ROOT / "avatar.py"), "plan", str(path)], cwd=ROOT, env=env,
                                  capture_output=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr.decode("cp1252", "replace")[-500:])
        self.assertIn("a red silk ".encode() + "áo y?m".encode("cp1252"), done.stdout)

    def test_every_shipped_set_plans_cleanly(self):
        """Each set gives its count of distinct poses without --allow-repeats (the menu does not pass it),
        and its persona is fictional and passes the rules."""
        paths = sorted((ROOT / "sets").glob("*.json"))
        self.assertGreaterEqual(len(paths), 8)
        for path in paths:
            s = core.load_set(path)
            self.assertTrue(s["persona_data"].get("fictional"), path.name)
            jobs, warnings = stills.plan_jobs(s, LIBRARY)
            self.assertEqual(len(jobs), s["count"], path.name)
            self.assertEqual(warnings, [], path.name)
            self.assertEqual(len({j["prompt"] for j in jobs}), len(jobs), path.name)  # no repeated prompt

    def test_the_look_sets_and_test_picture_place_both_hands(self):
        """A hand the prompt leaves loose is where an extra hand tends to appear. Close-ups are left out:
        naming hands there pulls one into the frame."""
        names = ["first-picture"] + [p.stem for p in sorted((ROOT / "sets").glob("look-*.json"))]
        for name in names:
            jobs, _ = stills.plan_jobs(core.load_set(ROOT / "sets" / f"{name}.json"), LIBRARY)
            for j in jobs:
                if j["shot"].startswith("Close-up"):
                    continue
                words = re.findall(r"\b(hands?|arms?)\b", j["action"])
                both = any(w.endswith("s") for w in words) or len(words) >= 2
                self.assertTrue(both, f"{name} {j['pose']}: {j['action']}")

    def test_the_looks_share_the_test_persona_body_and_sliders(self):
        demo = json.loads((ROOT / "personas" / "demo.json").read_text(encoding="utf-8"))
        for name in ("look-korean", "look-japanese", "look-taiwanese", "look-vietnamese"):
            p = json.loads((ROOT / "personas" / f"{name}.json").read_text(encoding="utf-8"))
            self.assertEqual(p["name"], name)
            self.assertEqual(p["body_loras"], demo["body_loras"], name)
            self.assertTrue(p["body"].endswith(demo["body"].split(", ", 2)[2]), name)  # same figure, own skin
            self.assertGreaterEqual(p["age"], 21, name)

    def test_pose_ids_are_unique_within_each_place(self):
        generic = [p["id"] for p in LIBRARY["poses"]]
        self.assertEqual(len(generic), len(set(generic)))
        for key, place in LIBRARY["places"].items():
            ids = generic + [p["id"] for p in place.get("poses", [])]
            self.assertEqual(len(ids), len(set(ids)), key)

    def test_the_plan_command_prints_and_a_refusal_returns_1(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["plan", str(ROOT / "sets" / "knit-living-room.json"), "--count", "2"]), 0)
        self.assertIn("2 pictures for set", out.getvalue())
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(cli.main(["plan", str(ROOT / "sets" / "nothing-here.json")]), 1)
        self.assertIn("refused:", err.getvalue())

    def test_check_knows_the_files_of_every_stage(self):
        files = cli.stage_files(CFG)
        self.assertEqual(set(files), {"stills z-image", "stills moody-moss", "video wan22-14b-fast", "video wan22-14b", "video wan22-5b", "train"})
        self.assertEqual(len(files["video wan22-14b-fast"]), 6)
        self.assertEqual(len(files["video wan22-14b"]), 4)
        for stage, pairs in files.items():
            self.assertIn(stage.split()[0], cli.NODES)
            for kind, name in pairs:
                self.assertIn(kind, cli.LOADERS)
                self.assertIn(name, cli.SOURCES, name)
        have = {"unet": [CFG["model"]["unet"]], "clip": [CFG["model"]["clip"]], "vae": [], "lora": None}
        self.assertEqual(cli.missing_files(files["stills z-image"], have), [("vae", CFG["model"]["vae"])])


if __name__ == "__main__":
    unittest.main()
