<!-- rk-archival-hero -->
<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/banner-dark.png" />
    <source media="(prefers-color-scheme: light)" srcset="assets/readme/banner-light.png" />
    <img alt="Reel Lens v6 — Open-Source Polyglot Video Intelligence Studio" src="assets/readme/banner-light.png" width="100%" />
  </picture>
</p>
<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-254032.svg?style=flat-square" alt="MIT License" /></a> <a href="https://github.com/Ryan-Khan/reel-lens/releases"><img src="https://img.shields.io/badge/Release-v6.0.0-9b4b22.svg?style=flat-square" alt="v6.0.0" /></a> <img src="https://img.shields.io/badge/Stack-Rust%20%7C%20Go%20%7C%20C11%20%7C%20FFmpeg%20%7C%20Python%20%7C%20Node-1b2d24.svg?style=flat-square" alt="6 Engines" /> <img src="https://img.shields.io/badge/API%20Keys-None%20Required-4d7c0f.svg?style=flat-square" alt="Zero API Keys" />
</p>
<p align="center">
  <a href="https://ryan-khan.github.io/"><strong>Portfolio &amp; Live Trials</strong></a> &middot; <a href="https://github.com/Ryan-Khan"><strong>@Ryan-Khan</strong></a> &middot; <a href="https://github.com/Ryan-Khan/reel-lens/releases/latest"><strong>Latest Release ↗</strong></a>
</p>
<p align="center">
  <img src="assets/readme/preview.webp" alt="Reel Lens contact sheet frames and extracted color palette" width="92%" style="border-radius:10px;" />
</p>

---

# Reel Lens v6 — Open-Source Polyglot Video Intelligence Studio

[![License: MIT](https://img.shields.io/badge/License-MIT-254032.svg?style=flat-square)](LICENSE)
[![Release](https://img.shields.io/badge/Release-v6.0.0-9b4b22.svg?style=flat-square)](https://github.com/Ryan-Khan/reel-lens/releases)
[![Engines](https://img.shields.io/badge/Stack-Rust%20%7C%20Go%20%7C%20C11%20%7C%20FFmpeg%20%7C%20Python%20%7C%20Node-1b2d24.svg?style=flat-square)](#6-engine-polyglot-stack-v600)
[![Zero API Keys](https://img.shields.io/badge/API%20Keys-None%20Required-4d7c0f.svg?style=flat-square)](#quick-start)

> **Free, open-source (MIT License), zero-API-key video intelligence.**
> An ultra-fast local Antigravity plugin & CLI that assigns **six languages to the exact workloads they win** — analyzing **public YouTube videos, YouTube Shorts, Instagram Reels, and local MP4/MOV/WebM files** with real DSP metrics and a 10-agent offline dashboard.

## 6-Engine Polyglot Stack (`v6.0.0`)
| Engine | Language | Assigned Workload |
|---|---|---|
| **Multi-Core DSP** (`scripts/rust/src/main.rs`) | **Rust `1.101.0` (`--release`, LTO, 12 threads)** | Parallel full-video RGB motion curve, Rec.709 luma/fade dips, edge sharpness, HSV saturation, mean RGB, `dHash` near-dup count, **χ² color-histogram scene cuts**, ZCR, 1s RMS consistency & 3-band audio crossover (`bass`/`mid`/`high`) |
| **Concurrent I/O & Frame Pool** (`scripts/go/main.go`) | **Go `1.27.5` (stdlib HTTP/2 + goroutines)** | Connection-pooled parallel storyboard sprite downloads (`go-http2-pool`) + bounded goroutine `ffmpeg` keyframe extraction (`go-ffmpeg-pool`) |
| **Zero-Spawn In-Proc Hot Path** (`scripts/native/reellens_dsp.c`) | **C11 (`-O3`, `20 KB` `.so`)** | In-process `ctypes` `dHash64` + hardware `popcount` frame dedup & backup DSP kernel |
| **Media Decode** (`ffmpeg 8`, `ffprobe`, `yt-dlp`) | **C / ASM** | Container probing, `ebur128` LUFS, `silencedetect`, captions & stream metadata |
| **Orchestration & Agents** (`analyze_link.py`) | **Python 3** | Pipeline coordination, 24h versioned cache, Hook Score (0–100), FFT BPM & Cut-on-Beat sync, Pillow contact sheets/barcode, automatic graceful fallbacks & 10-agent parallel fan-out |
| **Interactive Visual Report** (`scripts/ui/dashboard_builder.mjs`) | **Node.js 22 + HTML5/CSS3/Canvas** | Zero-CDN offline `dashboard.html`: Hook Score dial, retention/motion curve, 3-band audio bars, clickable hex palette, color barcode, searchable transcript & contact-sheet gallery |

## Build Native Engines
```bash
(cd skills/analyze-video-link/scripts/go && go build -ldflags="-s -w" -o reellens-fetch .)
(cd skills/analyze-video-link/scripts/rust && cargo build --release)
make -C skills/analyze-video-link/scripts/native
```
*(All native binaries have automatic Python/NumPy/Pillow fallbacks if not yet compiled on a new machine.)*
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

## License — MIT (Open Source)
Released under the permissive **[MIT License](LICENSE)** — free to use, modify, fork, study, and build on in personal or commercial projects with attribution.

Respect platform terms of service: Reel Lens does **not** bypass logins, private accounts, or bot/CAPTCHA gates.
