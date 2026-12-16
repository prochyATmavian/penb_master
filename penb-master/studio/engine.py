"""Load the local RE:BUILD engine with a separate project and evidence store."""

import os
import sys
from pathlib import Path
from .pdf_fonts import register_report_fonts

ROOT = Path(__file__).resolve().parents[1]
# In a checkout the shared engine lives one level above the application.
_default_engine = ROOT.parent
if not (_default_engine / "backend/penb_pipeline.py").is_file():
    _default_engine = ROOT / "runtime/engine"
if not (_default_engine / "backend/penb_pipeline.py").is_file():
    _default_engine = ROOT.parent / "semestrální projekt"
ENGINE = Path(os.environ.get("REBUILD_ROOT", _default_engine)).resolve()
DATA = Path(os.environ.get("PENB_DATA", ROOT / "runtime")).resolve()
if not (ENGINE / "backend/penb_pipeline.py").is_file():
    raise RuntimeError("REBUILD_ROOT musí ukazovat na projekt s výpočtovým jádrem RE:BUILD.")
_local_runtime = ROOT / "runtime"
if DATA.is_relative_to((ENGINE / "data").resolve()) or (
    DATA.is_relative_to(ENGINE) and not (ROOT.parent == ENGINE and DATA.is_relative_to(_local_runtime))
):
    raise RuntimeError("Použijte vlastní úložiště v runtime/ nebo mimo původní projekt.")
sys.path.insert(0, str(ENGINE))
from backend import store

store.DATA = DATA
register_report_fonts()

from backend import app as native
from backend import penb, penb_pipeline, source_data

__all__ = ["ROOT", "ENGINE", "DATA", "store", "native", "penb", "penb_pipeline", "source_data"]
