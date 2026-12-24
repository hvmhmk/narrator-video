from __future__ import annotations

import json
import queue
import threading
from pathlib import Path
from types import SimpleNamespace

try:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
except ImportError as exc:
    raise SystemExit(
        "tkinter tidak tersedia. Pasang paket python3-tk, "
        "atau pakai web GUI: python -m narrator.web"
    ) from exc

from .providers import PRESETS, VOICES, preset

WEIGHTS = [
    ("deteksi", 0.05),
    ("nonton", 0.42),
    ("dengar", 0.20),
    ("naskah", 0.08),
    ("suara", 0.20),
    ("mux", 0.05),
]


class NarratorApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Narator Video")
        self.geometry("880x620")
        self.minsize(760, 560)
        self.events: queue.Queue = queue.Queue()
        self.busy = False
        self._build()
        self.after(120, self._drain)

    def _build(self) -> None:
        pad = {"padx": 8, "pady": 4}

        src = ttk.LabelFrame(self, text="Sumber")
        src.pack(fill="x", **pad)
        self.source = tk.StringVar()
        ttk.Entry(src, textvariable=self.source).pack(
            side="left", fill="x", expand=True, padx=6, pady=6)
        ttk.Button(src, text="Pilih video",
                   command=self._pick).pack(side="left", padx=6, pady=6)

        api = ttk.LabelFrame(self, text="API")
        api.pack(fill="x", **pad)
        self.provider = tk.StringVar(value="Mistral")
        self.base = tk.StringVar()
        self.model = tk.StringVar()
        self.key = tk.StringVar()

        row1 = ttk.Frame(api)
        row1.pack(fill="x", padx=6, pady=3)
        ttk.Label(row1, text="Provider", width=10).pack(side="left")
        combo = ttk.Combobox(row1, textvariable=self.provider, state="readonly",
                             values=list(PRESETS.keys()), width=18)
        combo.pack(side="left")
        combo.bind("<<ComboboxSelected>>", self._apply_preset)

        for label, var, secret in (("Base URL", self.base, False),
                                   ("Model", self.model, False),
                                   ("API Key", self.key, True)):
            row = ttk.Frame(api)
            row.pack(fill="x", padx=6, pady=3)
            ttk.Label(row, text=label, width=10).pack(side="left")
            ttk.Entry(row, textvariable=var,
                      show="*" if secret else "").pack(
                side="left", fill="x", expand=True)

        opt = ttk.LabelFrame(self, text="Render")
        opt.pack(fill="x", **pad)
        self.mode = tk.StringVar(value="auto")
        self.voice = tk.StringVar(value="Ardi (pria)")
        self.max_block = tk.StringVar(value="8.0")
        row5 = ttk.Frame(opt)
        row5.pack(fill="x", padx=6, pady=3)
        ttk.Label(row5, text="Mode", width=10).pack(side="left")
        ttk.Combobox(row5, textvariable=self.mode, state="readonly", width=10,
                     values=("auto", "audio", "vision", "hybrid")).pack(
            side="left")
        ttk.Label(row5, text="Voice", width=6).pack(side="left", padx=(14, 0))
        ttk.Combobox(row5, textvariable=self.voice, state="readonly", width=18,
                     values=list(VOICES.keys())).pack(side="left")
        ttk.Label(row5, text="Max blok", width=8).pack(side="left", padx=(14, 0))
        ttk.Entry(row5, textvariable=self.max_block, width=6).pack(side="left")

        act = ttk.Frame(self)
        act.pack(fill="x", **pad)
        self.btn = ttk.Button(act, text="Mulai", command=self._start)
        self.btn.pack(side="left")
        self.bar = ttk.Progressbar(act, mode="determinate", maximum=100)
        self.bar.pack(side="left", fill="x", expand=True, padx=10)
        self.pct = ttk.Label(act, text="0%", width=5)
        self.pct.pack(side="left")

        self.log = tk.Text(self, height=16, wrap="word", state="disabled")
        self.log.pack(fill="both", expand=True, padx=8, pady=(4, 8))

        self._apply_preset()

    def _apply_preset(self, _event=None) -> None:
        table = preset(self.provider.get())
        self.base.set(table["base"])
        self.model.set(table["vision"] or table["text"])

    def _pick(self) -> None:
        path = filedialog.askopenfilename(
            filetypes=[("Video", "*.mp4 *.mov *.mkv *.webm *.avi"),
                       ("Semua", "*.*")])
        if path:
            self.source.set(path)

    def _write(self, text: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _report(self, phase: str, done: int, total: int, note: str) -> None:
        self.events.put(("progress", phase, done, total, note))

    def _start(self) -> None:
        if self.busy:
            return
        source = Path(self.source.get().strip())
        if not source.exists():
            messagebox.showerror("Sumber", "Pilih file video dulu")
            return
        if not self.key.get().strip() and self.mode.get() != "audio":
            messagebox.showerror("API Key", "Isi API key dulu")
            return

        self.busy = True
        self.btn.configure(state="disabled")
        self.bar.configure(value=0)
        self._write(f"--- mulai: {source.name} ---")
        threading.Thread(target=self._run, args=(source,), daemon=True).start()

    def _run(self, source: Path) -> None:
        try:
            work = source.parent / ".narration_work"
            work.mkdir(parents=True, exist_ok=True)
            cfg_path = work / "gui.json"
            cfg = {
                "out_dir": str(source.parent / "narration_out"),
                "work_dir": str(work),
                "mode": self.mode.get(),
                "scene_threshold": 0.32,
                "max_block": float(self.max_block.get() or 8.0),
                "vision_base": self.base.get().strip(),
                "vision_model": self.model.get().strip(),
                "vision_key": self.key.get().strip(),
                "llm_base": self.base.get().strip(),
                "llm_model": self.model.get().strip(),
                "llm_key": self.key.get().strip(),
                "tts_voice": VOICES[self.voice.get()],
            }
            cfg_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")

            from .cli import cmd_run

            args = SimpleNamespace(
                source=source, config=cfg_path, mode=self.mode.get(),
                preset=None, whisper=None, device=None,
                music=None, music_gain=None, refresh_view=False,
                reencode=False, reuse_script=False, reuse_voice=False,
            )
            cmd_run(args, report=self._report)
            self.events.put(("done", "", 0, 0, "selesai"))
        except Exception as exc:
            self.events.put(("error", "", 0, 0, str(exc)))

    def _drain(self) -> None:
        try:
            while True:
                kind, phase, done, total, note = self.events.get_nowait()
                if kind == "progress":
                    self._write(f"[{phase}] {note}")
                    self._advance(phase, done, total)
                elif kind == "done":
                    self.bar.configure(value=100)
                    self.pct.configure(text="100%")
                    self.busy = False
                    self.btn.configure(state="normal")
                elif kind == "error":
                    self._write(f"GAGAL: {note}")
                    self.busy = False
                    self.btn.configure(state="normal")
        except queue.Empty:
            pass
        self.after(120, self._drain)

    def _advance(self, phase: str, done: int, total: int) -> None:
        start = 0.0
        span = 0.0
        for name, weight in WEIGHTS:
            if name == phase:
                span = weight
                break
            start += weight
        frac = (done / total) if total else 1.0
        value = (start + span * min(1.0, frac)) * 100.0
        self.bar.configure(value=value)
        self.pct.configure(text=f"{value:.0f}%")


def main() -> None:
    NarratorApp().mainloop()


if __name__ == "__main__":
    main()
