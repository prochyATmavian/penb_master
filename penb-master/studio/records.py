"""Atomic, local workflow records. Outputs are never located inside source folders."""

import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from .engine import DATA, penb


def directory(pid):
    if Path(pid).name != pid or pid in ("", ".", ".."):
        raise ValueError("Neplatné ID projektu.")
    return DATA / "studio" / pid


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as tmp:
        json.dump(data, tmp, ensure_ascii=False, allow_nan=False)
    Path(tmp.name).replace(path)


def read(path, default=None):
    return json.loads(path.read_text()) if path.is_file() else default


def inference_settings(job):
    return {key: job.get(key) for key in ("model", "reasoning_effort")}


def source_hash(doc):
    return penb.digest([(a["id"], a["sha256"]) for a in doc.evidence if not a.get("studio_answers")])
