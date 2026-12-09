# Phase 2: How to make a product/launch video for our own web app with Claude Code

Compiled 9 Dec 2026. Every link below was opened on 9 Dec 2026 and returned HTTP 200. Licences come from each repo's GitHub API metadata or its README/licence text. Nothing here was rendered or test-installed by us.

Target type (approved by Lukáš in pt55u): classic product/launch films with animated real UI, short headlines, 3–4 feature beats, proof, and a logo end card.

---

## 1. Recommendation

### Primary: official HyperFrames (HeyGen) + Claude Code

- Claude Code guide: https://hyperframes.heygen.com/guides/with-claude-code
- Launch-video guide (verified example prompt, knobs): https://hyperframes.heygen.com/guides/product-launch-video
- Prompting guide (prompt skeleton, iteration rules): https://hyperframes.heygen.com/prompting/overview
- Audio (what is free): https://hyperframes.heygen.com/guides/voice-and-audio
- Beginner walkthrough from a third party, FounderMag: https://foundermag.co/tutorials/hyperframes-launch-video-with-claude-code/
- Repo: https://github.com/heygen-com/hyperframes

Why this one:
| Criterion | Finding |
|---|---|
| Fits the medium | The video is plain **HTML/CSS/JS** with `data-*` timing and a paused GSAP timeline, which is exactly what Lukáš likes. No React. |
| Cost | **Free.** Apache-2.0, commercial use allowed. Local renders need no account and no credits. A HeyGen account or API key is only needed for HeyGen voices/music, cloud rendering, the hosted connector and the "Reference" style-copying feature (**HyperFrames Pro, $25/month**). |
| Windows / Node | The FAQ says the CLI and skills run on Windows, including PowerShell rendering, and the Studio app has a Windows installer. It needs **Node.js 22.19+** and FFmpeg. |
| Launch-video specific | It has an official **product-launch-video workflow**. Give it a URL and it captures the real screens and the site's palette. The docs say a launch build takes about 10–15 minutes. |
| Maintenance | About 97.8k stars on GitHub, npm `hyperframes` latest 0.10.28. This is the most-maintained option among the candidates. |
| Free audio | Local **Kokoro** TTS; music you add yourself, or local generation if you install it; a bundled SFX set plus Openverse. |
| QA tooling built in | `lint`, `check` (layout, motion, contrast), `snapshot --at` (still frames), draft vs high renders, beat analysis `npx hyperframes beats`. |

Caveat: FounderMag says the Studio desktop app for Windows is "coming soon", but the current official FAQ lists a Windows installer. Either way we don't need the app, because `npx hyperframes preview` opens the same editor in the browser.

### Backup 1: howseen-ai/claude-motion-design (pure HTML + `seek(t)`, Playwright, ffmpeg)
- https://github.com/howseen-ai/claude-motion-design
- **MIT**, 940 stars, last push 4 Oct 2026. Free: Chromium, ffmpeg, Python. It needs no Remotion, so there is no Remotion licence question.
- Install: `mkdir -p ~/.claude/skills && cp -r skill/motion-design ~/.claude/skills/` plus `pip install playwright imageio-ffmpeg numpy pillow && python -m playwright install chromium`. Python and Playwright work on Windows, but the README's shell examples are bash/mac-style (for example `open -R` to reveal the file).
- Strengths: the best **craft and QA rules** of all the candidates.
  - Beat map: BPM → beat length, and the music drop lands on the reveal or logo.
  - Approve 4 stills before the full render.
  - Contact sheet, phone-size sheet, cut strips, pop/flash detection.
  - Score each area 1–10 and repeat until everything is 8+.
  - "Example data" labels, and a `brand/` folder plus `facts.md`.
  - Anti-"AI motion" rules: one accent colour, one thing moves at a time, no bounce, springs with damping ≥ 0.72.
  - A separate **Product film mode** (§11): screens are rebuilt in code from pixel-sampled tokens and checked side by side against the screenshots.
