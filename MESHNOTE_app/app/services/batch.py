"""v3 single batch pipeline: every dropped folder / ZIP / .unitypackage / model file -> all models -> PNGs.

GUI drops, drops onto MESHNOTE.exe (argv) and "Open with" all call :func:`run_batch`.
No model is ever "chosen": every supported model file found is analysed and gets its own
image set.  A failure in one model or one input never stops the others.

.unitypackage: dropped directly, its models (and images, for texture relinking) are rebuilt
in a temp folder and analysed.  Unity AnimationClips (.anim) found in the input - loose, in a ZIP or
in a .unitypackage (when the package itself is not expanded, only its clips are read) - are listed on
a model's 04 page only when their bindings prove they belong to it (unity_anim.py).  Found inside a folder / ZIP, it is expanded only when that
folder / ZIP holds no model files of its own (BOOTH sets often ship the same FBX both loose
and inside the package; analysing both would duplicate every image set).

Output (never inside the input)::

    <folder of MESHNOTE.exe>/MESHNOTE_Output/<input name>[_002]/
      (customise "出力先": <chosen folder>/MESHNOTE_Output/...; when the MESHNOTE.exe folder is not writable,
       e.g. under Program Files: <parent of the input>/MESHNOTE_Output/..., then Pictures/MESHNOTE/MESHNOTE_Output)
        analysis.log                       batch log (relative paths only)
        <model id>/transparent/01_topology.png  02_uv.png  03_rig_structure.png  04_shape_keys_animations.png
                                           (+ 02_uv_02.png ... pages; 04 only when the model has shape keys
                                           or animations; pages switched off in customise are not written)
        <model id>/white/      (same file names: the finished transparent page over #FFFFFF)
        <model id>/analysis.json           facts measured by the worker + output record
        <model id>/<armature>/...          only when one file holds several clearly separate rigs
"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import shutil
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from app import __version__
from app.models.analysis import parse_analysis
from app.models.options import ComposeOptions
from app import paths as app_paths
from app.paths import default_output_dir
from app.services import safe_unitypackage, safe_zip, unity_anim
from app.services.blender_runner import CancelToken, WorkerError, cleanup, run_worker
from app.services.sheets import compose_pages, png_bytes

MODEL_EXT = {".blend": "blend", ".fbx": "fbx", ".glb": "glb", ".gltf": "gltf", ".vrm": "vrm", ".obj": "obj"}
NOTE_EXT = {
    ".vroid": "VRoid Studio のプロジェクトは直接解析できません（VRoid Studio から VRM を書き出してください）",
    ".zip": "ZIP 内の ZIP は展開しません",
    ".rar": "RAR は対象外です",
    ".7z": "7z は対象外です",
}
SKIP_DIRS = {"__macosx", ".git", ".svn", "node_modules", "$recycle.bin", "system volume information"}
OUTPUT_DIR = "MESHNOTE_Output"
OUT_PAT = re.compile(r"^MESHNOTE_Output(_\d{3})?$|_MESHNOTE(_\d{3})?$|^\..*\.partial-[0-9a-f]+$", re.I)
MAX_FILES = 50000
INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


# ----------------------------------------------------------------------------- results


@dataclass
class ModelResult:
    model_id: str
    rel: str
    status: str  # ok | partial | failed | cancelled
    folder: Optional[Path] = None
    files: list = field(default_factory=list)
    error: str = ""
    notes: list = field(default_factory=list)
    seconds: float = 0.0
    meshes: list = field(default_factory=list)
    digest: str = ""
    exclude_patterns: str = ""


@dataclass
class InputResult:
    name: str
    kind: str  # folder | zip | unitypackage | file
    status: str  # ok | partial | failed | cancelled
    out_dir: Optional[Path] = None
    location: str = ""  # sibling | fallback | custom
    error: str = ""
    models: list = field(default_factory=list)
    skipped: list = field(default_factory=list)  # [(rel, reason)]
    clips: list = field(default_factory=list)  # unity_anim.Clip candidates found in this input


@dataclass
class BatchResult:
    inputs: list = field(default_factory=list)
    cancelled: bool = False

    def counts(self) -> dict:
        c = {"ok": 0, "partial": 0, "failed": 0, "cancelled": 0}
        for i in self.inputs:
            if not i.models and i.status in ("failed", "cancelled"):
                c[i.status] += 1
            for m in i.models:
                c[m.status] = c.get(m.status, 0) + 1
        return c


# ----------------------------------------------------------------------------- helpers


def paths_from_argv(argv: list) -> list:
    """Items Explorer passes when they are dropped on MESHNOTE.exe / a shortcut / "Open with"."""
    out, seen = [], set()
    for a in argv:
        if not a or a.startswith("-"):
            continue
        a = a.strip().strip('"')
        p = Path(a)
        try:
            exists = p.exists()
        except OSError:
            exists = False
        if exists:
            key = os.path.normcase(str(p.resolve()))
            if key not in seen:
                seen.add(key)
                out.append(str(p))
    return out


def safe_name(s: str, fallback: str = "model") -> str:
    s = INVALID.sub("_", s or "").strip().strip(".")
    s = re.sub(r"\s+", " ", s)[:80].rstrip(" .")
    return s or fallback


def _writable(d: Path) -> bool:
    try:
        d.mkdir(parents=True, exist_ok=True)
        probe = d / f".meshnote_write_test_{uuid.uuid4().hex[:8]}"
        probe.mkdir()
        probe.rmdir()
        return True
    except OSError:
        return False


def unique_dir(parent: Path, base: str) -> Path:
    cand = parent / base
    n = 2
    while cand.exists():
        cand = parent / f"{base}_{n:03d}"
        n += 1
    return cand


_APP_ROOT = object()  # session_dir default: the MESHNOTE.exe folder (app_paths.app_output_root)


def session_dir(input_path: Path, fallback_root: Optional[Path] = None, override_root: Optional[Path] = None,
                app_root=_APP_ROOT):
    """Output folder of one input and where it is: custom (customise folder) > app (next to MESHNOTE.exe,
    the default) > sibling (next to the input) > fallback (Pictures). app_root=None skips the app folder."""
    name = safe_name(input_path.name if input_path.is_dir() else input_path.stem, "input")
    if override_root:
        root = Path(override_root) / OUTPUT_DIR
        if _writable(root):
            return unique_dir(root, name), "custom"
    base = app_paths.app_output_root() if app_root is _APP_ROOT else app_root
    if base:
        root = Path(base) / OUTPUT_DIR
        if _writable(root):
            return unique_dir(root, name), "app"
    root = input_path.parent / OUTPUT_DIR
    if _writable(root):
        return unique_dir(root, name), "sibling"
    fb = Path(fallback_root) if fallback_root else default_output_dir()
    root = fb / OUTPUT_DIR
    root.mkdir(parents=True, exist_ok=True)
    return unique_dir(root, name), "fallback"


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


UPKG_NOT_EXPANDED = "モデルファイルが別にあるため展開していません（unitypackage 単体をドロップすると解析します）"


def find_models(root: Path, exclude: str = "", packages: Optional[list] = None):
    """All supported model files under root (sorted), plus what was skipped and why.

    .unitypackage files are appended to ``packages`` (rel order) when a list is given,
    otherwise reported as skipped."""
    pats = [p.strip() for p in (exclude or "").split(",") if p.strip()]
    models, skipped = [], []
    count = 0
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = Path(dirpath).relative_to(root)
        keep = []
        for d in sorted(dirnames):
            if d.lower() in SKIP_DIRS:
                continue
            if OUT_PAT.search(d):
                skipped.append(((rel_dir / d).as_posix(), "MESHNOTE の出力フォルダ"))
                continue
            if os.path.islink(os.path.join(dirpath, d)):
                skipped.append(((rel_dir / d).as_posix(), "リンク（追跡しません）"))
                continue
            keep.append(d)
        dirnames[:] = keep
        for fn in sorted(filenames):
            count += 1
            if count > MAX_FILES:
                skipped.append(("…", f"ファイル数が上限（{MAX_FILES}）を超えたため以降を探索していません"))
                return models, skipped
            p = Path(dirpath) / fn
            rel = (rel_dir / fn).as_posix()
            ext = p.suffix.lower()
            if pats and any(fnmatch.fnmatch(rel, pt) or fnmatch.fnmatch(fn, pt) for pt in pats):
                skipped.append((rel, "カスタマイズの除外設定"))
                continue
            if ext in MODEL_EXT:
                if os.path.islink(p):
                    skipped.append((rel, "リンク（追跡しません）"))
                    continue
                models.append((p, rel))
            elif ext == ".unitypackage":
                if packages is not None and not os.path.islink(p):
                    packages.append((p, rel))
                else:
                    skipped.append((rel, UPKG_NOT_EXPANDED))
            elif ext in NOTE_EXT:
                skipped.append((rel, NOTE_EXT[ext]))
            elif re.search(r"\.blend\d+$", fn, re.I):
                skipped.append((rel, "Blender の自動バックアップ（.blend1 等）"))
    return models, skipped


def model_ids(rels: list) -> dict:
    """Stable, collision-free folder names: <stem>_<ext>, prefixed with folders only when needed."""
    def base(rel, depth):
        p = Path(rel)
        parts = list(p.parent.parts)[-depth:] if depth else []
        return safe_name("_".join(parts + [p.stem + "_" + p.suffix.lower().lstrip(".")]))

    out = {}
    depth = {r: 0 for r in rels}
    for _ in range(12):
        names = {r: base(r, depth[r]) for r in rels}
        dup = {}
        for r, n in names.items():
            dup.setdefault(n.lower(), []).append(r)
        clash = [rs for rs in dup.values() if len(rs) > 1]
        if not clash:
            return names
        for rs in clash:
            for r in rs:
                depth[r] += 1
        out = names
    # still clashing (identical paths are impossible, but be safe)
    seen = {}
    for r in rels:
        n = out.get(r) or base(r, 0)
        k = n.lower()
        seen[k] = seen.get(k, 0) + 1
        out[r] = n if seen[k] == 1 else f"{n}_{seen[k]:02d}"
    return out


def model_digest(path, root):
    digest = sha256(path)
    if path.suffix.lower() != ".gltf":
        return digest
    # A glTF can keep positions, weights, UVs and animation channels in separate buffers.
    from urllib.parse import unquote, urlsplit
    try:
        doc = json.loads(path.read_text(encoding="utf-8-sig"))
    except (ValueError, OSError):
        return digest  # malformed input is reported by the importer
    combined = hashlib.sha256(digest.encode())
    buffers = doc.get("buffers", []) if isinstance(doc, dict) else []
    for buf in buffers if isinstance(buffers, list) else []:
        uri = buf.get("uri") if isinstance(buf, dict) else None
        if not isinstance(uri, str) or uri.startswith("data:"):
            continue
        parsed = urlsplit(uri)
        if parsed.scheme or parsed.netloc:
            continue
        dependency = (path.parent / unquote(parsed.path)).resolve()
        if dependency.is_relative_to(root.resolve()) and dependency.is_file():
            combined.update(sha256(dependency).encode())
    return combined.hexdigest()


def redact(text: str, *roots) -> str:
    """Remove local absolute paths (input root, temp folders, home = user name) from log text."""
    import tempfile
    out = text or ""
    pairs = [(str(r), "<input>") for r in roots if r] + [(tempfile.gettempdir(), "<temp>"), (str(Path.home()), "~")]
    for src, dst in pairs:
        for v in {src, src.replace("\\", "\\\\"), src.replace("\\", "/")}:
            if v:
                out = re.sub(re.escape(v), lambda m: dst, out, flags=re.I)
    out = re.sub(r"[A-Za-z]:[\\/]+Users[\\/]+[^\\/\s'\"]+", "~", out)
    out = re.sub(r"/home/[^/\s'\"]+", "~", out)
    return out


class BatchLog:
    def __init__(self):
        self.lines = []

    def __call__(self, msg: str):
        self.lines.append(time.strftime("%H:%M:%S ") + msg)

    def text(self) -> str:
        return "\n".join(self.lines) + "\n"


# ----------------------------------------------------------------------------- one model


def _write_model(dst: Path, pages: list, analysis_raw: dict, meta: dict) -> list:
    """Write PNGs + analysis.json into dst atomically (temp folder + rename)."""
    tmp = dst.parent / f".{dst.name}.partial-{uuid.uuid4().hex[:8]}"
    tmp.mkdir(parents=True)
    try:
        names = []
        for name, im in pages:
            (tmp / name).parent.mkdir(parents=True, exist_ok=True)  # transparent/ and white/
            (tmp / name).write_bytes(png_bytes(im))
            names.append(name)
        payload = dict(analysis_raw)
        payload["meshnote"] = dict(meta, outputs=names)
        (tmp / "analysis.json").write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        os.rename(tmp, dst)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return names


def _load_with_clips(analysis_path: Path, clips: list, log: BatchLog, indent: str = "    "):
    """analysis.json of the worker + Unity clips proven to belong to this model."""
    raw = json.loads(analysis_path.read_text(encoding="utf-8"))
    if clips:
        summary = unity_anim.associate(raw, clips)
        log(f"{indent}unity clips: {summary.get('listed', 0)} of {summary.get('candidates', 0)} tied to this model")
    return parse_analysis(raw, analysis_path.parent), raw


def _process_model(path: Path, rel: str, mid: str, root: Path, out_dir: Path, blender: str, opts: ComposeOptions,
                   cancel: Optional[CancelToken], log: BatchLog, on_stage: Callable[[str], None], label: str,
                   clips: Optional[list] = None) -> ModelResult:
    t0 = time.time()
    res = ModelResult(mid, rel, "failed")
    before = model_digest(path, root)

    def event(ev):
        if ev.get("type") == "progress":
            on_stage(ev.get("stage", ""))

    on_stage("load")
    try:
        run = run_worker(blender, str(path), str(root), mode="inventory" if opts.analyze_only else "analyze",
                         camera=opts.camera, on_event=event, cancel=cancel)
    except WorkerError as e:
        res.status = "cancelled" if e.code == "CANCELLED" else "failed"
        res.error = e.code
        log(f"  {rel}: {e.code} {redact(e.detail, root)[:200]}".rstrip())
        return res
    try:
        if opts.analyze_only:
            raw = json.loads(run.analysis_path.read_text(encoding="utf-8"))
        else:
            an, raw = _load_with_clips(run.analysis_path, clips or [], log)
        res.digest = before
        res.exclude_patterns = opts.exclude_patterns
        res.meshes = [i for i in raw.get("inventory", []) if i.get("in_scope") and i["type"] == "MESH"]
        if opts.analyze_only:
            if model_digest(path, root) != before:
                raise ValueError("解析中にモデルが変更されました。もう一度ドロップしてください")
            res.folder = out_dir / mid  # created only when parts are exported into it (no empty folders)
            res.status = "ok"
            res.notes.append("INVENTORY_ONLY")
            res.seconds = round(time.time() - t0, 1)
            log(f"  {rel}: メッシュ {len(res.meshes)} 件を解析")
            return res
        on_stage("compose")
        o = ComposeOptions(**opts.to_dict())
        o.label = label
        pages, pmeta = compose_pages(an, o, seed_key=f"{rel}|{path.stat().st_size}")
        on_stage("save")
        meta = {"version": __version__, "model_id": mid, "source_rel_path": rel, "options": o.normalized().to_dict(),
                "pages": pmeta["pages"],
                "measurement": {"triangles": "sum over original polygons of (corners - 2), before modifiers",
                                "scope": "visible, render-enabled mesh objects with faces; see scope.excluded"}}
        meta["options"].pop("custom_path", None)
        res.files = _write_model(out_dir / mid, pages, raw, meta)
        res.folder = out_dir / mid
        if not pages:
            res.notes.append("NO_PAGES_FOR_OPTIONS")
            log(f"  {rel}: no page to write with the current customise settings (analysis.json only)")
        warn = [w for w in an.warnings if w.get("severity") in ("warn", "error")]
        res.status = "partial" if warn else "ok"
        res.notes = [w.get("code") for w in warn] + res.notes
        log(f"  {rel} -> {mid}/ ({', '.join(res.files)}) status {res.status}"
            + (f" warnings {res.notes}" if res.notes else ""))
        for ex in (raw.get("scope") or {}).get("excluded", []):
            log(f"    excluded object {ex.get('name')}: {ex.get('reason')}")
        for pg, pv in pmeta["pages"].items():
            pr = pv.get("protection") or {}
            if pr.get("applied"):
                log(f"    {pg}: protection {pr['design']} on_content {pr['on_content']} covered {pr['content_covered']}"
                    f" opaque {pr.get('opaque_area_of_content')} opaque_over_lines {pr.get('opaque_over_lines')}"
                    f" tier {pr.get('placement_tier')}"
                    + (f" tiles {pr['tiles_protected']}/{pr['tiles_with_uv']}" if "tiles_protected" in pr else ""))
            tl = pv.get("tree") or {}
            if tl.get("split_reason"):
                log(f"    {pg}: tree split onto {tl['pages']} pages ({tl['split_reason']})")
        mg = raw.get("model_groups") or {}
        log(f"    grouping: {mg.get('decision', 'whole_scene')}"
            + (f" ambiguous={mg.get('ambiguous_objects')}" if mg.get("ambiguous_objects") else ""))
        # several clearly separate rigs in one file: also one image set per rig
        if mg.get("separable"):
            for g in mg.get("armature_groups", []):
                if cancel and cancel.cancelled:
                    break
                sub = safe_name(g["armature"], "armature")
                if sub.casefold() == "parts":
                    sub = unique_dir(res.folder, "parts_armature").name
                try:
                    r2 = run_worker(blender, str(path), str(root), scope=g["objects"], camera=opts.camera, cancel=cancel)
                    an2, raw2 = _load_with_clips(r2.analysis_path, clips or [], log, "      ")
                    o2 = ComposeOptions(**o.to_dict())
                    o2.label = f"{label or Path(rel).name} · {g['armature']}"
                    p2, pm2 = compose_pages(an2, o2, seed_key=f"{rel}|{g['armature']}")
                    names = _write_model(res.folder / sub, p2, raw2,
                                         dict(meta, group=g["armature"], pages=pm2["pages"]))
                    res.files += [f"{sub}/{n}" for n in names]
                    log(f"    group {g['armature']} -> {mid}/{sub}/")
                    cleanup(r2)
                except Exception as e:  # keep the whole-scene result
                    res.status = "partial"
                    res.notes.append(f"GROUP_FAILED:{g['armature']}")
                    log(f"    group {g['armature']} failed: {type(e).__name__}")
    except Exception as e:
        res.status = "failed"
        res.error = str(e) if isinstance(e, ValueError) else "COMPOSE_FAILED"
        log(f"  {rel}: COMPOSE_FAILED {type(e).__name__}: {redact(str(e), root)[:200]}")
    finally:
        cleanup(run)
    if model_digest(path, root) != before:  # never expected: the worker only reads
        res.notes.append("SOURCE_CHANGED")
        log(f"  {rel}: WARNING source file changed during processing")
    res.seconds = round(time.time() - t0, 1)
    return res


# ----------------------------------------------------------------------------- the batch


def _clips_in(root: Path, prefix: str, log: BatchLog) -> list:
    clips = unity_anim.scan_folder(root)
    for c in clips:
        c.rel = prefix + c.rel
    if clips:
        log(f"unity animation clips found: {len(clips)} in {prefix or './'}")
    return clips


def _package_clips(pp: Path, rel: str, log: BatchLog, temps: list) -> list:
    """Only the AnimationClips of a package that is not expanded for models (names; never models)."""
    try:
        ex = safe_unitypackage.extract(pp, keep=safe_unitypackage.ANIM_ONLY)
    except safe_unitypackage.PackageRejected as e:
        log(f"unitypackage {rel}: clips not read ({e.code})")
        return []
    temps.append(ex.temp)
    return _clips_in(ex.root, rel + "/", log)


def _expand_nested(pkgs: list, has_models: bool, opts: ComposeOptions, inp: InputResult, log: BatchLog,
                   temps: list) -> list:
    """Models from .unitypackage files found inside a folder / ZIP, as (path, rel, root).

    Expanded only when the folder / ZIP has no model files of its own.  A rejected package is
    recorded as skipped; if every package fails and nothing else is there, the first error
    becomes the input's error."""
    out = []
    if not pkgs:
        return out
    if has_models:
        for pp, rel in pkgs:
            inp.skipped.append((rel, UPKG_NOT_EXPANDED))
            inp.clips += _package_clips(pp, rel, log, temps)
        return out
    first_err = ""
    for pp, rel in pkgs:
        try:
            ex = safe_unitypackage.extract(pp)
        except safe_unitypackage.PackageRejected as e:
            inp.skipped.append((rel, f"unitypackage を展開できませんでした（{e.code}）"))
            first_err = first_err or e.code
            continue
        temps.append(ex.temp)
        log(f"unitypackage {rel}: {ex.assets} assets, {ex.kept} model/image/clip files extracted")
        inp.clips += _clips_in(ex.root, rel + "/", log)
        for n_, why in ex.skipped:
            inp.skipped.append((f"{rel}/{n_}", why))
        found, skipped = find_models(ex.root, opts.exclude_patterns)
        inp.skipped += [(f"{rel}/{r_}", why) for r_, why in skipped]
        out += [(mp_, f"{rel}/{r_}", ex.root) for mp_, r_ in found]
    if not out and first_err:
        inp.error = first_err
    return out


