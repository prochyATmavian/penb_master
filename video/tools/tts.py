"""Voiceover: vo/script.txt -> vo/scene-NN.wav + vo/scene-NN.json (word times + subtitle chunks).

Uses Edge TTS (cs-CZ-AntoninNeural). Word boundaries drive subtitles and visual cues.
Usage: python tools/tts.py [scene-03 ...]   (no args = all scenes; cached unless the text changed)
"""
import asyncio
import hashlib
import json
import re
import subprocess
import sys

import edge_tts

from common import FFMPEG, VO, duration

VOICE = "cs-CZ-AntoninNeural"
RATE = "+8%"
WORD = re.compile(r"[0-9A-Za-zÀ-ž]+")


def parse(path):
    scenes, cur = {}, None
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("# "):
            continue
        if line.startswith("## "):
            cur = line[3:].strip()
            scenes[cur] = []
            continue
        scenes[cur].append(line)
    return scenes


def split_line(line):
    """-> list of chunks: dict(shown, spoken)"""
    out = []
    for part in line.split(" | "):
        shown = re.sub(r"\{([^|}]*)\|([^}]*)\}", r"\1", part).strip()
        spoken = re.sub(r"\{([^|}]*)\|([^}]*)\}", r"\2", part).strip()
        out.append(dict(shown=shown, spoken=spoken))
    return out


async def synth(text, mp3):
    com = edge_tts.Communicate(text, VOICE, rate=RATE, boundary="WordBoundary")
    words, audio = [], bytearray()
    async for chunk in com.stream():
        if chunk["type"] == "audio":
            audio += chunk["data"]
        elif chunk["type"] == "WordBoundary":
            words.append(dict(t=chunk["offset"] / 1e7, d=chunk["duration"] / 1e7, w=chunk["text"]))
    mp3.write_bytes(bytes(audio))
    return words


def build(scene, lines):
    """A scene is one or more spoken segments; "[[pause=1.5]]" on its own line inserts silence between them,
    so the picture has time for a click or a recalculation before the voice goes on."""
    segments = [dict(pause=0.0, chunks=[])]
    for line in lines:
        m = re.fullmatch(r"\[\[pause=([\d.]+)\]\]", line)
        if m:
            segments.append(dict(pause=float(m.group(1)), chunks=[]))
        else:
            segments[-1]["chunks"] += split_line(line)
    segments = [g for g in segments if g["chunks"] or g["pause"]]
    plan = [(g["pause"], " ".join(c["spoken"] for c in g["chunks"])) for g in segments]
    key = hashlib.sha256((VOICE + RATE + json.dumps(plan, ensure_ascii=False)).encode()).hexdigest()[:16]
    meta_path = VO / f"{scene}.json"
    if meta_path.exists() and json.loads(meta_path.read_text(encoding="utf-8")).get("key") == key:
        print(scene, "cached")
        return
    words, subs, inputs, labels, t = [], [], [], [], 0.0
    for k, g in enumerate(segments):
        if g["pause"]:
            inputs += ["-f", "lavfi", "-t", str(g["pause"]), "-i", "anullsrc=r=48000:cl=mono"]
            labels.append(f"[{len(labels)}:a]")
            t += g["pause"]
        if not g["chunks"]:
            continue
        mp3 = VO / f"{scene}.speech-{k}.mp3"
        spoken = " ".join(c["spoken"] for c in g["chunks"])
        seg_words = asyncio.run(synth(spoken, mp3))
        i = 0
        for c in g["chunks"]:  # align subtitle chunks to word boundaries by token count
            n = len(WORD.findall(c["spoken"]))
            seg = seg_words[i:i + n]
            if len(seg) != n:
                raise SystemExit(f"{scene}: ran out of word boundaries at {c['spoken']!r}")
            for want, got in zip(WORD.findall(c["spoken"]), seg):
                if want.lower() != got["w"].lower().strip(".,:;?!–-"):
                    print(f"  warn {scene}: expected {want!r}, boundary says {got['w']!r}")
            subs.append(dict(start=t + seg[0]["t"], end=t + seg[-1]["t"] + seg[-1]["d"], text=c["shown"]))
            i += n
        if i != len(seg_words):
            print(f"  warn {scene}: {len(seg_words) - i} extra word boundaries: {[w['w'] for w in seg_words[i:]]}")
        words += [dict(t=round(w["t"] + t, 3), d=round(w["d"], 3), w=w["w"]) for w in seg_words]
        inputs += ["-i", str(mp3)]
        labels.append(f"[{len(labels)}:a]")
        t += duration(mp3)
    wav = VO / f"{scene}.wav"
    filt = "".join(labels) + f"concat=n={len(labels)}:v=0:a=1,aresample=48000[a]"
    subprocess.run([FFMPEG, "-y", "-loglevel", "error", *inputs, "-filter_complex", filt, "-map", "[a]",
                    "-ac", "1", "-c:a", "pcm_s16le", str(wav)], check=True)
    dur = duration(wav)
    meta = dict(key=key, voice=VOICE, rate=RATE, duration=round(dur, 3), words=words,
                subs=[dict(s, start=round(s["start"], 3), end=round(s["end"], 3)) for s in subs])
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{scene}: {dur:.2f} s, {len(words)} words, {len(subs)} subtitles")


if __name__ == "__main__":
    scenes = parse(VO / "script.txt")
    for name in sys.argv[1:] or scenes:
        build(name, scenes[name])
