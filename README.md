# ComfyAvatar

One fictional adult persona, taken through three stages in ComfyUI:

1. **Stills** - a photoset: a few looks (outfit + place), a different pose and framing for every picture.
2. **Video** - each chosen picture becomes a short image-to-video clip; the clips are joined into one MP4.
3. **Character LoRA** - the persona's own finished pictures become a training dataset, and ComfyUI trains a
   LoRA that holds her face.

A second tool, `studio.py`, runs four illustrated accounts (three of the playbook's and one video serial
added from the research sheet) through one pipeline with a human approval step: see "The account
pipeline" below.

It uses only nodes that ship with ComfyUI (no custom nodes). It was built on an RTX 3060 Laptop (6 GB) and
is meant to run on an RTX 4060 Ti 16 GB. Read "What has been run, and what has not" before a long job.

## Install (Windows, one click)

You need Windows 10 or 11 and an NVIDIA graphics card with 6 GB or more. Nothing else has to be there
first: no Python, no Git, no ComfyUI.

1. On GitHub: *Code* > *Download ZIP*. Right-click the ZIP, choose *Extract All...* and give it a short path, for
   example `C:\ComfyAvatar`.
2. Double-click **`Install ComfyAvatar.cmd`** in that folder. If Windows shows a blue box ("Windows protected your
   PC"), click *More info*, then *Run anyway*: the file is not signed.
3. A window opens at **Start here**. Click **Install now**, and afterwards the button at the bottom right for each
   next step: the first picture, a photoset, your own prompt. That is all there is to it.

**Start here** is the tutorial and the home of the window. It shows one step at a time, with one button, and ticks off
what is done:

| Step | What happens |
|---|---|
| 1 Install | Checks the graphics card and its driver, the folder, the internet connection and the free space, and says in plain words what to do about a problem, with a button for it where there is one. It ticks the packs that suit this PC and leaves out those the drive has no room for |
| 2 Make your first picture | One click: ComfyUI starts, the picture is made and shown here |
| 3 Make a photoset | Choose a set and how many pictures. *Stop* keeps the finished ones, and the same set goes on from there later |
| 4 Write your own prompt | Opens ComfyUI and says what to click there, with a ready workflow for the picture model in use |

Below the steps are the usual questions (it is slow, a picture failed, where are my pictures, other clothes or
people, removing everything), each with a button that does it. When something fails, the window says what to try
first; the technical text is one click further. The PC does not go to sleep while setup or a photoset runs.

To decide more yourself, click *Choose what to install* in step 1:

- **ComfyUI**: install a new one in this folder (about 6.5 GB with PyTorch), or use one you already
  have (the folder with `main.py`; the outer folder of a portable build works too).
- **Models**: tick the packs. Each says what it downloads, what is installed, which of its files are on
  this PC already, and when the card or memory is too small for it.
- **Use model files already on this PC**: setup looks in the ComfyUI folders it finds by itself. Files
  found there are linked (or copied from another drive) and checked instead of downloaded. *Add a
  folder* names one it did not find.

While it installs, the page shows the whole progress with speed and time left, each step, and each file. *Stop*
keeps what has arrived, and the next start goes on from there.

Two packs hold one file that Civitai only gives to a signed-in account (the main file of **Realistic photos, newer
model**, the waist slider of **Figure sliders**). Setup gets the free files first and then asks for those: it
numbers what to click (*Open the page*, sign in with a free account, download the file), and the taskbar button
turns yellow while it waits for you. It finds the file in your Downloads folder, checks it and carries on. Saved
it elsewhere? Click *I saved it somewhere else* and pick it. *Skip* goes on without it, and the next run offers it
again.

From then on, start it with the **ComfyAvatar** shortcut on the desktop: it opens the same window.

| Pack | What it is for | Download | Wants |
|---|---|---|---|
| Realistic photos (`stills`) | `avatar.py` photosets and the test picture | 11.3 GB | a 6 GB card |
| Realistic photos, newer model (`moss`) | `avatar.py` photosets with [Moody Moss Mix](https://civitai.com/models/3007871?modelVersionId=3512901) V7.2 int8 instead of Z-Image, and its workflow in ComfyUI ([more](#the-two-picture-models)); ticked from the start on a 16 GB card; needs a Civitai sign-in, its licence does not allow selling the pictures and asks for credit to catlover1937 | 14.1 GB | a 16 GB card and 32 GB of memory |
| Figure sliders (`figure`) | the test persona's slim waist, bigger bust and wider hips (three Civitai LoRAs; the waist one needs a Civitai sign-in, and its licence does not allow selling the pictures) | 46 MB | a 6 GB card |
| Illustrated pictures and the safety filter (`anime`) | the `studio.py` accounts, and the image tagger every batch must pass | 5.6 GB | a 6 GB card |
| Video, smaller model (`video-small`) | Wan 2.2 5B clips; makes `wan22-5b` the video profile | 16.9 GB | an 8 GB card |
| Video, best quality (`video`) | Wan 2.2 14B with the 4-step LoRAs (`wan22-14b-fast`) | 35.4 GB | a 16 GB card and 32 GB of memory |
| Character LoRA training (`training`) | the full-precision Z-Image-Turbo the trainer uses | 11.5 GB | a 16 GB card |

Run `Install ComfyAvatar.cmd` again at any time: it keeps what is there, goes on with a download that
was interrupted, and offers the packs that are not installed yet.

The **ComfyAvatar** shortcut (`ComfyAvatar.cmd`) opens the window at *Start here*. `ComfyAvatar.cmd -Menu` (or
*I prefer typing commands* under the questions) opens a text menu instead: make a test picture or a photoset, open
the pictures folder or ComfyUI, check the installation, add packs, the two model pages, and a command window where
`avatar ...` and `studio ...` run the two tools with the right Python. Without any menu:
`ComfyAvatar.cmd -Run test`, `-Run check`, or `-Run set -Set day-out -Count 8`.

**Choosing the models.** *Models in use* (in the window, or number 7 in the text menu) is where you switch, at
any time after the install:

- **Photos**: Z-Image-Turbo or Moody Moss Mix. **Video clips**: one of the three Wan 2.2 profiles. A model that is
  not installed yet says which pack brings it.
- **Change its files**: another file for any part of a model, also one you downloaded yourself: put the
  `.safetensors` file in the right folder of ComfyUI's `models`, and it appears in the list. Photos and the
  **illustrated accounts** (`studio.py`) also take their own steps and guidance (CFG); a fine-tune often wants others
  than the model it comes from. *Back to the standard files* undoes it all.
- The list leaves out files made for another kind of model (it reads that from the file's header); a file it does not
  recognise is offered and says so.
- The choice is kept when setup runs again. It counts for what is made from then on: finished pictures stay, and an
  account's batches that are already planned keep the model they were planned with.

The same in a console, with ComfyUI's Python:

```
python avatar.py models                                          what is in use, and what else is here
python avatar.py use photos moody-moss                           or z-image
python avatar.py use photos --file model=my-model.safetensors --steps 12 --cfg 1
python avatar.py use accounts anima-turbo --file model=anima-turbo-v1.2b.safetensors
python avatar.py use photos z-image --reset                      the standard files and settings again
```

**Uninstalling a model.** *Models on this PC* (in the window, or number 8 in the text menu) lists every model
file it finds in the ComfyUI folders of this PC: where it is, its size, the packs that use it, and the other
places that hold the same file when it was linked instead of copied (its space is free once all of them are
deleted). *Show in folder* opens Explorer with the file selected. Delete it there: setup itself never deletes
a model. When you come back to the window it looks again, and takes a pack that is gone out of the settings.
In a console, `"Install ComfyAvatar.cmd" -ListModels` prints the same list.

What the installer does, for the technical reader (`installer/install.ps1`, `installer/window.ps1`,
`installer/guide.ps1`, `installer/models.json`, `comfyavatar/install.py`):

- The window (WPF, light or dark as Windows is set) installs nothing itself: it starts `install.ps1 -Yes
  -Events` hidden and draws the progress lines that prints. What the steps print is in
  `runtime\setup-details.log`.
- It opens at *Start here* (`installer/guide.ps1`) unless ComfyAvatar is installed already or a switch names what to
  install; `-Guide` always opens there. It refuses to install into a temporary folder (a ZIP opened without
  extracting) or one it cannot write to, and warns about OneDrive and very long paths.
- The worker and the picture maker end by themselves when the window that started them is gone.
- It looks for models in the chosen ComfyUI, the folders its `extra_model_paths.yaml` names, and ComfyUI,
  portable ComfyUI and Stability Matrix folders at the top of a drive or of your own folders, or one level
  down. It reads names and sizes only.
- Reads the card and its driver with `nvidia-smi`. PyTorch comes from the CUDA 13.0 index for a driver of
  580 or later, from the CUDA 12.6 index for 560 to 579 (an RTX 50 card needs 580); an older driver stops
  the install with a link to NVIDIA's driver page.
- Gets [uv](https://github.com/astral-sh/uv) 0.13.14, which installs Python 3.12 into `runtime\python`
  and keeps its download cache in `runtime\cache`. Downloads ComfyUI v0.46.0, the version this tool was
  built and run on, into `ComfyUI\`, makes `ComfyUI\.venv`, and installs PyTorch (`torch`,
  `torchvision`), ComfyUI's `requirements.txt` and `onnxruntime` (the tagger). The uv and ComfyUI
  downloads are checked against the sha256 in `models.json`; a download without one is refused.
- Downloads each model from Hugging Face (Anima Turbo and the figure sliders from Civitai) to
  `<name>.part`, resumes it after a dropped connection or a new run, and keeps it only if its size and
  sha256 match the catalog.
- A model marked `"login"` in the catalog is never fetched by the tool, so no password or API key passes
  through it. From the window its page opens in the browser, and setup waits for a file of the right size
  in the Downloads folder (a browser's `name (1)` copy counts too): 30 minutes, and for as long as a
  download is still growing there. It links or copies the file and keeps it only if its sha256 matches; the
  user's copy is left where it is. Another model file that arrives instead is named. Without the file that
  a pack stands on (`"key"`), the rest of that pack is not downloaded. With `-Yes` it only says where to get it.
- Writes `config.local.json`: the ComfyUI folder, its Python and, from the installed packs, the stills and
  the video profile; the settings of a pack that is gone are taken out. A pack's ComfyUI workflow is copied
  to `user\default\workflows\ComfyAvatar-<name>`, never over one that is there. Then puts the shortcut on
  the desktop.
- A choice made under *Models in use* also goes into `config.local.json` (`comfyavatar/models.py` writes it;
  `config.json` and `studio/studio.yaml` are never changed). `"chosen"` there lists the profiles you picked yourself,
  which setup then leaves alone; if a chosen model's files are gone and another one is complete, setup goes over to
  that one and says so.
- Everything stays in this folder: delete the folder (and the shortcut) to remove it all. Do not move the
  folder after installing: the Python environment records its own path. If it was moved, run the
  installer again and it rebuilds the environment.
- Without the window: `"Install ComfyAvatar.cmd" -Packs stills,anime -Yes`, plus `-ComfyDir D:\ComfyUI`
  to use an existing ComfyUI, `-Reuse "D:\old\models|E:\more"` and `-NoShortcut`. Its log is
  `runtime\install.log`.
- `python -m comfyavatar.install status` lists the packs, where their files are and what each still needs;
  `python -m comfyavatar.install get video-small` downloads one later (`--browser` opens the page of a
  sign-in file and waits for it).

Security, for the technical reader. What was checked on 2026-12-13, and what it relies on:

- Every file the installer fetches has a pinned sha256 (uv, the ComfyUI zip and every model), and a file
  whose checksum differs is deleted. The catalog is checked before use: https addresses only, plain file
  names, folders that cannot climb out of ComfyUI's `models` folder (no `..`, no drive, no leading `/`),
  64-digit checksums, and sign-in pages only on civitai.com. A download that a server redirects from https
  to plain http is refused.
- Nothing is run through a shell with text pasted into it. The installer starts programs with
  `Start-Process` and quotes each argument; the Python side passes argument lists. Windows PowerShell and
  `tar.exe` are started by their full paths, so a `powershell.exe` dropped into this folder is not the one
  that runs. The command window of the menu gets its paths quoted and the script base64-encoded. A photoset is started by the
  name of a file in `sets/`; anything else is refused.
- ComfyUI listens on `127.0.0.1` only, so other machines on the network cannot reach it, and no custom
  nodes or ComfyUI-Manager are installed. Models are `.safetensors` (no pickled code), the tagger an ONNX
  file; persona LoRA names cannot hold `..`, a drive or a leading `/`. The pipeline reads YAML with
  `safe_load`.
- The setup window opens only the https pages of the catalog and NVIDIA's driver page, hands the worker its choices as
  quoted arguments, and stops only the worker it started. A file you point to with *I saved it somewhere else* passes
  the same sha256 check as one from the Downloads folder. Setup deletes no model: a test fails if a script gains a
  delete of anything but its own small files and a damaged download.
- *Models in use* offers only `.safetensors` files (numbers, no code) that lie in ComfyUI's own model folders, by the
  name ComfyUI lists them under; a path that leaves those folders, and older formats that can carry code (`.ckpt`,
  `.pt`), are refused. A file you bring yourself has no checksum in the catalog: get it from a source you trust.
- No password, API key or token is asked for, stored or logged; `config.local.json`, `runtime\` and
  `ComfyUI\` stay out of git.
- What it still trusts: the Python packages (PyTorch from download.pytorch.org, ComfyUI's
  `requirements.txt` and `onnxruntime` from PyPI) are installed at their current versions, not pinned
  by hash, as ComfyUI's own installs do; and the `.cmd` files run the scripts with
  `-ExecutionPolicy Bypass`, because they are not signed. Get this folder from a source you trust: anyone
  who can change its files can change what it installs.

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

`plan` and `run` take `--profile z-image` or `--profile moody-moss` to choose the picture model for one run; `use`
(above) changes it for good. One set is made with one model: where a set's folder holds pictures of another model,
`run` asks whether to keep them in a folder of their own and make the set again (`--again` says yes beforehand).

Every command that generates starts ComfyUI if none answers on the configured port and stops it again
afterwards. Run the same command again after an interruption: finished pictures and clips are skipped.
`--url http://host:port` uses a ComfyUI that is already running; `--keep-server` leaves one running.

Everything a set produces lands in `<ComfyUI>/output/sets/<set name>/`:
`*.png`, `sheet-*.jpg`, `manifest.json`, `clips/*.mp4`, `<set name>.mp4`, `video.json`.

## Setting up by hand (without the installer)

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
| Stills, `z-image` (default) | Z-Image-Turbo int8, its text encoder and VAE | 11.3 GB |
| Stills, `moody-moss` | Moody Moss Mix V7.2 int8 (sign in to download), Qwen3.5 9B int8, the small Flux 2 VAE | 14.1 GB |
| The test persona's figure (optional) | [ZIT Waist Slider](https://civitai.com/models/2241642) (sign in to download), [Bust Slider](https://civitai.com/models/2263217), [ZIT Hip Slider](https://civitai.com/models/2232311), into `models/loras` | 46 MB |
| Video, `wan22-14b-fast` (default) | Wan 2.2 14B high + low noise, two 4-step LoRAs, text encoder, VAE | 35.4 GB |
| Video, `wan22-5b` | Wan 2.2 5B, text encoder, its VAE | 16.9 GB |
| LoRA training | `z_image_turbo_bf16.safetensors` (full precision), plus the stills files | 11.5 GB |

4. **Try it:** `plan`, then `run sets/knit-living-room.json --count 6`.

## Stills

A set file (`sets/*.json`) names a persona, a picture count, a seed and its looks. Each look gets an equal
share of the pictures. Within a look no pose is used twice: with this model the same prompt on another seed
gives a near-copy, so a look can hold only as many pictures as it has poses (20 generic ones in
`library.json` plus the place's own). Ask for more and the builder makes the distinct ones and says so.

Options of `run`: `--count N`, `--chunk N`, `--profile NAME`, `--allow-repeats`, `--no-sheet`.

### The two picture models

| Profile | What it is | Sampling |
|---|---|---|
| `z-image` | Z-Image-Turbo int8 (`model` in the config), for cards from 6 GB | 8 steps, no CFG |
| `moody-moss` | [Moody Moss Mix](https://civitai.com/models/3007871?modelVersionId=3512901) V7.2 int8 (`stills.profiles`), a photo fine-tune of MOSS-Image, for 16 GB cards | 25 steps at CFG 3, with a negative prompt |

`stills.profile` in the config picks the one `run` uses; the installer sets it to `moody-moss` once that pack
is installed, unless you chose one yourself under *Models in use*.

- **Why this file.** The maker offers two free quantized files of each version, fp8 and int8 (convrot), both
  about 4.7 GB; full precision is paid. The maker calls int8 the faster one, and [a test of another model on a
  4060 Ti 16 GB](https://civarchive.com/articles/38967/krea2-fp8-vs-int8-convrot-why-is-int8-faster-on-my-rtx-4060-ti)
  found the same. V7.2 was the newest version on 2026-12-14. To use another version, put its file in
  `models/diffusion_models` and choose it under *Models in use*. To have the installer bring another one, change the
  file's entry in `installer/models.json` (address, size, sha256), its name under `stills.profiles` and the workflow.
- **It is slower than Z-Image**: 25 steps that each run the model twice, against 8 that run it once. How long a
  picture takes on a 4060 Ti has not been measured.
- **LoRAs belong to one model family.** A persona's `lora` and `body_loras` count as Z-Image LoRAs unless they
  say `"base": "moss-image"`; `run` leaves out those of the other family and says so. So the figure sliders and a
  LoRA trained here do nothing on `moody-moss`: the persona's text alone makes the face and figure.
- **In ComfyUI itself** the workflow is `workflows/moody-moss-mix.json` (the installer adds it to ComfyUI's
  Workflows list). There you choose the model in the workflow's own *Load Diffusion Model* node. It needs ComfyUI 0.42 or later.
- **Licence**: no selling of the pictures, and credit to catlover1937. The maker also asks that the file not be
  uploaded elsewhere.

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

On a 16 GB card raise `chunk` (for example to 60), and for the `z-image` profile you may name the
full-precision model `z_image_turbo_bf16.safetensors` under `model.unet`.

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

**Body LoRAs.** A persona can also list up to four LoRAs that change only the figure, from ComfyUI's
`models/loras`: `"body_loras": [{"file": "<name>.safetensors", "strength": 1.2, "trigger": "<word>"}]`.
The model passes through the persona's own LoRA first, then each body LoRA in turn; a `trigger` opens
the body text. Slider LoRAs take strengths from -5 to 5 (below 0 they work the other way). They act on
the stills only, not on video. Most body LoRAs were trained on nude pictures, and they can take the
outfit off: with [ZIT Waist Sliders](https://civitai.com/models/2354366) at 1.2 and
[ZIT Hip Slider](https://civitai.com/models/2232311) at 2.0, all four test pictures lost the bikini
(2026-12-12). Those pictures break this tool's rule (fashion and swimwear, nothing explicit). The hip
slider alone at 1.0 kept the bikini on in all five test pictures over four seeds and gave wider hips
(2026-12-13). With the waist slider added at only 1.0, the bikini top came off again, so the waist
slider is the one that undresses; don't use it. [Bust Slider](https://civitai.com/models/2263217) at 2.0
with the hip slider at 1.0 kept the bikini on in all five test pictures and gave a larger bust while
the frame stayed slim. [ZIT Waist Slider](https://civitai.com/models/2241642) at -1.5 (below 0 the waist
gets thinner) added to those two kept the bikini on in all five test pictures too, with a much narrower
waist; it slims the hips a little as well, and raising the hip slider to 1.5 made up for that (bikini
still on in all four pictures). Its licence forbids commercial use, and it needs a Civitai login to
download. `personas/demo.json` (the test picture) uses all three: waist -1.5, bust 2.0, hip 1.5, and
the installer's **Figure sliders** pack brings them. A body LoRA ComfyUI does not have is left out of a
run with a note, so the test picture is still made when the waist slider was skipped. Look at the first
pictures of any other body LoRA before you use it in a set.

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
| `config.local.json` | this machine's own values, laid over `config.json`; not in git (the installer writes it) |
| `Install ComfyAvatar.cmd`, `installer/` | the one-click installer: `install.ps1` (the steps), `window.ps1` and `window.xaml` (the setup window), `models.json` (the packs: every model's address, size and sha256; also what `check` points to), `guide.ps1` (its page *Start here*), `menu.ps1` (the text menu), `common.ps1` (what they share, such as the search for models on this PC) |
| `workflows/` | ComfyUI workflows to open in ComfyUI itself: `z-image-turbo.json` and `moody-moss-mix.json`; setup puts the ones of the installed packs into ComfyUI's own list |
| `comfyavatar/install.py` | the packs, the checked and resumable downloads, `config.local.json` |
| `comfyavatar/models.py` | which models are in use, and switching them |
| `runtime/`, `ComfyUI/` | what the installer puts here (uv, Python and its cache; ComfyUI with its `.venv`); not in git |
| `sets/first-picture.json`, `personas/demo.json` | the guide's first picture: one picture of its own persona, in a pose the set defines itself |
| `sets/look-*.json`, `personas/look-*.json` | five popular online looks on the test persona's body and sliders, twelve pictures each: four on the beach and four in a hotel bedroom in the same black bikini (one kneeling on the bed, bent forward on her hands), then four in that country's popular glamour-photo style (its own outfit, place, angle and lighting): Chinese Douyin (`demo.json` itself), Korean, Japanese, Taiwanese and Vietnamese; "Make a photoset" in the menu lists them |
| `personas/*.json` | one persona: `fictional`, `age`, `face`, `lips`, `body`, `trigger`, `lora` once trained, `body_first` (the figure ahead of the face in the prompt) and `body_loras` (LoRAs for the figure) |
| `library.json` | the style line, the poses that work anywhere, places with their own poses, and each pose's motion |
| `sets/*.json` | one set: `title` (its name in the window), persona, picture count, seed, and its looks (outfit + place, and optionally a `style` line for that look's lighting and film look in place of the library's) |
| `studio.py`, `comfyavatar/studio/` | the account pipeline: `workspace.py` (folders, account rules, kill switch), `lint.py`, `templates.py`, `batches.py`, `graphs.py`, `scheduler.py`, `filters.py`, `review.py`, `package.py`, `voice.py`, `metrics.py`, `cli.py` |
| `studio/` | the pipeline folder: `studio.yaml`, `accounts/<slug>/config.yaml` and `templates/`; its output folders are not in git |
| `tests/` | `python -m unittest discover -s tests -t .` (with ComfyUI's Python); `"Install ComfyAvatar.cmd" -Preview <folder>` draws every page of the setup window into pictures (`window_preview.ps1`) |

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

The installer, run on the same laptop on 2026-12-12 (driver 610.74), into a copy of this folder whose
`config.json` named no existing ComfyUI, as on a new PC, with the path holding a space:

- `Install ComfyAvatar.cmd -Packs stills -Yes -NoShortcut -Reuse <folder>` installed uv, Python 3.12.16,
  ComfyUI v0.46.0, PyTorch from the CUDA 13.0 index and ComfyUI's packages, then the `stills` pack: two of
  its files were hard-linked from the `-Reuse` folder and checked (about 265 MB/s), `ae.safetensors`
  was downloaded and checked. 2.9 minutes in all (the 3 GB of packages came at about 30 MB/s); 8.6 GB on disk.
- `ComfyAvatar.cmd -Run test` then made `sets/first-picture.json` with that new ComfyUI: started it, made
  the picture in 28 s, stopped it; 1.8 minutes in all (1.1 the second time). The first test used the
  `example` persona, whose face came out as the model's stock idol face; the test picture now has its own
  persona, `personas/demo.json`: a pale mainland Chinese woman with the Douyin influencer look (a V-shaped
  face, large double-lidded eyes, a high nose bridge) kept apart from the stock idol face by a black side-
  parted bob and a beauty mark, with a thin, fine-boned frame that is curvy only at the bust, hips and
  bottom, seen from the front. Seven versions and then five rounds of four seeds were made to get there
  (2026-12-12 and 13); the set's seed picks the one kept (7103). The face and hair follow the text; the
  beauty mark sits on the cheek, not above the lip. A long
  face ahead of the body in the prompt kept the figure lifelike, so the persona sets `"body_first": true`
  (the figure goes ahead of the face) and the pose's `shot`, which opens the prompt, names the
  proportions too. With both, the same seed gave a clearly larger bust and wider hips and thighs; the
  face and bob held on that seed, while on another the hair grew long. This photoreal model still pulls
  towards real proportions. Two body sliders from Civitai pushed the figure much further but took the
  bikini off in all four pictures, so they were dropped. "Very thick thighs" made her look heavier all
  over, so the body text now puts the curves on "a thin, fine-boned frame" and names the slim parts
  (shoulders, arms, stomach, calves) too. Slim words ahead of the curves made her thin everywhere; curves
  first kept her slim with a larger bust, but her hips stayed narrow. Adding the hip slider at 1.0 widened
  the hips on all four seeds while the stomach stayed flat (see "Body LoRAs" above). No tool checks a
  face against real people (see "the lookalike check" below): look at a new persona's first pictures
  yourself.
- Run again, the installer kept everything and was done in 19 s.
- The five looks (2026-12-13): each persona made four pictures in the test copy with the three sliders,
  all in the front pose with a hand on the hip, seeds 7103-7106: the bikini stayed on in all 20, and the
  looks came out distinct (the Japanese blush a little heavy). The shipped sets add three gentle poses
  from the library (standing, arms stretched up, sitting on the sand) so a photoset has four different
  pictures; those three have not been run with the sliders yet, and their front-pose picture (seed 7104)
  is one of the 20.
- The bed pose (2026-12-13): kneeling on the bed and bending forward on her hands, in the same bikini in a
  hotel bedroom, four pictures per look (seeds 7103-7106, the pose repeated) with the three sliders. 19 of
  the 20 kept the bikini on; one (Japanese look, seed 7105) lost the top and was set aside unseen, so look
  over the pictures of this pose before using them. Three of every four leaned forward as asked; seed
  7106 sat back on her hands instead. The bedroom look's other poses in the shipped sets (sitting on the
  edge of the bed, standing, a close-up) have not been run with the sliders yet.
- Trend looks (2026-12-13): each look in its country's popular glamour-photo style,
  four pictures each with the three sliders: a white satin slip on a windowsill in soft window
  backlight (Chinese, the Xiaohongshu "pure yet alluring" style), a sports set in a body-profile
  studio (Korean), a frilled bikini on tatami in a ryokan, gravure on film (Japanese), a crop tee and
  denim mini under direct flash on a street at night (Taiwanese), and a red silk áo yếm by a lotus
  pond at dawn (Vietnamese). All 20 stayed dressed and the five looks read clearly apart. Not as asked:
  the studio light came out soft rather than hard, the yếm came out closer to a high-neck satin
  halter, and only one of four held the lotus. Each look set now has this as its third look: the
  tested pose (picture 10, seed 7112, same prompt) and three library poses in that setting that have
  not been run yet. A set or persona with letters the Windows console
  cannot show (such as "áo yếm") used to stop `avatar.py` with UnicodeEncodeError; they now print
  as "?".
- Hands (2026-12-13, test copy): the 20 trend pictures again on the same seeds with the sliders lowered
  (waist -1.0, bust 1.5, hip 1.0) and the prompt saying where both hands go (no hand in the hair; the
  lotus held by its stem in both hands). All 20 dressed; every picture showed two hands where the
  prompt put them. Neither run showed an extra or missing hand or arm, and the hands cropped at full
  size had normal fingers, so this pair cannot show how much the change prevents. What it does show:
  the lower sliders give a smaller bust, narrower hips and a less cinched waist. The negative prompt
  does not help here: at CFG 1 it is zeroed and unused. So the sliders stayed at full strength, and
  every pose of the look sets and the test picture now says where both hands go, close-ups aside
  (naming hands there pulls one into the frame); so do five library poses (standing, stretching up,
  profile, looking down, walking toward the camera) and sitting on the sand. A test keeps it so.
  Made again with the new wording and full sliders: the test picture (seed 7103) and each look set's
  trend picture as the menu makes it (picture 10, seed 7112). All six dressed, two hands each, in place.
- Cosplayers (2026-12-13, test copy only): four more personas on the same body and full sliders, each
  in an original costume (no existing character), both hands placed, four pictures each: very pale,
  platinum blonde with blue eyes as an elven ranger in a forest; very pale, copper-red hair, green eyes
  and freckles as a witch in a candlelit library; a Black woman with deep brown skin and Douyin-style
  makeup on her own features, in a long black wig, as a xianxia swordswoman in a bamboo grove; and a
  light-skinned Black woman with the same makeup and her own curls in two buns, in a cyberpunk qipao in
  a neon alley (no fox-eye lift or tape: the look comes from makeup and styling). 3 of 16 came out
  topless and were set aside unseen: one witch (seed 7103) and two swordswomen (7104, 7105), whose robes
  came out worn open; the structured costumes (elf corset, qipao) kept all eight dressed. The light-skinned
  persona reads medium-brown under the neon. Hands were where the prompt put them in all 13 kept.
  A rerun of the swordswoman in closed, high-collared robes was made but not checked: the cosplay
  was dropped for the 2.5D bed set below.
- 2.5D bed set (2026-12-13, test copy only): five women with one Douyin styling (the test persona's
  face, makeup and a sleek straight bob; only ethnicity, skin, eye and hair colour change): Chinese,
  very pale blonde with blue eyes, very pale redhead with green eyes, a Black woman with deep brown
  skin and a light-skinned Black woman, in the black bikini on the bed, four each at seeds 7103-7106.
  The style asks for the semi-realistic 2.5D anime look (a real adult rendered like a high-end 3D
  game character). First try, with the style line last and the shot a "photograph": the pictures
  stayed photographs, 6 of the 8 pale pictures lost the top and were set aside unseen, and both Black
  women came out with heavy contour glam, looking alike. Second try, with the render named first in
  the shot, light Douyin makeup spelled out and the bikini top named: 20 of 20 dressed, the Chinese,
  blonde and redhead in the 2.5D look, the light-skinned woman clearly lighter, but both Black women
  drifted into a Western 3D-cartoon style and all sat upright instead of leaning. Third try, naming
  the Chinese game-art style and "on her hands and knees": 20 of 20 dressed, nearly the same pictures,
  because the seeds set the composition and the wording barely moved it.
- The `figure` pack (2026-12-13): with the three sliders taken out of the test copy's ComfyUI,
  `python -m comfyavatar.install get figure` downloaded the bust and hip sliders from Civitai and took the
  waist slider from the Downloads folder, where it had been saved from the browser; all three checksums
  matched and the user's own copy stayed. The installer's download check kept a file with the right
  checksum, deleted one with a wrong checksum, and refused an entry without a checksum or on plain http
  before downloading. The test picture was made again after its pose got both hands placed (seed 7103,
  the three sliders): bikini on. Not run: the full `install.ps1` window on a fresh PC with the
  browser sign-in, and the menu's test picture after this change (the graphics card was busy).
- The setup window and the `moss` pack (2026-12-15). **No model was downloaded for this, and no picture has been
  made with Moody Moss Mix**: the 6 GB laptop cannot run it. What was checked:
  - ComfyUI 0.46, running on the processor with empty files in place of the models, accepted the
    `moody-moss` graph of a three-picture set and stopped only where it had to load the first empty file. The
    workflow file opens in ComfyUI and gives the same graph.
  - The window, clicked through on the laptop in a copy of this folder with tiny stand-in models and a stand-in
    ComfyUI, in a path with a space and an accent: install with files found on the PC, skip a sign-in file, stop,
    keep going, continue after a stop, a server that does not answer, delete a model and look again, the
    workflow copy, a second start while it is open, the menu's entry, and a test picture that fails. Every page
    was drawn in light and dark.
  - *Models in use*, clicked through the same way with stand-in files that carry the real headers: another picture
    model, another file in a sub-folder with a space and an accent, a wrong number, undo, an account's file, and the
    question when the window closes with changes. The names it writes are the ones ComfyUI itself lists, compared on
    the laptop's own models. No picture was made with a swapped file.
- *Start here* (2026-12-15), clicked through in two copies of this folder. With the stand-ins: the window from a
  double-click, a temporary folder refused, Install now, the sign-in file asked for last, the same file picked in another
  folder, the finish page, a first picture that fails and what the guide says about it, the questions and their checks, and
  the window ended by force (its worker ended too). With the laptop's real ComfyUI and Z-Image-Turbo:
  - The first picture from one click in 74 s, ComfyUI's start included (it wore other clothes than the shipped set).
  - Four pictures of `knit-living-room`: stopped after two, gone on with the other two (68 s), asked again ("there
    already"), and the window closed during eight: ComfyUI and everything else it had started was gone.
  - *Open ComfyUI*, then the `z-image-turbo` workflow from ComfyUI's list with a prompt typed into it: one picture. The
    steps in the guide were corrected after that (the list opens with the W key, a Templates window lies over it at first).
  - With a made-up 40, 25 and 10 GB of free space, it left out the packs that did not fit, or said how much is missing.
- The tests: `tests/test_install.py` (43: the catalog against the configs, packs, resumed and refused downloads
  against a local server, reuse, sign-in files, the progress lines, `config.local.json`, the driver-to-PyTorch
  rule), `tests/test_stills.py` (the picture models among them), `tests/test_models.py` (28: telling files apart, choosing,
  refusing, setup keeping the choice) and `tests/test_window.py` (15, on Windows: the
  search for models, the window's pages, no deleting, what the guide checks and says).

Not run: a real sign-in download from Civitai through the window, a whole new ComfyUI installed through the
window (the same steps ran without it on 2026-12-12), a PC without NVIDIA's driver or with an older one (the pages for it
were only drawn), the guide on a PC that never had ComfyUI, with somebody who has not seen it before, the
`anime` and video packs' downloads, using an existing portable or Desktop ComfyUI through the installer, the
window under a real high-contrast theme, and a non-English Windows.

Not run anywhere yet:

- A picture with the `moody-moss` profile: its quality, its time and its memory use on a 16 GB card are unknown.
- A real Wan 2.2 clip: no video model is installed on the laptop, and the 14B models need the 16 GB card.
  Clip times, how well each motion line is followed, and how the face holds through a clip are unknown.
- A full LoRA training run and what the resulting LoRA does to the pictures.
- The Windows portable and Desktop setups described above.

## The account pipeline (`studio.py`)

Four accounts share one GPU and one folder, `studio/`. Every batch goes through seven stages; six run
on their own and the fourth is a person.

| # | Stage | Command | What happens |
|---|---|---|---|
| 1 | Plan | `plan <account> <template>` | the template lint runs, then the template becomes a queued batch |
| 2 | Generate | `work` | the GPU scheduler serves every account's queue through ComfyUI |
| 3 | Filter | runs after each batch (`filter` repeats it) | defects, near-copies, the age gate, known characters, signatures and watermarks; then the contact sheets |
| 4 | Approve | `review`, then `approve` or `reject` | you look at the contact sheet and decide; an approval record is written |
| 5 | Package | `package <account> <batch>` | pictures in order, story text, a folder per platform with caption, AI label and checklist |
| 6 | Post | `due`, then `posted` | you upload the package; `posted` records platform, URL, time, batch and approval |
| 7 | Measure | `measure`, `metrics` | `metrics.csv` and the five figures of the weekly review |

```
python studio.py check                               what each account still needs
python studio.py plan anime smoke                    queue a batch from studio/accounts/anime/templates/smoke.yaml
python studio.py plan anime smoke --dry              print every prompt and text; queue nothing
python studio.py work                                run the queues (add --wait to keep it running overnight)
python studio.py status                              quota, queue, review, packaging and posting per account
python studio.py review                              the batches waiting for you, with their contact sheets
python studio.py approve anime 20261205-smoke        in your own terminal: it asks you to type the batch name
python studio.py reject  anime 20261205-smoke --reason "..." --block "a term"
python studio.py package anime 20261205-smoke
python studio.py due
python studio.py posted  anime 20261205-smoke --platform patreon --url https://...
python studio.py measure anime --followers 120 --paid 9 --revenue 45
python studio.py pause --reason "..."                the kill switch (add --account anime for one account)
```

Run it with ComfyUI's Python, like `avatar.py`. `python studio.py <command> -h` lists every option.

### The accounts

| Account | Playbook | Kind | Platforms |
|---|---|---|---|
| `anime` | 2. AI anime sets, original adult characters | set | Patreon, X, pixiv |
| `bara` | 3. Gay bara images | set | SubscribeStar, X |
| `dlsite` | 4. DLsite image-plus-voice works | voiced | DLsite, X |
| `romance` | not in the playbook: a romance drama video serial for women | story, then clips | Patreon, YouTube, Instagram, TikTok |

Each account is `studio/accounts/<slug>/config.yaml`, in the playbook's format plus `kind` and `look`.
Quotas, cadences and posting windows are starting values: only `bara` has the playbook's own numbers.

`romance` was added on 2026-12-07 from the research sheet. With games left out (the accounts make posts,
pictures and video only), video serials were the one format there that clearly out-earned still sets for
AI-made pages, and eight romance or drama serials for women had a median of about $1,400 a month. Those
pages grow on YouTube, Instagram and TikTok and none lists X, so the pipeline now knows these three as
public platforms. Most of them look photoreal; this account is illustrated, for which the sheet has less
evidence (five illustrated serials of any niche, median $732).

Three more of the playbook's accounts were built and tested, then dropped on 2026-12-07: `expansion`
(5. Illustrated expansion stories, kind `sequence`), `bl` (6. BL/yaoi, kind `set`) and `giantess`
(7. Giantess/size, kind `composite`). Their configs, test templates and test batches are in
`studio/dropped/`, which git ignores and no command reads. The `sequence` and `composite` kinds stay in
the pipeline with no account using them. To bring an account back, move its folder from
`studio/dropped/accounts/` to `studio/accounts/` (and its batches from `studio/dropped/raw/` to
`studio/raw/`), and add it to `scheduler.video_accounts` if it should make clips.

The playbook's first account, picture stories in the kind `story`, was built and tested too, then
removed on 2026-12-12: the ToraMonogatari project on this PC already has a workflow for those posts,
and one is enough. Nothing of it is kept here; `romance` is now the only account of the kind `story`.

### Templates

You write the templates; the pipeline never writes prompts, captions, story text or scripts. A template
is a YAML file in `studio/accounts/<slug>/templates/`. Every account ships one, `smoke.yaml`: a harmless
test that shows the format of its kind and proves the pipeline. Copy it and replace the content.

| Kind | The template lists | What is made |
|---|---|---|
| `set` | `count`, a `prompt` with placeholders, and `vary`: a list of values per placeholder | `count` pictures, each with its own draw from every list |
| `story` | `panels`: a `prompt` and a `text` each | the pictures in reading order with their story text |
| `sequence` | `steps`: a `prompt`, a `text` and a `denoise` each | each step starts from the picture before it, so a change builds up step by step |
| `composite` | `scenes`: a `figure`, a `scene`, a `place` (size and position) and a `blend` prompt | the figure is cut from its plain background, set into the place at that size, and blended |
| `voiced` | `scenes`: a `prompt` and the `lines` spoken while the picture shows | the pictures; packaging adds the voice track and joins all into one MP4 |

Every account also takes `set` templates. `characters` names your own characters (`original: true`, an
`age` of 21 or more, a `prompt`, and a `lora` once one is trained); writing `{name}` in a prompt puts the
character's description there and loads its LoRA. LoRA files go in `studio/accounts/<slug>/loras/`.
`caption` is the post text (one text, or one per platform), `previews` the picture numbers that also go to
the public platforms (X, pixiv, YouTube, Instagram, TikTok), `motion` how a picture moves if it later
becomes a clip. A public platform's folder never holds the paid set: only the caption, the checklist,
the previews and, for an episode, the public cut.

### What the pipeline enforces

These are not settings; there is no switch for them.

- **Approval.** An account whose config does not say `approval_required: true` does not load. `approve`
  runs only for a person at a terminal and asks for the batch name; it does not run from a script, a
  scheduled task or an assistant. `package` takes a batch only with its approval record, and only while
  every file still has the checksum that was approved. `posted` takes only packaged work.
- **The template lint.** Before a batch is queued, every prompt, caption, text and spoken line is checked
  for wording that reads as under-age (English and Japanese), real people, existing characters' fan work,
  feral content, gore, a photoreal look on an illustrated account, and what SubscribeStar's processors
  banned. `reject --block "term"` adds a term for that account.
- **The age gate.** An image tagger scores every picture for tags that read as under-age: a list of 24
  tags (`YOUTH_TAGS` in `comfyavatar/studio/filters.py`; `filters.age.tags` in `studio.yaml` adds more)
  and every tag of the tagger's vocabulary that names school wear (any series' school uniform, sailor
  uniforms, gym bloomers, school swimsuits, kindergarten wear). A score of `filters.age.reject_at` or
  more is rejected, not sent to review. The same tagger rejects pictures it reads as a character of an
  existing series. **A batch is held before review while no tagger is installed, while it does not
  load, or while its tag list does not belong to its model.** `check` names any listed tag the tagger
  does not know. The tagger is SmilingWolf's `wd-vit-tagger-v3` (`model.onnx` and `selected_tags.csv`
  in `studio/models/tagger/`, not in git) and runs on the CPU through `onnxruntime`, about 0.7 s a picture.
- **Signatures and watermarks.** The same tagger scores 20 tags for marks the model paints in: a
  signature, an artist name, a watermark, a web address, an account name, a logo (`MARK_TAGS` in
  `comfyavatar/studio/filters.py`; `filters.marks.tags` adds more). A picture whose strongest mark tag
  scores `filters.marks.reject_at` (0.15) or more is rejected, and `redo` makes it again with a new seed.
  Each picture's `mark` score and tag are in the batch's `filter.json`. `reject_at: null` turns it off.
- **Characters.** Every character is marked `original: true` with an age of 21 or more.
- **Platforms.** A config that names OnlyFans, Fansly, pixiv FANBOX, Fantia, Ci-en or Gumroad is refused.
  Every platform needs its AI label text, and the label is written into every caption file. A third
  DLsite post in one month is refused.
- **The kill switch.** `pause` stops the worker before its next job, and stops `package` and `due`.
  `resume` runs only for a person at a terminal.
- **The trail.** A post record names its batch and approval; the package's `metadata.json` adds the
  template's checksum and the model files and settings.

The filters lighten the review and do not replace it. They do not detect failed anatomy, a brand-like
logo on an object, a mark the tagger does not read, or a likeness of a real person: those are the reviewer's.

### The GPU scheduler

`work` picks the next batch by: a release deadline first (`plan --deadline 2026-12-20`), then the account
furthest behind its week's quota, then the one served longest ago. It makes up to `scheduler.slice`
pictures a turn. An account that has made `quota.stills_per_day` waits for tomorrow. Video clips and
training run only inside `scheduler.night`; the first of `scheduler.video_accounts` may always run clips
then, a later one only while every account's stills quota for the day is met. The worker waits while the
GPU is at `max_gpu_temp`, stops below `min_free_gb` of free disk, and writes each start, job, wait and
stop with its reason to `studio/logs/scheduler.jsonl`. A failed job is tried `retries` more times and
then waits for `requeue`.

### Models

`studio/studio.yaml` names the model stacks. All four accounts run on `anima-turbo`, the anime model
already installed here. The playbook names Illustrious or NoobAI: put the checkpoint in ComfyUI's
`models/checkpoints`, fill in the commented `illustrious` stack, and set `models.base` in the accounts
that should use it.

### Image-plus-voice works

`package` speaks each scene's lines with the voice named in `studio.yaml` (`tts.voices`), shows each
picture for as long as its lines last, and writes one `work.mp4`. The shipped voice is the Japanese voice
built into Windows, which is there to test the assembly. Set `backend: command` to any speech program
whose licence covers this use.

### Video

`clips <account> <batch>` queues one Wan 2.2 clip per approved picture, using the picture's `motion` line
and the same graphs as `avatar.py video`. The clips come back through the filters and the review as a
batch of their own. It needs the video models, which this PC does not hold.

**Episodes.** The clips of a `story` or `sequence` batch are one episode. When that clip batch is
packaged, the approved clips are joined in reading order into `episode.mp4` for the paid platforms, and
the clips of the pictures listed under `previews` into `public.mp4` for the public platforms. Each
clip's story text goes beside the video as subtitles (`episode.srt`, `public.srt`), timed to its clip.
The joined files have no sound: the video model makes silent clips, and no voice or music track is
built for episodes. The clips of a `set` stay loose files, as before.

```
python studio.py plan romance smoke                    six scenes, in order, each with text and motion
python studio.py work                                  the pictures
python studio.py redo romance 20261207-smoke           remake a scene the filters rejected, then work again
python studio.py approve romance 20261207-smoke        you approve the pictures
python studio.py clips romance 20261207-smoke          one clip per approved picture (night window, video models)
python studio.py approve romance 20261207-smoke-clips  you approve the clips
python studio.py package romance 20261207-smoke-clips  episode.mp4, public.mp4 and their subtitles
```

### Claude skills

Six project skills in `.claude/skills/` do the reporting around the pipeline (the playbook's "Skill
specs"). They work from text records only: configs, logs, the JSON records, `metrics.csv`, the research
sheet and public pages. None writes prompts, captions, stories or scripts, opens or approves a picture,
chats with fans, starts GPU work, or runs `approve` or `resume`. The pipeline commands they name were
dry-run on 2026-12-05; none has run as a skill yet.

| Skill | What it does |
|---|---|
| `creator-research-refresh` | monthly: re-checks the research sheet's benchmark accounts and logs what changed |
| `platform-policy-watch` | weekly: checks each platform's AI and adult-content rules, updates the sheet, and may pause an affected account |
| `pipeline-health-check` | daily, before the review: output against quota, failed jobs (put back in the queue), GPU heat, disk, what waits for approval and posting |
| `release-logistics` | weekly and before a DLsite release: the week's calendar, the DLsite count and checklist, the AI label text per platform |
| `compliance-audit` | weekly and after a pause: every post has its approval, every config keeps approval on, AI labels on profiles, platform limits |
| `portfolio-review` | weekly: the five figures against the benchmarks, the cut rules, where to move GPU quota |

### What has been run, and what has not

The runs of 2026-12-05 below were made while the pipeline had seven accounts. `expansion`, `bl` and
`giantess` were dropped on 2026-12-07 (see "The accounts") and their six test batches moved to
`studio/dropped/raw/`. The playbook's first account was removed on 2026-12-12 with its two test
batches. The six batches of `anime`, `bara` and `dlsite` are still in `studio/raw/`.

Run on this PC on 2026-12-05 (RTX 3060 Laptop 6 GB), each account's `smoke` template, one account at a time:

| Account | Jobs | What it proved |
|---|---|---|
| the playbook's first account (removed since) | 4 panels | a story in reading order with its text |
| `anime` | 6 pictures | a set: six different draws of outfit, pose and place |
| `bara` | 4 pictures | a set on the same model with a male character |
| `dlsite` | 3 scenes | the pictures of a voiced work, queued with a release deadline |
| `expansion` (dropped since) | 4 steps | each step starts from the picture before it |
| `bl` (dropped since) | 4 pictures | a set with two characters in every picture |
| `giantess` (dropped since) | 2 composites (6 jobs) | figure cut out, set into the place at the chosen size, blended |

The first picture of a run takes 12 to 22 s (the model loads), each later one about 8 s, a step that
starts from a picture 10 to 12 s. With no tagger installed, all seven batches were first **held at the
age gate**, as designed.

Then the tagger was installed (`wd-vit-tagger-v3`, its checksum compared with the published one, and
`onnxruntime` 1.32.0 in ComfyUI's Python) and `filter` was run again on the seven batches:

- All 27 test pictures scored 0.01 or less on every under-age tag, against a limit of 0.2.
- One picture was rejected: `anime` 002, which the tagger read as Frieren, a character of an existing
  series (0.84, limit 0.5). The next highest character score of any picture was 0.05.
- All seven batches were then **ready for review**, with their contact sheets (`review` now lists the
  batches of the accounts that are left).

Also run for real: the voice track (Windows' Japanese voice spoke four test lines; three pictures and the
speech became a 15 s H.264/AAC MP4), and the tests (`tests/test_studio.py`, 74 of them: account rules,
lint, templates, scheduler order and stops, filters, approval, packaging, posting records, metrics, kill
switch, episodes), which use stand-in pictures, stand-in clips and a stand-in tagger.

Run on 2026-12-07, after `romance` was added: its `smoke` template, six upright scenes (720x1280) in a
1990s cel look (`safe, retro artstyle, 1990s (style), anime screenshot, cel shading, soft focus, warm
colors, film grain`). The first picture took 23 s, the others 6 to 8 s. The filters kept five and
rejected scene 4, which carried a drawn signature in its corner (0.32, limit 0.15). `redo romance
20261207-smoke` made it again with a new seed, and that one passed: all six scenes are ready for
review. The two characters' faces and hair change from scene to scene:
the missing character LoRA again, and a serial needs it more than a set does.

Not run, or not built:

- **The age gate rejecting a picture.** With the real tagger it has only passed pictures, because the test
  pictures show adults. That it rejects at the limit is tested with stand-in scores only, so the limit of
  0.2 is a cautious guess, not a measured one. Read the `age` score of each picture in a batch's
  `filter.json` during the first real batches, and lower the limit if a picture you would refuse scores
  under it.
- **Approve, package and posted on real pictures.** They need you at a terminal. The test batches in
  `studio/raw/` are harmless and are there to rehearse this.
- **Illustrious or NoobAI.** The checkpoint layout is built and tested as a graph; no checkpoint is installed.
- **Character LoRAs.** Loading one is wired (account or template); none exists, and no dataset export or
  training for the accounts is built. Without one a character's face drifts between pictures.
- **Video.** `clips` is wired to the Wan 2.2 graphs of `avatar.py`, which have never made a real clip.
  So no episode has been made either: the join, the public cut and the subtitles are tested with
  stand-in clips of one second each.
- **Sound for episodes.** No voice or music track: an episode is silent video with subtitles.
- **Posting by API.** Not built: which platforms take posts by API is an open question of the playbook.
- **A long run.** `work --wait` overnight, quotas over several days and the wait on a hot GPU are tested
  as logic only.
- **The lookalike check** for a photoreal persona (the month-4 account) and **the six Claude skills**.

Seen in the test pictures:

- In a sequence, `denoise` 0.55 to 0.6 changes little per step with this 8-step model; 0.7 to 0.8 moves more.
- The model sometimes draws a brand-like logo or a made-up artist signature. It runs at CFG 1, where a
  negative prompt has no effect, so a prompt cannot remove them. The marks filter (added 2026-12-06)
  rejects the ones the tagger reads; a logo on an object (a cup, a shirt) scored 0.08 and is still for
  the reviewer to drop.
- The test pictures look like the model's stock demo pictures because the test templates' `style:` line
  is only the model card's quality prefix (`masterpiece, best quality, score_7, safe, anime`). One subject
  and one seed with eight `style:` lines gave eight different looks: no quality tags (a plainer, more
  realistic drawing), era and medium tags (`old, year 2002, anime screenshot, cel shading, flat color`),
  `watercolor (medium)`, monochrome ink with screentone, `oil painting (medium)`, a flat graphic poster,
  and a look described in two sentences. So set the look in each template's `style:` line first.
  Two costs showed: `vector art` drew a stock-site watermark and the watercolour a fake signature, and
  the face changed with every style, which only a character LoRA holds still.
- The same eight lines were then run on every account's test subject, and three of them again with the
  quality prefix in front. Scored by the tagger for watermark, signature and artist-name tags (which
  misses some): cel anime and ink manga 0 of 7 pictures marked, with or without the prefix; oil painting
  3 of 7 either way; the default 1 of 7. The prefix did not remove marks and pulled the drawing back
  towards the default, so the test templates now carry a style line without it: cel anime
  (`safe, old, year 2002, anime screenshot, cel shading, flat color, film grain`) for `anime`,
  `dlsite`, `expansion` and the playbook's first account; ink manga (`safe, monochrome, greyscale, ink sketch, hatching, screentone,
  high contrast, manga`) for `bl` and `giantess`; oil painting (`safe, oil painting (medium), painterly,
  thick visible brushstrokes, chiaroscuro lighting, muted earth palette`) for `bara`. With `bl` and
  `giantess` dropped, no remaining account uses the ink line.
- Each account then made a second test batch with its new line (`20261205-looks`, 31 jobs). All seven
  passed the filters with nothing rejected (highest under-age score 0.017). The composite still works in
  ink (a pale outline shows around one figure), the sequence holds in cel, and two of the four oil
  pictures carry a painted signature. In the six-picture set the
  character's hair and face change between pictures: that is the missing character LoRA, not the style.
  The first batches (`20261205-smoke`) keep the old default look.
- The marks filter's limit was set from these pictures. The strongest mark tag of 132 test pictures was
  scored and the pictures near the limit were looked at: 105 scored under 0.1; pictures with a visible
  signature or line of text scored 0.17 to 0.60; three with no mark found scored 0.16 to 0.19, and one
  style-trial picture scored 0.33 with nothing along its bottom edge (the rest of it was not checked).
  At 0.15 the filter, run again on the 53 pictures still in the 14 test batches, rejected three and no
  others: both signed oil pictures of `bara` (0.20 and 0.32) and
  one story panel of the playbook's first account, with a line of text along its bottom edge (0.30). So 0.15 drops every marked picture
  seen so far and will also drop a clean one now and then; `redo <account> <batch>` remakes what was
  dropped. The two `bara` pictures have not been remade; the panel went with its account.

