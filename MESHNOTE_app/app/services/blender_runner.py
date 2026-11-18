"""Run the Blender worker in a separate, isolated process.

* arguments are always passed as a list (never ``shell=True``),
* ``--factory-startup --disable-autoexec`` is forced (no user add-ons, no embedded scripts),
* user config/script folders are redirected to an empty temp folder,
* progress is read from ``@@MESHNOTE`` JSON lines on stdout,
* supports timeout and cancellation (terminate → kill).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from app.paths import worker_script, user_data_dir

PREFIX = "@@MESHNOTE "


class WorkerError(Exception):
    def __init__(self, code: str, detail: str = "", log_path: Optional[str] = None):
        super().__init__(code)
        self.code = code
        self.detail = detail
        self.log_path = log_path


@dataclass
class RunResult:
    out_dir: Path
    analysis_path: Path
    status: str
    log_path: Path
    duration: float
    events: list = field(default_factory=list)


class CancelToken:
    def __init__(self):
        self._ev = threading.Event()

    def cancel(self):
        self._ev.set()

    @property
    def cancelled(self) -> bool:
        return self._ev.is_set()


def build_command(blender: str, input_path: str, out_dir: str, root: str, mode: str = "analyze",
                  scope_file: Optional[str] = None, camera: str = "auto") -> list:
    cmd = [
        blender, "--background", "--factory-startup", "--disable-autoexec", "--python-exit-code", "1",
        "--python", str(worker_script()), "--",
        "--input", str(input_path), "--out", str(out_dir), "--root", str(root), "--mode", mode, "--camera", camera,
    ]
    if scope_file:
        cmd += ["--scope", str(scope_file)]
    return cmd


def isolated_env(tmp: Path) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("PYTHON", "BLENDER_"))}
    cfg = tmp / "_blender_user"
    for sub in ("config", "scripts", "datafiles"):
        (cfg / sub).mkdir(parents=True, exist_ok=True)
    env["BLENDER_USER_CONFIG"] = str(cfg / "config")
    env["BLENDER_USER_SCRIPTS"] = str(cfg / "scripts")
    env["BLENDER_USER_DATAFILES"] = str(cfg / "datafiles")
    env["PYTHONNOUSERSITE"] = "1"
    env["TMP"] = env["TEMP"] = env["TMPDIR"] = str(tmp)
    return env


def run_worker(blender: str, input_path: str, root: str, *, mode: str = "analyze", scope: Optional[list] = None,
               camera: str = "auto", on_event: Optional[Callable[[dict], None]] = None,
               cancel: Optional[CancelToken] = None, timeout: float = 1800.0,
               work_dir: Optional[Path] = None) -> RunResult:
    t0 = time.time()
    work = Path(work_dir) if work_dir else Path(tempfile.mkdtemp(prefix="meshnote_"))
    out = work / "result"
    out.mkdir(parents=True, exist_ok=True)
    scope_file = None
    if scope is not None:
        scope_file = work / "scope.json"
        scope_file.write_text(json.dumps({"objects": scope}, ensure_ascii=False), encoding="utf-8")
    logs = user_data_dir() / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    log_path = logs / f"worker_{time.strftime('%Y%m%d_%H%M%S')}_{os.getpid()}_{mode}.log"
    cmd = build_command(blender, input_path, str(out), root, mode, str(scope_file) if scope_file else None, camera)
    flags = 0
    if os.name == "nt":
        flags = 0x08000000 | 0x00004000  # CREATE_NO_WINDOW | BELOW_NORMAL_PRIORITY_CLASS
    events = []
    with open(log_path, "w", encoding="utf-8", errors="replace") as log:
        log.write("CMD: " + " ".join(f'"{c}"' for c in cmd) + "\n")
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                    env=isolated_env(work), cwd=str(work), creationflags=flags,
                                    text=True, encoding="utf-8", errors="replace", bufsize=1)
        except OSError as e:
            raise WorkerError("BLENDER_MISSING", str(e), str(log_path))

        killed = {"why": None}

        def watchdog():
            while proc.poll() is None:
                if cancel and cancel.cancelled:
                    killed["why"] = "CANCELLED"
                elif time.time() - t0 > timeout:
                    killed["why"] = "TIMEOUT"
                if killed["why"]:
                    try:
                        proc.terminate()
                        try:
                            proc.wait(5)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                    except OSError:
                        pass
                    return
                time.sleep(0.2)

        th = threading.Thread(target=watchdog, daemon=True)
        th.start()
        assert proc.stdout is not None
        for line in proc.stdout:
            log.write(line)
            if line.startswith(PREFIX):
                try:
                    ev = json.loads(line[len(PREFIX):])
                except json.JSONDecodeError:
                    continue
                events.append(ev)
                if on_event:
                    try:
                        on_event(ev)
                    except Exception:
                        pass
        code = proc.wait()
        th.join(1)
        log.write(f"\nEXIT: {code}\n")
    if killed["why"]:
        shutil.rmtree(work, ignore_errors=True)
        raise WorkerError(killed["why"], "", str(log_path))
    ap = out / "analysis.json"
    if not ap.exists():
        raise WorkerError("CRASHED", f"exit code {code}", str(log_path))
    try:
        data = json.loads(ap.read_text(encoding="utf-8"))
    except Exception as e:
        raise WorkerError("CRASHED", f"invalid analysis.json: {e}", str(log_path))
    if data.get("status") == "failed":
        err = (data.get("error") or {}).get("code")
        if not err:
            codes = [w.get("code") for w in data.get("warnings", []) if w.get("severity") == "error"]
            err = codes[0] if codes else "WORKER_EXCEPTION"
        if err not in ("UNSUPPORTED_FORMAT", "IMPORT_FAILED", "NO_MESH_IN_SCOPE", "NO_GEOMETRY"):
            err = "WORKER_EXCEPTION" if err != "NO_GEOMETRY" else err
        if err == "NO_GEOMETRY":
            err = "NO_MESH_IN_SCOPE"
        raise WorkerError(err, (data.get("error") or {}).get("message", ""), str(log_path))
    return RunResult(out_dir=out, analysis_path=ap, status=data.get("status", "ok"), log_path=log_path,
                     duration=time.time() - t0, events=events)


def cleanup(result_or_dir) -> None:
    p = result_or_dir.out_dir.parent if isinstance(result_or_dir, RunResult) else Path(result_or_dir)
    if p.name.startswith("meshnote_"):
        shutil.rmtree(p, ignore_errors=True)
