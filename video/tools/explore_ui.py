"""One-off: screenshot the running PENB master app to plan which real screens go into the film.
Read-only: never clicks Uložit / Přepočítat PENB."""
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parents[1] / "brand" / "screens" / "explore"
HERO = "4a2499ff-82c9-4cf6-8660-264e3f64e8b4"
URL = f"http://127.0.0.1:8788/?projekt={HERO}"
def say(s): sys.stdout.buffer.write((s + "\n").encode("utf-8"))

with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
    pg.goto(URL, wait_until="networkidle"); pg.wait_for_timeout(800)
    pg.get_by_role("button", name="Upravit vstupy").click()
    pg.wait_for_load_state("networkidle"); pg.wait_for_timeout(1000)
    pg.get_by_role("button", name="Vstupy do výpočtu").click()
    pg.wait_for_load_state("networkidle"); pg.wait_for_timeout(2500)
    pg.get_by_text("Hodinová data", exact=True).click(); pg.wait_for_timeout(1500)
    pg.screenshot(path=OUT / "05b-hodinova.png", full_page=True)
    say("==== HODINOVA\n" + pg.locator("main, .shell").first.inner_text()[:1500])
    pg.get_by_text("Zpět k zadání").click(); pg.wait_for_timeout(1000)
    pg.get_by_role("button", name="Stěny").click(); pg.wait_for_timeout(600)
    pg.get_by_role("button", name="Katalog").first.click(); pg.wait_for_timeout(1200)
    pg.screenshot(path=OUT / "06-katalog.png", full_page=False)
    say("==== KATALOG\n" + pg.locator("body").inner_text()[-1800:])
    pg.keyboard.press("Escape"); pg.wait_for_timeout(500)
    pg.goto(URL, wait_until="networkidle"); pg.wait_for_timeout(800)
    pg.get_by_role("button", name="S AI").click(); pg.wait_for_timeout(1500)
    pg.screenshot(path=OUT / "07-sai.png", full_page=True)
    say("==== S AI\n" + pg.locator("body").inner_text()[:1200])
    b.close()
