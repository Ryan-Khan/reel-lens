# Reel Lens (`v4.0.0`) — 10-Agent Parallel Video Intelligence Studio

Ultra-fast local Antigravity plugin & CLI that analyzes **the entire video** from any **public YouTube video, YouTube Short, Instagram Reel link, or local video file** — **zero API keys required**.

## What's New in `v4.0.0` (Informed by Deep Open-Source Code Analysis)
- **Measured 0–100 Hook & Pacing Score:** Pixel + audio-measured scoring across first-3s motion, audio punch, brightness, cut speed, volume consistency, and text-overlay edge density — with concrete actionable fixes.
- **Pure-NumPy Beat Sync & Tempo Analysis:** FFT spectral-flux onset envelope, autocorrelation BPM refinement, percussive energy ratio, and **Cut-on-Beat sync ratio vs chance baseline** (zero `librosa`/`scipy` needed).
- **Motion Profile & Fade/Flash Detection:** Full-video motion curve, static-shot %, peak-motion timestamp, and black/white fade-dip detection.
- **Perceptual `dHash` Deduplication & Black-Frame Filtering:** Drops pure-black fade frames and near-duplicate consecutive shots (64-bit Hamming distance `<= 3`) so every contact-sheet tile shows new visual information.
- **Chronological Color Barcode (`barcode.png`):** Filmstrip color-arc barcode (`900×120`) showing lighting, color grading, and act shifts at a glance.
- **Hardened URL Validation:** Allow-listed YouTube/Instagram hosts only, rejecting embedded credentials and direct IP literals, with portable `Path.home()` runtime lookup.

## Core Capabilities (from `v3.1.0`)
- **YouTube "Most Replayed" Retention Heatmap:** Top 5 distinct replay peaks aligned with spoken transcript lines + 10-bin retention curve.
- **Public Storyboard Sprite Fallback:** When raw MP4 streams return `HTTP 403`, fetches up to 6 public YouTube storyboard sprite sheets (`sb0`/`sb1`) in parallel to build `sheet_*.jpg`, `palette.png`, and `barcode.png`.
- **Direct Local Video File Input:** Pass any downloaded/private `.mp4`, `.mov`, or `.webm` path straight to `analyze_link.py`.
- **Versioned 24h Cache:** Repeat lookups return in `~1 ms` (`--fresh` to bypass).

## Quick Start

### Requirements
- Python 3.10+
- `ffmpeg` and `ffprobe` on `PATH`
- `yt-dlp` (for URL analysis)
- Python packages: `Pillow` and optional `numpy` (enables Hook Score, Beat Sync & Motion Profile)

```bash
pip install -r requirements.txt
python3 skills/analyze-video-link/scripts/analyze_link.py "<YouTube-or-IG-Reel-URL-or-local-mp4>" --out-dir ./reel-lens-out --max-frames 24
```

### Options
- `--max-frames 24` (up to `36`)
- `--scene-threshold 0.16` (lower = more sensitive cut detection)
- `--lang en,ta` (subtitle language prefixes)
- `--no-video` (metadata + transcript only)
- `--keep-video` (retain downloaded MP4)
- `--fresh` (bypass 24h local cache)

## Install as an Antigravity Plugin
Copy or symlink this folder into `~/.gemini/config/plugins/reel-lens`, then ask Antigravity to analyze any public YouTube video, Short, Instagram Reel, or local `.mp4`.

## The 10 Specialist Agents
1. `visual-analyst` — framing, composition, lighting, color palette, barcode & props
2. `audio-script-analyst` — hook lines, WPM, `LUFS`, BPM/beat sync, dead-air %, keywords & CTAs
3. `hook-retention-psychologist` — 0–5s scroll-stop psychology, Hook Score, open loops & drop-off risks
4. `story-arc-architect` — act structure, escalating tension & reusable beat sheet
5. `editing-rhythm-director` — cut cadence, beat alignment, fade dips, silence drops & pacing spec
6. `thumbnail-ctr-designer` — 0.5s read test, title synergy & 3 CTR concepts
7. `typography-overlay-auditor` — visible text, diegetic graphics & `9:16` safe zones
8. `comment-audience-decoder` — viewer persona, clip-worthy Shorts & share/debate triggers
9. `recreation-strategist` — shot-by-shot recreation blueprint & editing checklist
10. `brand-adaptation-director` — brand-tailored scripts, hooks & shoot plans

## Credits & Open-Source Inspiration
Architecture and signal-processing ideas in `v4.0.0` were independently implemented after studying these excellent permissive-licensed open-source projects:
- [`JuneYaooo/rea-video`](https://github.com/JuneYaooo/rea-video) (Apache-2.0) — beat-grid cut-alignment & harmonic/percussive audio analysis ideas
- [`kunchenguid/reav`](https://github.com/kunchenguid/reav) (MIT) — spectral-flux autocorrelation tempo estimation, fade/transition detection & color barcode concept
- [`guimatheus92/mcp-video-analyzer`](https://github.com/guimatheus92/mcp-video-analyzer) (MIT) — perceptual `dHash` frame dedup, black-frame filtering & SSRF/URL hardening patterns
- [`Sehrish64/reel-hook-analyzer`](https://github.com/Sehrish64/reel-hook-analyzer) (MIT) — transparent pixel+audio Hook Score heuristic & actionable fixes concept

## License
MIT — see [LICENSE](LICENSE). Respect platform terms of service: Reel Lens does **not** bypass logins, private accounts, or bot/CAPTCHA gates.
