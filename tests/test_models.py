"""Switching models after the install: what can be chosen, what is refused, and that setup keeps the choice."""
import contextlib
import io
import json
import shutil
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from comfyavatar import cli, install, models, stills, video
from comfyavatar.core import ROOT, SetError, load_json, merge

# The tensors each family is known by, with the shapes of the published files.
SHAPES = {
    "z-image": {"cap_embedder.1.weight": [3840, 2560], "noise_refiner.0.attention.k_norm.weight": [128]},
    "moss-image": {"shared_block_modulation.weight": [15360], "layers.0.proj.ffn_up_gate.weight": [8192, 2560]},
    "anima": {"model.diffusion_model.blocks.0.mlp.layer1.weight": [8192, 2048], "model.diffusion_model.llm_adapter.blocks.0.cross_attn.q_proj.weight": [1024, 1024]},
    "wan22-14b": {"head.modulation": [1, 2, 5120], "head.head.weight": [64, 5120], "patch_embedding.weight": [5120, 36, 1, 2, 2]},
    "wan22-5b": {"head.modulation": [1, 2, 3072], "head.head.weight": [192, 3072], "patch_embedding.weight": [3072, 48, 1, 2, 2]},
    "qwen3 2560": {"model.layers.0.self_attn.q_norm.weight": [128], "model.layers.0.post_attention_layernorm.weight": [2560]},
    "qwen3 1024": {"model.layers.0.self_attn.q_norm.weight": [128], "model.layers.0.post_attention_layernorm.weight": [1024]},
    "qwen3.5 4096": {"model.language_model.layers.0.linear_attn.A_log": [32], "model.language_model.layers.0.input_layernorm.weight": [4096]},
    "umt5-xxl": {"shared.weight": [256384, 4096], "encoder.block.23.layer.1.DenseReluDense.wi_1.weight": [10240, 4096]},
    "image vae 16": {"decoder.conv_in.weight": [512, 16, 3, 3]},
    "image vae 32": {"decoder.conv_in.weight": [384, 32, 3, 3]},
    "video vae 16": {"decoder.conv1.weight": [384, 16, 3, 3, 3]},
    "video vae 48": {"decoder.conv1.weight": [1024, 48, 3, 3, 3]},
    "wan22-14b lora": {"diffusion_model.blocks.0.cross_attn.k.lora_down.weight": [64, 5120]},
    "z-image lora": {"diffusion_model.layers.0.attention.to_k.lora_A.weight": [4, 3840]},
}


def write_model(path, shapes):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    head = json.dumps({"__metadata__": {"format": "pt"}, **{k: {"dtype": "F32", "shape": s, "data_offsets": [0, 0]} for k, s in shapes.items()}}).encode()
    path.write_bytes(struct.pack("<Q", len(head)) + head)


