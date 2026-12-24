from __future__ import annotations

import json
import queue
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import unquote, urlparse

from .history import History, Job, make_id
from .jobs import JobQueue

HOST = "127.0.0.1"
PORT = 8777
ROOT = Path.cwd()
WORK = ROOT / ".narration_work"
OUT = ROOT / "narration_out"
CFG = WORK / "web.json"
UPLOADS = WORK / "uploads"
MUSIC = WORK / "music"

WEIGHTS = {
    "deteksi": (0.00, 0.05),
    "nonton": (0.05, 0.42),
    "dengar": (0.42, 0.62),
    "naskah": (0.62, 0.70),
    "suara": (0.70, 0.95),
    "mux": (0.95, 1.00),
}


class Bus:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.subs: list[queue.Queue] = []

    def sub(self) -> queue.Queue:
        q: queue.Queue = queue.Queue()
        with self.lock:
            self.subs.append(q)
        return q

    def drop(self, q: queue.Queue) -> None:
        with self.lock:
            if q in self.subs:
                self.subs.remove(q)

    def push(self, event: dict) -> None:
        with self.lock:
            targets = list(self.subs)
        for q in targets:
            q.put(event)


STATE = {"bus": Bus(), "lock": threading.Lock(), "result": ""}
HISTORY = History(WORK / "history.json")


def _cfg_load() -> dict:
    if CFG.exists():
        try:
            return json.loads(CFG.read_text(encoding="utf-8"))
        except ValueError:
            return {}
    return {}


def _cfg_save(payload: dict) -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    CFG.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def run_pipeline(cfg: dict, source: Path) -> bool:
    bus: Bus = STATE["bus"]
    started = time.time()
    job = Job(
        job_id=make_id(str(source)),
        name=source.name,
        source=str(source),
        mode=cfg.get("mode", "auto"),
        voice=cfg.get("voice", ""),
        cfg=cfg,
    )
    HISTORY.add(job)

    def report(phase: str, done: int, total: int, note: str) -> None:
        bus.push({"type": "progress", "phase": phase,
                  "done": done, "total": total, "note": note})

    try:
        from .cli import cmd_run
        from .settings import load_settings

        _cfg_save(cfg)
        args = SimpleNamespace(
            source=source, config=CFG, mode=cfg.get("mode", "auto"),
            preset=cfg.get("preset") or None,
            whisper=cfg.get("whisper") or None,
            device=None,
            music=cfg.get("music") or None,
            music_gain=cfg.get("music_gain"),
            refresh_view=False,
            reencode=False, reuse_script=False, reuse_voice=False,
        )
        cmd_run(args, report=report)
        settings = load_settings(source, CFG)
        final = settings.final_mp4()
        size = final.stat().st_size if final.exists() else 0
        HISTORY.update(job.job_id, status="selesai", output=str(final),
                       output_name=final.name, size=size,
                       seconds=round(time.time() - started, 1))
        STATE["result"] = final.name
        bus.push({"type": "done", "file": final.name,
                  "size": size, "job_id": job.job_id})
        return True
    except Exception as exc:
        HISTORY.update(job.job_id, status="gagal",
                       seconds=round(time.time() - started, 1))
        bus.push({"type": "error", "message": str(exc), "job_id": job.job_id})
        return False


def _emit_queue(rows: list[dict]) -> None:
    STATE["bus"].push({"type": "queue", "rows": rows})


def _execute(source: Path, cfg: dict) -> bool:
    return run_pipeline(cfg, source)


QUEUE = JobQueue(_execute, emit=_emit_queue)