- Weaknesses: it's one studio's internal playbook (Howseen). It has no CLI, and it references private folders and resources (`howseen-video/INDEX.md`, `~/Desktop/…`). Its SFX/music default to Mixkit. The skill names 21st.dev, which needs a key and has a limited free tier.
- **Use it as our "quality rules" layer** on top of HyperFrames.

### Backup 2: omnigami guide "Product launch video with Claude Code" (method, not a tool)
- https://omnigami.ai/guides/launch-video-with-claude-code
- It is a free **readable guide** with five steps: story → capture the real screens → build as `seek(t)` code → review like an editor → render with sound. Its 34 s example (Lamplit) has five acts: Problem 0–4 s, Promise 4–10, Proof 10–26 (4 steps), Result 26–29, Ask 29–34.
- Capture advice: run the app in a real browser with a **sample account**, capture at **3x pixel density** so zoom-ins stay sharp, and skip crossfades that hide a button causing a change.
- Review advice: contact sheet, phone-size sheet, cut strips, and a fresh reviewer session.
- Sound: master to about −14 LUFS.
- **Cost/licence:** the guide is free to read. The matching "Product film" skill is free but needs a **free omnigami account and acceptance of its own licence**. That licence allows use and output, but not redistribution. Some sibling skills (Device film, Cutout film) are **Pro/paid**.
- Use it for the **capture plan and the still-review loop**. We don't need to install its skill.

---

## 2. Evaluation of all candidates

| Candidate | Link | What it is | Licence / cost | Windows / Node | Verdict |
|---|---|---|---|---|---|
| **HyperFrames official: Claude Code + product launch guide** | https://hyperframes.heygen.com/guides/with-claude-code · https://hyperframes.heygen.com/guides/product-launch-video | Plugin for Claude Code; HTML/CSS/JS compositions → MP4 | Apache-2.0, free locally. Pro $25/mo only for "Reference"; HeyGen account only for HeyGen voices/music or cloud | Officially supports Windows (PowerShell); Node 22.19+; FFmpeg | **Primary** |
| **FounderMag tutorial** | https://foundermag.co/tutorials/hyperframes-launch-video-with-claude-code/ | Beginner step-by-step: plugin install → 5 s smoke test → ~30 s launch from a landing page → fixes via agent or Studio → lint/check/snapshot → draft, then high render | Free article | Node 22+, FFmpeg; its FFmpeg installs are brew/apt | **Use together with the primary** as the human walkthrough |
| **howseen-ai/claude-motion-design** | https://github.com/howseen-ai/claude-motion-design | Skill: pure HTML `seek(t)`, Playwright, ffmpeg; beat-synced audio; critique loop; product-film mode | MIT, free | Python + Playwright + ffmpeg (cross-platform); bash/mac examples | **Backup 1** (rules layer) |
| **omnigami guide** | https://omnigami.ai/guides/launch-video-with-claude-code | 5-step method: story → capture → code → review → render | Guide free; skill needs free account + own licence; some Pro skills paid | Node 20+, ffmpeg, Chrome | **Backup 2** (capture + review method) |
| remocn launch-video | https://remocn.dev/docs/guides/launch-video | Ready **Remotion** template, ~35 s, 8 scenes (Pain → Reveal → Tagline → Positioning → Montage → Value → Install → Outro), "9 blanks" prompt | remocn MIT, free; but it **requires Remotion**, whose licence is free only for individuals and companies ≤ 3 people | Node-based, cross-platform | Good fill-in-the-blanks prompt, but mainly shader/typography scenes. **Less focus on real UI.** Remotion licence dependency |
| anudeepadi/launch-video-skills | https://github.com/anudeepadi/launch-video-skills | Skill + small renderer (`npx launch-video-skills setup/new/render`): HTML/CSS scenes → Playwright → ffmpeg, local Kokoro voice + whisper sync | MIT, free; npm v0.2.0 | Node 18+, Python 3.10+, ffmpeg | Useful **craft.md** (hook in 2 s, end-card hold 1.5–2 s, professional vs "AI slop" table). Only 1 star, young, rebuilds UI rather than using screenshots |
| theboringhumane/launch-video-skill | https://github.com/theboringhumane/launch-video-skill | Skill **on top of HyperFrames**: reference analysis, beat map, real UI, Kokoro VO per line, mixing, 60 fps, review | MIT, free | Node 20+, ffmpeg, **uv**, Chrome; **helper scripts are bash** (`.sh`), so native Windows needs Git Bash/WSL | Good review/audio references. The best add-on to HyperFrames, but only 2 stars |
| moritzkremb tutorial post (24 Sep 2026) | https://x.com/moritzkremb/status/2103115037334262241 | 23-min video, chapter 1 "Product launch videos" at 2:20 | Free to watch on X | n/a | I read the transcript (X captions). It **shows** the one-prompt Notion film (46 s, 9 parallel sub-agents) but **gives no step-by-step install**. Under the hood it used the HyperFrames CLI, whisper.cpp and Python-synthesized music/SFX. Inspiration only; it is one of our 5 approved examples |
| nex-ai guide | https://nex-ai.co/en/guides/opus-5-5-ai-video-harness-guide/ | Essay: "prompt is 10 %, harness is 90 %": studio rules, real brand, reference style guide, beat grid, director's brief, critique loop | Free to read | n/a | Framework-agnostic mindset. Overlaps with howseen §9b |
| iadil (extra) | https://iadil.com/posts/claude-code-product-explainer-videos | 5 product explainer videos + downloadable prompts; HTML/canvas + Three.js, Playwright, ffmpeg, synthesized music | Free article/prompts | Tested on Windows with WSL | Different flavour (3D canvas explainers). Confirms the "one still per scene before full render" and "2+ rounds" pattern |

