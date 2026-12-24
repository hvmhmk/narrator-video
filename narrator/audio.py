from __future__ import annotations

import subprocess
from pathlib import Path

from .probe import MediaInfo, need_ffmpeg


def extract_wav(src: Path, dst: Path, sample_rate: int = 16000) -> Path:
    dst.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        need_ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(src),
        "-vn", "-ac", "1", "-ar", str(sample_rate),
        "-af", "highpass=f=80,afftdn=nr=8:nf=-30",
        "-c:a", "pcm_s16le",
        str(dst),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"ekstrak audio gagal: {proc.stderr[-800:]}")
    if not dst.exists() or dst.stat().st_size < 1024:
        raise RuntimeError(f"audio kosong: {dst}")
    return dst


def silence_wav(duration: float, dst: Path, sample_rate: int = 16000) -> Path:
    dst.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        need_ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi",
        "-i", f"anullsrc=channel_layout=mono:sample_rate={sample_rate}",
        "-t", f"{duration:.3f}",
        "-c:a", "pcm_s16le",
        str(dst),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"buat audio senyap gagal: {proc.stderr[-800:]}")
    return dst


def prepare_audio(info: MediaInfo, dst: Path,
                  sample_rate: int = 16000) -> Path:
    if info.has_audio:
        return extract_wav(info.path, dst, sample_rate)
    return silence_wav(info.duration, dst, sample_rate)
