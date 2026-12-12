"""Scene timeline from the real voiceover lengths -> film/timing.js + out/voiceover.wav.

Each scene = LEAD (visual before the voice) + voice + TAIL (hold after the voice).
Scene 1 starts its voice at frame 0 (no intro, per the brief).
"""
import json
import subprocess

from common import CONFIG, FFMPEG, FILM, OUT, VO

SCENES = [f"scene-0{i}" for i in range(1, 8)]
LEAD = {"scene-01": 0.0}
TAIL = {"scene-04": 1.2, "scene-06": 1.6, "scene-07": 4.0}
DEFAULT_LEAD, DEFAULT_TAIL = 0.4, 0.7
if CONFIG:
    LEAD, TAIL = CONFIG.get("lead", {}), CONFIG.get("tail", {})
    SCENES = [name for group in CONFIG["groups"] for name in group]


MAX_LINE = 68  # longer subtitle chunks are shown as two consecutive lines (cue indices s:n stay unchanged)
NORM = str.maketrans("", "", ".,;:!?„“\"()–—")


def split_long(sub, words):
    """Split one long chunk at a word near its middle (prefer after a comma); time the split by the
    voiceover word timestamp of the first word of the second half, or by text length if it was spoken differently."""
    text = sub["text"]
    if sub.get("placeholder") or len(text) <= MAX_LINE:
        return [sub]
    spaces = [i for i, ch in enumerate(text) if ch == " "]
    best = min(spaces, key=lambda i: abs(i - len(text) / 2) - (14 if text[i - 1] == "," else 0))
    first, second = text[:best], text[best + 1:]
    head = second.split(" ", 1)[0].translate(NORM).lower()
    inside = [w for w in words if sub["start"] - 0.05 <= w["t"] < sub["end"]]
    hit = next((w["t"] for w in inside if w["w"].translate(NORM).lower() == head and w["t"] > sub["start"] + 0.6), None)
    cut = hit if hit is not None else sub["start"] + (sub["end"] - sub["start"]) * len(first) / len(text)
    cut = round(cut - 0.08, 3)
    return [dict(sub, text=first, end=cut), dict(sub, text=second, start=cut)]


def build():
    t, scenes = 0.0, []
    for name in SCENES:
        meta = json.loads((VO / f"{name}.json").read_text(encoding="utf-8"))
        lead, tail = LEAD.get(name, DEFAULT_LEAD), TAIL.get(name, DEFAULT_TAIL)
        dur = round(lead + meta["duration"] + tail, 3)
        shift = lambda x: round(x + lead, 3)
        scenes.append(dict(
            id=name, start=round(t, 3), dur=dur, lead=lead, voice=meta["duration"],
            words=[dict(t=shift(w["t"]), d=w["d"], w=w["w"]) for w in meta["words"]],
            subs=[dict(s, start=shift(s["start"]), end=shift(s["end"])) for s in meta["subs"]],
        ))
        scenes[-1]["lines"] = [part for sub in scenes[-1]["subs"] for part in split_long(sub, scenes[-1]["words"])]
        t += dur
    total = round(t, 3)
    timing = dict(fps=30, total=total, scenes=scenes)
    FILM.mkdir(exist_ok=True)
    (FILM / "timing.js").write_text("window.TIMING = " + json.dumps(timing, ensure_ascii=False) + ";\n", encoding="utf-8")
    print(f"total {total:.2f} s ({int(total // 60)}:{total % 60:05.2f})")
    for s in scenes:
        print(f"  {s['id']}  start {s['start']:7.2f}  dur {s['dur']:6.2f}")
    return timing


def mix(timing):
    """Place each scene's voice at its start, then loudness-normalise (two-pass) to -14 LUFS, TP -1.5."""
    OUT.mkdir(parents=True, exist_ok=True)
    raw, final = OUT / "voiceover.raw.wav", OUT / "voiceover.wav"
    args, labels = [], []
    for i, s in enumerate(timing["scenes"]):
        args += ["-i", str(VO / f"{s['id']}.wav")]
        ms = int(round((s["start"] + s["lead"]) * 1000))
        labels.append(f"[{i}:a]adelay={ms}|{ms}[a{i}]")
    n = len(timing["scenes"])
    graph = ";".join(labels) + ";" + "".join(f"[a{i}]" for i in range(n)) + \
        f"amix=inputs={n}:normalize=0,apad,atrim=0:{timing['total']}[out]"
    subprocess.run([FFMPEG, "-y", "-loglevel", "error", *args, "-filter_complex", graph, "-map", "[out]",
                    "-ar", "48000", "-ac", "2", str(raw)], check=True)
    probe = subprocess.run([FFMPEG, "-hide_banner", "-i", str(raw), "-af",
                            "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"],
                           capture_output=True, text=True).stderr
    m = json.loads(probe[probe.rindex("{"):probe.rindex("}") + 1])
    norm = (f"loudnorm=I=-14:TP=-1.5:LRA=11:measured_I={m['input_i']}:measured_TP={m['input_tp']}:"
            f"measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true")
    subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-i", str(raw), "-af", norm, "-ar", "48000", str(final)], check=True)
    raw.unlink()
    print(f"voiceover -> {final}  (measured {m['input_i']} LUFS before normalisation)")


if __name__ == "__main__":
    mix(build())
