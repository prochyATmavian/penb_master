"""Write code, static assets and public climate tables to a tar stream."""
import os
from pathlib import Path
import sys
import tarfile

app = Path(__file__).resolve().parents[1]
engine = Path(os.environ.get("REBUILD_ROOT", app.parent)).resolve()
vendor = Path(os.environ.get("PENB_WEB_VENDOR", engine / "web/vendor"))
files = {
    "deploy/prepare_voice.py": app / "deploy/prepare_voice.py",
    **{f"frontend/assets/voice/{name}": app / "frontend/assets/voice" / name
       for name in ("cs-04.tar.gz", "worker.js", "NOTICE.txt")},
    "Dockerfile": app / "deploy/Dockerfile",
    "penb-codex.socket": app / "deploy/penb-codex.socket",
    "penb-codex@.service": app / "deploy/penb-codex@.service",
    "deploy/configure_mail.py": app / "deploy/configure_mail.py",
    "penb-mail.socket": app / "deploy/penb-mail.socket",
    "penb-mail@.service": app / "deploy/penb-mail@.service",
    "penb-map.socket": app / "deploy/penb-map.socket",
    "penb-map@.service": app / "deploy/penb-map@.service",
    "penb-master.service": app / "deploy/penb-master.service",
    "requirements.txt": engine / "requirements.txt",
    "scripts/fetch_cuzk_context.py": engine / "scripts/fetch_cuzk_context.py",
    "web/vendor/vue.js": vendor / "vue.js",
    "web/vendor/VUE-LICENSE": vendor / "VUE-LICENSE",
}
for name in ("project.json", "vstupy.json", "vypocet.json", "penb.pdf"):
    files["studio/demo_data/" + name] = app / "studio/demo_data" / name

for root, pattern in [(app, "studio/*.py"), (app, "frontend/**/*"), (engine, "backend/**/*.py"),
                      (engine, "backend/schemas/*"), (engine, "backend/solar-thermal-services-projection.json"),
                      (engine, "validation/penb/mpo-2022/ENB2023-*")]:
    for path in sorted(root.glob(pattern)):
        if root == app and path.suffix not in {".js", ".css", ".svg", ".png", ".woff2", ".html", ".py", ".txt"}:
            continue
        if path.is_file() and not path.name.startswith(".") and not path.is_symlink():
            files[str(path.relative_to(root))] = path
for name in ["backend/penb_pipeline.py", "studio/server.py", "frontend/index.html",
             "validation/penb/mpo-2022/ENB2023-klima_data-csv.csv"]:
    if name not in files:
        sys.exit(f"Missing {name}. Set REBUILD_ROOT to the engine directory.")
for name, path in files.items():
    if not path.is_file() and name.startswith("frontend/assets/voice/"):
        sys.exit("Run python3 deploy/prepare_voice.py before packaging.")
    if not path.is_file():
        sys.exit(f"Missing {path}. Run setup.sh or set PENB_WEB_VENDOR to the built web/vendor directory.")
with tarfile.open(fileobj=sys.stdout.buffer, mode="w|", format=tarfile.GNU_FORMAT) as archive:
    for name, path in files.items():
        archive.add(path, arcname=name, recursive=False)