class Bench(unittest.TestCase):
    """A copy of the app's configs beside a ComfyUI that holds the Z-Image and Anima files."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "app é"
        self.comfy = self.root / "ComfyUI"
        (self.root / "installer").mkdir(parents=True)
        (self.root / "studio").mkdir()
        shutil.copy(ROOT / "config.json", self.root)
        shutil.copy(ROOT / "installer" / "models.json", self.root / "installer")
        shutil.copy(ROOT / "studio" / "studio.yaml", self.root / "studio")
        self.local = self.root / "config.local.json"
        self.local.write_text(json.dumps({"comfy_dir": self.comfy.as_posix(), "port": 8200}), encoding="utf-8")
        self.add("diffusion_models/z_image_turbo_int8_convrot.safetensors", "z-image")
        self.add("text_encoders/qwen_3_4b_fp8_mixed.safetensors", "qwen3 2560")
        self.add("vae/ae.safetensors", "image vae 16")
        self.add("diffusion_models/anima-turbo-v1.1.safetensors", "anima")
        self.add("text_encoders/qwen_3_06b_base.safetensors", "qwen3 1024")
        self.add("vae/qwen_image_vae.safetensors", "video vae 16")

    def add(self, name, family):
        write_model(self.comfy / "models" / name, SHAPES[family])

    def add_moss(self):
        self.add("diffusion_models/Moody-Moss-Mix-V7.2_00001__clean-int8_convrot.safetensors", "moss-image")
        self.add("text_encoders/qwen3.5_9b_int8_convrot.safetensors", "qwen3.5 4096")
        self.add("vae/flux2-vae_small.safetensors", "image vae 32")

    def choices(self):
        return models.Choices(self.root)

    def change(self, *changes, **kw):
        models.apply(self.choices(), changes, **kw)
        return merge(load_json(self.root / "config.json"), load_json(self.local))

    def refused(self, text, *changes):
        before = self.local.read_bytes()
        with self.assertRaisesRegex(SetError, text):
            self.change(*changes)
        self.assertEqual(self.local.read_bytes(), before)  # nothing of it was saved


class Families(unittest.TestCase):
    def test_each_kind_of_file_is_recognised_by_its_header(self):
        for name, shapes in SHAPES.items():
            kind = "lora" if "lora" in name else "vae" if "vae" in name else "clip" if name.startswith(("qwen", "umt5")) else "unet"
            with self.subTest(name):
                self.assertEqual(models.family(kind, shapes), name)

    def test_a_file_without_known_marks_is_unknown_not_refused(self):
        for kind in models.FOLDERS:
            self.assertIsNone(models.family(kind, {"something.weight": [3]}))

    def test_a_damaged_or_foreign_file_has_no_header(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "x.safetensors"
            for data in (b"", b"abc", b"\xff" * 64, struct.pack("<Q", 4) + b"[1] ", struct.pack("<Q", 8) + b'{"a": 1}'):
                path.write_bytes(data)
                self.assertEqual(models.header(path), {}, data)
            self.assertEqual(models.header(Path(d) / "none"), {})

    def test_the_standard_files_of_every_known_model_fit_their_slots(self):
        """WANTS names a slot of each profile in the config, and no slot that is not there."""
        c = models.Choices()
        for role in models.ROLES:
            for name in c.names(role):
                self.assertEqual(set(models.wants(role, name, c.model(role, name))) - {"lora_high", "lora_low"},
                                 set(c.slots(role, name)) - {"lora_high", "lora_low"}, name)


class Choosing(Bench):
    def test_another_profile_is_kept_as_a_choice(self):
        self.add_moss()
        cfg = self.change("photos=moody-moss")
        self.assertEqual(stills.model_of(cfg)["profile"], "moody-moss")
        self.assertEqual(cfg["chosen"], ["stills"])
        self.assertEqual(cfg["port"], 8200)  # the user's other settings stay
        self.assertEqual(stills.model_of(self.change("photos=z-image"))["profile"], "z-image")

    def test_a_model_that_is_not_complete_is_refused_and_says_what_to_tick(self):
        self.refused('tick "Realistic photos, newer model"', "photos=moody-moss")
        self.refused("there is no clips model", "clips=sora")
        self.refused("is not one of", "pictures=z-image")
        self.refused("is not a change like", "photos")
        self.refused("config.yaml", "accounts=anima-turbo")  # each account names its own

    def test_another_file_of_the_same_family(self):
        self.add("diffusion_models/mine/tune.safetensors", "z-image")
        cfg = self.change("photos/z-image/unet=mine/tune.safetensors", "photos/z-image/steps=12", "photos/z-image/cfg=1.5")
        m = stills.model_of(cfg)
        self.assertEqual((m["unet"], m["steps"], m["cfg"]), (models.native("mine/tune.safetensors"), 12, 1.5))  # spelled as ComfyUI lists it
        self.assertEqual(m["clip"], "qwen_3_4b_fp8_mixed.safetensors")
        # back to the standard: the override goes, nothing is left behind
        self.change("photos/z-image=standard")
        self.assertEqual(load_json(self.local), {"comfy_dir": self.comfy.as_posix(), "port": 8200})

    def test_choosing_the_standard_file_again_leaves_no_override(self):
        self.add("vae/other.safetensors", "image vae 16")
        self.change("photos/z-image/vae=other.safetensors")
        self.change("photos/z-image/vae=ae.safetensors")
        self.assertNotIn("model", load_json(self.local))

    def test_a_file_of_another_family_is_refused_unless_the_user_insists(self):
        self.refused("made for another model", "photos/z-image/unet=anima-turbo-v1.1.safetensors")
        self.refused("made for another model", "photos/z-image/clip=qwen_3_06b_base.safetensors")
        cfg = self.change("photos/z-image/unet=anima-turbo-v1.1.safetensors", anyway=True)
        self.assertEqual(cfg["model"]["unet"], "anima-turbo-v1.1.safetensors")

    def test_a_file_nobody_knows_can_be_chosen(self):
        write_model(self.comfy / "models/diffusion_models/new.safetensors", {"x.weight": [1]})
        self.assertEqual(self.change("photos/z-image/unet=new.safetensors")["model"]["unet"], "new.safetensors")

    def test_only_safetensors_inside_comfyuis_folders(self):
        (self.comfy / "models/diffusion_models/pickled.ckpt").write_bytes(b"x")
        outside = self.root / "outside.safetensors"
        write_model(outside, SHAPES["z-image"])
        self.refused("choose a .safetensors", "photos/z-image/unet=pickled.ckpt")
        self.refused("choose a .safetensors", "photos/z-image/unet=../../../outside.safetensors")
        self.refused("choose a .safetensors", f"photos/z-image/unet={outside}")
        self.refused("is not in ComfyUI's models/diffusion_models", "photos/z-image/unet=nowhere.safetensors")

    def test_bad_numbers_are_refused(self):
        for value in ("0", "201", "8.5", "many", "nan", "?"):
            self.refused("steps", f"photos/z-image/steps={value}")
        for value in ("-1", "31", "inf", "nan"):
            self.refused("cfg", f"photos/z-image/cfg={value}")
        self.refused("no setting", "clips/wan22-5b/steps=10")

    def test_all_changes_or_none(self):
        self.add("vae/other.safetensors", "image vae 16")
        self.refused("is not in ComfyUI", "photos/z-image/vae=other.safetensors", "photos/z-image/unet=nowhere.safetensors")

    def test_own_files_can_complete_a_profile_in_the_same_step(self):
        self.add_moss()
        (self.comfy / "models/diffusion_models/Moody-Moss-Mix-V7.2_00001__clean-int8_convrot.safetensors").rename(self.comfy / "models/diffusion_models/v9.safetensors")
        self.refused("not complete", "photos=moody-moss")
        cfg = self.change("photos=moody-moss", "photos/moody-moss/unet=v9.safetensors")
        self.assertEqual(stills.model_of(cfg)["unet"], "v9.safetensors")

    def test_clips_take_another_profile_and_files(self):
        self.add("diffusion_models/wan2.2_ti2v_5B_fp16.safetensors", "wan22-5b")
        self.add("text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors", "umt5-xxl")
        self.add("vae/wan2.2_vae.safetensors", "video vae 48")
        self.add("diffusion_models/my-5b.safetensors", "wan22-5b")
        cfg = self.change("clips=wan22-5b", "clips/wan22-5b/unet=my-5b.safetensors")
        profile = video.profile_of(cfg)
        self.assertEqual((profile["name"], profile["unet"]), ("wan22-5b", "my-5b.safetensors"))

    def test_extra_model_paths_count_too(self):
        shared = self.root / "shared"
        write_model(shared / "unets" / "far.safetensors", SHAPES["z-image"])
        (self.comfy / "extra_model_paths.yaml").write_text(f"a:\n    base_path: {shared.as_posix()}\n    diffusion_models: unets\nb:\n", encoding="utf-8")
        self.assertEqual(self.change("photos/z-image/unet=far.safetensors")["model"]["unet"], "far.safetensors")


class Accounts(Bench):
    def test_an_account_stack_takes_another_file_and_studio_yaml_stays(self):
        try:
            from comfyavatar.studio.workspace import Studio, yaml
        except ImportError:
            self.skipTest("no PyYAML")
        if yaml is None:
            self.skipTest("no PyYAML")
        self.add("diffusion_models/anima-turbo-v1.2b.safetensors", "anima")
        before = (self.root / "studio/studio.yaml").read_bytes()
        cfg = self.change("accounts/anima-turbo/unet=anima-turbo-v1.2b.safetensors", "accounts/anima-turbo/steps=10")
        stack = Studio(cfg, self.root / "studio").stack("anima-turbo")
        self.assertEqual((stack["unet"], stack["steps"], stack["clip"], stack["look"]), ("anima-turbo-v1.2b.safetensors", 10, "qwen_3_06b_base.safetensors", "illustrated"))
        self.assertEqual((self.root / "studio/studio.yaml").read_bytes(), before)
        # a stack that studio.yaml does not have (any more) is not made out of the choice alone
        cfg["studio"]["stacks"]["gone"] = {"unet": "x.safetensors"}
        self.assertNotIn("gone", Studio(cfg, self.root / "studio").settings()["stacks"])


class Setup(Bench):
    """The installer writes config.local.json on every run: the user's choice must come through it."""

    def configure(self):
        cat = install.load_catalog()
        sizes = {f["name"]: f for f in cat["files"].values()}
        for path in (self.comfy / "models").rglob("*.safetensors"):  # what is there counts as complete
            if path.name in sizes:
                sizes[path.name]["size"] = path.stat().st_size
        out = io.StringIO()
        with mock.patch.object(install, "LOCAL_CONFIG", self.local), mock.patch.object(install, "load_catalog", lambda *a: cat), \
                mock.patch.object(models, "ROOT", self.root), mock.patch.object(models.Choices.__init__, "__defaults__", (self.root, None)), \
                mock.patch.object(install.write_local_config, "__defaults__", (None, None, self.local, ())), contextlib.redirect_stdout(out):
            self.assertEqual(install.main(["config", "--comfy-dir", str(self.comfy)]), 0)
        return load_json(self.local), out.getvalue()

    def test_setup_uses_the_newer_model_until_the_user_chooses(self):
        self.add_moss()
        cfg, said = self.configure()
        self.assertEqual(cfg["stills"]["profile"], "moody-moss")
        self.assertNotIn("chosen", cfg)
        self.change("photos=z-image")
        cfg, said = self.configure()
        self.assertEqual(cfg["stills"]["profile"], "z-image")
        self.assertIn("stills profile z-image", said)

    def test_chosen_files_come_through_setup(self):
        self.add("diffusion_models/tune.safetensors", "z-image")
        self.change("photos/z-image/unet=tune.safetensors", "photos/z-image/steps=12")
        cfg, _ = self.configure()
        self.assertEqual(cfg["model"], {"unet": "tune.safetensors", "steps": 12})

    def test_a_chosen_model_whose_files_were_deleted_gives_way(self):
        self.add_moss()
        self.change("photos=z-image")
        (self.comfy / "models/diffusion_models/z_image_turbo_int8_convrot.safetensors").unlink()
        cfg, said = self.configure()
        self.assertEqual(cfg["stills"]["profile"], "moody-moss")
        self.assertEqual(cfg.get("chosen") or [], [])
        self.assertIn("z-image is not complete any more: photos are made with moody-moss now", said)

    def test_it_stays_where_there_is_nothing_else(self):
        self.change("photos=z-image")
        (self.comfy / "models/diffusion_models/z_image_turbo_int8_convrot.safetensors").unlink()
        cfg, said = self.configure()
        self.assertEqual((cfg["stills"]["profile"], cfg["chosen"]), ("z-image", ["stills"]))
        self.assertNotIn("any more", said)

    def test_a_choice_goes_with_its_pack(self):
        self.add_moss()
        self.change("photos=moody-moss")
        for name in ("diffusion_models/Moody-Moss-Mix-V7.2_00001__clean-int8_convrot", "vae/flux2-vae_small"):
            (self.comfy / "models" / f"{name}.safetensors").unlink()
        cfg, _ = self.configure()
        self.assertNotIn("chosen", cfg)
        self.assertNotIn("stills", cfg)


