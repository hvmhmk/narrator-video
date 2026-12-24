from __future__ import annotations

import asyncio
import json
import math
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path

from .probe import need_ffmpeg, need_ffprobe
from .script import ScriptLine, fit_words

MAX_RATE = 45
SLOT_PAD = 0.12
CONCURRENCY = 4


@dataclass(frozen=True)
class VoiceTake:
    index: int
    start: float
    end: float
    text: str
    rate_pct: int
    duration: float
    file: str

    @property
    def slot(self) -> float:
        return max(0.0, self.end - self.start)

    @property
    def overflow(self) -> float:
        return round(max(0.0, self.duration - self.slot), 3)


def _rate_str(pct: int) -> str:
    return f"+{pct}%" if pct >= 0 else f"{pct}%"


def probe_duration(path: Path) -> float:
    proc = subprocess.run(
        [need_ffprobe(), "-v", "error", "-show_entries", "format=duration",
         "-of", "json", str(path)],
        capture_output=True, text=True,
    )
    if proc.returncode != 0:
        return 0.0
    try:
        return float(json.loads(proc.stdout)["format"]["duration"])
    except (KeyError, ValueError, TypeError):
        return 0.0


async def _say(text: str, voice: str, rate_pct: int,
               pitch: str, dst: Path) -> None:
    import edge_tts

    comm = edge_tts.Communicate(text, voice,
                                rate=_rate_str(rate_pct), pitch=pitch)
    await comm.save(str(dst))


def _to_wav(src: Path, dst: Path) -> Path:
    proc = subprocess.run(
        [need_ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
         "-i", str(src), "-ar", "48000", "-ac", "2",
         "-c:a", "pcm_s16le", str(dst)],
        capture_output=True, text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"konversi wav gagal: {proc.stderr[-600:]}")
    return dst


def _trim_to(text: str, keep_ratio: float) -> str:
    tokens = text.split()
    if not tokens:
        return text
    keep = max(2, math.floor(len(tokens) * keep_ratio))
    if keep >= len(tokens):
        return text
    return fit_words(" ".join(tokens[:keep]), keep)


async def _one(line: ScriptLine, settings, voice_dir: Path,
               sem: asyncio.Semaphore) -> VoiceTake:
    async with sem:
        if not line.spoken:
            return VoiceTake(line.index, line.start, line.end, "", 0, 0.0, "")

        slot = max(0.6, (line.end - line.start) - SLOT_PAD)
        base_rate = int(
            str(settings.tts_rate).replace("%", "").replace("+", "") or 0)
        text = line.text
        rate = base_rate
        mp3 = voice_dir / f"{line.index:04d}.mp3"
        wav = voice_dir / f"{line.index:04d}.wav"

        await _say(text, settings.tts_voice, rate, settings.tts_pitch, mp3)
        dur = probe_duration(mp3)

        if dur > slot and dur > 0:
            needed = int(math.ceil((dur / slot - 1.0) * 100)) + base_rate + 2
            rate = min(MAX_RATE, max(base_rate, needed))
            if rate > base_rate:
                await _say(text, settings.tts_voice, rate,
                           settings.tts_pitch, mp3)
                dur = probe_duration(mp3)

        if dur > slot and dur > 0:
            shorter = _trim_to(text, slot / dur * 0.94)
            if shorter and shorter != text:
                text = shorter
                rate = base_rate
                await _say(text, settings.tts_voice, rate,
                           settings.tts_pitch, mp3)
                dur = probe_duration(mp3)

        _to_wav(mp3, wav)
        return VoiceTake(
            index=line.index,
            start=line.start,
            end=line.end,
            text=text,
            rate_pct=rate,
            duration=round(dur, 3),
            file=str(wav),
        )


async def _render(lines: list[ScriptLine], settings, report=None) -> dict:
    voice_dir = settings.voice_dir()
    voice_dir.mkdir(parents=True, exist_ok=True)
    sem = asyncio.Semaphore(CONCURRENCY)
    tasks = [asyncio.create_task(_one(line, settings, voice_dir, sem))
             for line in lines]
    takes: list[VoiceTake] = []
    done = 0
    for fut in asyncio.as_completed(tasks):
        takes.append(await fut)
        done += 1
        if report:
            report("suara", done, len(lines), f"take {done}/{len(lines)}")
    takes.sort(key=lambda t: t.index)
    return {
        "voice": settings.tts_voice,
        "rate": settings.tts_rate,
        "takes": [asdict(t) for t in takes],
        "terisi": sum(1 for t in takes if t.file),
        "overflow": sum(1 for t in takes if t.overflow > 0.02),
        "total_durasi": round(sum(t.duration for t in takes), 3),
    }


def render_voice(lines: list[ScriptLine], settings, report=None) -> dict:
    report_state = {"last": 0}

    def relay(phase: str, done: int, total: int, note: str) -> None:
        report_state["last"] = done
        if report:
            report(phase, done, total, note)

    result = asyncio.run(_render(lines, settings, relay))
    dst = settings.work_dir / "voice.json"
    dst.write_text(json.dumps(result, indent=2, ensure_ascii=False),
                   encoding="utf-8")
    return result


def load_takes(dst: Path) -> list[VoiceTake]:
    payload = json.loads(Path(dst).read_text(encoding="utf-8"))
    return [VoiceTake(**row) for row in payload["takes"]]


async def list_voices(prefix: str = "id-ID") -> list[str]:
    import edge_tts

    voices = await edge_tts.list_voices()
    return sorted(v["ShortName"] for v in voices
                  if v["ShortName"].startswith(prefix))
