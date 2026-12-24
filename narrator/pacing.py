from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, replace

from .probe import Block, need_ffmpeg
from .script import ScriptLine
from .transcribe import BlockText

_FREEZE_START = re.compile(r"freeze_start:\s*([0-9.]+)")
_FREEZE_END = re.compile(r"freeze_end:\s*([0-9.]+)")


@dataclass(frozen=True)
class Pacing:
    rest: set[int]
    reason: dict[int, str]

    def is_rest(self, index: int) -> bool:
        return index in self.rest


def freeze_spans(src, noise: float = 0.003,
                 min_len: float = 1.0) -> list[tuple[float, float]]:
    proc = subprocess.run(
        [need_ffmpeg(), "-hide_banner", "-nostats", "-i", str(src), "-an",
         "-vf", f"freezedetect=n={noise}:d={min_len}",
         "-map", "0:v:0", "-f", "null", "-"],
        capture_output=True, text=True,
    )
    if proc.returncode != 0:
        return []

    starts = [float(x) for x in _FREEZE_START.findall(proc.stderr)]
    ends = [float(x) for x in _FREEZE_END.findall(proc.stderr)]
    spans: list[tuple[float, float]] = []
    for i, start in enumerate(starts):
        if i < len(ends) and ends[i] > start:
            spans.append((start, ends[i]))
    return spans


def _overlap(block: Block, spans: list[tuple[float, float]]) -> float:
    total = 0.0
    for start, end in spans:
        lo = max(block.start, start)
        hi = min(block.end, end)
        if hi > lo:
            total += hi - lo
    return total / max(0.001, block.length)


def plan_pacing(blocks: list[Block], source_blocks: list[BlockText],
                spans: list[tuple[float, float]], mode: str,
                min_silence_ratio: float = 0.10,
                static_coverage: float = 0.85,
                min_gap: int = 2) -> Pacing:
    by_index = {b.index: b for b in source_blocks}
    static = {b.index: _overlap(b, spans) for b in blocks}

    rest: set[int] = set()
    reason: dict[int, str] = {}
    last_rest = -99

    for block in blocks:
        if block.index == 0:
            continue
        view = by_index.get(block.index)
        spoken = view.speech_ratio if view else 1.0
        still = static.get(block.index, 0.0)
        gap = block.index - last_rest

        if mode in ("audio", "hybrid") and spoken <= min_silence_ratio:
            if gap >= min_gap:
                rest.add(block.index)
                reason[block.index] = f"bisu {spoken:.0%}"
                last_rest = block.index
            continue

        if still >= static_coverage and gap >= max(min_gap, 3):
            if mode == "vision" or spoken <= min_silence_ratio * 2:
                rest.add(block.index)
                reason[block.index] = f"statis {still:.0%}"
                last_rest = block.index

    return Pacing(rest=rest, reason=reason)


def apply_pacing(lines: list[ScriptLine], pacing: Pacing) -> list[ScriptLine]:
    out: list[ScriptLine] = []
    for line in lines:
        if pacing.is_rest(line.index) and line.spoken:
            out.append(replace(line, text="", origin="jeda"))
        else:
            out.append(line)
    return out


def summarize(pacing: Pacing) -> str:
    if not pacing.rest:
        return "tanpa jeda"
    items = ", ".join(
        f"{i}:{why}" for i, why in sorted(pacing.reason.items())[:6])
    more = "" if len(pacing.reason) <= 6 else f" (+{len(pacing.reason) - 6})"
    return f"{len(pacing.rest)} jeda - {items}{more}"
