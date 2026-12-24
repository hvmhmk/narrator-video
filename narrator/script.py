from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path

from .transcribe import BlockText

WPS = 2.4
MARGIN = 0.9

_TAIL = {
    "dan", "atau", "yang", "di", "ke", "dari", "untuk", "dengan", "pada",
    "itu", "ini", "akan", "adalah", "karena", "saat", "ketika", "juga",
    "tapi", "bahwa", "sebagai", "oleh", "dalam", "serta", "lalu", "jadi",
}

_SENT = re.compile(r"(?<=[.!?])\s+")
_FENCE = re.compile(r"```(?:json)?|```", re.IGNORECASE)


@dataclass(frozen=True)
class ScriptLine:
    index: int
    start: float
    end: float
    text: str
    budget: int
    origin: str

    @property
    def spoken(self) -> bool:
        return bool(self.text.strip())


def budget_for(length: float, rate_pct: int = 0, cap: int = 34) -> int:
    speed = WPS * (1.0 + rate_pct / 100.0)
    usable = max(0.0, length - 0.25)
    return max(0, min(cap, int(usable * speed * MARGIN)))


def _strip_tail(tokens: list[str]) -> list[str]:
    kept = list(tokens)
    while kept and kept[-1].strip(".,;:!?—–").lower() in _TAIL:
        kept.pop()
    return kept


def fit_words(text: str, limit: int) -> str:
    clean = " ".join(text.split())
    if not clean or limit <= 0:
        return ""
    tokens = clean.split()
    if len(tokens) <= limit:
        return clean if clean[-1] in ".!?" else clean + "."
    kept = _strip_tail(tokens[:limit])
    if not kept:
        return ""
    body = " ".join(kept).rstrip(",;:—–")
    return body if body.endswith((".", "!", "?")) else body + "."


def condense(text: str, limit: int) -> str:
    clean = " ".join(text.split())
    if not clean or limit <= 0:
        return ""
    if len(clean.split()) <= limit:
        return fit_words(clean, limit)
    clauses = [c for c in _SENT.split(clean) if c.strip()]
    picked: list[str] = []
    for clause in clauses:
        if len(" ".join(picked + [clause]).split()) > limit:
            break
        picked.append(clause)
    if picked:
        return fit_words(" ".join(picked), limit)
    return fit_words(clean, limit)


SYSTEM_PROMPT = (
    "Kamu penulis naskah narasi video. Tulis dalam bahasa Indonesia, "
    "gaya narator dokumenter yang hangat dan langsung. "
    "Balas HANYA JSON array, tanpa penjelasan, tanpa pagar kode. "
    'Format: [{"index": 0, "text": "..."}]'
)


def _user_prompt(blocks: list[BlockText], budgets: list[int],
                 full_text: str, style: str) -> str:
    rows = []
    for block, limit in zip(blocks, budgets):
        rows.append({
            "index": block.index,
            "durasi_detik": round(block.end - block.start, 2),
            "maks_kata": limit,
            "transkrip": block.text[:400],
        })
    payload = {
        "gaya": style,
        "total_durasi_detik": round(blocks[-1].end, 2) if blocks else 0,
        "blok": rows,
    }
    return (
        "Tulis narasi untuk tiap blok berikut.\n"
        "Aturan wajib:\n"
        "1. Satu blok satu kalimat narasi, boleh dua kalimat pendek.\n"
        "2. JANGAN lewat dari maks_kata tiap blok.\n"
        "3. Blok dengan transkrip kosong tetap diberi narasi dari konteks.\n"
        "4. Jangan mengulang kalimat yang sama antar blok.\n"
        "5. Jangan menyebut kata transkrip, subtitle, atau detik.\n"
        f"Konteks keseluruhan:\n{full_text[:4000]}\n\n"
        f"Data blok:\n{json.dumps(payload, ensure_ascii=False, indent=1)}"
    )


def _post(settings, system: str, user: str) -> str:
    import httpx

    url = settings.llm_base.rstrip("/") + "/chat/completions"
    headers = {
        "Authorization": f"Bearer {settings.llm_key}",
        "Content-Type": "application/json",
    }
    body = {
        "model": settings.llm_model,
        "temperature": 0.7,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
    with httpx.Client(timeout=180.0) as client:
        resp = client.post(url, headers=headers, json=body)
        resp.raise_for_status()
        data = resp.json()
    return data["choices"][0]["message"]["content"]


def _parse(raw: str) -> dict[int, str]:
    cleaned = _FENCE.sub("", raw).strip()
    start = cleaned.find("[")
    end = cleaned.rfind("]")
    if start == -1 or end == -1:
        raise ValueError("balasan bukan JSON array")
    rows = json.loads(cleaned[start:end + 1])
    out: dict[int, str] = {}
    for row in rows:
        try:
            out[int(row["index"])] = str(row.get("text", ""))
        except (KeyError, TypeError, ValueError):
            continue
    return out


def build_script(blocks: list[BlockText], settings,
                 full_text: str) -> list[ScriptLine]:
    rate = int(str(settings.tts_rate).replace("%", "").replace("+", "") or 0)
    budgets = [
        budget_for(b.end - b.start, rate, settings.max_words_per_block)
        for b in blocks
    ]

    written: dict[int, str] = {}
    if settings.llm_base and settings.llm_model and settings.llm_key:
        prompt = _user_prompt(blocks, budgets, full_text, settings.llm_style)
        for attempt in range(2):
            try:
                written = _parse(_post(settings, SYSTEM_PROMPT, prompt))
                if written:
                    break
            except Exception as exc:
                if attempt == 1:
                    print(f"[naskah] llm gagal, mode ringkas: {exc}")

    lines: list[ScriptLine] = []
    for block, limit in zip(blocks, budgets):
        if limit < 3:
            lines.append(ScriptLine(block.index, block.start, block.end,
                                    "", limit, "pendek"))
            continue
        if block.index in written:
            text = fit_words(written[block.index], limit)
            origin = "llm"
        else:
            text = condense(block.text, limit)
            origin = "ringkas"
        if not text.strip():
            text = ""
            origin = "kosong"
        lines.append(ScriptLine(block.index, block.start, block.end,
                                text, limit, origin))
    return lines


def save_script(lines: list[ScriptLine], dst: Path) -> None:
    payload = {
        "lines": [asdict(line) for line in lines],
        "total_kata": sum(len(l.text.split()) for l in lines),
        "terisi": sum(1 for l in lines if l.spoken),
        "kosong": sum(1 for l in lines if not l.spoken),
    }
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps(payload, indent=2, ensure_ascii=False),
                   encoding="utf-8")


def load_script(dst: Path) -> list[ScriptLine]:
    payload = json.loads(dst.read_text(encoding="utf-8"))
    return [ScriptLine(**row) for row in payload["lines"]]
