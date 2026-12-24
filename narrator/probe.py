from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")

_PTS = re.compile(r"pts_time:([0-9.]+)")


def need_ffmpeg() -> str:
    if not FFMPEG:
        raise RuntimeError("ffmpeg tidak ada di PATH")
    return FFMPEG


def need_ffprobe() -> str:
    if not FFPROBE:
        raise RuntimeError("ffprobe tidak ada di PATH")
    return FFPROBE


@dataclass(frozen=True)
class MediaInfo:
    path: Path
    duration: float
    width: int
    height: int
    fps: float
    has_audio: bool
    audio_channels: int


@dataclass(frozen=True)
class Block:
    index: int
    start: float
    end: float

    @property
    def length(self) -> float:
        return max(0.0, self.end - self.start)


def _run(cmd: list[str]) -> tuple[int, str, str]:
    proc = subprocess.run(cmd, capture_output=True, text=True)
    return proc.returncode, proc.stdout, proc.stderr


def probe(src: Path) -> MediaInfo:
    code, out, err = _run(
        [need_ffprobe(), "-v", "error", "-print_format", "json",
         "-show_format", "-show_streams", str(src)]
    )
    if code != 0:
        raise RuntimeError(f"ffprobe gagal: {err[-800:]}")

    data = json.loads(out)
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if video is None:
        raise RuntimeError(f"tidak ada stream video: {src}")

    num, _, den = (video.get("avg_frame_rate") or "0/1").partition("/")
    fps = float(num) / float(den) if den and float(den) != 0 else 0.0
    duration = float(
        data.get("format", {}).get("duration")
        or video.get("duration")
        or 0.0
    )
    return MediaInfo(
        path=src,
        duration=duration,
        width=int(video.get("width") or 0),
        height=int(video.get("height") or 0),
        fps=round(fps, 3),
        has_audio=audio is not None,
        audio_channels=int((audio or {}).get("channels") or 0),
    )


def scene_marks(src: Path, duration: float,
                threshold: float = 0.32,
                min_scene: float = 1.2) -> list[float]:
    code, out, err = _run([
        need_ffmpeg(), "-hide_banner", "-nostats", "-i", str(src),
        "-filter_complex",
        f"select='gt(scene,{threshold})',metadata=print:file=-",
        "-an", "-f", "null", "-",
    ])
    if code != 0:
        raise RuntimeError(f"deteksi scene gagal: {err[-800:]}")

    hits = sorted({float(m) for m in _PTS.findall(out)})
    marks: list[float] = [0.0]
    for t in hits:
        if t - marks[-1] < min_scene:
            continue
        if duration - t < min_scene:
            continue
        marks.append(round(t, 3))
    if duration - marks[-1] > 0.05:
        marks.append(round(duration, 3))
    return marks


def even_marks(duration: float, count: int) -> list[float]:
    count = max(1, count)
    step = duration / count
    return [round(i * step, 3) for i in range(count)] + [round(duration, 3)]


def build_blocks(marks: list[float], max_block: float = 8.0) -> list[Block]:
    blocks: list[Block] = []
    for start, end in zip(marks, marks[1:]):
        span = end - start
        if span <= 0.05:
            continue
        parts = max(1, math.ceil(span / max_block))
        step = span / parts
        for k in range(parts):
            blocks.append(Block(
                index=len(blocks),
                start=round(start + k * step, 3),
                end=round(start + (k + 1) * step, 3),
            ))
    return blocks
