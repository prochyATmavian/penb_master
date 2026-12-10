"""Gemini TTS client: one request = one WAV, cached on disk so a request is never spent twice.

The key comes from GEMINI_API_KEY in the environment, video/.env or the repo's .env (all git-ignored).
It is only ever sent in the request header to Google and never printed.
Free tier (Dec 2026): about 3 requests a minute and 10 a day per model, so a scene is one request.
"""
import base64
import hashlib
import json
import os
import time
import urllib.error
import urllib.request

from common import ROOT, VO

URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
FLASH, LITE = "gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts"
CACHE = VO / "gemini"
GAP = 21  # seconds between requests (3 a minute)
_last = 0.0


def key():
    if os.environ.get("GEMINI_API_KEY"):
        return os.environ["GEMINI_API_KEY"]
    for env in (ROOT / ".env", ROOT.parent / ".env"):
        if env.exists():
            for line in env.read_text(encoding="utf-8-sig").splitlines():
                name, _, value = line.partition("=")
                if name.strip() == "GEMINI_API_KEY" and value.strip():
                    return value.strip().strip("\"'")
    raise SystemExit("GEMINI_API_KEY is missing: put it into video/.env")


def synth(text, voice, style, model=FLASH, take=0):
    """-> path of the cached WAV. Raise `take` to get another reading of the same text."""
    global _last
    body = dict(
        model=model,
        input=[dict(type="user_input", content=[dict(
            type="text", text=text, annotations=[dict(type="speech_metadata", style=style)])])],
        response_format=dict(type="audio"),
        generation_config=dict(speech_config=[dict(voice=voice)]),
    )
    name = hashlib.sha256(json.dumps([body, take], ensure_ascii=False).encode()).hexdigest()[:16]
    wav = CACHE / f"{name}.wav"
    if wav.exists():
        return wav
    CACHE.mkdir(parents=True, exist_ok=True)
    time.sleep(max(0.0, _last + GAP - time.time()) if _last else 0)
    secret = key()
    req = urllib.request.Request(URL, data=json.dumps(body).encode(), method="POST",
                                 headers={"x-goog-api-key": secret, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=300) as res:
            data = json.load(res)
    except urllib.error.HTTPError as e:
        raise SystemExit(f"Gemini {e.code}: {e.read().decode(errors='replace').replace(secret, '***')[:1500]}")
    finally:
        _last = time.time()
    audio = [c["data"] for s in data.get("steps", []) if s.get("type") == "model_output"
             for c in s.get("content", []) if c.get("type") == "audio"]
    if not audio:
        raise SystemExit(f"Gemini returned no audio: {json.dumps(data)[:800]}")
    wav.write_bytes(base64.b64decode(audio[-1]))
    (CACHE / f"{name}.json").write_text(json.dumps(
        dict(model=model, voice=voice, style=style, take=take, text=text, usage=data.get("usage")),
        ensure_ascii=False, indent=1), encoding="utf-8")
    return wav
