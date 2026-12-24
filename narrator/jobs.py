from __future__ import annotations

import itertools
import queue as stdq
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path


@dataclass
class Task:
    task_id: str
    name: str
    source: str
    cfg: dict = field(default_factory=dict)
    state: str = "antre"
    added: float = field(default_factory=time.time)
    started: float = 0.0
    finished: float = 0.0
    note: str = ""


class JobQueue:
    def __init__(self, runner, emit=None, max_size: int = 20) -> None:
        self.runner = runner
        self.emit = emit or (lambda rows: None)
        self.max_size = max_size
        self.tasks: list[Task] = []
        self.lock = threading.Lock()
        self.slots: stdq.Queue[str] = stdq.Queue()
        self.counter = itertools.count(1)
        self.worker: threading.Thread | None = None

    def start(self) -> None:
        if self.worker is None or not self.worker.is_alive():
            self.worker = threading.Thread(target=self._loop, daemon=True)
            self.worker.start()

    def submit(self, source: Path, cfg: dict) -> Task | None:
        with self.lock:
            active = sum(1 for t in self.tasks if t.state in ("antre", "jalan"))
            if active >= self.max_size:
                return None
            task = Task(task_id=f"t{next(self.counter):03d}",
                        name=source.name, source=str(source), cfg=cfg)
            self.tasks.append(task)
        self.slots.put(task.task_id)
        self._notify()
        return task

    def cancel(self, task_id: str) -> bool:
        with self.lock:
            for task in self.tasks:
                if task.task_id == task_id and task.state == "antre":
                    task.state = "batal"
                    self._notify()
                    return True
        return False

    def clear_done(self) -> None:
        with self.lock:
            self.tasks = [t for t in self.tasks
                          if t.state in ("antre", "jalan")]
        self._notify()

    def busy(self) -> bool:
        with self.lock:
            return any(t.state == "jalan" for t in self.tasks)

    def rows(self) -> list[dict]:
        with self.lock:
            return [asdict(t) for t in self.tasks]

    def _notify(self) -> None:
        try:
            self.emit(self.rows())
        except Exception:
            pass

    def _loop(self) -> None:
        while True:
            task_id = self.slots.get()
            target = None
            with self.lock:
                for task in self.tasks:
                    if task.task_id == task_id and task.state == "antre":
                        task.state = "jalan"
                        task.started = time.time()
                        target = task
                        break
            if target is None:
                continue
            self._notify()
            ok = False
            try:
                ok = bool(self.runner(Path(target.source), target.cfg))
            except Exception as exc:
                target.note = str(exc)
            with self.lock:
                if target.state == "jalan":
                    target.state = "selesai" if ok else "gagal"
                target.finished = time.time()
            self._notify()