Excluded: **Keyframes (getkeyframes.com)**, a paid pack, which Lukáš doesn't want.

---

## 3. Step-by-step recipe for our own web app (app-agnostic)

Placeholders: `[APP NAME]`, `[APP URL]` (landing page), `[APP URL]/…` (in-app screens), `[LOGO FILE]`, `[#BRAND_BG]`, `[#ACCENT]`, `[CTA]`.

### Step 0: Install once (Windows PowerShell or macOS/Linux terminal)
```bash
node --version                 # must be >= 22.19
ffmpeg -version                # install if missing: Windows  winget install Gyan.FFmpeg   ·  mac  brew install ffmpeg  ·  Ubuntu  sudo apt install ffmpeg
npx hyperframes doctor         # checks Node, headless browser, FFmpeg

claude plugin marketplace add heygen-com/hyperframes
claude plugin install hyperframes@hyperframes
claude plugin details hyperframes    # should list skills: hyperframes, general-video, media-use
```
Start a new Claude Code session (or run `/reload-plugins`). Then do a 5-second smoke test in an empty folder:
```text
Using /hyperframes:hyperframes, make a 5-second title card that says "Hello world".
```
(Source: FounderMag + official Claude Code guide.)

Optional rules layer: copy `skill/motion-design/SKILL.md` from https://github.com/howseen-ai/claude-motion-design into `~/.claude/skills/motion-design/` and tell Claude "also follow the craft and critique rules in the motion-design skill".

### Step 1: Prepare the project folder and feed the app
```
[app]-launch/
  brand/
    logo.svg               # [LOGO FILE]
    palette.txt            # bg, text, ONE accent hex, font names
    screenshots/           # real UI captures, 2x–3x pixel density
    reference.mp4          # optional: one of the 5 approved launch films, for pacing only
  facts.md                 # every number/claim with its source + date; no facts.md → no numbers on screen
  assets/bgm/              # music track with a known licence (e.g. Mixkit free licence)
```
How to feed the app:
1. **URL:** give `[APP URL]`. HyperFrames captures the real site: its screens, palette, fonts and words. This suits public landing pages.
2. **Screenshots for in-app screens** (behind login): log in with a **sample/demo account**, never customer data. Capture at 1440×900 with device scale 2–3 so zoom-ins stay sharp (omnigami). Put the files in `brand/screenshots/` and name them in the prompt (`brand/screenshots/dashboard.png`). You can also give Claude Code a capture plan (page → clicks/typing to reach the state) and let it drive the browser with Playwright.
3. **Brand colours:** either say "use the site's own palette", or give exact hexes: `bg [#BRAND_BG], text […], one accent [#ACCENT]`. Save the logo as a file and name its path.
4. **facts.md:** list the features that are live and any numbers with sources. Anything illustrative gets an on-screen label **"Example data"**.

