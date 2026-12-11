"""Render film/index.html to MP4: Playwright seeks every frame, FFmpeg encodes.

  python tools/render.py --stills 2,12.5,40          full-size PNG stills -> out/stills/
  python tools/render.py --draft                     960x540 draft -> out/draft.mp4
  python tools/render.py                             1920x1080 master -> out/penb-master-obhajoba.mp4
  python tools/render.py --from 120 --to 156 --draft only part of the film (for quick checks)
"""
import argparse
import base64
import functools
import http.server
import json
import math
import multiprocessing as mp
import os
import subprocess
import sys
import threading
import time

from playwright.sync_api import sync_playwright

from common import CONFIG, FFMPEG, FFPROBE, FILM, FPS, H, OUT, ROOT, W, duration

ARGS = ["--force-color-profile=srgb", "--font-render-hinting=none", "--hide-scrollbars",
        "--disable-gpu-vsync", "--run-all-compositor-stages-before-draw"]
ENCODE = ["-vf", "scale=in_range=pc:out_range=tv:out_color_matrix=bt709,format=yuv420p",
          "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]


def serve():
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass
    handler = functools.partial(Quiet, directory=str(ROOT))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{srv.server_address[1]}/{FILM.relative_to(ROOT).as_posix()}/index.html"


def open_film(p, url, scale):
    browser = p.chromium.launch(args=ARGS)
    page = browser.new_page(viewport={"width": W, "height": H}, device_scale_factor=scale)
    page.goto(url)
    page.wait_for_function("window.ready === true", timeout=120000)
    errors = page.evaluate("window.ERRORS")
    if errors:
        raise RuntimeError("film errors:\n  " + "\n  ".join(errors))  # not SystemExit: that would hang the worker pool
    return browser, page


SEEK = "async t => { window.seek(t); await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))); }"


def worker(job):
    url, a, b, scale, part, crf, preset, delay = job
    time.sleep(delay)  # stagger start-up so the workers don't all fetch the images at once
    with sync_playwright() as p:
        browser, page = open_film(p, url, scale)
        cdp = page.context.new_cdp_session(page)
        enc = subprocess.Popen([FFMPEG, "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(FPS),
                                "-c:v", "mjpeg", "-i", "-", *ENCODE, "-c:v", "libx264", "-preset", preset,
                                "-crf", str(crf), "-r", str(FPS), str(part)], stdin=subprocess.PIPE)
        for i in range(a, b):
            page.evaluate(SEEK, i / FPS)
            shot = cdp.send("Page.captureScreenshot", {"format": "jpeg", "quality": 94, "optimizeForSpeed": True})
            enc.stdin.write(base64.b64decode(shot["data"]))
        enc.stdin.close()
        enc.wait()
        browser.close()
    return part


def stills(url, times, scale=1):
    folder = OUT / "stills"
    folder.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser, page = open_film(p, url, scale)
        for t in times:
            page.evaluate(SEEK, t)
            path = folder / f"t{t:07.2f}.png"
            page.screenshot(path=path)
            print(path)
        browser.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--draft", action="store_true")
    ap.add_argument("--stills")
    ap.add_argument("--from", dest="t0", type=float, default=0)
    ap.add_argument("--to", dest="t1", type=float)
    ap.add_argument("--workers", type=int, default=max(1, min(6, (os.cpu_count() or 4) // 2)))
    ap.add_argument("--out")
    a = ap.parse_args()
    url = serve()
    if a.stills:
        return stills(url, [float(x) for x in a.stills.split(",")], 0.5 if a.draft else 1)

    total = json.loads((FILM / "timing.js").read_text(encoding="utf-8").split("=", 1)[1].rstrip().rstrip(";"))["total"]
    f0, f1 = round(a.t0 * FPS), math.ceil((a.t1 or total) * FPS)
    scale, crf, preset = (0.5, 22, "veryfast") if a.draft else (1, 16, "medium")
    name = a.out or ("draft.mp4" if a.draft else CONFIG.get("out", "penb-master-obhajoba.mp4"))
    parts_dir = OUT / "parts"
    parts_dir.mkdir(parents=True, exist_ok=True)
    n = max(1, min(a.workers, (f1 - f0) // 60 or 1))
    edges = [f0 + (f1 - f0) * k // n for k in range(n + 1)]
    jobs = [(url, edges[k], edges[k + 1], scale, parts_dir / f"part-{k:02d}.mp4", crf, preset, 1.5 * k) for k in range(n)]
    started = time.time()
    print(f"rendering frames {f0}-{f1} ({(f1 - f0) / FPS:.1f} s) with {n} workers, scale {scale}")
    with mp.Pool(n) as pool:
        parts = pool.map(worker, jobs)
    print(f"frames done in {time.time() - started:.0f} s")
    listing = parts_dir / "list.txt"
    listing.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts), encoding="utf-8")
    video = parts_dir / "video.mp4"
    subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(video)], check=True)
    audio = OUT / "voiceover.wav"
    final = OUT / name
    subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-i", str(video), "-ss", f"{f0 / FPS:.3f}", "-t", f"{(f1 - f0) / FPS:.3f}",
                    "-i", str(audio), "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "256k",
                    "-movflags", "+faststart", str(final)], check=True)
    frames = subprocess.run([FFPROBE, "-v", "error", "-count_packets", "-select_streams", "v:0",
                             "-show_entries", "stream=nb_read_packets", "-of", "csv=p=0", str(final)], capture_output=True, text=True).stdout.strip()
    print(f"{final}  {duration(final):.2f} s, {frames} frames (expected {f1 - f0})")


if __name__ == "__main__":
    sys.exit(main())
