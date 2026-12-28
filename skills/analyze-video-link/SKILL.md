---
name: analyze-video-link
description: Ultra-fast 10-agent parallel deep video analysis studio for YouTube videos, Shorts, public Instagram Reels, and local video files. Runs cached local `yt-dlp` + `ffmpeg` + `ffprobe` + `Pillow` + `numpy` extraction with Hook Score (0-100), FFT BPM & Cut-on-Beat sync, motion profile & fade dips, perceptual dHash dedup, chronological color barcode, YouTube "Most Replayed" retention heatmap peaks, and automatic storyboard sprite fallback when MP4 streams return HTTP 403, then fans out across 10 specialized parallel subagents.
---

# Analyze Video Link (`reel-lens` v4.0 — 10-Agent Parallel Studio)

Run [analyze_link.py](scripts/analyze_link.py) first, then fan out across the **10 bundled specialist subagents** in parallel (`Model: "flash"` for maximum speed!).

## Step 1 — Fast Parallel Local Extraction

```bash
python3 "$HOME/.gemini/config/plugins/reel-lens/skills/analyze-video-link/scripts/analyze_link.py" "<URL-or-local-file>" --out-dir "<scratch-dir>/reel-lens-out" --max-frames 24
```
- **URLs & Local Video Files:** Accepts YouTube videos, Shorts, public Instagram Reels, **or** direct local `.mp4`/`.mov`/`.webm` paths (for downloaded/private Reels).
- **Hook Score & Motion Profile (`hook_score`, `motion_profile`):** Honest pixel+audio-measured `0–100` score across first-3s motion, audio punch, brightness, pacing, volume consistency, and text-overlay edge density — plus concrete fixes, peak-motion timestamp, static-shot %, and fade/flash dips.
- **Pure-NumPy Beat Sync (`beat_sync`):** FFT spectral-flux BPM, pulse strength, percussive ratio, and **Cut-on-Beat sync ratio vs chance baseline**.
- **Clean Visual Artifacts:** Perceptual `dHash` dedup + black-frame filtering, `palette.png`, chronological **`barcode.png`**, and timestamped `sheet_*.jpg` contact sheets.
- **Public YouTube Storyboard Fallback (`frame_source: "storyboard"`):** When raw MP4 streams return `HTTP 403`, fetches up to 6 public storyboard sprite sheets (`sb0`/`sb1`) in parallel.
- **Real Viewer Retention Heatmap (`retention_heatmap.top_peaks`):** Extracts YouTube "Most Replayed" peaks aligned with spoken transcript lines + 10-bin retention curve.
- Options: `--max-frames 36`, `--scene-threshold 0.12`, `--lang en,ta`, `--no-video`, `--keep-video`, `--fresh`.
- If a link hits a login wall, private Reel, or anti-bot/CAPTCHA gate, **stop and report that clearly** — never bypass logins or bot checks (offer local `.mp4` upload instead).

## Step 2 — Stage 1 Parallel Fan-Out (Launch All Relevant Analysts in ONE Turn!)

Invoke these specialists simultaneously with `invoke_subagent` (`Model: "flash"`):
1. **`visual-analyst`** — all `sheet_*.jpg` + `palette.png` + `barcode.png` (label whether `frame_source` is `"video"` or `"storyboard"`; add `thumbnail.jpg` if helpful)
2. **`audio-script-analyst`** — `report.md` + `transcript.txt` (WPM, `LUFS`, BPM/beat sync, dead-air %, keywords & CTAs)
3. **`hook-retention-psychologist`** — 0–5s scroll-stop hook, `hook_score` + fixes, open loops, pattern interrupts, drop-off risks + real `retention_heatmap.top_peaks`
4. **`story-arc-architect`** — full act structure, conflict/character arcs, reusable beat sheet + `barcode.png` act shifts + heatmap peak validation
5. **`editing-rhythm-director`** — cut pacing, `beat_sync` alignment, `motion_profile` + fade dips, silence-for-tension drops & pacing target sheet
6. **`thumbnail-ctr-designer`** — `thumbnail.jpg`/cover 0.5s read test, scan path, title synergy & 3 CTR concepts
7. **`typography-overlay-auditor`** — visible text, `text_edge_density`, diegetic graphics, contrast & `9:16` safe-zone audit
8. **`comment-audience-decoder`** — viewer persona, top 3 clip-worthy Shorts/Reels (prioritize `retention_heatmap.top_peaks`!), debate & share triggers

*(Skip any strictly unavailable metric without hallucinating — e.g. if YouTube returns HTTP 403 on raw video and falls back to storyboard sprites, report `frame_source: "storyboard"` accurately and never invent `LUFS`, `BPM`, `hook_score`, or exact cut counts.)*

## Step 3 — Stage 2 Parallel Strategy Synthesis (When User Wants to Recreate / Adapt)

Feed Stage 1 findings into:
9. **`recreation-strategist`** — shootable shot-by-shot recreation blueprint & editing spec
10. **`brand-adaptation-director`** — tailored concepts, scripts & production checklist for the user's own brand

## Step 4 — Unified Executive Teardown

Merge all specialist outputs cleanly into one crisp, scannable, zero-fluff master report linking `report.md`, `report.json`, `transcript.txt`, `thumbnail.jpg`, and any generated `sheet_*.jpg` / `palette.png` / `barcode.png`.
