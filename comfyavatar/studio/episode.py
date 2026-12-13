"""An episode of a video serial: the approved clips of a story, joined in reading order.

The clips the video model makes carry no sound, so the joined file has none; the story text of each
clip goes beside it as subtitles (.srt), timed to the clip it belongs to.
"""
import os
from fractions import Fraction
from pathlib import Path

from ..core import SetError


def join(clips, out_path, crf=18):
    """Join video files into one H.264 MP4, at the first clip's size and frame rate.
    Returns the length of each clip in seconds, in order."""
    try:
        import av
    except ImportError:
        raise SetError("joining clips needs PyAV: run this with ComfyUI's Python")
    if not clips:
        raise SetError("no clips to join")
    out_path = Path(out_path)
    part = out_path.with_name(out_path.stem + ".part.mp4")
    lengths, stream, rate, width, height, pts = [], None, None, 0, 0, 0
    try:
        with av.open(str(part), "w") as out:
            for clip in clips:
                frames = 0
                try:
                    src = av.open(str(clip))
                except (OSError, av.error.FFmpegError) as e:
                    raise SetError(f"{Path(clip).name} is not a video file this can read: {e}")
                with src:
                    if not src.streams.video:
                        raise SetError(f"{Path(clip).name} has no picture track")
                    if stream is None:
                        v = src.streams.video[0]
                        rate = Fraction(v.average_rate or 16).limit_denominator(1000)
                        width, height = v.width // 2 * 2, v.height // 2 * 2
                        stream = out.add_stream("libx264", rate=rate)
                        stream.width, stream.height, stream.pix_fmt = width, height, "yuv420p"
                        stream.options = {"crf": str(crf), "preset": "medium"}
                    for frame in src.decode(video=0):
                        # A new frame, so the clip's own clock does not carry into the joined file.
                        fresh = av.VideoFrame.from_ndarray(frame.to_ndarray(format="rgb24"), format="rgb24")
                        fresh = fresh.reformat(width=width, height=height, format="yuv420p")
                        fresh.pts = pts
                        pts += 1
                        frames += 1
                        out.mux(stream.encode(fresh))
                if not frames:
                    raise SetError(f"{Path(clip).name} holds no frames")
                lengths.append(frames / float(rate))
            out.mux(stream.encode(None))
    except Exception:
        part.unlink(missing_ok=True)
        raise
    os.replace(part, out_path)
    return lengths


def stamp(seconds):
    ms = round(seconds * 1000)
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def subtitles(texts, lengths):
    """SubRip text: each clip's story text shows for as long as its clip runs. Empty when no clip has text."""
    out, start, n = [], 0.0, 0
    for text, length in zip(texts, lengths):
        if str(text or "").strip():
            n += 1
            out.append(f"{n}\n{stamp(start)} --> {stamp(start + length)}\n{str(text).strip()}\n")
        start += length
    return "\n".join(out)
