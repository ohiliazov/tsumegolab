"""Encodes frames to an Instagram-friendly MP4 (H.264, yuv420p, 30 fps, faststart)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from .render import Frame, Renderer


def ffmpeg_exe() -> str:
    if exe := shutil.which("ffmpeg"):
        return exe
    import imageio_ffmpeg

    return imageio_ffmpeg.get_ffmpeg_exe()


def encode(
    frames: list[Frame],
    renderer: Renderer,
    out: Path,
    fps: int = 30,
    transition: float = 0.22,
) -> float:
    """Renders and encodes ``frames``; returns the video duration in seconds.

    Stones that appear or disappear between consecutive frames are animated over
    ``transition`` seconds (capped at half of the frame's own duration).
    """
    W, H = renderer.fmt.width, renderer.fmt.height
    cmd = [
        ffmpeg_exe(), "-y", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(fps), "-i", "-",
        "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
        "-movflags", "+faststart", "-r", str(fps), str(out),
    ]  # fmt: skip
    out.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    elapsed = 0.0
    emitted = 0
    prev = None
    try:
        for frame in frames:
            n_trans = 0
            if prev is not None and frame.animate and prev.stones != frame.snapshot.stones:
                n_trans = max(1, min(round(transition * fps), int(frame.duration * fps / 2)))
                for i in range(1, n_trans + 1):
                    img = renderer.render(frame, prev, i / (n_trans + 1))
                    proc.stdin.write(img.tobytes())
                    emitted += 1
            elapsed += frame.duration
            target = max(round(elapsed * fps), emitted + 1)
            data = renderer.render(frame).tobytes()
            for _ in range(target - emitted):
                proc.stdin.write(data)
            emitted = target
            prev = frame.snapshot
        proc.stdin.close()
    except BrokenPipeError:
        pass
    err = proc.stderr.read().decode() if proc.stderr else ""
    if proc.wait() != 0:
        raise RuntimeError(f"ffmpeg failed: {err.strip()}")
    return emitted / fps
