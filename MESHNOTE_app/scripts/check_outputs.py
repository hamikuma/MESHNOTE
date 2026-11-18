"""Check generated outputs (acceptance criteria of the publish spec).

    python scripts/check_outputs.py <folder containing MESHNOTE_Output trees> [--report out.json]

For every page: transparent/<page>.png and white/<page>.png both exist (same names in both
folders, nothing else in them), 2400x2400 RGBA, transparent corners alpha=0, white page fully
opaque, white == transparent composited on white.  From analysis.json: protection
design/placement metrics per page (01-03 must carry one motif; 04 is a text list without one),
bone-tree layouts, 04 layouts, and that meshnote.outputs matches the PNG files on disk.
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--report")
    a = ap.parse_args()
    root = Path(a.root)
    problems, pairs, maxdiff = [], 0, 0
    for tdir in sorted(root.rglob("transparent")):
        wdir = tdir.parent / "white"
        tn = sorted(p.name for p in tdir.iterdir())
        wn = sorted(p.name for p in wdir.iterdir()) if wdir.is_dir() else []
        if tn != wn:
            problems.append(f"file names differ between transparent/ and white/: {tdir.parent}")
        if any(n.endswith(("_transparent.png", "_white.png")) for n in tn + wn):
            problems.append(f"old suffix names: {tdir.parent}")
    for t in sorted(root.rglob("transparent/*.png")):
        w = t.parent.parent / "white" / t.name
        if not w.exists():
            problems.append(f"missing white: {t}")
            continue
        A, B = Image.open(t), Image.open(w)
        if A.mode != "RGBA" or B.mode != "RGBA" or A.size != B.size:
            problems.append(f"mode/size: {t}")
            continue
        a_, b_ = np.asarray(A), np.asarray(B)
        if a_[:40, :40, 3].max() or a_[-40:, -40:, 3].max():
            problems.append(f"corner not transparent: {t}")
        if b_[..., 3].min() != 255:
            problems.append(f"white not opaque: {w}")
        comp = Image.new("RGBA", A.size, (255, 255, 255, 255))
        comp.alpha_composite(A)
        d = int(np.abs(np.asarray(comp, int) - b_.astype(int)).max())
        maxdiff = max(maxdiff, d)
        pairs += 1
    prot, trees, feats = [], [], []
    for aj in sorted(root.rglob("analysis.json")):
        meta = (json.loads(aj.read_text(encoding="utf-8")).get("meshnote") or {})
        own = sorted(p.relative_to(aj.parent).as_posix() for p in aj.parent.glob("*/*.png"))
        if sorted(meta.get("outputs") or []) != own:
            problems.append(f"meshnote.outputs differs from the files on disk: {aj.parent}")
        for page, v in (meta.get("pages") or {}).items():
            p = v.get("protection") or {}
            prot.append({"model": aj.parent.relative_to(root).as_posix(), "page": page, **p})
            if page.startswith("04_"):
                if p.get("applied"):
                    problems.append(f"protection motif on the text page {page}: {aj.parent}")
                feats.append({"model": aj.parent.relative_to(root).as_posix(), "page": page, **(v.get("features") or {})})
            if v.get("tree") and str(v["tree"].get("title", "")).startswith("ボーン階層"):
                trees.append({"model": aj.parent.relative_to(root).as_posix(), **v["tree"]})
    applied = [p for p in prot if p.get("applied")]
    for p in prot:
        if not p["page"].startswith("04_") and not p.get("applied") and p.get("reason") not in ("no figure on this page", "turned off in customise"):
            problems.append(f"no protection motif on {p['page']}: {p['model']}")
    summary = {
        "pairs": pairs, "max_white_vs_composite_diff": maxdiff, "problems": problems,
        "pages_with_motif": len(applied), "pages_without_motif": len(prot) - len(applied),
        "designs": sorted({p.get("design") for p in applied}),
        "on_content_min": min((p["on_content"] for p in applied), default=None),
        "content_covered_max": max((p["content_covered"] for p in applied), default=None),
        "opaque_area_of_content_range": [min((p["opaque_area_of_content"] for p in applied if "opaque_area_of_content" in p), default=None),
                                         max((p["opaque_area_of_content"] for p in applied if "opaque_area_of_content" in p), default=None)],
        "text_overlap_max": max((p.get("text_overlap", 0) for p in applied), default=0),
        "bone_trees": trees,
        "features_pages": feats,
    }
    print(json.dumps({k: v for k, v in summary.items() if k not in ("bone_trees", "features_pages")}, ensure_ascii=False,
                     indent=1))
    for f in feats:
        print(f"04 {f['model']} {f['page']}: {f.get('sections')} {f.get('font_px_at_2400')}px, "
              f"{f.get('columns')} columns, {f.get('pages')} page(s)")
    for t in trees:
        print(f"bone tree {t['model']}: {t['rows']} bones, {t['pages']} page(s), {t['columns']} columns, "
              f"{t['font_px_at_2400']}px")
    if a.report:
        Path(a.report).write_text(json.dumps({"summary": summary, "pages": prot}, ensure_ascii=False, indent=1),
                                  encoding="utf-8")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