### Step 2: Story / beat map before any code
Ask for a storyboard first and approve it. HyperFrames can "offer three storylines" for longer films, and the Studio app has "Start with a storyboard".

Default structure (from the 5 approved examples + the guides), for ~35–45 s at 16:9:

| Beat | Time (≈) | Content |
|---|---|---|
| 1 Hook / problem | 0–4 s | The problem in the user's words, big kinetic type, one accent word |
| 2 Product reveal | 4–9 s | "[APP NAME]" + one-line promise; the app UI enters (window/morph) |
| 3–5 Feature beats (3) | 9–30 s | Real UI per beat: cursor moves and clicks, typing, state change; one-line caption; result stays readable ≥ 1–1.5 s |
| 6 Proof | 30–36 s | Real number/customer logos/3 screens side by side, **only if sourced in facts.md**, otherwise a breadth montage without numbers |
| 7 Logo end card | 36–42 s | Logo + tagline + `[CTA]` + URL, hold ≥ 2 s |

Timing for beat sync: at 120 BPM one beat is 0.5 s and one bar is 2 s. Put each cut or big move on a beat or downbeat, and put the **music drop on the product reveal or logo**.

### Step 3: Ready-to-paste Claude Code prompt template
```text
Using /hyperframes:hyperframes

Make a ~40-second 1920x1080 launch video (30 fps) for [APP NAME] ([APP URL]).

INPUTS
- Brand: use the site's own palette and fonts; logo at brand/[LOGO FILE]; one accent colour [#ACCENT] on background [#BRAND_BG].
- Real UI: screenshots in brand/screenshots/ (list: [...]). Use ONLY these real screens. Do not invent UI, controls, features or numbers.
- Facts: facts.md. Any illustrative content on screen must carry a small label "Example data".
- Reference (pacing/structure only, never its logo/UI/copy): brand/reference.mp4

BEFORE BUILDING
1. Read the inputs, then write BEATS.md: a beat table with time, on-screen element, motion, exact caption, sound.
2. Show me 4 stills (one per act) and STOP for my OK.

STRUCTURE (keep it; don't drop the hook or the end card)
- Beat 1 (0–4 s) HOOK: "[PROBLEM LINE, user's words]", big type, one accent word.
- Beat 2 (4–9 s) PRODUCT REVEAL: "[APP NAME]" + "[ONE-LINE PROMISE]"; the app window enters.
- Beat 3 (9–16 s) FEATURE 1: "[CAPTION 1]", real UI, cursor clicks "[CONTROL]", the result appears.
- Beat 4 (16–23 s) FEATURE 2: "[CAPTION 2]", ...
- Beat 5 (23–30 s) FEATURE 3: "[CAPTION 3]", ...
- Beat 6 (30–36 s) PROOF: "[PROOF, only if in facts.md]" / breadth montage of 3 real screens.
- Beat 7 (36–42 s) END CARD: logo + "[TAGLINE]" + "[CTA]" + "[APP URL]", held ≥ 2 s with a subtle idle drift.

MOTION & LOOK
- One idea per scene; one thing moves at a time; springs, no cartoon bounce; no rainbow gradients, particles, glowing chrome, emoji or lorem ipsum.
- Kinetic headlines: masked word-by-word rise, one accent word. Cursor choreography in the UI beats.
- Text big enough to read at phone width (360 px). Safe margins ~110 px.
- No frozen frames except the final hold. Transformations/morphs preferred over hard cuts.

SOUND (free/local only)
- No voiceover. Music-led: use assets/bgm/[TRACK].mp3 (licence confirmed).
- Run `npx hyperframes beats` on the track; put cuts, cursor clicks and the logo hit on the detected beat grid; drop on the reveal or logo.
- Small UI SFX (click, pop, whoosh) only on visible actions, under the music.
- Final loudness about −14 LUFS, true peak ≤ −1 dBTP.

DELIVERABLES
- 16:9 master 1920x1080; later a 9:16 version recomposed (own layout, not cropped).
- Draft render first (--quality draft), then snapshots at every beat for review.
```
Variants:
- Vertical teaser: `~20-second 1080x1920`, hook + 2 feature beats + end card.
- With voiceover: add `Local Kokoro TTS voice, confident; music ducked under the voice.` Write `~40 seconds`, not `40 seconds`, because the spoken audio sets the length.

