"""Preserve original bytes and explicitly describe every derived image space."""
from __future__ import annotations

import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageOps


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def object_hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def implementation_signature():
    root=Path(__file__).parent
    paths=sorted([*root.rglob("*.py"),*root.rglob("*.schema.json")])
    return object_hash({str(p.relative_to(root)):sha256(p) for p in paths})


def ingest_photos(paths, case_dir, max_dimension=2400):
    """Idempotent HEIC/JPEG/PNG intake; normalized coordinates refer to oriented pixels.

    Full-size oriented JPEGs are for annotation, smaller JPEGs for SfM. Original
    files are copied byte-for-byte. Changed inputs require a different case folder.
    """
    if not 800 <= max_dimension <= 8000:
        raise ValueError("max_dimension must be between 800 and 8000")
    import pillow_heif
    pillow_heif.register_heif_opener()
    case = Path(case_dir)
    selected = [Path(p).resolve() for p in paths]
    if not selected:
        raise ValueError("At least one photograph is required")
    if len({p.stem for p in selected}) != len(selected):
        raise ValueError("Photo identifiers (filename stems) must be unique")
    old_path=case/"manifest.json"
    previous=read_json(old_path) if old_path.exists() else None
    if previous:
        old_inputs=[(p["id"],p["original_sha256"]) for p in previous["photos"]]
        new_inputs=[(p.stem,sha256(p)) for p in selected]
        if previous["max_dimension"] != max_dimension or old_inputs != new_inputs:
            raise ValueError("Case inputs differ; create a new case folder before changing sources or image size")
    for folder in ("originals", "images", "sfm-images"):
        (case / folder).mkdir(parents=True, exist_ok=True)
    records = []
    for path in selected:
        digest = sha256(path)
        target = case / "originals" / path.name
        if target.exists() and sha256(target) != digest:
            raise ValueError(f"Existing original changed: {path.name}")
        if not target.exists():
            shutil.copyfile(path, target)
        with Image.open(target) as source:
            exif = source.getexif()
            extra = exif.get_ifd(34665) if 34665 in exif else {}
            image = ImageOps.exif_transpose(source).convert("RGB")
            original_size = list(image.size)
            f35 = float(extra.get(41989, 0)) or None
            metadata = dict(make=str(exif.get(271, "")), model=str(exif.get(272, "")),
                            lens=str(extra.get(42036, "")), focal_length_35mm=f35,
                            captured_local=str(extra.get(36867, exif.get(306, ""))),
                            utc_offset=str(extra.get(36881, "")))
            # Deliberately do not propagate MakerNote, GPS, binary EXIF or thumbnails.
            image.save(case / "images" / f"{path.stem}.jpg", quality=96)
            image.thumbnail((max_dimension, max_dimension), Image.Resampling.LANCZOS)
            image.save(case / "sfm-images" / f"{path.stem}.jpg", quality=96)
            record = dict(id=path.stem, source_path=str(path), original=f"originals/{path.name}",
                          original_sha256=digest, oriented_size=original_size,
                          image=f"images/{path.stem}.jpg", sfm_image=f"sfm-images/{path.stem}.jpg",
                          sfm_size=list(image.size), metadata=metadata)
            record["image_sha256"] = sha256(case / record["image"])
            record["sfm_sha256"] = sha256(case / record["sfm_image"])
            # 35 mm equivalence is diagonal, including portrait images. This is a
            # focal prior, not a laboratory camera calibration.
            record["focal_prior_px"] = f35 / np.hypot(36, 24) * np.hypot(*image.size) if f35 else None
            records.append(record)
    manifest = dict(schema_version=1, coordinate_convention="normalized oriented x right, y down; pixel = normalized * [width,height]",
                    created_utc=previous["created_utc"] if previous else datetime.now(timezone.utc).isoformat(),
                    max_dimension=max_dimension, photos=records)
    manifest["input_signature"] = object_hash(dict(max_dimension=max_dimension,
        photos=[(r["id"], r["original_sha256"], r["sfm_sha256"]) for r in records]))
    old = case / "manifest.json"
    if old.exists() and read_json(old)["input_signature"] != manifest["input_signature"]:
        raise ValueError("Case inputs differ; create a new case folder instead of invalidating an existing survey")
    write_json(old, manifest)
    contact_sheet(case, manifest)
    return manifest


def verify_manifest(case_dir):
    case = Path(case_dir)
    manifest = read_json(case / "manifest.json")
    for photo in manifest["photos"]:
        for field, digest in (("original", "original_sha256"), ("image", "image_sha256"), ("sfm_image", "sfm_sha256")):
            if sha256(case / photo[field]) != photo[digest]:
                raise ValueError(f"Source hash mismatch: {photo['id']} {field}")
    return manifest


def contact_sheet(case, manifest):
    width, height = 450, 410
    rows = (len(manifest["photos"]) + 2) // 3
    sheet = Image.new("RGB", (3 * width, rows * height), "#20242b")
    draw = ImageDraw.Draw(sheet)
    for index, photo in enumerate(manifest["photos"]):
        with Image.open(case / photo["image"]) as im:
            tile = ImageOps.contain(im, (width - 12, height - 32))
            x, y = index % 3 * width, index // 3 * height
            sheet.paste(tile, (x + (width - tile.width) // 2, y + 27))
            draw.text((x + 10, y + 8), photo["id"], fill="white")
    sheet.save(case / "contact-sheet.jpg", quality=94)
