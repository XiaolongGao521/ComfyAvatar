"""Tests for the character LoRA stage. Run: python -m unittest discover -s tests -t ."""
import copy
import json
import os
import tempfile
import unittest
from pathlib import Path

from comfyavatar import core, lora, stills
from tests.test_stills import CFG, LIBRARY, PERSONA, links_resolve, spec

try:
    from PIL import Image
except ImportError:
    Image = None

# The inputs ComfyUI 0.46's Train LoRA node requires (read from its /object_info).
TRAIN_INPUTS = {
    "model", "latents", "positive", "batch_size", "grad_accumulation_steps", "steps", "learning_rate", "rank",
    "optimizer", "loss_function", "seed", "training_dtype", "lora_dtype", "quantized_backward", "algorithm",
    "gradient_checkpointing", "checkpoint_depth", "offloading", "existing_lora", "bucket_mode", "bypass_mode",
}


def cfg_in(d):
    return dict(copy.deepcopy(CFG), input_dir=str(Path(d) / "input"), output_dir=str(Path(d) / "output"), loras_dir=str(Path(d) / "loras"))


def finished_set(d, name, count, looks=None, size=(100, 150)):
    """A set folder with pictures, as a run leaves it. Returns the dataset source triple."""
    jobs, _ = stills.plan_jobs(dict(spec(count=count, looks=looks), name=name), LIBRARY)
    set_dir = Path(d) / "output" / "sets" / name
    set_dir.mkdir(parents=True)
    for j in jobs:
        Image.new("RGB", size, (200, 180, 160)).save(set_dir / f"{j['name']}_00001_.png")
    return name, set_dir, jobs


class Captions(unittest.TestCase):
    def test_a_caption_names_the_trigger_and_what_changes_but_not_the_face(self):
        jobs, _ = stills.plan_jobs(spec(count=4), LIBRARY)
        for j in jobs:
            text = lora.caption_for(j, "exmpl7x")
            self.assertIn("of exmpl7x, a woman.", text)
            self.assertIn("She wears a white knit dress and " + j["action"], text)
            self.assertTrue(text.startswith(j["shot"]))
            self.assertIn(j["place_text"], text)
            for face_word in ("cheekbones", "black hair", "lipstick", "28-year-old", "Korean", "Glossy magazine"):
                self.assertNotIn(face_word, text)


