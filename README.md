# ComfyAvatar

One fictional adult persona, taken through three stages in ComfyUI:

1. **Stills** - a photoset: a few looks (outfit + place), a different pose and framing for every picture.
2. **Video** - each chosen picture becomes a short image-to-video clip; the clips are joined into one MP4.
3. **Character LoRA** - the persona's own finished pictures become a training dataset, and ComfyUI trains a
   LoRA that holds her face.

It uses only nodes that ship with ComfyUI (no custom nodes). It was built on an RTX 3060 Laptop (6 GB) and
is meant to run on an RTX 4060 Ti 16 GB. Read "What has been run, and what has not" before a long job.

## Use

Run it with ComfyUI's own Python: it has Pillow (contact sheets, datasets) and PyAV (joining clips).

```
python avatar.py check                                   which model files each stage still needs
python avatar.py plan    sets/knit-living-room.json      print every prompt; generates nothing
python avatar.py run     sets/knit-living-room.json      make the pictures and the contact sheets
python avatar.py video   sets/knit-living-room.json --clips 8
python avatar.py dataset example sets/knit-living-room.json sets/day-out.json
python avatar.py train   example
```

Every command that generates starts ComfyUI if none answers on the configured port and stops it again
afterwards. Run the same command again after an interruption: finished pictures and clips are skipped.
`--url http://host:port` uses a ComfyUI that is already running; `--keep-server` leaves one running.

Everything a set produces lands in `<ComfyUI>/output/sets/<set name>/`:
`*.png`, `sheet-*.jpg`, `manifest.json`, `clips/*.mp4`, `<set name>.mp4`, `video.json`.

## Setting up on another machine

1. **ComfyUI 0.46 or later.** Update an older install first.
2. **Tell ComfyAvatar where ComfyUI is.** Leave `config.json` alone and write a `config.local.json` beside
   it (it is not in git; its keys go over `config.json`):
   - *Git clone with a `.venv`*: `{"comfy_dir": "D:/ComfyUI"}`.
   - *Windows portable build*: `{"comfy_dir": ".../ComfyUI_windows_portable/ComfyUI",
     "python": ".../ComfyUI_windows_portable/python_embeded/python.exe"}`, and run `avatar.py` with that
     same `python.exe`.
   - *ComfyUI Desktop app, or any ComfyUI you start yourself*: start it, give its folders as
     `"output_dir"`, `"input_dir"` and `"loras_dir"` (full paths), and pass its address on every command:
     `--url http://127.0.0.1:8188` (use the port your ComfyUI shows).

   In JSON, write paths with `/` or with doubled `\\`. `"comfy_args": ["--some-flag"]` adds flags to the
   ComfyUI that ComfyAvatar starts.
