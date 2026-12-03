"""Tests for the video stage. Run: python -m unittest discover -s tests -t ."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from comfyavatar import core, video
from tests.test_stills import CFG, LIBRARY, links_resolve

try:
    import av
except ImportError:
    av = None


def rows(n=6):
    poses = ["stand-front", "walk-toward", "spin", "closeup-front", "kneel", "hair-tie", "crouch", "look-down"]
    return [{"index": i + 1, "name": f"{i + 1:03d}-{poses[i]}", "pose": poses[i], "seed": 100 + i,
             "motion": f"She moves in way {i}; the camera stays still.", "file": f"{i + 1:03d}-{poses[i]}_00001_.png"}
            for i in range(n)]


def with_pictures(d, some):
    for r in some:
        (Path(d) / r["file"]).write_bytes(b"x")


class Profiles(unittest.TestCase):
    def test_frame_counts_follow_the_models_4k_plus_1_rule(self):
        self.assertEqual(video.frames_for(5, 16), 81)
        self.assertEqual(video.frames_for(5, 24), 121)
        self.assertEqual(video.frames_for(3, 16), 49)
        self.assertEqual(video.frames_for(3.5, 16), 57)
        self.assertEqual(video.frames_for(0.1, 16), 5)

    def test_every_shipped_profile_is_valid_and_keeps_the_pictures_shape(self):
        for name in CFG["video"]["profiles"]:
            p = video.profile_of(CFG, name)
            self.assertEqual(p["frames"] % 4, 1, name)
            self.assertTrue(p["negative"], name)
            self.assertAlmostEqual(p["width"] / p["height"], CFG["width"] / CFG["height"], places=3, msg=name)
        self.assertEqual(video.profile_of(CFG)["name"], CFG["video"]["profile"])

    def test_a_bad_profile_is_refused(self):
        def cfg_with(**change):
            cfg = copy.deepcopy(CFG)
            cfg["video"]["profiles"]["wan22-14b-fast"].update(change)
            return cfg
        for change in ({"width": 650}, {"kind": "other"}, {"split_step": 4}, {"split_step": 0}, {"lora_low": ""}):
            with self.assertRaises(core.SetError, msg=repr(change)):
                video.profile_of(cfg_with(**change), "wan22-14b-fast")
        with self.assertRaises(core.SetError):
            video.profile_of(CFG, "no-such-profile")
        cfg = copy.deepcopy(CFG)
        cfg["video"]["profiles"]["wan22-5b"]["width"] = 720  # a multiple of 16 but not of 32
        with self.assertRaises(core.SetError):
            video.profile_of(cfg, "wan22-5b")
        del cfg["video"]["profiles"]["wan22-14b"]["unet_low"]
        with self.assertRaises(core.SetError):
            video.profile_of(cfg, "wan22-14b")


class Motion(unittest.TestCase):
    def test_every_shipped_pose_says_how_it_moves(self):
        poses = LIBRARY["poses"] + [p for place in LIBRARY["places"].values() for p in place["poses"]]
        for p in poses:
            self.assertTrue(p.get("motion", "").strip(), p["id"])
            self.assertIn("camera", p["motion"], p["id"])
        self.assertTrue(LIBRARY["motion_default"])

    def test_the_prompt_is_the_motion_then_the_shared_style(self):
        text = video.motion_prompt({"pose": "p", "motion": "She waves."}, LIBRARY)
        self.assertEqual(text, "She waves. " + LIBRARY["motion_style"])
        self.assertTrue(video.motion_prompt({"pose": "p", "motion": ""}, LIBRARY).startswith(LIBRARY["motion_default"]))
        with self.assertRaises(core.SetError):
            video.motion_prompt({"pose": "p", "motion": ""}, {})
        with self.assertRaises(core.SetError):
            video.motion_prompt({"pose": "p", "motion": "A teen waves."}, LIBRARY)


class Picking(unittest.TestCase):
    def test_only_finished_pictures_become_clips(self):
        all_rows = rows(6)
        with tempfile.TemporaryDirectory() as d:
            with_pictures(d, all_rows[:4])
            self.assertEqual([r["index"] for r in video.pick_clips(all_rows, d)], [1, 2, 3, 4])

    def test_clips_are_spread_evenly_and_never_repeat(self):
        all_rows = rows(8)
        with tempfile.TemporaryDirectory() as d:
            with_pictures(d, all_rows)
            self.assertEqual([r["index"] for r in video.pick_clips(all_rows, d, count=4)], [1, 3, 5, 7])
            self.assertEqual([r["index"] for r in video.pick_clips(all_rows, d, count=3)], [1, 3, 6])
            self.assertEqual(len(video.pick_clips(all_rows, d, count=20)), 8)

    def test_only_takes_numbers_names_and_pose_ids(self):
        all_rows = rows(6)
        with tempfile.TemporaryDirectory() as d:
            with_pictures(d, all_rows)
            picked = video.pick_clips(all_rows, d, only="2, 004-closeup-front,kneel")
            self.assertEqual([r["index"] for r in picked], [2, 4, 5])
            with self.assertRaises(core.SetError):
                video.pick_clips(all_rows, d, only="2,99")

    def test_a_finished_clip_is_found_again(self):
        row = rows(1)[0]
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(video.clip_of(d, row))
            (Path(d) / "clips").mkdir()
            (Path(d) / "clips" / f"{row['name']}_00001_.mp4").write_bytes(b"x")
            self.assertEqual(video.clip_of(d, row).name, f"{row['name']}_00001_.mp4")


class Graphs(unittest.TestCase):
    def graph(self, profile_name):
        p = video.profile_of(CFG, profile_name)
        row = rows(1)[0]
        return p, row, video.clip_graph(row, "sets/t/001-stand-front_00001_.png [output]", "She waves.", p, "sets/t/clips/001-stand-front")

    def test_the_fast_14b_graph_splits_the_steps_between_two_models(self):
        p, row, g = self.graph("wan22-14b-fast")
        self.assertTrue(links_resolve(g))
        high, low = g["ks_high"]["inputs"], g["ks_low"]["inputs"]
        self.assertEqual((high["start_at_step"], high["end_at_step"]), (0, 2))
        self.assertEqual((high["add_noise"], high["return_with_leftover_noise"]), ("enable", "enable"))
        self.assertEqual(high["noise_seed"], row["seed"])
        self.assertEqual(low["start_at_step"], 2)
        self.assertGreaterEqual(low["end_at_step"], p["steps"])
        self.assertEqual((low["add_noise"], low["return_with_leftover_noise"]), ("disable", "disable"))
        self.assertEqual(low["latent_image"], ["ks_high", 0])
        for part in ("high", "low"):
            self.assertEqual(g[f"ks_{part}"]["inputs"]["model"], [f"shift_{part}", 0])
            self.assertEqual(g[f"shift_{part}"]["inputs"]["model"], [f"lora_{part}", 0])
            self.assertEqual(g[f"lora_{part}"]["inputs"]["model"], [f"unet_{part}", 0])
            self.assertEqual(g[f"lora_{part}"]["inputs"]["lora_name"], p[f"lora_{part}"])
            self.assertEqual(g[f"unet_{part}"]["inputs"]["unet_name"], p[f"unet_{part}"])
            self.assertEqual((g[f"ks_{part}"]["inputs"]["steps"], g[f"ks_{part}"]["inputs"]["cfg"]), (4, 1))
            # Both samplers take the conditioning that carries the start picture.
            self.assertEqual(g[f"ks_{part}"]["inputs"]["positive"], ["i2v", 0])
            self.assertEqual(g[f"ks_{part}"]["inputs"]["negative"], ["i2v", 1])

    def test_the_clip_starts_on_the_still_and_is_saved_under_the_set(self):
        p, row, g = self.graph("wan22-14b-fast")
        self.assertEqual(g["image"]["inputs"]["image"], "sets/t/001-stand-front_00001_.png [output]")
        i2v = g["i2v"]["inputs"]
        self.assertEqual(i2v["start_image"], ["image", 0])
        self.assertEqual((i2v["width"], i2v["height"], i2v["length"]), (640, 960, 81))
        self.assertEqual(g["pos"]["inputs"]["text"], "She waves.")
        self.assertEqual(g["neg"]["inputs"]["text"], p["negative"])
        self.assertEqual(g["clip"]["inputs"]["type"], "wan")
        self.assertEqual(g["dec"]["inputs"]["samples"], ["ks_low", 0])
        self.assertEqual(g["video"]["inputs"], {"images": ["dec", 0], "fps": 16})
        self.assertEqual(g["save"]["inputs"]["filename_prefix"], "sets/t/clips/001-stand-front")

    def test_the_full_14b_graph_has_no_speed_lora(self):
        p, _, g = self.graph("wan22-14b")
        self.assertTrue(links_resolve(g))
        self.assertNotIn("lora_high", g)
        self.assertNotIn("lora_low", g)
        self.assertEqual(g["shift_high"]["inputs"]["model"], ["unet_high", 0])
        self.assertEqual((g["ks_high"]["inputs"]["steps"], g["ks_high"]["inputs"]["end_at_step"], g["ks_high"]["inputs"]["cfg"]), (20, 10, 3.5))

    def test_the_5b_graph_uses_one_model_and_its_own_latent_node(self):
        p, row, g = self.graph("wan22-5b")
        self.assertTrue(links_resolve(g))
        self.assertEqual(g["i2v"]["class_type"], "Wan22ImageToVideoLatent")
        self.assertEqual(g["i2v"]["inputs"]["length"], 121)
        ks = g["ks"]["inputs"]
        self.assertEqual((ks["positive"], ks["negative"], ks["latent_image"]), (["pos", 0], ["neg", 0], ["i2v", 0]))
        self.assertEqual((ks["seed"], ks["steps"], ks["cfg"], ks["sampler_name"]), (row["seed"], 20, 5, "uni_pc"))
        self.assertEqual(g["video"]["inputs"]["fps"], 24)


def tiny_clip(path, frames, shade, size=(64, 96), fps=16):
    with av.open(str(path), "w") as out:
        stream = out.add_stream("libx264", rate=fps)
        stream.width, stream.height, stream.pix_fmt = size[0], size[1], "yuv420p"
        for _ in range(frames):
            frame = av.VideoFrame(size[0], size[1], "rgb24")
            frame.planes[0].update(bytes([shade]) * (frame.planes[0].line_size * size[1]))
            out.mux(stream.encode(frame))
        out.mux(stream.encode(None))


@unittest.skipIf(av is None, "PyAV is not installed (ComfyUI's Python has it)")
class Joining(unittest.TestCase):
    def test_clips_join_in_order_into_one_video(self):
        with tempfile.TemporaryDirectory() as d:
            a, b, c = Path(d) / "a.mp4", Path(d) / "b.mp4", Path(d) / "c.mp4"
            tiny_clip(a, 5, 20)
            tiny_clip(b, 7, 128)
            tiny_clip(c, 4, 235, size=(32, 48))  # another size is scaled to the first clip's
            out = Path(d) / "joined.mp4"
            frames, seconds = video.join_clips([a, b, c], out)
            self.assertEqual(frames, 16)
            self.assertAlmostEqual(seconds, 1.0)
            self.assertFalse((Path(d) / "joined.part.mp4").exists())
            with av.open(str(out)) as joined:
                stream = joined.streams.video[0]
                self.assertEqual((stream.codec_context.width, stream.codec_context.height), (64, 96))
                self.assertEqual(stream.codec_context.name, "h264")
                levels = [int(f.to_ndarray(format="gray").mean()) for f in joined.decode(video=0)]
            self.assertEqual(len(levels), 16)
            # dark clip, then mid, then bright: the order is kept
            self.assertTrue(max(levels[:5]) < min(levels[5:12]) <= max(levels[5:12]) < min(levels[12:]), levels)

    def test_nothing_to_join_is_refused(self):
        with self.assertRaises(core.SetError):
            video.join_clips([], "x.mp4")


class Manifest(unittest.TestCase):
    def test_the_video_manifest_lists_the_clips_without_the_negative_prompt(self):
        chosen = rows(2)
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "clips").mkdir()
            (Path(d) / "clips" / f"{chosen[0]['name']}_00001_.mp4").write_bytes(b"x")
            video.write_manifest(d, "t", video.profile_of(CFG), chosen, {chosen[0]["name"]: 300.0})
            data = json.loads((Path(d) / "video.json").read_text(encoding="utf-8"))
        self.assertEqual([c["clip"] for c in data["clips"]], [f"{chosen[0]['name']}_00001_.mp4", None])
        self.assertEqual(data["clips"][0]["seconds_to_make"], 300.0)
        self.assertNotIn("negative", data["profile"])
        self.assertEqual(data["profile"]["frames"], 81)


if __name__ == "__main__":
    unittest.main()
