"""Voiceover: vo/script.txt -> vo/scene-NN.wav + vo/scene-NN.json (word times + subtitle chunks).

Voice: Gemini 3.8 Flash TTS, a native Czech voice from its library (free tier, key in video/.env, see gemini.py).
A few scenes share one request (the free tier allows about ten a day). The recording is then cut at the silences
between the spoken parts, brought to one speaking tempo and loudness, and the word times that drive the subtitles
and the picture are aligned locally against the known text (align.py).
Usage: python tools/tts.py            (recordings are cached in vo/gemini; only changed text costs a request)
"""
import json
import re
import subprocess

import align
import gemini
from common import CONFIG, FFMPEG, VO, duration

VOICE = "cs-cz-advisor-1"
STYLE = ("engaged, confident Czech narrator of a modern product video, natural lively conversational pace, "
         "varied intonation, forward energy, only short pauses between sentences")
GROUPS = [["scene-01"], ["scene-02", "scene-03"], ["scene-04", "scene-05"], ["scene-06", "scene-07"]]
TAKE = {"scene-03.0": 1}  # {"scene-02": 1} or {"scene-01.2": 1} asks for another reading of that group or part
# Parts recorded on their own after the rest was approved (the voice mispronounced "AI"). The value is the old wording:
# it keeps the approved group recording in the cache and shows where to cut the old part out.
PATCH = {
    "scene-01.2": "Jde to až teď, protože nové modely á í přečtou i naskenovaný výkres a vyhláška od září "
                  "dva tisíce dvacet čtyři počítá s hodinovým výpočtem.",
    "scene-03.0": "Á í má jediný úkol: najít v podkladech čísla pro výpočet.",
    "scene-04.0": "Tady práce á í končí. Energetickou třídu neodhaduje. Tu počítá vlastní jádro, "
                  "takže stejné vstupy dají vždy stejný výsledek.",
}
REFERENCE = "scene-01"  # the reading whose natural tempo the user approved; the other groups are matched to it
if CONFIG:  # another film: same voice and style, its own scenes, and the approved tempo as a number
    GROUPS, TAKE, PATCH = CONFIG["groups"], CONFIG.get("take", {}), CONFIG.get("patch", {})
HEAD, TAIL = 0.10, 0.90  # silence kept around every spoken part; [[pause=s]] comes on top of it
LOUDNESS = -18
WORD = align.WORD
VOWELS = "aeiouyáéíóúůýě"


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


def syllables(text):
    total = 0
    for w in WORD.findall(text.lower()):
        n = len(re.findall(rf"ou|au|eu|[{VOWELS}]", w)) + len(re.findall(rf"(?<=[^{VOWELS}])[rl](?=[^{VOWELS}rl]|$)", w))
        total += max(n, 1) if len(w) > 1 else int(w in VOWELS)
    return total


def segments(name, lines):
    """A scene is one or more spoken parts; "[[pause=1.5]]" on its own line inserts silence between them,
    so the picture has time for a click or a recalculation before the voice goes on."""
    out = [dict(pause=0.0, chunks=[])]
    for line in lines:
        m = re.fullmatch(r"\[\[pause=([\d.]+)\]\]", line)
        if m:
            out.append(dict(pause=float(m.group(1)), chunks=[]))
        else:
            out[-1]["chunks"] += split_line(line)
    for k, g in enumerate(out):
        g["id"] = f"{name}.{k}"
        g["text"] = " ".join(c["spoken"] for c in g["chunks"])
        g["recorded"] = PATCH.get(g["id"], g["text"])  # what the group recording says at this place
    return out


def rate(path, text):
    """Syllables a second while the voice is actually speaking."""
    quiet = sum(b - a for a, b in align.silences(path))
    return syllables(text) / (duration(path) - quiet)


def record(group, scenes):
    text = "\n\n".join(" ".join(g["recorded"] for g in scenes[name]) for name in group)
    return gemini.synth(text, VOICE, STYLE, take=TAKE.get(group[0], 0)), text


def level(raw, tempo):
    """Same tempo and loudness for every group; a stretch under 2 % is left alone."""
    out = raw.with_suffix(".level.wav")
    info = subprocess.run([FFMPEG, "-hide_banner", "-i", str(raw), "-af", "ebur128", "-f", "null", "-"],
                          capture_output=True, text=True).stderr
    gain = LOUDNESS - float(re.findall(r"I:\s+(-[\d.]+) LUFS", info)[-1])
    stretch = f"rubberband=tempo={tempo:.4f}:formant=preserved:pitchq=quality," if abs(tempo - 1) >= 0.02 else ""
    subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-i", str(raw), "-af",
                    f"aresample=48000,{stretch}volume={gain:.2f}dB,alimiter=limit=0.89:level=disabled",
                    "-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le", str(out)], check=True)
    return out