def _discover(p, opts, inp, log, temps):
    kind = inp.kind
    if kind == "zip":
        try:
            ex = safe_zip.extract(p)
        except safe_zip.ZipRejected as e:
            inp.error = e.code
            log(f"ZIP rejected: {e.code}")
            return []
        temps.append(ex.temp)
        root = ex.root
        for n_, why in ex.skipped:
            inp.skipped.append((n_, why))
        pkgs = []
        found, skipped = find_models(root, opts.exclude_patterns, pkgs)
        models = [(mp_, r_, root) for mp_, r_ in found]
        inp.skipped += skipped
        inp.clips += _clips_in(root, "", log)
        models += _expand_nested(pkgs, bool(found), opts, inp, log, temps)
    elif kind == "folder":
        root = p
        pkgs = []
        found, skipped = find_models(root, opts.exclude_patterns, pkgs)
        models = [(mp_, r_, root) for mp_, r_ in found]
        inp.skipped += skipped
        if found or pkgs:
            inp.clips += _clips_in(root, "", log)
        models += _expand_nested(pkgs, bool(found), opts, inp, log, temps)
    elif kind == "unitypackage":
        root = p.parent
        try:
            ex = safe_unitypackage.extract(p)
        except safe_unitypackage.PackageRejected as e:
            inp.error = e.code
            log(f"unitypackage rejected: {e.code}")
            return []
        temps.append(ex.temp)
        log(f"unitypackage: {ex.assets} assets, {ex.kept} model/image/clip files extracted")
        inp.skipped += ex.skipped
        inp.clips += _clips_in(ex.root, "", log)
        found, skipped = find_models(ex.root, opts.exclude_patterns)
        models = [(mp_, r_, ex.root) for mp_, r_ in found]
        inp.skipped += skipped
    else:
        root = p.parent
        models = [(p, p.name, root)]
    return models


