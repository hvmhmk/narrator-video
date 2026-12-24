from __future__ import annotations

import argparse
import sys
from dataclasses import replace
from pathlib import Path

from .audio import prepare_audio
from .mux import mux
from .pacing import apply_pacing, freeze_spans, plan_pacing, summarize
from .presets import apply_to, names as preset_names
from .presets import describe as describe_preset
from .probe import build_blocks, even_marks, probe, scene_marks
from .script import build_script, load_script, save_script
from .settings import (MODES, WHISPER_MODELS, dump_settings, load_settings,
                       resolve_mode)
from .transcribe import assign, load_words, save_transcript, transcribe
from .tts import list_voices, load_takes, render_voice
from .vision import describe, merge_with_speech


def _reporter(report):
    def say(phase: str, note: str) -> None:
        print(note)
        if report:
            report(phase, 1, 1, note)

    return say


def cmd_run(args: argparse.Namespace, report=None) -> int:
    say = _reporter(report)

    settings = load_settings(args.source, args.config)

    chosen = getattr(args, "preset", None) or settings.video_preset
    if chosen:
        settings = apply_to(settings, chosen, settings.presets_file)
        say("preset", f"[preset] {describe_preset(chosen, settings.presets_file)}")

    if getattr(args, "mode", None):
        settings = replace(settings, mode=args.mode)
    if getattr(args, "whisper", None):
        settings = replace(settings, whisper_model=args.whisper)
    if getattr(args, "device", None):
        settings = replace(settings, whisper_device=args.device)
    if getattr(args, "music_gain", None) is not None:
        settings = replace(settings, music_gain_db=args.music_gain)

    dump_settings(settings, settings.work_dir / "settings.json")

    info = probe(settings.source)
    mode = resolve_mode(settings, info.has_audio)
    say("deteksi", f"[probe] {info.width}x{info.height} "
                   f"{info.duration:.1f}s "
                   f"audio={'ya' if info.has_audio else 'tidak'} mode={mode}")

    marks = scene_marks(settings.source, info.duration,
                        settings.scene_threshold, settings.min_scene)
    if len(marks) < 3:
        marks = even_marks(info.duration, settings.fallback_blocks)
    blocks = build_blocks(marks, settings.max_block)
    say("deteksi", f"[deteksi] {len(blocks)} blok narasi")

    wav = settings.audio_wav()
    if mode in ("audio", "hybrid"):
        prepare_audio(info, wav, settings.sample_rate)

    payload: dict = {"words": [], "language": mode, "full_text": ""}
    source_blocks: list = []
    viewed: list = []

    if mode in ("vision", "hybrid"):
        payload, viewed = describe(blocks, settings, report,
                                   getattr(args, "refresh_view", False))
        source_blocks = viewed
        say("nonton", f"[nonton] {sum(1 for b in viewed if b.text)} blok "
                      f"terlihat")

    if mode in ("audio", "hybrid"):
        speech = transcribe(wav, settings.whisper_model,
                            settings.whisper_device, settings.language)
        heard = assign(blocks, load_words(speech))
        say("dengar", f"[dengar] {len(speech['words'])} kata, "
                      f"bahasa={speech['language']}")
        if mode == "audio":
            payload, source_blocks = speech, heard
        else:
            source_blocks = merge_with_speech(viewed, heard)

    save_transcript(payload, source_blocks, settings.transcript_json())

    spans = freeze_spans(settings.source) if mode in ("vision", "hybrid") else []

    script_path = settings.script_json()
    if script_path.exists() and getattr(args, "reuse_script", False):
        lines = load_script(script_path)
        say("naskah", "[naskah] pakai ulang file lama")
    else:
        lines = build_script(source_blocks, settings,
                             payload.get("full_text", ""))
        say("naskah", f"[naskah] {sum(1 for l in lines if l.spoken)} "
                      f"baris terisi")

    pacing = plan_pacing(blocks, source_blocks, spans, mode,
                         settings.min_silence_ratio,
                         settings.static_coverage,
                         settings.silence_gap)
    lines = apply_pacing(lines, pacing)
    say("naskah", f"[jeda] {summarize(pacing)}")
    save_script(lines, script_path)

    voice_path = settings.work_dir / "voice.json"
    if voice_path.exists() and getattr(args, "reuse_voice", False):
        takes = load_takes(voice_path)
        say("suara", "[suara] pakai ulang take lama")
    else:
        result = render_voice(lines, settings, report)
        takes = load_takes(voice_path)
        say("suara", f"[suara] {result['terisi']} take, "
                     f"overflow={result['overflow']}")

    music = None
    raw_music = getattr(args, "music", None) or settings.music_file
    if raw_music:
        candidate = Path(raw_music).expanduser()
        if candidate.exists():
            music = candidate
            say("mux", f"[musik] {candidate.name}")
        else:
            say("mux", f"[musik] tidak ada: {candidate}")

    out = mux(settings.source, takes, settings.final_mp4(),
              info.duration, info.has_audio,
              settings.tts_gain_db, getattr(args, "reencode", False),
              music, settings.music_gain_db, settings.music_fade)
    say("mux", f"[selesai] {out}")
    return 0


