"""Shared paths for the film tools."""
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]          # video/
REPO = ROOT.parent                                   # penb_master/
VO = ROOT / "vo"
FILM = ROOT / "film"
OUT = ROOT / "out"
BRAND = ROOT / "brand"
DATA = ROOT / "data"

_WINGET = Path.home() / "AppData/Local/Microsoft/WinGet/Packages/Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe"


def _tool(name: str) -> str:
    found = shutil.which(name)
    if found:
        return found
    hits = sorted(_WINGET.glob(f"ffmpeg-*/bin/{name}.exe"))
    if hits:
        return str(hits[-1])
    raise SystemExit(f"{name} not found: install FFmpeg (winget install Gyan.FFmpeg) or put it on PATH")


FFMPEG = _tool("ffmpeg")
FFPROBE = _tool("ffprobe")

W, H, FPS = 1920, 1080, 30


def duration(path) -> float:
    import subprocess
    out = subprocess.run([FFPROBE, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True, check=True).stdout
    return float(out.strip())