PAGE = r"""<!doctype html>
<html lang="id"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Narator Video</title>
<style>
:root{--bg:#0e1116;--panel:#161b23;--line:#242c38;--fg:#dbe3ee;--dim:#8894a6;--acc:#3ba55d}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.5 ui-sans-serif,system-ui,sans-serif}
.wrap{max-width:860px;margin:0 auto;padding:28px 20px 60px}
h1{font-size:19px;margin:0 0 4px}
p.sub{color:var(--dim);margin:0 0 22px;font-size:13px}
fieldset{background:var(--panel);border:1px solid var(--line);border-radius:10px;margin:0 0 14px;padding:14px 16px}
legend{color:var(--dim);font-size:11px;text-transform:uppercase;letter-spacing:.09em;padding:0 6px}
label{display:block;color:var(--dim);font-size:11px;margin:10px 0 4px;text-transform:uppercase;letter-spacing:.05em}
input,select{width:100%;background:#0b0f14;border:1px solid var(--line);border-radius:6px;color:var(--fg);padding:8px 10px;font:13px ui-monospace,monospace}
input[type=file]{padding:6px}
.row{display:grid;grid-template-columns:1fr 1fr;gap:12px}
button{background:var(--acc);color:#06120a;border:0;border-radius:7px;padding:10px 22px;font-weight:650;cursor:pointer;font-size:13px}
button:disabled{background:#2c3541;color:#66748a;cursor:default}
#bar{height:6px;background:#0b0f14;border-radius:4px;overflow:hidden;margin:16px 0 6px}
#fill{height:100%;width:0;background:var(--acc);transition:width .25s}
#meta{color:var(--dim);font-size:12px;font-variant-numeric:tabular-nums}
#log{background:#0b0f14;border:1px solid var(--line);border-radius:8px;padding:12px;height:220px;overflow:auto;font:12px/1.65 ui-monospace,monospace;color:#9fb0c6;white-space:pre-wrap;margin-top:14px}
#dl{display:none;margin-top:16px}
a.dl{color:var(--acc);font-weight:600}
.item,.q{display:flex;align-items:center;gap:12px;padding:9px 0;border-bottom:1px solid var(--line);font-size:12px}
.item b,.q b{flex:1;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.item span,.q span{color:var(--dim);font-size:11px;white-space:nowrap}
.item a{color:var(--acc);font-size:11px;text-decoration:none}
.item button,.q button{background:#1f2733;color:var(--fg);padding:4px 11px;font-size:11px}
.tag{font-size:10px;padding:2px 7px;border-radius:9px;background:#1f2733;color:#8894a6;text-transform:uppercase}
.tag.jalan{background:#173a24;color:#5ed07f}
.tag.selesai{background:#1c2430;color:#7d8ba1}
.tag.gagal{background:#3a1a1a;color:#d06a6a}
.tag.batal{background:#2a2430;color:#8d7fa6}
</style></head><body><div class="wrap">
<h1>Narator Video</h1>
<p class="sub">Video mentah masuk, narasi keluar. Tanpa subtitle.</p>

<fieldset><legend>Sumber</legend>
<label>File video</label>
<input type="file" id="file" accept="video/*">
</fieldset>

<fieldset><legend>API</legend>
<div class="row"><div><label>Provider</label>
<select id="provider">
<option>Mistral</option><option>Gemini</option><option>OpenAI</option>
<option>OpenRouter</option><option>Lokal (Ollama)</option><option>Manual</option>
</select></div>
<div><label>API Key</label><input type="password" id="key" placeholder="simpan lokal"></div></div>
<label>Base URL</label><input id="base">
<label>Model</label><input id="model">
</fieldset>

<fieldset><legend>Render</legend>
<div class="row">
<div><label>Mode</label><select id="mode">
<option>auto</option><option>audio</option><option>vision</option><option>hybrid</option></select></div>
<div><label>Voice</label><select id="voice">
<option value="id-ID-ArdiNeural">Ardi (pria)</option>
<option value="id-ID-GadisNeural">Gadis (wanita)</option></select></div></div>
<div class="row">
<div><label>Jenis video</label><select id="preset">
<option value="">(tanpa preset)</option></select></div>
<div><label>Model transkrip</label><select id="whisper">
<option value="">default (config)</option></select></div></div>
<div class="row">
<div><label>Max blok (detik)</label><input id="maxblock" value="8.0"></div>
<div><label>Volume musik (dB)</label><input id="musicgain" value="-16"></div></div>
<label>Musik latar (opsional)</label>
<input type="file" id="music" accept="audio/*">
</fieldset>

<button id="go">Mulai</button>
<div id="bar"><div id="fill"></div></div>
<div id="meta">siap</div>
<div id="log"></div>
<div id="dl"><a class="dl" id="dlLink">unduh hasil</a></div>

<fieldset style="margin-top:22px"><legend>Antrean</legend>
<div id="qbox"></div>
<button id="qclear">bersihkan selesai</button>
</fieldset>

<fieldset><legend>Riwayat</legend>
<div id="hist"></div>
</fieldset>
</div>
<script>
const P={Mistral:["https://api.mistral.ai/v1","pixtral-large-latest"],
Gemini:["https://generativelanguage.googleapis.com/v1beta/openai","gemini-2.0-flash"],
OpenAI:["https://api.openai.com/v1","gpt-4o-mini"],
OpenRouter:["https://openrouter.ai/api/v1","google/gemini-2.0-flash-001"],
"Lokal (Ollama)":["http://127.0.0.1:11434/v1","llava"],
Manual:["",""]};
const W={deteksi:[0,.05],nonton:[.05,.42],dengar:[.42,.62],naskah:[.62,.70],suara:[.70,.95],mux:[.95,1]};
const $=id=>document.getElementById(id);
function log(t){const l=$("log");l.textContent+=t+"\n";l.scrollTop=l.scrollHeight}
function pct(p,d,n){const w=W[p]||[0,1];const f=n?Math.min(1,d/n):1;
 $("fill").style.width=((w[0]+(w[1]-w[0])*f)*100).toFixed(1)+"%";
 $("meta").textContent=p+" - "+d+"/"+n}
$("provider").onchange=e=>{const v=P[e.target.value];$("base").value=v[0];$("model").value=v[1]};
$("provider").dispatchEvent(new Event("change"));
$("qclear").onclick=()=>fetch("/api/queue/clear",{method:"POST"});
fetch("/api/config").then(r=>r.json()).then(c=>{
 if(c.provider)$("provider").value=c.provider;
 if(c.base)$("base").value=c.base;
 if(c.model)$("model").value=c.model;
 if(c.key)$("key").value=c.key;
});
fetch("/api/presets").then(r=>r.json()).then(list=>{
 const s=$("preset");
 list.forEach(n=>{const o=document.createElement("option");o.value=n;o.textContent=n;s.appendChild(o)});
});
fetch("/api/whisper").then(r=>r.json()).then(list=>{
 const s=$("whisper");
 list.forEach(m=>{const o=document.createElement("option");o.value=m.id;o.textContent=m.id+" - "+m.label;s.appendChild(o)});
});
async function upload(file,kind){
 const r=await fetch("/api/upload",{method:"POST",
  headers:{"X-Filename":encodeURIComponent(file.name),"X-Kind":kind},body:file});
 return r.ok?await r.json():null;
}
$("go").onclick=async()=>{
 const f=$("file").files[0];
 if(!f){alert("pilih file dulu");return}
 $("dl").style.display="none";$("log").textContent="";
 log("unggah "+f.name+" ...");
 const up=await upload(f,"video");
 if(!up){log("unggah gagal");return}
 log("file siap: "+up.path);
 let musicPath="";
 const mf=$("music").files[0];
 if(mf){log("unggah musik "+mf.name+" ...");
  const mu=await upload(mf,"music");
  if(mu){musicPath=mu.path;log("musik siap")}else{log("musik gagal diunggah")}}
 const cfg={provider:$("provider").value,base:$("base").value.trim(),
  model:$("model").value.trim(),key:$("key").value.trim(),
  mode:$("mode").value,voice:$("voice").value,
  preset:$("preset").value,whisper:$("whisper").value,
  maxblock:parseFloat($("maxblock").value||"8"),
  music:musicPath,music_gain:parseFloat($("musicgain").value||"-16")};
 const st=await fetch("/api/start",{method:"POST",
  headers:{"Content-Type":"application/json"},
  body:JSON.stringify({source:up.path,config:cfg})});
 if(!st.ok){log("gagal masuk antrean");return}
 log("masuk antrean");
};
async function rerun(id){
 const r=await fetch("/api/rerun",{method:"POST",
  headers:{"Content-Type":"application/json"},body:JSON.stringify({job_id:id})});
 if(r.ok){$("log").textContent="";$("dl").style.display="none";log("ulang job "+id)}
 else{log("gagal ulang")}
}
function qrender(rows){
 const box=$("qbox");box.innerHTML="";
 if(!rows.length){box.innerHTML='<span style="color:#8894a6;font-size:12px">kosong</span>';return}
 rows.forEach(r=>{
  const d=document.createElement("div");d.className="q";
  const b=document.createElement("b");b.textContent=r.name;d.appendChild(b);
  const t=document.createElement("span");t.className="tag "+r.state;t.textContent=r.state;
  d.appendChild(t);
  if(r.state==="antre"){const c=document.createElement("button");c.textContent="x";
   c.onclick=()=>fetch("/api/queue/cancel",{method:"POST",
    headers:{"Content-Type":"application/json"},body:JSON.stringify({task_id:r.task_id})});
   d.appendChild(c)}
  box.appendChild(d)});
}
async function loadHistory(){
 const r=await fetch("/api/history");const rows=await r.json();
 const box=$("hist");box.innerHTML="";
 if(!rows.length){box.innerHTML='<span style="color:#8894a6;font-size:12px">belum ada</span>';return}
 rows.forEach(j=>{
  const d=document.createElement("div");d.className="item";
  const b=document.createElement("b");b.textContent=j.name;d.appendChild(b);
  const s=document.createElement("span");
  const mb=(j.size/1048576).toFixed(1);
  s.textContent=j.status+" - "+j.mode+" - "+(j.size?mb+" MB":"-");
  d.appendChild(s);
  if(j.output_ready){const a=document.createElement("a");
   a.textContent="unduh";a.href="/download?f="+encodeURIComponent(j.output_name);
   d.appendChild(a)}
  const btn=document.createElement("button");btn.textContent="ulang";
  btn.onclick=()=>rerun(j.job_id);d.appendChild(btn);
  box.appendChild(d)});
}
loadHistory();
const es=new EventSource("/api/events");
es.onmessage=e=>{
 const d=JSON.parse(e.data);
 if(d.type==="progress"){pct(d.phase,d.done,d.total);log("["+d.phase+"] "+d.note)}
 else if(d.type==="queue"){qrender(d.rows);
  if(d.rows.some(r=>r.state==="selesai"||r.state==="gagal"))loadHistory()}
 else if(d.type==="done"){$("fill").style.width="100%";$("meta").textContent="selesai";
  log("selesai: "+d.file);
  $("dlLink").href="/download?f="+encodeURIComponent(d.file);
  $("dl").style.display="block"}
 else if(d.type==="error"){$("meta").textContent="gagal";log("GAGAL: "+d.message)}
};
</script></body></html>
"""