def cmd_inspect(args: argparse.Namespace) -> int:
    settings = load_settings(args.source, args.config)
    if getattr(args, "preset", None):
        settings = apply_to(settings, args.preset, settings.presets_file)
    info = probe(settings.source)
    marks = scene_marks(settings.source, info.duration,
                        settings.scene_threshold, settings.min_scene)
    blocks = build_blocks(marks, settings.max_block)
    print(f"durasi={info.duration:.2f}s potongan={len(marks)} "
          f"blok={len(blocks)}")
    for block in blocks:
        print(f"  [{block.index:02d}] {block.start:7.2f} -> "
              f"{block.end:7.2f} ({block.length:.2f}s)")
    return 0


def cmd_voices(args: argparse.Namespace) -> int:
    import asyncio

    for name in asyncio.run(list_voices("id-ID")):
        print(name)
    return 0


def cmd_presets(args: argparse.Namespace) -> int:
    for name in preset_names():
        print(describe_preset(name))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser("narrator")
    sub = parser.add_subparsers(dest="cmd", required=True)

    run = sub.add_parser("run", help="video mentah ke video bernarasi")
    run.add_argument("source", type=Path)
    run.add_argument("-c", "--config", type=Path, default=None)
    run.add_argument("--mode", choices=list(MODES), default=None)
    run.add_argument("--preset", default=None, help=", ".join(preset_names()))
    run.add_argument("--whisper", choices=list(WHISPER_MODELS), default=None)
    run.add_argument("--device", choices=("auto", "cpu", "cuda"), default=None)
    run.add_argument("--music", default=None, help="file musik latar")
    run.add_argument("--music-gain", type=float, default=None)
    run.add_argument("--refresh-view", action="store_true")
    run.add_argument("--reencode", action="store_true")
    run.add_argument("--reuse-script", action="store_true")
    run.add_argument("--reuse-voice", action="store_true")
    run.set_defaults(func=cmd_run)

    inspect = sub.add_parser("inspect", help="lihat hasil deteksi")
    inspect.add_argument("source", type=Path)
    inspect.add_argument("-c", "--config", type=Path, default=None)
    inspect.add_argument("--preset", default=None)
    inspect.set_defaults(func=cmd_inspect, mode=None, report=None)

    voices = sub.add_parser("voices", help="daftar voice edge-tts")
    voices.set_defaults(func=cmd_voices)

    presets = sub.add_parser("presets", help="daftar preset video")
    presets.set_defaults(func=cmd_presets)

    args = parser.parse_args(argv)
    return args.func(args)


def entry() -> None:
    sys.exit(main())


if __name__ == "__main__":
    entry()
