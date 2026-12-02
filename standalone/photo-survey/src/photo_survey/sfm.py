"""An optional, actual COLMAP computation; disconnected components stay separate."""
from __future__ import annotations

import sqlite3
from pathlib import Path

import numpy as np

from .evidence import object_hash, read_json, verify_manifest, write_json


def reconstruct(case_dir, max_features=16000, num_threads=6):
    import pycolmap
    case = Path(case_dir)
    manifest = verify_manifest(case)
    options = dict(engine="pycolmap", version=pycolmap.__version__, max_features=max_features,
                   threads=num_threads, camera_model="SIMPLE_RADIAL", seed=19)
    signature = object_hash(dict(inputs=manifest["input_signature"], options=options))
    out = case / "sfm" / signature[:12]
    out.mkdir(parents=True, exist_ok=True)
    summary_path = out / "summary.json"
    if summary_path.exists():
        result = read_json(summary_path)
        write_json(case / "sfm-result.json", result)
        return result
    database = out / "database.db"
    features = pycolmap.FeatureExtractionOptions()
    features.max_image_size = manifest["max_dimension"]
    features.num_threads = num_threads
    features.sift.max_num_features = max_features
    # Group by physical lens/zoom/resolution. All images of a group share one
    # estimated calibration, not one independently over-fitted camera per image.
    groups = {}
    for photo in manifest["photos"]:
        metadata = photo["metadata"]
        key = (metadata["model"], metadata["lens"], metadata["focal_length_35mm"], tuple(photo["sfm_size"]))
        groups.setdefault(key, []).append(photo)
    for photos in groups.values():
        reader = pycolmap.ImageReaderOptions()
        prior = photos[0]["focal_prior_px"]
        if prior:
            w, h = photos[0]["sfm_size"]
            reader.camera_params = f"{prior},{w/2},{h/2},0"
        pycolmap.extract_features(str(database), str(case / "sfm-images"),
            image_names=[Path(p["sfm_image"]).name for p in photos],
            camera_mode=pycolmap.CameraMode.SINGLE, camera_model="SIMPLE_RADIAL",
            reader_options=reader, extraction_options=features, device=pycolmap.Device.cpu)
    matching = pycolmap.FeatureMatchingOptions()
    matching.num_threads = num_threads
    matching.guided_matching = True
    pycolmap.match_exhaustive(str(database), matching_options=matching, device=pycolmap.Device.cpu)
    mapping = pycolmap.IncrementalPipelineOptions()
    mapping.num_threads = num_threads
    mapping.min_model_size = 2
    mapping.random_seed = 19
    mapping.mapper.random_seed = 19
    # Close-range facade pairs often do not meet the default 16 degree seed
    # angle. Four degrees is allowed; per-point angles remain in diagnostics.
    mapping.mapper.init_min_tri_angle = 4.0
    saved = sorted((out / "models").glob("*/cameras.bin"))
    if saved:
        models = {int(p.parent.name):pycolmap.Reconstruction(str(p.parent)) for p in saved}
    else:
        models = pycolmap.incremental_mapping(str(database), str(case / "sfm-images"),
                                             str(out / "models"), options=mapping)
    components = []
    for model_id, model in models.items():
        cameras = {}
        for image in model.images.values():
            camera = model.cameras[image.camera_id]
            pose = image.cam_from_world()
            cameras[Path(image.name).stem] = dict(image_name=image.name, width=camera.width, height=camera.height,
                camera_model=camera.model.name, camera_params=camera.params.tolist(),
                rotation=pose.rotation.matrix().tolist(), translation=pose.translation.tolist(),
                center=image.projection_center().tolist())
        points = np.asarray([p.xyz for p in model.points3D.values()])
        colors = np.asarray([p.color for p in model.points3D.values()])
        point_path = out / f"component-{model_id}-points.npz"
        np.savez_compressed(point_path, xyz=points, rgb=colors)
        components.append(dict(id=str(model_id), registered_images=sorted(cameras), cameras=cameras,
            points_count=len(points), points_file=str(point_path.relative_to(case)),
            mean_reprojection_error_px=float(model.compute_mean_reprojection_error()),
            mean_track_length=float(model.compute_mean_track_length()), scale="arbitrary",
            native_model=str((out / "models" / str(model_id)).relative_to(case))))
    matched_pairs = []
    with sqlite3.connect(database) as connection:
        names = dict(connection.execute("SELECT image_id, name FROM images"))
        for pair_id, count, config in connection.execute("SELECT pair_id,rows,config FROM two_view_geometries WHERE rows>0"):
            a, b = divmod(pair_id, 2147483647)
            matched_pairs.append(dict(a=names[a], b=names[b], inliers=count, configuration=config))
    covered = {name for c in components for name in c["registered_images"]}
    result = dict(schema_version=1, signature=signature, options=options, input_signature=manifest["input_signature"],
                  components=components, matched_pairs=matched_pairs,
                  unregistered_images=[p["id"] for p in manifest["photos"] if p["id"] not in covered],
                  metric=False, independently_checked=False)
    write_json(summary_path, result)
    write_json(case / "sfm-result.json", result)
    return result
