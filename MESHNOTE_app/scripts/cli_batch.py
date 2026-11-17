"""Headless batch run (same pipeline as the GUI / EXE drop).

    python scripts/cli_batch.py <folder|zip|model> [...] [--out-root DIR]

Without --out-root the output goes next to each input (MESHNOTE_Output/...).
"""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.services import blender_locator  # noqa: E402
from app.services.batch import run_batch  # noqa: E402


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--out-root")
    a = ap.parse_args()
    b = blender_locator.locate()
    if not b:
        print("Blender not found")
        return 3
    t0 = time.time()

    def prog(ev):
        if ev.get("phase") == "model_done":
            print(f"  [{ev['model_index'] + 1}/{ev['models_total']}] {ev['model_name']}: {ev['status']}", flush=True)

    res = run_batch(a.paths, b.path, on_progress=prog, override_root=Path(a.out_root) if a.out_root else None)
    for i in res.inputs:
        print(f"{i.name}: {i.status} {i.error} -> {i.out_dir}")
        for m in i.models:
            print(f"   {m.status:9s} {m.rel} -> {m.model_id} {m.files} {m.error} {m.notes} {m.seconds}s")
    print("counts", res.counts(), f"{time.time() - t0:.1f}s")
    c = res.counts()
    return 0 if (c["ok"] + c["partial"]) and not c["failed"] else (1 if c["ok"] + c["partial"] else 2)


if __name__ == "__main__":
    sys.exit(main())