class Describe(Bench):
    def test_what_the_window_draws(self):
        self.add("diffusion_models/tune.safetensors", "z-image")
        data = json.loads(json.dumps(self.choices().describe()))
        sample = load_json(ROOT / "tests" / "window_models.json")  # what tests/window_preview.ps1 shows
        self.assertEqual([r["id"] for r in data["roles"]], [r["id"] for r in sample["roles"]])
        for real, drawn in zip(data["roles"], sample["roles"]):
            self.assertEqual(set(real), set(drawn))
            self.assertEqual(set(real["profiles"][0]), set(drawn["profiles"][0]))
            self.assertEqual(set(real["profiles"][0]["slots"][0]), set(drawn["profiles"][0]["slots"][0]))
        photos, clips, accounts = data["roles"]
        self.assertEqual((photos["profile"], accounts["profile"]), ("z-image", None))
        z, moss = photos["profiles"]
        self.assertTrue(z["ready"])
        self.assertEqual([o["name"] for o in z["slots"][0]["options"]], ["tune.safetensors", "z_image_turbo_int8_convrot.safetensors"])  # Anima is not offered here
        self.assertEqual((moss["ready"], moss["pack"]), (False, "Realistic photos, newer model"))
        self.assertEqual({p["pack"] for p in clips["profiles"]}, {"Video, best quality", "Video, smaller model"})

    def test_the_commands(self):
        out = io.StringIO()
        with mock.patch.object(models.Choices.__init__, "__defaults__", (self.root, None)), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            self.assertEqual(cli.main(["models"]), 0)
            self.assertIn("* z-image", out.getvalue())
            self.assertEqual(cli.main(["use", "photos", "--steps", "10"]), 0)
            self.assertEqual(load_json(self.local)["model"], {"steps": 10})
            self.assertEqual(cli.main(["use", "photos", "--reset"]), 0)
            self.assertNotIn("model", load_json(self.local))
            self.assertEqual(cli.main(["use", "photos", "moody-moss"]), 1)
            self.assertEqual(cli.main(["use", "photos"]), 1)
            self.assertEqual(cli.main(["use", "photos", "--file", "brain=x.safetensors"]), 1)


