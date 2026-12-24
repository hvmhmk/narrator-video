from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from narrator.history import History, Job, make_id
from narrator.jobs import JobQueue
from narrator.mux import build_filter
from narrator.pacing import apply_pacing, plan_pacing
from narrator.presets import apply_to, describe, names
from narrator.probe import Block, build_blocks, even_marks
from narrator.script import ScriptLine, budget_for, condense, fit_words
from narrator.settings import load_settings, resolve_mode
from narrator.transcribe import BlockText, Word
from narrator.tts import VoiceTake


def test_blocks_cover_duration(tmp_path: Path) -> None:
    marks = even_marks(60.0, 6)
    blocks = build_blocks(marks, 8.0)
    assert blocks[0].start == 0.0
    assert abs(blocks[-1].end - 60.0) < 0.01
    assert all(b.length <= 8.001 for b in blocks)


def test_budget_scales_with_duration() -> None:
    assert budget_for(0.5) < 3
    assert budget_for(1.0) <= budget_for(8.0)
    assert budget_for(8.0) <= 34


def test_fit_words_drops_dangling_conjunction() -> None:
    assert fit_words("satu dua tiga empat lima dan", 4) == "satu dua tiga empat."
    assert fit_words("", 5) == ""
    assert fit_words("dua kata", 4).endswith(".")


def test_condense_keeps_whole_clauses() -> None:
    text = "Satu kalimat penuh. Dua kalimat lagi di sini. Tiga."
    assert condense(text, 6) == "Satu kalimat penuh."


def _takes() -> list[VoiceTake]:
    return [
        VoiceTake(0, 0.0, 5.0, "hai", 4, 1.2, "/tmp/a.wav"),
        VoiceTake(1, 5.0, 9.0, "halo", 0, 1.5, "/tmp/b.wav"),
    ]


def test_filter_without_music_ducks_original() -> None:
    graph = build_filter(_takes(), 60.0, True, 1.5, False, 1)
    assert graph.count("adelay") == 2
    assert "[base][vsc]sidechaincompress" in graph
    assert "amix=inputs=2:normalize=0[aout]" in graph
    assert "asplit=2" in graph


def test_filter_with_music_ducks_both() -> None:
    graph = build_filter(_takes(), 60.0, True, 1.5, True, 2)
    assert "[1:a]" in graph and "[music]" in graph
    assert "asplit=3" in graph
    assert "amix=inputs=3:normalize=0[aout]" in graph


def test_filter_silent_source_without_takes() -> None:
    graph = build_filter([], 30.0, False, 1.5, False, 1)
    assert "anullsrc" in graph
    assert "[base]anull[aout]" in graph


def _settings(tmp_path: Path):
    src = tmp_path / "v.mp4"
    src.write_bytes(b"x" * 16)
    cfg = tmp_path / "c.json"
    cfg.write_text(json.dumps({
        "vision_base": "http://x/v1", "vision_model": "m", "vision_key": "k",
        "out_dir": str(tmp_path / "o"), "work_dir": str(tmp_path / "w"),
    }), encoding="utf-8")
    return load_settings(src, cfg)


def test_mode_resolution(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    assert resolve_mode(settings, False) == "vision"
    assert resolve_mode(settings, True) == "hybrid"


def test_preset_applies_known_fields(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    applied = apply_to(settings, "Alam/Dokumenter")
    assert applied.tts_rate == "+4%"
    assert applied.max_block == 7.0
    assert apply_to(settings, "tidak-ada") == settings
    assert "Alam/Dokumenter" in names()
    assert describe("Produk/Iklan").startswith("Produk/Iklan:")


def test_pacing_marks_silent_blocks() -> None:
    blocks = [Block(i, i * 5.0, (i + 1) * 5.0) for i in range(6)]
    texts = [BlockText(b.index, b.start, b.end, "kata",
                       [Word(b.start, b.start + 0.4, "kata", 0.9)])
             for b in blocks]
    lines = [ScriptLine(b.index, b.start, b.end, "narasi uji.", 10, "llm")
             for b in blocks]
    pacing = plan_pacing(blocks, texts, [(6.0, 12.0)], "audio", 0.10, 0.85, 2)
    result = apply_pacing(lines, pacing)
    assert pacing.rest
    assert 0 not in pacing.rest
    assert any(line.origin == "jeda" for line in result)


def test_history_roundtrip(tmp_path: Path) -> None:
    history = History(tmp_path / "hist.json")
    job = Job(job_id=make_id("a"), name="a.mp4", source="/x/a.mp4")
    history.add(job)
    history.update(job.job_id, status="selesai", size=5)
    assert history.get(job.job_id)["status"] == "selesai"
    assert len(history.rows()) == 1
    history.clear()
    assert history.rows() == []


def test_queue_caps_active_tasks() -> None:
    seen: list[Path] = []
    queue = JobQueue(lambda src, cfg: seen.append(src) or True,
                     emit=lambda rows: None, max_size=2)
    queue.start()
    assert queue.submit(Path("/x/1.mp4"), {}) is not None
    assert queue.submit(Path("/x/2.mp4"), {}) is not None
    assert queue.submit(Path("/x/3.mp4"), {}) is None