3. **Run `python avatar.py check`.** It lists, for each stage, the model files that are missing, the
   folder each belongs in and where to download it. The stills template in ComfyUI ("Z-Image-Turbo Int8:
   Text to Image") and the video template ("Wan 2.2 14B Image to Video") download the same files.

| Stage | Files | Download |
|---|---|---|
| Stills | Z-Image-Turbo int8, its text encoder and VAE | 11.3 GB |
| Video, `wan22-14b-fast` (default) | Wan 2.2 14B high + low noise, two 4-step LoRAs, text encoder, VAE | 35.4 GB |
| Video, `wan22-5b` | Wan 2.2 5B, text encoder, its VAE | 16.9 GB |
| LoRA training | `z_image_turbo_bf16.safetensors` (full precision), plus the stills files | 11.5 GB |

4. **Try it:** `plan`, then `run sets/knit-living-room.json --count 6`.

## Stills

A set file (`sets/*.json`) names a persona, a picture count, a seed and its looks. Each look gets an equal
share of the pictures. Within a look no pose is used twice: with this model the same prompt on another seed
gives a near-copy, so a look can hold only as many pictures as it has poses (20 generic ones in
`library.json` plus the place's own). Ask for more and the builder makes the distinct ones and says so.

Options of `run`: `--count N`, `--chunk N`, `--allow-repeats`, `--no-sheet`.

Writing prompts that work (from the tests of 2026-12-02):

- The shot type goes first ("Full-body photograph taken from a distance, ... of her"). The builder does
  this; write a pose's `shot` as the opening words of a sentence.
- Keep "focus on her face" and lens words out of the style line: they turn every picture into a waist-up
  portrait.
- Write the adult cues into the persona ("defined cheekbones", "a mature, elegant look", "a tall slim adult
  figure"). An age alone gives a face that reads young.
- "Dewy" skin is drawn as water drops. Use "a natural satin finish".
- A pose that covers the mouth sets `"masked": true`, which leaves the lips out of the persona.
- Describe the garment exactly (length, neckline): loose wording lets it drift between pictures.

On a 16 GB card raise `chunk` (for example to 60), and you may name the full-precision model
`z_image_turbo_bf16.safetensors` under `model.unet`.

## Video

`video` reads the set's `manifest.json`, picks the pictures to animate and makes one clip per picture with
Wan 2.2 image-to-video. The clip starts on the still, so face, outfit and place come from the picture; the
prompt only says how she and the camera move. That text is the pose's `"motion"` line in `library.json`
followed by the shared `"motion_style"`.

```
python avatar.py video sets/knit-living-room.json --plan          print the motion prompts; generates nothing
python avatar.py video sets/knit-living-room.json --clips 8       8 pictures spread evenly over the set
python avatar.py video sets/knit-living-room.json --only 3,7,spin by number, name or pose id
python avatar.py join  sets/knit-living-room.json                 join the finished clips again
```

Delete a clip you do not like from `clips/` and run `video` again to remake it (change its pose's motion
line first, or it comes out the same), or run `join` to leave it out.

Profiles (`config.json`, `video.profiles`; pick one with `--profile` or `video.profile`):

| Profile | What it is | Clip |
|---|---|---|
| `wan22-14b-fast` | Wan 2.2 14B with the lightx2v 4-step LoRAs | 640x960, 5 s at 16 fps |
| `wan22-14b` | the same without the speed LoRAs: 20 steps, slower, follows the prompt more closely | 640x960, 5 s at 16 fps |
| `wan22-5b` | Wan 2.2 5B, for cards under 12 GB | 704x1056, 5 s at 24 fps |

The settings are those of ComfyUI's own Wan 2.2 templates. Width and height must be multiples of 16 (14B)
or 32 (5B); keep the 2:3 shape of the pictures or the sides are cut. For a quick draft set 480x720.

What to expect on a 4060 Ti 16 GB: the 14B models are 13.3 GB each and are swapped during every clip, so
the machine wants 32 GB of system memory or more. Published times for a 5-second clip on that card range
from about 4 to over 20 minutes; none was measured here. Start with `--clips 2`.

Not in the tool: upscaling the clips, frame interpolation and sound. ComfyUI has templates for the first
two.

## Character LoRA

The stills stage keeps the face by repeating one persona description. That holds while the prompts stay
close to each other; a LoRA holds it across a wider range of shots, light and places.

```
python avatar.py dataset example sets/knit-living-room.json sets/day-out.json
python avatar.py train   example --plan      print the settings; trains nothing
python avatar.py train   example
```

1. **The persona needs a `"trigger"`**: one made-up word (the example uses `exmpl7x`).
2. **`dataset`** copies the finished pictures of the named sets (one persona) into
   `<ComfyUI>/input/<name>/`, resized to `lora.dataset_size`, with a caption file each. A caption names the
   trigger and describes the shot, outfit, pose and place, not the face: what the captions leave out is
   what the trigger learns. Poses that cover the face are left out.
3. **Look through that folder** and delete every picture (and its `.txt`) whose face is off. Aim for 20 to
   40 pictures from several sets, so outfits and places differ. This step decides the result.
4. **`train`** runs ComfyUI's built-in Train LoRA node on that folder, saves the file and a loss chart
   under `<ComfyUI>/output/loras/`, and copies the LoRA to `models/loras/<name>.safetensors`.
5. **Use it**: add `"lora": {"file": "<name>.safetensors", "strength": 1.0}` to the persona file. Prompts
   then lead with the trigger and the model passes through the LoRA.

Settings are under `lora.train` in the config (defaults: 2000 steps, rank 16, learning rate 0.0001, one
picture per step; every input of the Train LoRA node can be set there). Things to know before a long run:

- The dataset is the tool's own generated pictures of a fictional persona. Do not train on photos of a
  real person.
- Z-Image-Turbo is a distilled model, and plain LoRA training on a distilled model can wear the 8-step
  quality down. If pictures turn soft with the LoRA, lower `strength`, or train for fewer steps.
- The Train LoRA node is marked experimental in ComfyUI, and no full training run has been made with this
  tool yet (see the last section).
- Training keeps the whole model on the card. The full-precision model is 11.5 GB, which leaves a 16 GB
  card about 4 GB for the training itself. If it runs out of memory: set `"offloading": true` under
  `lora.train`; then try a smaller `lora.dataset_size` such as `[512, 768]` (rebuild the dataset with
  `--replace`). Untested alternative: train on the small int8 model with
  `"unet": "z_image_turbo_int8_convrot.safetensors", "bypass_mode": true`.
- When ComfyUI runs out of memory while training it may stop outright or drop the job; the tool reports
  either and stops. Starting ComfyUI with `"comfy_args": ["--disable-dynamic-vram"]` in the config turned
  that crash into a plain out-of-memory error on the laptop.
- The dataset folder is the standard picture + caption layout, so other trainers (ai-toolkit,
  musubi-tuner) read it as it is. A LoRA they make works here too: put it in `models/loras` and name it in
  the persona.

## Rules the tool enforces

- A persona must say `"fictional": true` and an `age` of 21 or more. Never describe a real person or use a
  real person's name or likeness.
- Wording that reads as under-age (in the persona, an outfit, a place, a pose or a motion) is refused.

The shipped lists are fashion and swimwear, nothing explicit.

## Files

| File | What it holds |
|---|---|
| `avatar.py`, `comfyavatar/` | the tool: `core.py` (rules, files, ComfyUI client), `stills.py`, `video.py`, `lora.py`, `cli.py` |
| `config.json` | where ComfyUI is, the picture size, the model files and settings of all three stages |
| `config.local.json` | this machine's own values, laid over `config.json`; not in git |
| `personas/*.json` | one persona: `fictional`, `age`, `face`, `lips`, `body`, `trigger`, and `lora` once trained |
| `library.json` | the style line, the poses that work anywhere, places with their own poses, and each pose's motion |
| `sets/*.json` | one set: persona, picture count, seed, and its looks (outfit + place) |
| `tests/` | `python -m unittest discover -s tests -t .` |

## What has been run, and what has not

Run on the 6 GB laptop (2026-12-02):

- Stills, end to end: sets of 6 to 22 pictures. 8 steps at 1024x1536 take 18-22 s, with slow stretches of
  30-75 s a picture when the machine is hot or busy. Expect roughly 8-15 s a picture on the 4060 Ti (a
  projection, not a measurement).
- Video: the tests, including a real join of clips. ComfyUI itself checked the graphs of all three
  profiles and found nothing wrong except the model files that are not installed there. A real job loaded
  a set's picture, saved a clip through the same save step, and the join put two such clips together.
- LoRA: the dataset export, on a real set. The training job loaded that dataset, encoded the pictures and
  captions and set up the model, then ran out of memory at the first training step: a 6 GB card cannot
  hold this model for training (5.86 GB were in use), even with 128x192 pictures. No LoRA has been trained.

Not run anywhere yet:

- A real Wan 2.2 clip: no video model is installed on the laptop, and the 14B models need the 16 GB card.
  Clip times, how well each motion line is followed, and how the face holds through a clip are unknown.
- A full LoRA training run and what the resulting LoRA does to the pictures.
- The Windows portable and Desktop setups described above.
