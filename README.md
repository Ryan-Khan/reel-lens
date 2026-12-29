# Reel Lens (`v5.0.0`) — Polyglot 10-Agent Video Intelligence Studio

Ultra-fast local Antigravity plugin & CLI that analyzes **the entire video** from any **public YouTube video, YouTube Short, Instagram Reel link, or local video file** — **zero API keys required**.

## Polyglot Architecture (`v5.0.0`) — Right Language for Each Job
| Layer | Language | Responsibility |
|---|---|---|
| **DSP Kernel** (`scripts/native/reellens_dsp.c` → `libreellens_dsp.so`) | **C11 (`-O3`)** | Single-pass RGB motion/luma/saturation, **Sobel-like edge sharpness**, **χ² color-histogram scene delta**, **64-bit dHash + hardware `popcount`**, **3-band audio crossover (bass `<250 Hz` / mid `250–3k Hz` / high `>3k Hz`)**, **zero-crossing rate**, and half-wave onset flux |
| **Media Decode & Extraction** (`ffmpeg`, `ffprobe`, `yt-dlp`) | **C / ASM** | Fast container probing, `ebur128` LUFS, `silencedetect`, caption VTT download & parallel storyboard sprites |
| **Orchestration & Agents** (`analyze_link.py`) | **Python 3** | `ctypes` binding to C11 DSP (auto-compiles with `gcc`; automatic **NumPy/Pillow fallback** when no compiler is present), versioned 24h cache, Hook Score, FFT BPM & Cut-on-Beat sync, contact sheets & 10-agent fan-out |
| **Interactive Visual Report** (`scripts/ui/dashboard_builder.mjs` → `dashboard.html`) | **Node.js 22 + HTML5/CSS3/Canvas** | Zero-dependency offline interactive dashboard: Hook Score gauge, retention/motion canvas chart, 3-band audio spectrum, clickable hex palette, color barcode, searchable transcript & contact-sheet gallery |

## What's New in `v5.0.0`
- **Native C11 DSP Library (`libreellens_dsp.so`, `20 KB`):** Zero-warning `-O3 -std=c11` kernel called via `ctypes` with automatic safe NumPy/Pillow fallback.
- **New Signal Metrics:** Per-frame **edge sharpness**, **3-band audio energy (`bass`/`mid`/`high`)**, **zero-crossing rate (`zcr`)**, **motion curve series**, and **χ² histogram scene delta** helper.
- **Interactive Offline `dashboard.html`:** Generated automatically beside `report.md` via Node.js (`v22`) — zero CDN dependencies.
- **Engine Telemetry:** Every `report.json` / `report.md` records `dsp_backend` (`c11-native` vs `numpy-fallback`), `dsp_ms`, `ui_builder`, and `total_ms`.

## What's Included from `v4.0.0`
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
- Python 3.10+ (`Pillow` + optional `numpy`)
- `ffmpeg` and `ffprobe` on `PATH`
- `yt-dlp` (for URL analysis)
- Optional **`gcc` / `make`** (compiles `libreellens_dsp.so` C11 native kernel; falls back cleanly to NumPy otherwise)
- Optional **Node.js 18+** (builds interactive offline `dashboard.html`)

```bash
pip install -r requirements.txt
make -C skills/analyze-video-link/scripts/native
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
