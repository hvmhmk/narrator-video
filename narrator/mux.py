from __future__ import annotations

import subprocess
from pathlib import Path

from .probe import need_ffmpeg
from .tts import VoiceTake

FMT = "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo"


def _take_chain(input_index: int, take: VoiceTake, gain_db: float) -> str:
    delay_ms = max(0, int(round(take.start * 1000)))
    return (
        f"[{input_index}:a]{FMT},volume={gain_db:.1f}dB,"
        f"adelay={delay_ms}|{delay_ms}[g{take.index}]"
    )


def _base_chain(duration: float, has_audio: bool) -> str:
    if has_audio:
        return f"[0:a]highpass=f=55,{FMT}[base]"
    return (f"anullsrc=r=48000:cl=stereo,atrim=0:{duration:.3f},"
            f"{FMT}[base]")


def build_filter(takes: list[VoiceTake], duration: float,
                 has_audio: bool, gain_db: float = 1.5,
                 has_music: bool = False, first_take: int = 1,
                 music_gain: float = -16.0,
                 music_fade: float = 2.0) -> str:
    parts = [_base_chain(duration, has_audio)]
    spoken = [t for t in takes if t.file]

    if has_music:
        fade_out = max(0.0, duration - music_fade)
        parts.append(
            f"[1:a]{FMT},volume={music_gain:.1f}dB,"
            f"atrim=0:{duration:.3f},asetpts=N/SR/TB,"
            f"afade=t=in:st=0:d=1.5,"
            f"afade=t=out:st={fade_out:.3f}:d={music_fade:.1f}[music]"
        )

    for offset, take in enumerate(spoken):
        parts.append(_take_chain(first_take + offset, take, gain_db))

    if spoken:
        labels = "".join(f"[g{t.index}]" for t in spoken)
        if len(spoken) == 1:
            parts.append(f"{labels}anull[voice]")
        else:
            parts.append(
                f"{labels}amix=inputs={len(spoken)}:normalize=0:"
                f"dropout_transition=0[voice]"
            )
        parts.append("[voice]asplit=3[vmix][vsc][vsc2]"
                     if has_music else "[voice]asplit=2[vmix][vsc]")
        parts.append("[base][vsc]sidechaincompress="
                     "threshold=0.05:ratio=8:attack=12:release=320[duck]")
        if has_music:
            parts.append("[music][vsc2]sidechaincompress="
                         "threshold=0.06:ratio=5:attack=15:release=420[mduck]")
            parts.append("[duck][mduck][vmix]amix=inputs=3:normalize=0[aout]")
        else:
            parts.append("[duck][vmix]amix=inputs=2:normalize=0[aout]")
    else:
        if has_music:
            parts.append("[base][music]amix=inputs=2:normalize=0[aout]")
        else:
            parts.append("[base]anull[aout]")

    return ";".join(parts)


def mux(video: Path, takes: list[VoiceTake], dst: Path,
        duration: float, has_audio: bool,
        gain_db: float = 1.5, reencode: bool = False,
        music: Path | None = None,
        music_gain: float = -16.0,
        music_fade: float = 2.0) -> Path:
    spoken = [t for t in takes if t.file]
    dst.parent.mkdir(parents=True, exist_ok=True)

    cmd: list[str] = [need_ffmpeg(), "-y", "-hide_banner", "-loglevel", "error"]
    cmd += ["-i", str(video)]
    if music is not None:
        cmd += ["-stream_loop", "-1", "-i", str(music)]
    for take in spoken:
        cmd += ["-i", take.file]

    first_take = 2 if music is not None else 1
    graph = build_filter(takes, duration, has_audio, gain_db,
                         music is not None, first_take,
                         music_gain, music_fade)

    cmd += ["-filter_complex", graph, "-map", "0:v:0", "-map", "[aout]"]
    if reencode:
        cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", "20"]
    else:
        cmd += ["-c:v", "copy"]
    cmd += ["-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
            "-movflags", "+faststart", "-t", f"{duration:.3f}", str(dst)]

    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"mux gagal: {proc.stderr[-1200:]}")
    return dst
