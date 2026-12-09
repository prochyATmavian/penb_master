"""Tile still PNGs 2x2 (half size) for quick review: python tools/grid.py out.png a.png b.png ..."""
import sys
from PIL import Image, ImageDraw

out, files = sys.argv[1], sys.argv[2:]
cols = 2
rows = (len(files) + 1) // 2
sheet = Image.new("RGB", (960 * cols, 540 * rows), "#0d1526")
d = ImageDraw.Draw(sheet)
for i, f in enumerate(files):
    im = Image.open(f).convert("RGB").resize((960, 540), Image.LANCZOS)
    x, y = (i % cols) * 960, (i // cols) * 540
    sheet.paste(im, (x, y))
    d.rectangle([x, y, x + 150, y + 28], fill="#000")
    d.text((x + 8, y + 6), f.split("t0")[-1].replace(".png", " s"), fill="#fff")
sheet.save(out)
