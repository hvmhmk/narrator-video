from __future__ import annotations

import hashlib
import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

MAX_ITEMS = 60


@dataclass
class Job:
    job_id: str
    name: str
    source: str
    output: str = ""
    output_name: str = ""
    mode: str = "auto"
    voice: str = ""
    status: str = "jalan"
    when: float = field(default_factory=time.time)
    size: int = 0
    seconds: float = 0.0
    cfg: dict = field(default_factory=dict)


def make_id(source: str) -> str:
    stamp = f"{time.time():.6f}:{source}"
    return hashlib.sha1(stamp.encode()).hexdigest()[:10]


class History:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def rows(self) -> list[dict]:
        if not self.path.exists():
            return []
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except ValueError:
            return []
        return data if isinstance(data, list) else []

    def _save(self, rows: list[dict]) -> None:
        rows.sort(key=lambda r: r.get("when", 0), reverse=True)
        self.path.write_text(
            json.dumps(rows[:MAX_ITEMS], indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def add(self, job: Job) -> Job:
        rows = [r for r in self.rows() if r.get("job_id") != job.job_id]
        rows.insert(0, asdict(job))
        self._save(rows)
        return job

    def update(self, job_id: str, **fields) -> None:
        rows = self.rows()
        for row in rows:
            if row.get("job_id") == job_id:
                row.update(fields)
                break
        self._save(rows)

    def get(self, job_id: str) -> dict | None:
        for row in self.rows():
            if row.get("job_id") == job_id:
                return row
        return None

    def clear(self) -> None:
        self._save([])
