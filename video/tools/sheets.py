"""QA sheets from tutorial.md: contact sheet, phone-size sheets and scene-cut strips.

  python tools/sheets.py [video]      default out/draft.mp4 -> out/contact*.png, out/phone-*.png, out/cuts.png
"""
import json
import subprocess
import sys

from common import FFMPEG, FILM, OUT, duration


def run(*args):
    subprocess.run([FFMPEG, "-y", "-loglevel", "error", *args], check=True)


def main():
    video = sys.argv[1] if len(sys.argv) > 1 else str(OUT / "draft.mp4")
    total = duration(video)
    # contact sheet: 2 fps, 30 tiles per sheet (15 s per sheet)
    per = 15
    for k in range(int(total // per) + 1):
        run("-ss", str(k * per), "-t", str(per), "-i", video, "-vf", "fps=2,scale=270:-1,tile=6x5",
            "-frames:v", "1", str(OUT / f"contact-{k:02d}.png"))
    # phone check: 1 fps at 360 px wide, 15 tiles per sheet
    per = 15
    for k in range(int(total // per) + 1):
        run("-ss", str(k * per), "-t", str(per), "-i", video, "-vf", "fps=1,scale=360:-1,tile=5x3",
            "-frames:v", "1", str(OUT / f"phone-{k:02d}.png"))
    # cut strips: 12 frames across each scene boundary (0.1 s apart)
    timing = json.loads((FILM / "timing.js").read_text(encoding="utf-8").split("=", 1)[1].rstrip().rstrip(";"))
    for s in timing["scenes"][1:]:
        t = max(0, s["start"] - 0.6)
        run("-ss", f"{t:.2f}", "-t", "1.2", "-i", video, "-vf", "fps=10,scale=320:-1,tile=12x1",
            "-frames:v", "1", str(OUT / f"cut-{s['id']}.png"))
    print("sheets written to", OUT)


if __name__ == "__main__":
    main()
