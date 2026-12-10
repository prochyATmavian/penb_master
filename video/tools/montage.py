"""Review helper: montage.py out.png cols width img... (labels = file names)."""
import sys
from pathlib import Path
from PIL import Image, ImageDraw
out, cols, w, *files = sys.argv[1:]
cols, w = int(cols), int(w)
ims = []
for f in files:
    im = Image.open(f).convert("RGB"); im = im.resize((w, round(im.height * w / im.width))); ImageDraw.Draw(im).text((6, 4), Path(f).stem, fill="red"); ims.append(im)
h = max(i.height for i in ims); rows = -(-len(ims) // cols)
s = Image.new("RGB", (cols * (w + 8), rows * (h + 8)), "#555")
for k, i in enumerate(ims): s.paste(i, ((k % cols) * (w + 8), (k // cols) * (h + 8)))
s.save(out)
