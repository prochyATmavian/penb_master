"""Opt-in official Czech map snapshots; entirely independent from application data.

An address point is not a footprint selection. The analyst must inspect ortho.png
and explicitly select a building ID. Raw responses, requested extents, dates and
hashes remain in the case. Acquisition dates are never inferred from download time.
"""
from __future__ import annotations

from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from urllib.parse import urlparse
from xml.etree import ElementTree as ET

import numpy as np
from PIL import Image

from .evidence import read_json, sha256, write_json

GEOCODER = "https://ags.cuzk.gov.cz/arcgis/rest/services/RUIAN/MapServer/exts/GeocodeSOE/findAddressCandidates"
WFS = "https://services.cuzk.gov.cz/wfs/inspire-bu-wfs.asp"
ORTHO = "https://ags.cuzk.gov.cz/arcgis1/rest/services/ORTOFOTO/MapServer/export"
HEIGHTS = "https://ags.cuzk.gov.cz/arcgis2/rest/services/"
GML = "{http://www.opengis.net/gml/3.2}"


def _get(client, url, params=None):
    response = client.get(url, params=params)
    response.raise_for_status()
    return response


def search_address(query, output_path):
    import httpx
    with httpx.Client(timeout=60, follow_redirects=False) as client:
        response = _get(client, GEOCODER, dict(f="json", SingleLine=query, outSR=4326, maxLocations=10, outFields="*"))
    data = response.json()
    if "error" in data:
        raise ValueError(data["error"])
    result = dict(query=query, url=str(response.url), retrieved_utc=datetime.now(timezone.utc).isoformat(), response=data)
    write_json(output_path, result)
    return result


def parse_buildings(raw):
    from shapely.geometry import Polygon
    root = ET.fromstring(raw)
    if not root.tag.endswith("FeatureCollection"):
        raise ValueError("Expected WFS FeatureCollection")
    matched = root.attrib.get("numberMatched", "unknown")
    if matched.isdigit() and int(matched) > int(root.attrib.get("numberReturned", 0)):
        raise ValueError("WFS response truncated; reduce extent")
    features = []
    for member in root.findall("{http://www.opengis.net/wfs/2.0}member"):
        building = list(member)[0]
        polygons = []
        for node in building.findall(".//" + GML + "Polygon"):
            def ring(part):
                pos = part.find(".//" + GML + "posList")
                if pos is None:
                    raise ValueError("Unsupported GML ring without posList")
                dim = int(pos.attrib.get("srsDimension", "2"))
                values = np.asarray(list(map(float, pos.text.split()))).reshape(-1, dim)
                return values[:, :2].tolist()
            exterior = node.find(GML + "exterior")
            if exterior is None:
                continue
            shell = ring(exterior)
            holes = [ring(p) for p in node.findall(GML + "interior")]
            polygon = Polygon(shell, holes)
            if not polygon.is_valid:
                raise ValueError("Invalid public building polygon")
            polygons.append(dict(shell=shell, holes=holes, area_m2=polygon.area))
        if polygons:
            features.append(dict(id=building.attrib[GML + "id"], polygons=polygons,
                                 area_m2=sum(p["area_m2"] for p in polygons)))
    return features


