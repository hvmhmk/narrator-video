from __future__ import annotations

import base64
import hashlib
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from .probe import Block, need_ffmpeg
from .transcribe import BlockText

SAMPLES = (0.18, 0.5, 0.82)
WORKERS = 4
CACHE = "viewed.json"

PROMPT = (
    "Kamu narator dokumenter alam yang menonton potongan video. "
    "Frame-framenya berurutan sesuai waktu. "
    "Balas SATU kalimat bahasa Indonesia tentang aksi yang benar-benar "
    "terjadi, bukan daftar objek. Sebut subjek, gerakan, dan tempatnya. "
    "Maksimal 24 kata. Tanpa pembuka, tanpa tanda kutip, tanpa label."
)


def _cache_path(settings) -> Path:
    return settings.work_dir / CACHE


def _seed(blocks: list[Block], settings) -> str:
    stat = settings.source.stat()
    parts = [
        settings.source.name, str(stat.st_size), str(int(stat.st_mtime)),
        str(settings.scene_threshold), str(settings.min_scene),
        str(settings.max_block), settings.vision_model,
        str(settings.vision_frames), str(settings.frame_width),
        str(len(blocks)),
    ]
    return hashlib.sha1("|".join(parts).encode()).hexdigest()[:16]


def load_cached(blocks: list[Block], settings) -> list[BlockText] | None:
    path = _cache_path(settings)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return None
    if data.get("seed") != _seed(blocks, settings):
        return None
    rows = data.get("blocks") or []
    if len(rows) != len(blocks):
        return None
    out: list[BlockText] = []
    for block, row in zip(blocks, rows):
        if int(row.get("index", -1)) != block.index:
            return None
        out.append(BlockText(block.index, block.start, block.end,
                             str(row.get("text", "")), []))
    return out


def save_cached(blocks: list[Block], out: list[BlockText], settings) -> None:
    payload = {
        "seed": _seed(blocks, settings),
        "blocks": [{"index": b.index, "text": b.text} for b in out],
    }
    path = _cache_path(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False),
                    encoding="utf-8")


def _pack(blocks: list[Block], out: list[BlockText]) -> dict:
    duration = round(blocks[-1].end, 3) if blocks else 0.0
    return {
        "language": "vision",
        "language_prob": 1.0 if any(b.text for b in out) else 0.0,
        "duration": duration,
        "words": [],
        "full_text": " ".join(b.text for b in out if b.text).strip(),
    }


def _grab(src: Path, t: float, dst: Path, width: int) -> Path | None:
    if dst.exists() and dst.stat().st_size > 512:
        return dst
    dst.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [need_ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
         "-ss", f"{max(0.0, t):.3f}", "-i", str(src),
         "-frames:v", "1", "-vf", f"scale={width}:-2",
         "-q:v", "3", str(dst)],
        capture_output=True, text=True,
    )
    if proc.returncode != 0 or not dst.exists() or dst.stat().st_size < 512:
        return None
    return dst


def _b64(path: Path) -> str:
    return base64.b64encode(path.read_bytes()).decode("ascii")


def _clean(raw: str) -> str:
    text = " ".join(raw.replace("\n", " ").split()).strip()
    text = text.strip('"').strip("'").strip()
    for cut in ("Frame", "frame", "Gambar", "gambar", "Berikut"):
        if text.startswith(cut):
            text = text.split(":", 1)[-1].strip()
    if len(text.split()) > 28:
        head = text.split(".")[0].strip()
        text = head if head else " ".join(text.split()[:24])
    if not text:
        return ""
    return text if text.endswith((".", "!", "?")) else text + "."


def describe_block(block: Block, settings) -> str:
    if not (settings.vision_base and settings.vision_model
            and settings.vision_key):
        raise RuntimeError("vision_base / vision_model / vision_key kosong")

    import httpx

    frames: list[Path] = []
    for k, frac in enumerate(SAMPLES[: max(1, settings.vision_frames)]):
        at = block.start + block.length * frac
        frame = _grab(settings.source, at,
                      settings.work_dir / "frames" / f"{block.index:04d}_{k}.jpg",
                      settings.frame_width)
        if frame is not None:
            frames.append(frame)

    if not frames:
        return ""

    content: list[dict] = [{
        "type": "text",
        "text": f"{PROMPT}\nDurasi potongan: {block.length:.1f} detik. "
                f"Jumlah frame: {len(frames)}.",
    }]
    for frame in frames:
        content.append({
            "type": "image_url",
            "image_url": {"url": f"data:image/jpeg;base64,{_b64(frame)}"},
        })

    url = settings.vision_base.rstrip("/") + "/chat/completions"
    headers = {
        "Authorization": f"Bearer {settings.vision_key}",
        "Content-Type": "application/json",
    }
    body = {
        "model": settings.vision_model,
        "temperature": 0.4,
        "max_tokens": 160,
        "messages": [{"role": "user", "content": content}],
    }
    try:
        with httpx.Client(timeout=120.0) as client:
            resp = client.post(url, headers=headers, json=body)
            resp.raise_for_status()
            raw = resp.json()["choices"][0]["message"]["content"]
        return _clean(str(raw))
    except Exception as exc:
        print(f"[nonton] blok {block.index} gagal: {exc}")
        return ""


def describe(blocks: list[Block], settings, report=None,
             refresh: bool = False) -> tuple[dict, list[BlockText]]:
    if not refresh:
        cached = load_cached(blocks, settings)
        if cached is not None:
            if report:
                report("nonton", 1, 1, f"pakai cache ({len(cached)} blok)")
            return _pack(blocks, cached), cached

    out: list[BlockText | None] = [None] * len(blocks)
    total = len(blocks)
    done = 0
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        jobs = {pool.submit(describe_block, b, settings): i
                for i, b in enumerate(blocks)}
        for fut in as_completed(jobs):
            i = jobs[fut]
            block = blocks[i]
            out[i] = BlockText(block.index, block.start, block.end,
                               fut.result(), [])
            done += 1
            if report:
                report("nonton", done, total, f"blok {done}/{total}")

    resolved = [b for b in out if b is not None]
    save_cached(blocks, resolved, settings)
    return _pack(blocks, resolved), resolved


def merge_with_speech(viewed: list[BlockText],
                      heard: list[BlockText]) -> list[BlockText]:
    by_index = {b.index: b for b in heard}
    merged: list[BlockText] = []
    for block in viewed:
        other = by_index.get(block.index)
        if other is None or not other.text.strip():
            merged.append(block)
            continue
        if not block.text.strip():
            merged.append(other)
            continue
        merged.append(BlockText(
            index=block.index,
            start=block.start,
            end=block.end,
            text=f"{block.text} {other.text}",
            words=other.words,
        ))
    return merged
