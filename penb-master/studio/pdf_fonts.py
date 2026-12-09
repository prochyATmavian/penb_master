"""Use the same font aliases for the reporting modules and the calculation core."""

import os
from pathlib import Path


def register_report_fonts():
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    custom = os.getenv("PENB_FONT_DIR")
    candidates = [
        ("/System/Library/Fonts/Supplemental", "Arial.ttf", "Arial Bold.ttf"),
        ("/usr/share/fonts/truetype/liberation2", "LiberationSans-Regular.ttf", "LiberationSans-Bold.ttf"),
        ("/usr/share/fonts/truetype/liberation", "LiberationSans-Regular.ttf", "LiberationSans-Bold.ttf"),
        ("/usr/share/fonts/truetype/dejavu", "DejaVuSans.ttf", "DejaVuSans-Bold.ttf"),
    ]
    if custom:
        candidates = [(custom, "Regular.ttf", "Bold.ttf")]
    for folder, regular, bold in candidates:
        paths = (Path(folder) / regular, Path(folder) / bold)
        if not all(path.is_file() for path in paths):
            continue
        for normal_name, bold_name in (("Rebuild", "RebuildBold"), ("PENB-Regular", "PENB-Bold")):
            for name, file in zip((normal_name, bold_name), paths):
                if name not in pdfmetrics.getRegisteredFontNames():
                    pdfmetrics.registerFont(TTFont(name, str(file)))
        return
    raise RuntimeError("Pro PDF nainstalujte fonts-liberation2 nebo nastavte PENB_FONT_DIR.")