def fetch_snapshot(case_dir, latitude, longitude, radius=45, heights=True):
    import httpx
    from pyproj import Transformer
    if not (48 <= latitude <= 52 and 12 <= longitude <= 19 and 20 <= radius <= 150):
        raise ValueError("Expected Czech location and a 20–150 m radius")
    case = Path(case_dir)
    out = case / "map"
    out.mkdir(parents=True, exist_ok=True)
    request = dict(latitude=latitude, longitude=longitude, radius_m=radius, heights=heights)
    manifest_path = out / "manifest.json"
    if manifest_path.exists():
        existing = read_json(manifest_path)
        if existing["request"] != request:
            raise ValueError("Map request changed; preserve this snapshot and use a new case")
        for name, digest in existing["files_sha256"].items():
            if sha256(out / name) != digest:
                raise ValueError("Map snapshot hash mismatch")
        return existing
    x, y = Transformer.from_crs(4326, 5514, always_xy=True).transform(longitude, latitude)
    bbox = [x-radius, y-radius, x+radius, y+radius]
    bbox_text = ",".join(map(str, bbox))
    requests = []
    datasets = {}
    with httpx.Client(timeout=100, follow_redirects=False) as client:
        params = dict(service="WFS", request="GetFeature", version="2.0.0", typeNames="bu:Building",
                      srsName="urn:ogc:def:crs:EPSG::5514", bbox=bbox_text+",urn:ogc:def:crs:EPSG::5514", count=500)
        response = _get(client, WFS, params)
        (out / "buildings.gml").write_bytes(response.content)
        write_json(out / "buildings.json", parse_buildings(response.content))
        requests.append(str(response.url))
        response = _get(client, ORTHO, dict(f="image", bbox=bbox_text, bboxSR=5514, imageSR=5514,
                         size="1400,1400", format="png", transparent="false"))
        with Image.open(BytesIO(response.content)) as image:
            if image.size != (1400, 1400):
                raise ValueError("Unexpected ortho image size")
        (out / "ortho.png").write_bytes(response.content)
        requests.append(str(response.url))
        if heights:
            for name, cell in (("dmp", 1.0), ("dmr5g", 2.0)):
                service = HEIGHTS + name + "/ImageServer"
                metadata = _get(client, service, {"f":"json"}).json()
                if "error" in metadata:
                    raise ValueError(metadata["error"])
                write_json(out / f"{name}-service.json", metadata)
                count = int(np.ceil(2 * radius / cell))
                params = dict(f="json", bbox=bbox_text, bboxSR=5514, imageSR=5514, size=f"{count},{count}",
                              format="tiff", pixelType="F32", renderingRule='{"rasterFunction":"None"}',
                              interpolation="RSP_NearestNeighbor")
                response = _get(client, service + "/exportImage", params)
                info = response.json()
                if "error" in info:
                    raise ValueError(info["error"])
                href = urlparse(info["href"])
                if href.scheme != "https" or href.hostname != "ags.cuzk.gov.cz":
                    raise ValueError("Unexpected elevation raster host")
                raster = _get(client, info["href"]).content
                with Image.open(BytesIO(raster)) as image:
                    if image.mode != "F":
                        raise ValueError("Expected numerical Float32 heights, not a shaded image")
                    array = np.asarray(image, dtype=np.float32)
                if not np.all(np.isfinite(array) & (array > -500) & (array < 5000)):
                    raise ValueError("Elevation raster contains missing values")
                (out / f"{name}.tif").write_bytes(raster)
                np.savez_compressed(out / f"{name}.npz", heights_bpv_m=array)
                datasets[name] = dict(extent=info["extent"], shape=list(array.shape), export_cell_m=cell,
                                      native_cell_m=metadata.get("pixelSizeX"), service=service)
                requests.append(str(response.url))
    manifest = dict(schema_version=1, request=request, center_sjtsk=[x,y], bbox_sjtsk=bbox,
        crs="EPSG:5514", height_datum="Bpv", ortho_size=[1400,1400], datasets=datasets, request_urls=requests,
        retrieved_utc=datetime.now(timezone.utc).isoformat(), acquisition_date=None,
        attribution="© ČÚZK", license_note="See service metadata and https://cuzk.gov.cz/; preserve attribution.",
        limitations=["Acquisition date not verified. Download time is not acquisition time.",
                     "The analyst must explicitly identify the building. Public outline is not a measured roof edge."])
    manifest["files_sha256"] = {p.name:sha256(p) for p in out.iterdir() if p.is_file() and p.name != "manifest.json"}
    write_json(manifest_path, manifest)
    return manifest


def inspect_snapshot(case_dir):
    """List actual polygons with their own IDs; never silently choose a rectangle."""
    from shapely.geometry import Point, Polygon
    out = Path(case_dir) / "map"
    manifest = read_json(out / "manifest.json")
    for name, digest in manifest["files_sha256"].items():
        if sha256(out/name) != digest:
            raise ValueError("Map input changed")
    center = Point(manifest["center_sjtsk"])
    result = []
    for feature in read_json(out / "buildings.json"):
        for index, part in enumerate(feature["polygons"]):
            poly = Polygon(part["shell"], part["holes"])
            rectangle = np.asarray(poly.minimum_rotated_rectangle.exterior.coords)[:-1]
            lengths = np.linalg.norm(rectangle - np.roll(rectangle, -1, axis=0), axis=1)
            result.append(dict(id=feature["id"], polygon_index=index, area_m2=poly.area,
                distance_to_address_m=center.distance(poly), centroid_sjtsk=list(poly.centroid.coords[0]),
                bounding_rectangle_sides_m=sorted([float(lengths[0]), float(lengths[1])]),
                shell=part["shell"], holes=part["holes"]))
    return sorted(result, key=lambda r:r["distance_to_address_m"])
