"""Re-record the mock-data layer used by Blender-free tests (tests/fixtures/recorded/sample).

    python scripts/record_sample.py

Runs the real worker on the bundled synthetic sample and stores its output (minus temp renders).
"""
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.services.blender_locator import locate  # noqa: E402
from app.services.blender_runner import run_worker  # noqa: E402

info = locate()
if not info or not info.ok:
    sys.exit("Blender not found")
sample = ROOT / "app" / "assets" / "sample" / "MESHNOTE_Sample_Mannequin.blend"
res = run_worker(info.path, str(sample), str(sample.parent))
dst = ROOT / "tests" / "fixtures" / "recorded" / "sample"
dst.mkdir(parents=True, exist_ok=True)
for p in res.out_dir.rglob("*"):
    if p.is_file() and not p.name.endswith("_flat.png"):
        t = dst / p.relative_to(res.out_dir)
        t.parent.mkdir(parents=True, exist_ok=True)
        t.write_bytes(p.read_bytes())
shutil.rmtree(res.out_dir.parent, ignore_errors=True)
print("recorded", dst)
