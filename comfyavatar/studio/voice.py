"""The voice track of an image-plus-voice work: lines to speech, and pictures plus speech to one MP4.

A voice (studio.yaml, tts.voices) names its backend:

    sapi      a voice installed in Windows; good enough to test the assembly
    command   any text-to-speech program: {"backend": "command", "command": ["tts.exe", "--in", "{text_file}", "--out", "{out}"]}

Which speech model is licensed for commercial adult work is the operator's choice; nothing is bundled.
"""
import os
import subprocess
import tempfile
import wave
from pathlib import Path

from ..core import SetError

RATE = 44100
SAPI_SCRIPT = (
    "Add-Type -AssemblyName System.Speech; "
    "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
    "if ($env:STUDIO_TTS_VOICE) { $s.SelectVoice($env:STUDIO_TTS_VOICE) }; "
    "$s.Rate = [int]$env:STUDIO_TTS_RATE; "
    "$s.SetOutputToWaveFile($env:STUDIO_TTS_OUT); "
    "$s.Speak([IO.File]::ReadAllText($env:STUDIO_TTS_TEXT, [Text.Encoding]::UTF8)); "
    "$s.Dispose()"
)


def speak(text, out_wav, voice):
    """Write one WAV file that speaks the text."""
    out_wav = Path(out_wav)
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    backend = (voice or {}).get("backend")
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as f:
        f.write(text)
        text_file = f.name
    try:
        if backend == "sapi":
            env = dict(os.environ, STUDIO_TTS_VOICE=str(voice.get("name", "")), STUDIO_TTS_RATE=str(int(voice.get("rate", 0))),
                       STUDIO_TTS_OUT=str(out_wav), STUDIO_TTS_TEXT=text_file)
            command = ["powershell", "-NoProfile", "-NonInteractive", "-Command", SAPI_SCRIPT]
        elif backend == "command":
            parts = voice.get("command")
            if not isinstance(parts, list) or not parts:
                raise SetError('a "command" voice needs "command": the program and its arguments as a list, with {text_file} and {out}')
            env = None
            command = [str(p).replace("{text_file}", text_file).replace("{out}", str(out_wav)) for p in parts]
        else:
            raise SetError('a voice needs "backend": sapi or command')
        try:
            done = subprocess.run(command, env=env, capture_output=True, text=True, timeout=1800)
        except (OSError, subprocess.SubprocessError) as e:
            raise SetError(f"the voice program did not run: {e}")
        if done.returncode != 0 or not out_wav.exists() or out_wav.stat().st_size < 100:
            raise SetError(f"the voice program made no speech: {(done.stderr or done.stdout).strip()[:400]}")
    finally:
        os.unlink(text_file)
    return out_wav


def wav_seconds(path):
    with wave.open(str(path), "rb") as w:
        return w.getnframes() / w.getframerate()


def samples_of(path):
    """A sound file as mono float samples at RATE."""
    import av
    import numpy
    resampler = av.AudioResampler(format="fltp", layout="mono", rate=RATE)
    parts = []
    with av.open(str(path)) as src:
        for frame in src.decode(audio=0):
            for out in resampler.resample(frame):
                parts.append(out.to_ndarray()[0])
        for out in resampler.resample(None):
            parts.append(out.to_ndarray()[0])
    return numpy.concatenate(parts).astype(numpy.float32) if parts else numpy.zeros(0, dtype=numpy.float32)


def assemble(scenes, out_path, fps=12, gap=0.6, still_seconds=3.0, crf=18):
    """scenes is [(picture path, [sound paths])]. Each picture shows while its sounds play (or for
    still_seconds when it has none), with a short pause after each sound. Returns the length in seconds."""
    try:
        import av
        import numpy
        from PIL import Image
    except ImportError:
        raise SetError("assembling the work needs PyAV and Pillow: run this with ComfyUI's Python")
    if not scenes:
        raise SetError("no scenes to assemble")
    with Image.open(scenes[0][0]) as first:
        width, height = first.width // 2 * 2, first.height // 2 * 2
    out_path = Path(out_path)
    part = out_path.with_name(out_path.stem + ".part.mp4")
    pause = numpy.zeros(int(RATE * gap), dtype=numpy.float32)
    video_pts = audio_pts = 0
    with av.open(str(part), "w") as out:
        v = out.add_stream("libx264", rate=fps)
        v.width, v.height, v.pix_fmt = width, height, "yuv420p"
        v.options = {"crf": str(crf), "preset": "medium", "tune": "stillimage"}
        a = out.add_stream("aac", rate=RATE)
        a.layout = "mono"
        for picture, sounds in scenes:
            track = [numpy.concatenate([samples_of(s), pause]) for s in sounds]
            audio = numpy.concatenate(track) if track else numpy.zeros(int(RATE * still_seconds), dtype=numpy.float32)
            with Image.open(picture) as im:
                frame = av.VideoFrame.from_image(im.convert("RGB").resize((width, height), Image.LANCZOS))
            frame = frame.reformat(format="yuv420p")
            # Keep picture and sound in step over the whole work: count frames from the running sound length.
            frames = round((audio_pts + len(audio)) / RATE * fps) - video_pts
            for _ in range(max(1, frames)):
                frame.pts = video_pts
                video_pts += 1
                out.mux(v.encode(frame))
            for start in range(0, len(audio), 1024):
                chunk = audio[start:start + 1024]
                af = av.AudioFrame.from_ndarray(chunk[None, :], format="fltp", layout="mono")
                af.sample_rate = RATE
                af.pts = audio_pts
                audio_pts += len(chunk)
                out.mux(a.encode(af))
        out.mux(v.encode(None))
        out.mux(a.encode(None))
    os.replace(part, out_path)
    return audio_pts / RATE
