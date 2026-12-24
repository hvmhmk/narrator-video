from __future__ import annotations

import json
import os
from dataclasses import dataclass, replace
from pathlib import Path

MODES = ("auto", "audio", "vision", "hybrid")

WHISPER_MODELS: dict[str, str] = {
    "tiny": "39 MB - cepat, kasar",
    "base": "74 MB - dasar",
    "small": "244 MB - seimbang (default)",
    "medium": "769 MB - audio berisik",
    "large-v3": "1.5 GB - paling akurat",
}


@dataclass(frozen=True)
class Settings:
    source: Path
    out_dir: Path
    work_dir: Path

    mode: str = "auto"

    scene_threshold: float = 0.32
    min_scene: float = 1.2
    max_block: float = 8.0
    fallback_blocks: int = 24

    whisper_model: str = "small"
    whisper_device: str = "auto"
    language: str = "id"

    vision_base: str = ""
    vision_model: str = ""
    vision_key: str = ""
    vision_frames: int = 3
    frame_width: int = 768

    llm_base: str = ""
    llm_model: str = ""
    llm_key: str = ""
    llm_style: str = "narator dokumenter, hangat, tidak lebay"

    tts_voice: str = "id-ID-ArdiNeural"
    tts_rate: str = "+0%"
    tts_pitch: str = "+0Hz"
    tts_gain_db: float = 1.5

    max_words_per_block: int = 34
    sample_rate: int = 16000

    min_silence_ratio: float = 0.10
    static_coverage: float = 0.85
    silence_gap: int = 2

    music_file: str = ""
    music_gain_db: float = -16.0
    music_fade: float = 2.0

    video_preset: str = ""
    presets_file: Path | None = None

    def ensure_dirs(self) -> "Settings":
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.work_dir.mkdir(parents=True, exist_ok=True)
        return self

    def audio_wav(self) -> Path:
        return self.work_dir / "source.wav"

    def transcript_json(self) -> Path:
        return self.work_dir / "transcript.json"

    def blocks_json(self) -> Path:
        return self.work_dir / "blocks.json"

    def script_json(self) -> Path:
        return self.work_dir / "script.json"

    def voice_dir(self) -> Path:
        return self.work_dir / "voice"

    def final_mp4(self) -> Path:
        return self.out_dir / f"{self.source.stem}_narasi.mp4"


def _coerce(raw: dict) -> dict:
    out = dict(raw)
    for key in ("source", "out_dir", "work_dir", "presets_file"):
        if out.get(key):
            out[key] = Path(out[key]).expanduser().resolve()
    return out


def load_settings(source: Path, config_path: Path | None) -> Settings:
    payload: dict = {}
    if config_path is not None and Path(config_path).exists():
        payload = json.loads(Path(config_path).read_text(encoding="utf-8"))
    elif Path("narrator.json").exists():
        payload = json.loads(Path("narrator.json").read_text(encoding="utf-8"))

    env_map = {
        "NARRATOR_MODE": ("mode", str),
        "NARRATOR_LLM_BASE": ("llm_base", str),
        "NARRATOR_LLM_MODEL": ("llm_model", str),
        "NARRATOR_LLM_KEY": ("llm_key", str),
        "NARRATOR_VISION_BASE": ("vision_base", str),
        "NARRATOR_VISION_MODEL": ("vision_model", str),
        "NARRATOR_VISION_KEY": ("vision_key", str),
        "NARRATOR_VISION_FRAMES": ("vision_frames", int),
        "NARRATOR_VOICE": ("tts_voice", str),
        "NARRATOR_WHISPER": ("whisper_model", str),
        "NARRATOR_LANGUAGE": ("language", str),
        "NARRATOR_SCENE_THRESHOLD": ("scene_threshold", float),
    }
    for env_key, (field_name, caster) in env_map.items():
        value = os.environ.get(env_key)
        if value:
            payload[field_name] = caster(value)

    src = Path(source).expanduser().resolve()
    payload["source"] = src
    payload.setdefault("out_dir", src.parent / "narration_out")
    payload.setdefault("work_dir", src.parent / ".narration_work")

    settings = Settings(**_coerce(payload))
    if not settings.source.exists():
        raise FileNotFoundError(f"sumber tidak ada: {settings.source}")
    return settings.ensure_dirs()


def dump_settings(settings: Settings, path: Path) -> None:
    payload = {}
    for key, value in settings.__dict__.items():
        payload[key] = str(value) if isinstance(value, Path) else value
    Path(path).write_text(json.dumps(payload, indent=2, ensure_ascii=False),
                          encoding="utf-8")


def vision_ready(settings: Settings) -> bool:
    return bool(settings.vision_base and settings.vision_model
                and settings.vision_key)


def resolve_mode(settings: Settings, has_audio: bool) -> str:
    chosen = settings.mode if settings.mode in MODES else "auto"
    if chosen != "auto":
        if chosen in ("vision", "hybrid") and not vision_ready(settings):
            raise RuntimeError(
                "mode butuh vision_base / vision_model / vision_key")
        if chosen == "hybrid" and not has_audio:
            print("[mode] hybrid tanpa audio -> jadi vision")
            return "vision"
        return chosen
    if vision_ready(settings):
        return "hybrid" if has_audio else "vision"
    if not has_audio:
        print("[mode] video bisu tanpa model vision -> narasi dari potongan")
    return "audio"
