import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("MESHNOTE_DATA_DIR", str(ROOT / "tests" / ".userdata"))

GEN = ROOT / "tests" / "fixtures" / "generated"
RECORDED = ROOT / "tests" / "fixtures" / "recorded"


def _blender():
    from app.services.blender_locator import locate
    info = locate(os.environ.get("MESHNOTE_BLENDER"))
    return info if (info and info.ok) else None


BLENDER = _blender()
needs_blender = pytest.mark.skipif(BLENDER is None, reason="Blender not found (set MESHNOTE_BLENDER)")


@pytest.fixture(scope="session")
def blender():
    if BLENDER is None:
        pytest.skip("Blender not found")
    return BLENDER


@pytest.fixture(scope="session")
def fixtures_dir(blender):
    """Synthetic fixtures (regenerated once per session if missing)."""
    if not (GEN / "f3_humanoid_rig" / "Mannequin.blend").exists():
        subprocess.run([blender.path, "--background", "--factory-startup", "--python",
                        str(ROOT / "scripts" / "make_fixtures.py"), "--", "--out", str(GEN)], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=900)
    return GEN


@pytest.fixture(scope="session")
def recorded_sample():
    from app.models import load_analysis
    return load_analysis(RECORDED / "sample" / "analysis.json")