### Step 4: Build, then the still-frame review loop
```bash
npx hyperframes lint
npx hyperframes check                                   # layout, motion, contrast
npx hyperframes snapshot --at 2,6,12,19,26,33,39        # one still per beat -> snapshots/
npx hyperframes preview                                 # browser editor: scrub, hand-tweak text/timing
npx hyperframes render --quality draft --output draft.mp4
```
Contact sheets from the draft (from howseen §8):
```bash
ffmpeg -i draft.mp4 -vf "fps=2,scale=270:-1,tile=6x5" -frames:v 1 out/contact.png     # whole film
ffmpeg -i draft.mp4 -vf "fps=1,scale=360:-1,tile=5x3" -frames:v 1 out/phone.png       # phone-size readability
ffmpeg -ss <cut-0.1> -i draft.mp4 -vf "scale=320:-1,tile=12x1" -frames:v 1 out/strip.png  # consecutive frames through a fast move
```
Score 1–10: hook in the first 2 s · readability at 360 px · motion quality · variety (something new every 2–4 s) · composition · brand/data accuracy (no invented UI or numbers, "Example data" labels) · sound sync. Write the 3 worst problems with timestamps. Fix, re-render only the changed seconds if possible, re-score. **Repeat until everything is ≥ 8.**

Direct Claude like an editor, **one change per message**, with absolute targets:
- "The hook headline: font size 120 px, hold 1.5 s after it lands."
- "Beat 4: the cursor click lands on the downbeat at 18.0 s."
- "End card: replace '[old]' with '[new]'. The framing and motion are right, don't touch them."

Optional: run the critique as a **fresh Claude Code session** that gets only the frames. It sees what the builder stops seeing (omnigami, howseen).

### Step 5: Final render to MP4
```bash
npx hyperframes render --quality high --output launch_16x9.mp4
ffprobe -v error -show_entries stream=codec_name,width,height,r_frame_rate:format=duration launch_16x9.mp4
ffmpeg -nostats -i launch_16x9.mp4 -vn -af ebur128=peak=true -f null - 2>&1 | grep -E "^\s+(I:|Peak:)"   # ≈ −14 LUFS, peak ≤ −1 dBTP
```
Then make a 1 fps sheet of the **final** MP4 and look at every tile, because a render can differ from snapshots (late fonts, missing media). For byte-identical CI renders, add `--docker`.

### Typical iteration rounds
- HyperFrames docs: a launch build takes about 10–15 min, and the first version "is not a guaranteed final cut".
- howseen: the Howseen launch example took **5 iterations**. launch20 went from brief to v2 in about 2 h.
- omnigami / nex-ai / anudeepadi: plan on **several review passes** (2–4 critique rounds). nex-ai notes one extreme case of 163 model calls over ~7 h.
- **Realistic plan for us:** storyboard + 4 stills → v1 draft → 3–5 directing rounds → final master → 9:16 recompose. Expect one working session, not one prompt.

### Cost summary
- HyperFrames: free (Apache-2.0). Pro ($25/mo) only for copying a reference's style.
- Claude Code: our existing Claude plan/API usage.
- Music: use a track with a known free licence (for example the Mixkit free licence, https://mixkit.co/license/) or make our own. Don't reuse music from reference videos.
- Voice: local Kokoro is free.

### Windows notes
- HyperFrames CLI and skills: Windows including PowerShell (official FAQ). Node 22.19+.
- boringhumane helper scripts (`loudness.sh`, `sheet.sh`, `shoot-pages.sh`): bash, so use Git Bash/WSL or run the ffmpeg commands above directly.
- WSL2 rendering can be slow (HyperFrames troubleshooting).
