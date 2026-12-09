"""Read-only MCP for document detail and native operand schemas. No workflow tools."""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mcp.server.fastmcp import FastMCP, Image
from mcp.types import ToolAnnotations
from studio.engine import native, penb, penb_pipeline, source_data
from backend import penb_workflow, penb_climate, penb_profiles
from backend.penb_assessment_models import Assessment
from studio.records import read

mcp = FastMCP("penb_reader")
READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)
MODELS = {
    "assessment": Assessment,
    "pipeline": penb_pipeline.Request,
    "room": native.Room,
    "group": penb.Input,
    "fact": source_data.Fact,
}


@mcp.tool(annotations=READ_ONLY)
def schema(model: str, field: str = "", definition: str = "") -> dict:
    """List fields/required keys, inspect one field, or get a named $defs definition. Models: assessment, pipeline, room, group, fact."""
    s = MODELS[model].model_json_schema()
    if definition:
        s = s.get("$defs", {})[definition]
    if field:
        return s["properties"][field]
    if definition:
        return s
    return {
        "required": s.get("required", []),
        "properties": list(s["properties"]),
        "definitions": list(s.get("$defs", {})),
    }


@mcp.tool(annotations=READ_ONLY)
def catalogue() -> dict:
    """Native groups with metadata format, field ownership, normative climate and allowed usage profiles."""
    return dict(
        groups=[
            {"key": r[0], "expects": r[5], "calculation": penb_workflow.GROUP_FIELDS[r[0]]}
            for r in penb.INPUTS
        ],
        climate=penb_climate.catalogue(),
        profiles=penb_profiles.catalogue(),
    )


@mcp.tool(annotations=READ_ONLY)
def page_text(asset_id: str, page: int = 1, start: int = 0) -> dict:
    """Read an original text passage (up to 16000 characters) of an authorized document page."""
    if start < 0:
        raise ValueError("Neplatný začátek textu.")
    sources = read(Path(os.environ["PENB_READ_MANIFEST"]))
    text = native.evidence_tools.full_text(Path(sources[f"{asset_id}:{page}"]), page)
    return dict(text=text[start : start + 16000], start=start, total=len(text))


@mcp.tool(annotations=READ_ONLY)
def page_image(asset_id: str, page: int = 1, region: list[float] | None = None) -> Image:
    """Read a detail of one authorized building photo or PDF page; region coordinates range from 0 to 1."""
    sources = read(Path(os.environ["PENB_READ_MANIFEST"]))
    path = Path(sources[f"{asset_id}:{page}"])
    return Image(
        data=native.evidence_tools.preview(path, page, max_dimension=2400, region=region), format="jpeg"
    )


if __name__ == "__main__":
    mcp.run()
