from __future__ import annotations

import dataclasses
import json
from pathlib import Path

BUILTIN: dict[str, dict] = {
    "Alam/Dokumenter": {
        "scene_threshold": 0.32, "max_block": 7.0,
        "max_words_per_block": 30, "tts_rate": "+4%",
        "min_silence_ratio": 0.10, "static_coverage": 0.85,
        "silence_gap": 2, "vision_frames": 3,
        "tts_voice": "id-ID-ArdiNeural",
        "llm_style": "narator dokumenter alam, tenang, present tense",
    },
    "Vlog/Talking head": {
        "scene_threshold": 0.45, "max_block": 10.0,
        "max_words_per_block": 44, "tts_rate": "+0%",
        "min_silence_ratio": 0.08, "static_coverage": 0.92,
        "silence_gap": 3, "vision_frames": 1,
        "tts_voice": "id-ID-GadisNeural",
        "llm_style": "teman ngobrol, santai, langsung ke inti",
    },
    "Tutorial/Screencast": {
        "scene_threshold": 0.22, "max_block": 9.0,
        "max_words_per_block": 38, "tts_rate": "+0%",
        "min_silence_ratio": 0.12, "static_coverage": 0.90,
        "silence_gap": 2, "vision_frames": 2,
        "tts_voice": "id-ID-ArdiNeural",
        "llm_style": "pengajar sabar, satu langkah satu kalimat",
    },
    "Produk/Iklan": {
        "scene_threshold": 0.28, "max_block": 5.0,
        "max_words_per_block": 20, "tts_rate": "+8%",
        "min_silence_ratio": 0.06, "static_coverage": 0.80,
        "silence_gap": 1, "vision_frames": 3,
        "tts_voice": "id-ID-GadisNeural",
        "llm_style": "promosi tajam, kalimat pendek, tanpa basa-basi",
    },
    "Pemandangan/Sinematik": {
        "scene_threshold": 0.18, "max_block": 12.0,
        "max_words_per_block": 26, "tts_rate": "+0%",
        "min_silence_ratio": 0.14, "static_coverage": 0.75,
        "silence_gap": 4, "vision_frames": 2,
        "tts_voice": "id-ID-ArdiNeural",
        "llm_style": "puitis singkat, banyak jeda, tidak menjelaskan",
    },
    "Berita/Wawancara": {
        "scene_threshold": 0.50, "max_block": 8.0,
        "max_words_per_block": 36, "tts_rate": "+2%",
        "min_silence_ratio": 0.09, "static_coverage": 0.92,
        "silence_gap": 3, "vision_frames": 1,
        "tts_voice": "id-ID-ArdiNeural",
        "llm_style": "penyiar berita, netral, tanpa opini",
    },
}


def catalog(extra_file: Path | None = None) -> dict[str, dict]:
    table = dict(BUILTIN)
    if extra_file is not None and Path(extra_file).exists():
        try:
            custom = json.loads(Path(extra_file).read_text(encoding="utf-8"))
        except ValueError:
            custom = {}
        if isinstance(custom, dict):
            for name, patch in custom.items():
                if isinstance(patch, dict):
                    table[name] = {**table.get(name, {}), **patch}
    return table


def names(extra_file: Path | None = None) -> list[str]:
    return list(catalog(extra_file).keys())


def apply_to(settings, name: str, extra_file: Path | None = None):
    table = catalog(extra_file)
    if name not in table:
        return settings
    valid = {f.name for f in dataclasses.fields(settings)}
    patch = {k: v for k, v in table[name].items() if k in valid}
    return dataclasses.replace(settings, **patch)


def describe(name: str, extra_file: Path | None = None) -> str:
    table = catalog(extra_file)
    if name not in table:
        return f"{name}: tidak dikenal"
    patch = table[name]
    keys = ("max_block", "max_words_per_block", "scene_threshold", "tts_rate")
    bits = " ".join(f"{k}={patch[k]}" for k in keys if k in patch)
    return f"{name}: {bits}"