def export_parts(source, kind, model, blender, opts, names, individual, label, cancel, progress):
    opts = opts.normalized()
    opts.analyze_only = False
    allowed = {i["name"] for i in model.meshes}
    if not names or len(set(names)) != len(names) or not set(names) <= allowed:
        raise ValueError("選択対象が無効です。元の入力を再解析してください")
    temps = []
    log = BatchLog()
    try:
        inp = InputResult(source.name, kind, "ok")
        if not source.exists():
            raise ValueError("元の入力が見つかりません。作品を再度ドロップしてください")
        search_opts = ComposeOptions(exclude_patterns=model.exclude_patterns)
        models = _discover(source, search_opts, inp, log, temps)
        matches = [(p, root) for p, rel, root in models if rel == model.rel]
        if len(matches) != 1 or model_digest(*matches[0]) != model.digest:
            raise ValueError("元モデルが変更されたか見つかりません。再解析してください")
        path, root = matches[0]
        groups = [[name] for name in names] if individual else [names]
        results = []
        for index, group in enumerate(groups):
            if cancel.cancelled:
                break
            title = group[0] if individual else label.strip() or (group[0] if len(group) == 1 else "選択パーツ")
            def stage(name):
                progress(dict(phase="model", model_index=index, models_total=len(groups), model_name=title, stage=name))

            def event(ev):
                if ev.get("type") == "progress":
                    stage(ev.get("stage", "analyze"))

            stage("load")
            run = None
            try:
                run = run_worker(blender, str(path), str(root), scope=group, camera=opts.camera, cancel=cancel, on_event=event)
                an, raw = _load_with_clips(run.analysis_path, inp.clips, log)
                if set(raw["scope"]["objects"]) != set(group) or model_digest(path, root) != model.digest:
                    raise ValueError("選択対象が一致しません。再解析してください")
                stage("compose")
                opts.label = title
                pages, meta = compose_pages(an, opts, seed_key=json.dumps([model.rel, sorted(group)], ensure_ascii=False))
                if cancel.cancelled:
                    break
                if not pages:
                    raise ValueError("選択設定で出力できるページがありません")
                stage("save")
                parent = model.folder / "parts"
                base = safe_name(title, "part")[:max(1, min(80, 209 - len(str(parent))))].rstrip(" .") or "part"
                if Path(base).is_reserved():
                    base = "_" + base
                dst = unique_dir(parent, base)
                settings = opts.to_dict()
                settings.pop("custom_path", None)
                files = _write_model(dst, pages, raw, dict(meta, model_id=model.model_id, source_rel_path=model.rel,
                                     meshes=group, mode="individual" if individual else "group", part_name=title, options=settings))
                results.append(dict(name=title, folder=str(dst), preview=(dst / files[0]).as_uri(), error=""))
            except Exception as exc:
                if cancel.cancelled:
                    break
                results.append(dict(name=title, folder="", preview="", error=str(exc)))
            finally:
                if run:
                    cleanup(run)
        return results
    finally:
        for temp in temps:
            shutil.rmtree(temp, ignore_errors=True)


