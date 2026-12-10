"""Word times for a recording whose text is already known (Gemini TTS returns none). Runs locally: faster-whisper."""
import re
import subprocess
from difflib import SequenceMatcher

import numpy as np

from common import FFMPEG, duration

WORD = re.compile(r"[0-9A-Za-zÀ-ž]+")
_model = None


def model():
    global _model
    if _model is None:
        from faster_whisper import WhisperModel
        _model = WhisperModel("large-v3-turbo", device="cpu", compute_type="int8")
    return _model


def load(path, start=0.0, end=None):
    cut = ["-ss", str(start)] + (["-to", str(end)] if end is not None else [])
    raw = subprocess.run([FFMPEG, "-loglevel", "error", *cut, "-i", str(path), "-ar", "16000", "-ac", "1", "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32)


def silences(path, floor=-38, shortest=0.12):
    err = subprocess.run([FFMPEG, "-hide_banner", "-i", str(path), "-af", f"silencedetect=n={floor}dB:d={shortest}", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    starts = [max(0.0, float(x)) for x in re.findall(r"silence_start: ([\d.-]+)", err)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", err)]
    return list(zip(starts, ends + [duration(path)]))


def transcribe(audio):
    segs, _ = model().transcribe(audio, language="cs", word_timestamps=True, beam_size=5, condition_on_previous_text=False)
    return [w for s in segs for w in s.words]


def boundaries(path, parts, quiet):
    """Where to cut a recording of several consecutive parts: the longest silence near each change of part."""
    heard, times = "", []
    for w in transcribe(load(path)):
        for ch in "".join(WORD.findall(w.word)).lower():
            heard += ch
            times.append((w.start, w.end))
    known = ["".join(WORD.findall(p)).lower() for p in parts]
    blocks = [b for b in SequenceMatcher(None, "".join(known), heard, autojunk=False).get_matching_blocks() if b.size >= 3]
    cuts, pos = [], 0
    for part in known[:-1]:
        pos += len(part)
        before = max((b for b in blocks if b.a < pos), key=lambda b: b.a)
        after = min((b for b in blocks if b.a + b.size > pos), key=lambda b: b.a)
        left = times[min(before.b + min(before.size, pos - before.a), len(times)) - 1][1]
        right = times[after.b + max(0, pos - after.a)][0]
        lo, hi = min(left, right) - 0.6, max(left, right) + 0.6
        for floor in (None, -33, -28):  # a breath between two sentences is louder than real silence
            gaps = quiet if floor is None else silences(path, floor, 0.1)
            near = [(min(b, hi) - max(a, lo), a, b) for a, b in gaps if a < hi and b > lo]
            if near:
                break
        else:
            raise SystemExit(f"{path}: no silence between parts near {left:.2f}-{right:.2f} s")
        cuts.append(max(near)[1:])
    return cuts  # (silence start, silence end) between consecutive parts


def words(path, start, end, text, quiet):
    """Forced alignment of the known text inside [start, end] -> [dict(t, d, w)] relative to start."""
    from faster_whisper.audio import pad_or_trim
    from faster_whisper.tokenizer import Tokenizer
    m = model()
    audio = load(path, start, end)
    if len(audio) > 29.5 * 16000:
        raise SystemExit(f"{path}: part longer than 29.5 s")
    tok = Tokenizer(m.hf_tokenizer, True, task="transcribe", language="cs")
    feats = m.feature_extractor(audio)
    frames = min(int(len(audio) / 160), 3000)
    found = m.find_alignment(tok, [tok.encode(" " + text)], m.encode(pad_or_trim(feats, 3000)), frames)[0]
    out = []
    for item in found:
        names = WORD.findall(item["word"])
        for i, name in enumerate(names):  # one spoken token per entry, like the script's own tokens
            step = (item["end"] - item["start"]) / len(names)
            out.append([item["start"] + i * step, item["start"] + (i + 1) * step, name, item["probability"]])
    want = WORD.findall(text)
    if [o[2] for o in out] != want:
        raise SystemExit(f"{path}: alignment returned other words than the script: {[o[2] for o in out]}")
    for a, b in quiet:  # a pause belongs to no word
        a, b = a - start, b - start
        for o in out:
            if a <= o[0] < b < o[1]:
                o[0] = b
            if o[0] < a < o[1] <= b + 0.02:
                o[1] = a
    for p, q in zip(out, out[1:]):
        q[0] = max(q[0], p[0] + 0.04)
        p[1] = min(max(p[1], p[0] + 0.04), q[0])
    return [dict(t=o[0], d=max(0.04, o[1] - o[0]), w=o[2], p=float(o[3])) for o in out]