def edges(wav, quiet):
    """Where the voice starts and ends in a recording."""
    total = duration(wav)
    return (quiet[0][1] if quiet and quiet[0][0] < 0.05 else 0.0,
            quiet[-1][0] if quiet and quiet[-1][1] > total - 0.05 else total)


def build(group, scenes, target):
    raw, text = record(group, scenes)
    tempo = target / rate(raw, text)
    wav = level(raw, tempo)
    quiet = align.silences(wav)
    parts = [(name, g) for name in group for g in scenes[name]]
    cuts = align.boundaries(wav, [g["recorded"] for _, g in parts], quiet)
    first, last = edges(wav, quiet)
    spans = list(zip([first] + [b for _, b in cuts], [a for a, _ in cuts] + [last]))
    spans = [(wav, quiet, a, b) for a, b in spans]
    print(f"{'+'.join(group)}: {raw.name}, tempo x{tempo:.3f}")
    for i, (_, g) in enumerate(parts):
        if g["id"] in PATCH:
            own = gemini.synth(g["text"], VOICE, STYLE, take=TAKE.get(g["id"], 0))
            k = target / rate(own, g["text"])
            new = level(own, k)
            silent = align.silences(new)
            spans[i] = (new, silent, *edges(new, silent))
            print(f"  {g['id']} from {own.name}, tempo x{k:.3f}")
    for name in group:
        mine = [(g, s) for (n, g), s in zip(parts, spans) if n == name]
        t, ws, subs, chain, labels = 0.0, [], [], [], []
        for k, (g, (source, still, a, b)) in enumerate(mine):
            t += g["pause"]
            lo, hi = max(0.0, a - 0.06), min(duration(source), b + 0.12)  # keep the soft onset and the decay of the last sound
            found = align.words(source, lo, hi, g["text"], still)
            lead = HEAD - 0.06
            at = t + lead
            i = 0
            for c in g["chunks"]:
                n = len(WORD.findall(c["spoken"]))
                seg = found[i:i + n]
                subs.append(dict(start=round(at + seg[0]["t"], 3), end=round(at + seg[-1]["t"] + seg[-1]["d"], 3), text=c["shown"]))
                i += n
            assert i == len(found)
            ws += [dict(t=round(at + w["t"], 3), d=round(w["d"], 3), w=w["w"]) for w in found]
            weak = [w["w"] for w in found if w["p"] < 0.15]
            length = hi - lo
            chain.append(f"[{k}:a]atrim={lo:.4f}:{hi:.4f},asetpts=PTS-STARTPTS,afade=t=in:d=0.02,"
                         f"afade=t=out:st={length - 0.05:.4f}:d=0.05,adelay={int((g['pause'] + lead) * 1000)},apad=pad_dur={TAIL}[p{k}]")
            labels.append(f"[p{k}]")
            t = at + length + TAIL
            print(f"  {name}.{k}  {length:5.2f} s  {syllables(g['text']) / length:.2f} syl/s" + (f"  unsure: {weak}" if weak else ""))
        out = VO / f"{name}.wav"
        subprocess.run([FFMPEG, "-y", "-loglevel", "error", *(x for _, span in mine for x in ("-i", str(span[0]))), "-filter_complex",
                        ";".join(chain) + ";" + "".join(labels) + f"concat=n={len(labels)}:v=0:a=1[a]",
                        "-map", "[a]", "-ac", "1", "-ar", "48000", "-c:a", "pcm_s16le", str(out)], check=True)
        dur = duration(out)
        assert abs(dur - t) < 0.06, (dur, t)
        meta = dict(voice=f"{gemini.FLASH} · {VOICE}", tempo=round(tempo, 3), duration=round(dur, 3), words=ws, subs=subs)
        (VO / f"{name}.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
        print(f"  {name}: {dur:.2f} s, {len(ws)} words, {len(subs)} subtitles")


if __name__ == "__main__":
    scenes = {name: segments(name, lines) for name, lines in parse(VO / "script.txt").items()}
    target = CONFIG.get("tempo") or rate(*record(next(g for g in GROUPS if REFERENCE in g), scenes))
    print(f"reference tempo {target:.2f} syl/s while speaking")
    for group in GROUPS:
        build(group, scenes, target)
