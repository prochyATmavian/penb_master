"""Portable source/data bundle and a real offline recalculation check."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from .evidence import read_json, sha256, verify_manifest, write_json


def export_replay(case_dir, zip_path):
    case=Path(case_dir).resolve();target=Path(zip_path).resolve()
    verify_manifest(case)
    package=Path(__file__).resolve().parents[2]
    files=[]
    for path in package.rglob("*"):
        relative=path.relative_to(package)
        if path.is_file() and (relative.parts[0] in ("src","tests") or relative.name in
                ("README.md","pyproject.toml","recipe.schema.json")) and "__pycache__" not in relative.parts:
            files.append((path,"photo-survey/"+str(relative)))
    for path in case.rglob("*"):
        relative=path.relative_to(case)
        # Binary feature database is a disposable cache; original images, native
        # component models and all input manifests are enough to recompute it.
        if not path.is_file() or "__pycache__" in relative.parts or "previews" in relative.parts:
            continue
        if path.resolve()==target or path.suffix in (".zip",".db",".log") or path.name.endswith("-log.txt"):
            continue
        files.append((path,"photo-survey/case/"+str(relative)))
    manifest={arc:sha256(path) for path,arc in files}
    target.parent.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(target,"w",zipfile.ZIP_DEFLATED,compresslevel=4) as archive:
        for path,arc in files:archive.write(path,arc)
        import json
        archive.writestr("photo-survey/bundle-manifest.json",json.dumps(manifest,indent=2)+"\n")
    return dict(path=str(target),sha256=sha256(target),files=len(files),bytes=target.stat().st_size)


def verify_replay(zip_path, output_path=None):
    """Unpack, verify byte hashes, run evaluate in a separate interpreter, compare.

    No network calls and no RE:BUILD server. Uses the installed scientific Python
    dependencies, which are recorded in the bundled pyproject and validation file.
    """
    with tempfile.TemporaryDirectory(prefix="photo-survey-replay-") as tmp:
        root=Path(tmp).resolve()
        with zipfile.ZipFile(zip_path) as archive:
            for name in archive.namelist():
                destination=(root/name).resolve()
                if not destination.is_relative_to(root):
                    raise ValueError("Unsafe replay archive path")
            archive.extractall(root)
        package=root/"photo-survey"
        for arc,digest in read_json(package/"bundle-manifest.json").items():
            path=(root/arc).resolve()
            if not path.is_relative_to(root) or sha256(path)!=digest:
                raise ValueError(f"Replay byte mismatch: {arc}")
        case=package/"case"
        expected=read_json(case/"results.json")
        env=dict(os.environ)
        env["PYTHONPATH"]=str(package/"src")
        process=subprocess.run([sys.executable,"-m","photo_survey.cli","evaluate","--case",str(case)],
                               env=env,cwd=package,capture_output=True,text=True,timeout=120)
        if process.returncode:
            raise ValueError("Offline replay failed: "+process.stderr[-4000:])
        actual=read_json(case/"results.json")
        # Full recursive comparison includes every metric scenario, sensitivity
        # result, unscaled component and map fit; no rounding before comparison.
        if expected != actual:
            raise ValueError("Replay output differs from the delivered results")
        result=dict(status="passed",offline=True,full_json_identical=True,
                    result_signature=actual["signature"],originals=len(verify_manifest(case)["photos"]),
                    rebuild_required=False)
    if output_path:write_json(output_path,result)
    return result