@unittest.skipIf(Image is None, "Pillow is not installed (ComfyUI's Python has it)")
class Dataset(unittest.TestCase):
    def test_export_writes_a_resized_picture_and_a_caption_for_each_finished_picture(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = cfg_in(d)
            a = finished_set(d, "a", 3)
            b = finished_set(d, "b", 2, looks=[{"outfit": "a grey suit", "place": "office"}])
            os.remove(b[1] / f"{b[2][1]['name']}_00001_.png")  # one picture of b was never made
            folder, count = lora.export_dataset(cfg, "example", PERSONA, [a, b])
            self.assertEqual(folder, Path(d) / "input" / "example")
            self.assertEqual(count, 4)
            pairs = lora.dataset_pairs(folder)
            self.assertEqual(len(pairs), 4)
            for pic, txt in pairs:
                with Image.open(pic) as made:
                    self.assertEqual(made.size, (704, 1056))
                self.assertIn("exmpl7x", txt.read_text(encoding="utf-8"))
            self.assertEqual({p.name.split("-")[0] for p, _ in pairs}, {"a", "b"})
            info = json.loads((folder / lora.INFO_FILE).read_text(encoding="utf-8"))
            self.assertEqual((info["trigger"], info["pictures"], info["sets"]), ("exmpl7x", 4, ["a", "b"]))

    def test_a_pose_that_covers_the_face_is_left_out(self):
        with tempfile.TemporaryDirectory() as d:
            src = finished_set(d, "m", 2, looks=[{"outfit": "a black top", "place": "studio-grey", "pose_ids": ["mask-closeup", "stool"]}])
            _, count = lora.export_dataset(cfg_in(d), "example", PERSONA, [src])
            self.assertEqual(count, 1)

    def test_an_existing_dataset_is_kept_unless_replace_is_given(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = cfg_in(d)
            src = finished_set(d, "a", 3)
            folder, _ = lora.export_dataset(cfg, "example", PERSONA, [src])
            stale = folder / "old-picture.png"
            stale.write_bytes(b"x")
            with self.assertRaises(core.SetError):
                lora.export_dataset(cfg, "example", PERSONA, [src])
            self.assertTrue(stale.exists())
            _, count = lora.export_dataset(cfg, "example", PERSONA, [src], replace=True)
            self.assertFalse(stale.exists())
            self.assertEqual(len(lora.dataset_pairs(folder)), count)

    def test_a_persona_without_a_trigger_and_an_empty_set_are_refused(self):
        with tempfile.TemporaryDirectory() as d:
            src = finished_set(d, "a", 2)
            with self.assertRaises(core.SetError):
                lora.export_dataset(cfg_in(d), "example", {k: v for k, v in PERSONA.items() if k != "trigger"}, [src])
            with self.assertRaises(core.SetError):
                lora.export_dataset(cfg_in(d), "example", PERSONA, [("e", Path(d) / "nowhere", src[2])])

    def test_the_picture_is_cut_to_the_target_shape_not_stretched(self):
        wide = Image.new("RGB", (300, 100), (0, 0, 0))
        wide.paste((255, 255, 255), (100, 0, 200, 100))  # a white middle third
        out = lora.fit(wide, 64, 96)
        self.assertEqual(out.size, (64, 96))
        self.assertEqual(out.getpixel((32, 48)), (255, 255, 255))


class Training(unittest.TestCase):
    def test_the_graph_feeds_the_trainer_every_input_it_requires(self):
        g = lora.train_graph("example", CFG)
        self.assertTrue(links_resolve(g))
        train = g["train"]["inputs"]
        self.assertEqual(set(train), TRAIN_INPUTS)
        self.assertEqual((train["steps"], train["rank"], train["learning_rate"]), (2000, 16, 0.0001))
        self.assertEqual((train["model"], train["latents"], train["positive"]), (["unet", 0], ["make", 0], ["make", 1]))
        self.assertEqual(g["unet"]["inputs"]["unet_name"], CFG["lora"]["train"]["unet"])
        self.assertEqual(g["data"]["inputs"]["folder"], "example")
        self.assertEqual(g["make"]["inputs"], {"images": ["data", 0], "vae": ["vae", 0], "clip": ["clip", 0], "texts": ["data", 1]})
        self.assertEqual(g["clip"]["inputs"]["clip_name"], CFG["model"]["clip"])
        self.assertEqual(g["save"]["inputs"], {"lora": ["train", 0], "prefix": "loras/example", "steps": ["train", 2]})
        self.assertEqual(g["loss"]["inputs"]["loss"], ["train", 1])

    def test_config_settings_override_the_defaults_and_unknown_ones_are_refused(self):
        cfg = copy.deepcopy(CFG)
        cfg["lora"]["train"].update(steps=50, bypass_mode=True, offloading=True)
        train = lora.train_graph("x", cfg)["train"]["inputs"]
        self.assertEqual((train["steps"], train["bypass_mode"], train["offloading"], train["optimizer"]), (50, True, True, "AdamW"))
        cfg["lora"]["train"]["warmup"] = 10
        with self.assertRaises(core.SetError):
            lora.train_settings(cfg)
        with self.assertRaises(core.SetError):
            lora.train_settings({"lora": {"train": {"steps": 5}}})
        with self.assertRaises(core.SetError):
            lora.dataset_size({"lora": {"dataset_size": [700, 1056]}})

    def test_the_newest_trained_file_is_installed_under_the_plain_name(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = cfg_in(d)
            with self.assertRaises(core.SetError):
                lora.install_lora(cfg, "example")
            out = Path(d) / "output" / "loras"
            out.mkdir(parents=True)
            old, new, other = out / "example_100_steps_00001_.safetensors", out / "example_2000_steps_00002_.safetensors", out / "another_9_steps_00001_.safetensors"
            for n, (path, body) in enumerate(((old, b"old"), (new, b"new"), (other, b"other"))):
                path.write_bytes(body)
                os.utime(path, (1_700_000_000 + n, 1_700_000_000 + n))
            self.assertEqual(lora.newest_lora(cfg, "example"), new)
            installed = lora.install_lora(cfg, "example")
            self.assertEqual(installed, Path(d) / "loras" / "example.safetensors")
            self.assertEqual(installed.read_bytes(), b"new")

    def test_a_dataset_folder_lists_pictures_with_their_caption_files(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(lora.dataset_pairs(Path(d) / "none"), [])
            for name in ("b.png", "a.jpg", "a.txt", "notes.md", lora.INFO_FILE):
                (Path(d) / name).write_bytes(b"x")
            pairs = lora.dataset_pairs(d)
            self.assertEqual([(p.name, t.name, t.exists()) for p, t in pairs], [("a.jpg", "a.txt", True), ("b.png", "b.txt", False)])


if __name__ == "__main__":
    unittest.main()
