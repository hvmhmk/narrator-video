from __future__ import annotations

import json
import threading
from dataclasses import asdict, dataclass
from pathlib import Path

from .probe import Block

_MODEL_CACHE: dict[tuple[str, str], object] = {}
_MODEL_LOCK = threading.Lock()


@dataclass(frozen=True)
class Word:
    start: float
    end: float
    text: str
    prob: float

    @property
    def mid(self) -> float:
        return (self.start + self.end) / 2.0


@dataclass(frozen=True)
class BlockText:
    index: int
    start: float
    end: float
    text: str
    words: list[Word]

    @property
    def has_speech(self) -> bool:
        return bool(self.text.strip())

    @property
    def speech_ratio(self) -> float:
        span = max(0.001, self.end - self.start)
        spoken = sum(w.end - w.start for w in self.words)
        return min(1.0, spoken / span)


def _pick_device(requested: str) -> tuple[str, str]:
    if requested != "auto":
        compute = "float16" if requested == "cuda" else "int8"
        return requested, compute
    try:
        import torch

        if torch.cuda.is_available():
            return "cuda", "float16"
    except Exception:
        pass
    return "cpu", "int8"


def _load_model(name: str, device: str):
    from faster_whisper import WhisperModel

    key = (name, device)
    with _MODEL_LOCK:
        ready = _MODEL_CACHE.get(key)
    if ready is not None:
        return ready

    dev, compute = _pick_device(device)
    try:
        model = WhisperModel(name, device=dev, compute_type=compute)
    except Exception:
        model = WhisperModel(name, device="cpu", compute_type="int8")

    with _MODEL_LOCK:
        _MODEL_CACHE[key] = model
    return model


def transcribe(wav: Path, model_name: str = "small",
               device: str = "auto", language: str = "id") -> dict:
    model = _load_model(model_name, device)
    segments, info = model.transcribe(
        str(wav),
        language=language or None,
        beam_size=5,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 400},
        word_timestamps=True,
        condition_on_previous_text=False,
    )

    words: list[Word] = []
    for seg in segments:
        for w in (seg.words or []):
            token = (w.word or "").strip()
            if not token:
                continue
            words.append(Word(
                start=round(float(w.start), 3),
                end=round(float(w.end), 3),
                text=token,
                prob=round(float(getattr(w, "probability", 0.0)), 3),
            ))

    words.sort(key=lambda w: (w.start, w.end))
    return {
        "language": getattr(info, "language", language),
        "language_prob": round(
            float(getattr(info, "language_probability", 0.0)), 3),
        "duration": round(float(getattr(info, "duration", 0.0)), 3),
        "words": [asdict(w) for w in words],
    }


def load_words(payload: dict) -> list[Word]:
    return [Word(**w) for w in payload.get("words", [])]


def assign(blocks: list[Block], words: list[Word]) -> list[BlockText]:
    out: list[BlockText] = []
    cursor = 0
    total = len(words)
    for block in blocks:
        while cursor < total and words[cursor].mid < block.start:
            cursor += 1
        picked: list[Word] = []
        probe_at = cursor
        while probe_at < total and words[probe_at].mid < block.end:
            picked.append(words[probe_at])
            probe_at += 1
        cursor = probe_at
        out.append(BlockText(
            index=block.index,
            start=block.start,
            end=block.end,
            text=" ".join(w.text for w in picked).strip(),
            words=picked,
        ))
    return out


def save_transcript(payload: dict, blocks: list[BlockText], dst: Path) -> None:
    merged = dict(payload)
    merged["blocks"] = [
        {
            "index": b.index,
            "start": b.start,
            "end": b.end,
            "text": b.text,
            "speech_ratio": round(b.speech_ratio, 3),
            "words": [asdict(w) for w in b.words],
        }
        for b in blocks
    ]
    merged["full_text"] = " ".join(b.text for b in blocks if b.text).strip()
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps(merged, indent=2, ensure_ascii=False),
                   encoding="utf-8")
