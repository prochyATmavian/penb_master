"""Build the offline Czech recognizer from pinned, verified upstream packages."""
import argparse
import base64
import hashlib
from pathlib import Path
import re
import tarfile
from urllib.request import urlopen
import zipfile

OUT = Path(__file__).resolve().parents[1] / "frontend/assets/voice"
SOURCES = {
    "cs.zip": ("https://alphacephei.com/vosk/models/vosk-model-small-cs-0.4-rhasspy.zip",
               "287c3bbefc8ad67b4ab9636eecef3d62acc3719990777d03e226db5a7f19fbda"),
    "vosk-browser-0.0.8.tgz": ("https://registry.npmjs.org/vosk-browser/-/vosk-browser-0.0.8.tgz",
                               "fd16fc7e64c935d7a79cf07c8f67d84232b6485376a59144af8a234979a9a4b4"),
    "Apache.txt": ("https://www.apache.org/licenses/LICENSE-2.0.txt",
                   "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30"),
    "MIT.txt": ("https://raw.githubusercontent.com/rhasspy/cs_kaldi-rhasspy/master/LICENSE",
                "c5101f851a9a623a96a2c585189da5d19c8f062baea1a7d102d1b0da890aea80"),
}


def build(cache):
    cache.mkdir(parents=True, exist_ok=True)
    for name, (url, digest) in SOURCES.items():
        path = cache / name
        if not path.exists():
            with urlopen(url, timeout=120) as response:
                data = response.read()
        else:
            data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"Checksum mismatch: {name}")
        if not path.exists():
            path.write_bytes(data)
    OUT.mkdir(parents=True, exist_ok=True)
    with tarfile.open(cache / "vosk-browser-0.0.8.tgz") as pkg:
        script = pkg.extractfile("package/dist/vosk.js").read()
    # Serve the worker directly from our origin. Signal which result is the last
    # so the form can distinguish a pause in speech from the user's Stop action.
    worker = base64.b64decode(re.search(rb"var WorkerFactory = createBase64WorkerFactory\('([^']+)", script)[1])
    start = worker.rindex(b"removeRecognizer(recognizerId) {")
    last = worker.index(b'event: "result"', start)
    (OUT / "worker.js").write_bytes(
        b"// vosk-browser 0.0.8, modified final event. See NOTICE.txt.\n" +
        worker[:last] + worker[last:].replace(b'event: "result"', b'event: "closed"', 1))
    (OUT / "NOTICE.txt").write_text(
        "Vosk, Alpha Cephei. vosk-browser 0.0.8 by Ciaran O'Reilly (worker extracted, final event renamed).\n"
        "https://github.com/ccoreilly/vosk-browser\n" + (cache / "Apache.txt").read_text() +
        "\nCzech vosk-model-small-cs-0.4-rhasspy, repackaged from " + SOURCES["cs.zip"][0] +
        "\n" + (cache / "MIT.txt").read_text())
    with zipfile.ZipFile(cache / "cs.zip") as source, tarfile.open(
            OUT / "cs-04.tar.gz", "w:gz", format=tarfile.GNU_FORMAT) as pack:
        for item in source.infolist():
            info = tarfile.TarInfo("model/" + item.filename.split("/", 1)[1])
            if item.is_dir():
                info.type = tarfile.DIRTYPE
                info.mode = 0o755
                pack.addfile(info)
            else:
                info.size = item.file_size
                with source.open(item) as stream:
                    pack.addfile(info, stream)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache", type=Path, default=Path.home() / ".cache/penb-voice")
    build(parser.parse_args().cache)