class Handler(BaseHTTPRequestHandler):
    server_version = "Narator/1.0"

    def log_message(self, fmt: str, *args) -> None:
        return

    def _json(self, code: int, payload) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self) -> bytes:
        size = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(size) if size else b""

    def _file(self, code: int, path: Path, ctype: str,
              attach: bool = False) -> None:
        data = path.read_bytes()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        if attach:
            self.send_header("Content-Disposition",
                             f'attachment; filename="{path.name}"')
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/":
            body = PAGE.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/api/config":
            cfg = _cfg_load()
            self._json(200, {
                "provider": cfg.get("provider", "Mistral"),
                "base": cfg.get("vision_base", ""),
                "model": cfg.get("vision_model", ""),
                "key": cfg.get("vision_key", ""),
            })
            return
        if path == "/api/history":
            rows = []
            for row in HISTORY.rows():
                name = row.get("output_name") or ""
                rows.append({
                    "job_id": row.get("job_id"),
                    "name": row.get("name"),
                    "mode": row.get("mode"),
                    "status": row.get("status"),
                    "size": row.get("size", 0),
                    "seconds": row.get("seconds", 0),
                    "output_name": name,
                    "output_ready": bool(name) and (OUT / name).exists(),
                })
            self._json(200, rows)
            return
        if path == "/api/queue":
            self._json(200, QUEUE.rows())
            return
        if path == "/api/presets":
            from .presets import names as preset_names
            self._json(200, preset_names())
            return
        if path == "/api/whisper":
            from .settings import WHISPER_MODELS
            self._json(200, [{"id": k, "label": v}
                             for k, v in WHISPER_MODELS.items()])
            return
        if path == "/api/events":
            self._sse()
            return
        if path == "/download":
            query = parsed.query
            name = Path(unquote(query.split("f=")[-1])).name
            target = OUT / name
            if not target.exists():
                self._json(404, {"error": "tidak ada"})
                return
            self._file(200, target, "video/mp4", attach=True)
            return
        self._json(404, {"error": "tidak ada"})

    def do_POST(self) -> None:
        path = urlparse(self.path).path

        if path == "/api/upload":
            raw_name = self.headers.get("X-Filename") or "input.mp4"
            name = Path(unquote(raw_name)).name
            kind = self.headers.get("X-Kind") or "video"
            folder = UPLOADS if kind == "video" else MUSIC
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / name
            target.write_bytes(self._body())
            self._json(200, {"path": str(target),
                             "size": target.stat().st_size})
            return
        if path == "/api/start":
            payload = json.loads(self._body() or b"{}")
            source = Path(payload.get("source", ""))
            if not source.exists():
                self._json(400, {"error": "sumber tidak ada"})
                return
            task = QUEUE.submit(source, dict(payload.get("config", {})))
            if task is None:
                self._json(429, {"error": "antrean penuh"})
                return
            self._json(200, {"task_id": task.task_id})
            return
        if path == "/api/rerun":
            payload = json.loads(self._body() or b"{}")
            row = HISTORY.get(payload.get("job_id", ""))
            if row is None:
                self._json(404, {"error": "job tidak ada"})
                return
            source = Path(row.get("source", ""))
            if not source.exists():
                self._json(400, {"error": "file sumber sudah pindah"})
                return
            task = QUEUE.submit(source, row.get("cfg", {}))
            if task is None:
                self._json(429, {"error": "antrean penuh"})
                return
            self._json(200, {"task_id": task.task_id})
            return
        if path == "/api/queue/cancel":
            payload = json.loads(self._body() or b"{}")
            self._json(200, {"ok": QUEUE.cancel(payload.get("task_id", ""))})
            return
        if path == "/api/queue/clear":
            QUEUE.clear_done()
            self._json(200, {"ok": True})
            return
        if path == "/api/history/clear":
            HISTORY.clear()
            self._json(200, {"ok": True})
            return
        self._json(404, {"error": "tidak ada"})

    def _sse(self) -> None:
        bus: Bus = STATE["bus"]
        q = bus.sub()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        try:
            while True:
                try:
                    event = q.get(timeout=15)
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                    continue
                blob = json.dumps(event, ensure_ascii=False)
                self.wfile.write(f"data: {blob}\n\n".encode())
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            return
        finally:
            bus.drop(q)


def main() -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    QUEUE.start()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    url = f"http://{HOST}:{PORT}/"
    print(f"[web] {url}  (ctrl+c untuk stop)")
    try:
        webbrowser.open(url)
    except Exception:
        pass
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