def run_batch(paths: list, blender: str, *, options: Optional[ComposeOptions] = None,
              cancel: Optional[CancelToken] = None, on_progress: Optional[Callable[[dict], None]] = None,
              fallback_root: Optional[Path] = None, override_root: Optional[Path] = None) -> BatchResult:
    opts = (options or ComposeOptions()).normalized()
    result = BatchResult()

    def emit(**kw):
        if on_progress:
            try:
                on_progress(kw)
            except Exception:
                pass

    for ii, raw_path in enumerate(paths):
        p = Path(raw_path)
        name = p.name
        sfx = p.suffix.lower()
        kind = "folder" if p.is_dir() else ("zip" if sfx == ".zip" else ("unitypackage" if sfx == ".unitypackage" else "file"))
        inp = InputResult(name=name, kind=kind, status="failed")
        result.inputs.append(inp)
        log = BatchLog()
        log(f"MESHNOTE {__version__}  input: {name} ({kind})")
        emit(phase="scan", input_index=ii, inputs_total=len(paths), input_name=name)
        if cancel and cancel.cancelled:
            inp.status = "cancelled"
            continue
        temps = []
        try:
            if not p.exists():
                inp.error = "NOT_FOUND"
                continue
            if kind == "file" and p.suffix.lower() not in MODEL_EXT:
                inp.error = "VROID" if p.suffix.lower() == ".vroid" else "UNSUPPORTED_FORMAT"
                continue
            zip_before = sha256(p) if kind == "zip" else None
            models = _discover(p, opts, inp, log, temps)
            if not models and inp.error:  # every nested unitypackage was rejected
                continue
            if not models:
                only_vroid = any(r.lower().endswith(".vroid") for r, _ in inp.skipped)
                inp.error = "VROID" if only_vroid else "NO_MODELS"
                log(f"no supported model files ({inp.error})")
                continue
            out_dir, loc = session_dir(p, fallback_root, override_root)
            if not opts.analyze_only:  # part selection: folders appear only for the parts really exported
                out_dir.mkdir(parents=True, exist_ok=True)
            inp.out_dir, inp.location = out_dir, loc
            ids = model_ids([r for _, r, _ in models])
            names = [Path(r).name for _, r, _ in models]
            log(f"models found: {len(models)}; skipped entries: {len(inp.skipped)}; output: {loc}")
            for r_, why in inp.skipped:
                log(f"  skipped {r_}: {why}")
            for mi, (mp, rel, mroot) in enumerate(models):
                if cancel and cancel.cancelled:
                    inp.models.append(ModelResult(ids[rel], rel, "cancelled"))
                    continue
                label = ""
                if len(models) > 1:
                    label = rel if names.count(Path(rel).name) > 1 else Path(rel).name
                emit(phase="model", input_index=ii, inputs_total=len(paths), input_name=name, model_index=mi,
                     models_total=len(models), model_name=rel, stage="load")
                mr = _process_model(mp, rel, ids[rel], mroot, out_dir, blender, opts, cancel, log,
                                    lambda st, mi=mi, rel=rel: emit(phase="model", input_index=ii, inputs_total=len(paths),
                                                                    input_name=name, model_index=mi, models_total=len(models),
                                                                    model_name=rel, stage=st), label, inp.clips)
                inp.models.append(mr)
                emit(phase="model_done", input_index=ii, model_index=mi, models_total=len(models), model_name=rel,
                     status=mr.status)
            st = [m.status for m in inp.models]
            if all(s == "ok" for s in st):
                inp.status = "ok"
            elif any(s in ("ok", "partial") for s in st):
                inp.status = "partial"
            elif all(s == "cancelled" for s in st):
                inp.status = "cancelled"
            else:
                inp.status = "failed"
            if kind == "zip" and sha256(p) != zip_before:
                log("WARNING: the ZIP changed during processing")
        finally:
            for t_ in temps:
                shutil.rmtree(t_, ignore_errors=True)
            if inp.error:
                log(f"input failed: {inp.error}")
            if inp.out_dir is not None and inp.out_dir.is_dir():
                c = {s: sum(1 for m in inp.models if m.status == s) for s in ("ok", "partial", "failed", "cancelled")}
                log(f"summary: ok {c['ok']} / partial {c['partial']} / failed {c['failed']} / cancelled {c['cancelled']}")
                try:
                    (inp.out_dir / "analysis.log").write_text(log.text(), encoding="utf-8")
                except OSError:
                    pass
    result.cancelled = bool(cancel and cancel.cancelled)
    return result