class OneModelPerSet(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name) / "beach"
        self.dir.mkdir()
        self.model = {"profile": "z-image", "unet": "a.safetensors"}

    def made(self, profile, unet, picture=True):
        (self.dir / "manifest.json").write_text(json.dumps({"model": {"profile": profile, "unet": unet}, "pictures": []}), encoding="utf-8")
        if picture:
            (self.dir / "p_00001_.png").write_bytes(b"png")

    def check(self, again=False):
        with contextlib.redirect_stdout(io.StringIO()) as out, mock.patch.object(cli.sys, "stdin", None):
            cli.one_model(self.dir, self.model, again)
        return out.getvalue()

    def test_the_same_model_goes_on(self):
        self.made("z-image", "a.safetensors")
        self.assertEqual(self.check(), "")
        self.assertTrue(self.dir.exists())

    def test_another_model_or_another_file_of_it_is_refused(self):
        self.made("moody-moss", "m.safetensors")
        with self.assertRaisesRegex(SetError, "--again.*--profile moody-moss"):
            self.check()
        self.made("z-image", "b.safetensors")
        with self.assertRaisesRegex(SetError, "--again.*--file model=b.safetensors"):
            self.check()

    def test_again_keeps_the_old_pictures_under_another_name(self):
        for n, name in enumerate(("beach-moody-moss", "beach-moody-moss-2")):
            self.dir.mkdir(exist_ok=True)
            self.made("moody-moss", "m.safetensors")
            self.assertIn(name, self.check(again=True))
            self.assertFalse(self.dir.exists())
            self.assertTrue((self.dir.parent / name / "p_00001_.png").exists())

    def test_a_folder_without_pictures_is_just_used(self):
        self.made("moody-moss", "m.safetensors", picture=False)
        self.assertEqual(self.check(), "")


if __name__ == "__main__":
    unittest.main()
