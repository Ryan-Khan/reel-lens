#!/usr/bin/env python3
"""
Reel Lens v5.0 — Polyglot Deep Video Analyzer (C11 DSP + FFmpeg 8 + Python 3 + Node.js 22 HTML5 Dashboard).
Powered locally with zero API keys:
  - C11 (`libreellens_dsp.so`): single-pass RGB stats, edge sharpness, 64-bit dHash/popcount,
    3-band biquad audio split (bass/mid/high), zero-crossing rate & onset envelope
  - FFmpeg 8 / ffprobe / yt-dlp: container decode, ebur128 loudness, silence, VTT captions, storyboards
  - Python 3 (ctypes + Pillow/NumPy fallback): orchestration, 24h cache, Hook Score, beat sync, contact sheets
  - Node.js 22 (`dashboard_builder.mjs`): self-contained offline interactive `dashboard.html`

Extracts across the ENTIRE video:
  1. Full metadata, chapters, hashtags & engagement ratios
  2. Clean deduplicated timestamped transcript + WPM, hook script (0–5s), CTA cues & top keywords
  3. Technical profile via `ffprobe` (resolution, aspect ratio, orientation, FPS, codec, audio)
  4. Real shot-by-shot scene cut detection (`ffmpeg scdet`), fade dips & motion-energy curve
  5. Audio loudness (`ebur128` LUFS, LRA, peak), silence/dead-air detection, FFT tempo/BPM,
     harmonic/percussive split & Cut-on-Beat sync ratio
  6. Honest 0–100 pixel+audio Hook Score (first-3s motion, audio punch, brightness, pacing,
     consistency & text-overlay edge density) with actionable fixes
  7. Perceptual `dHash` frame dedup + black-frame filtering, dominant color palette (`palette.png`),
     chronological visual color barcode (`barcode.png`) & timestamped contact sheets (`sheet_*.jpg`)
  8. Aligned shot-by-shot timeline (`report.json` + human-readable `report.md`)
"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures
import ctypes
import glob
import hashlib
import html
import ipaddress
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

try:
    from PIL import Image, ImageDraw, ImageStat
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

try:
    import numpy as np
    HAS_NP = True
except ImportError:
    np = None  # type: ignore
    HAS_NP = False

VERSION = "6.0.0"

# Load native polyglot backends:
#   - Rust (`scripts/rust/target/release/reellens-dsp`): multi-core parallel full-video RGB + audio DSP
#   - Go   (`scripts/go/reellens-fetch`): HTTP/2 pooled storyboard downloads + concurrent ffmpeg frame grabs
#   - C11  (`scripts/native/libreellens_dsp.so`): zero-spawn in-process dHash64/popcount & fallback DSP
#   - Node (`scripts/ui/dashboard_builder.mjs`): zero-CDN interactive offline dashboard.html
_SCRIPT_DIR = Path(__file__).resolve().parent
_GO_FETCH_BIN = _SCRIPT_DIR / "go" / "reellens-fetch"
_RUST_DSP_BIN = _SCRIPT_DIR / "rust" / "target" / "release" / "reellens-dsp"
_C_DSP = None
_DSP_BACKEND = "numpy-fallback" if HAS_NP else "python-minimal"
_GO_IO_USED = "python-fallback"
_LAST_IO_MS = None


def _go_download_batch(jobs: list[dict], out_dir: Path, timeout_s: int = 8, max_workers: int = 8) -> dict[str, Path] | None:
    global _GO_IO_USED, _LAST_IO_MS
    if not _GO_FETCH_BIN.exists() or not jobs:
        return None
    req_file = out_dir / "_go_dl.json"
    try:
        req_file.write_text(json.dumps({"timeout_s": timeout_s, "max_workers": max_workers, "jobs": jobs}), encoding="utf-8")
        r = run([str(_GO_FETCH_BIN), "download", str(req_file)], timeout=timeout_s * 3 + 10)
        if r.returncode == 0 and r.stdout:
            data = json.loads(r.stdout)
            if data.get("ok"):
                _GO_IO_USED = data.get("backend") or "go-http2-pool"
                _LAST_IO_MS = data.get("elapsed_ms")
                return {res["id"]: Path(res["out"]) for res in data.get("results", []) if res.get("ok") and res.get("out")}
    except Exception:
        return None
    finally:
        req_file.unlink(missing_ok=True)
    return None


def _go_grab_frames(video_path: Path, picks: list[tuple[float, str]], out_dir: Path, max_workers: int = 8) -> list[dict] | None:
    global _GO_IO_USED, _LAST_IO_MS
    if not _GO_FETCH_BIN.exists() or not picks:
        return None
    req_file = out_dir / "_go_grab.json"
    jobs = [{"id": str(idx), "time": float(t), "out": str(out_dir / f"frame_{idx:02d}.jpg")} for idx, (t, _tag) in enumerate(picks, 1)]
    tag_map = {str(idx): (t, tag) for idx, (t, tag) in enumerate(picks, 1)}
    try:
        req_file.write_text(json.dumps({"video": str(video_path), "max_workers": max_workers, "jobs": jobs}), encoding="utf-8")
        r = run([str(_GO_FETCH_BIN), "grab", str(req_file)], timeout=90)
        if r.returncode == 0 and r.stdout:
            data = json.loads(r.stdout)
            if data.get("ok"):
                _GO_IO_USED = data.get("backend") or "go-ffmpeg-pool"
                _LAST_IO_MS = data.get("elapsed_ms")
                out: list[dict] = []
                for res in data.get("results", []):
                    if res.get("ok") and res.get("out") and Path(res["out"]).exists():
                        idx_s = res["id"]
                        t, tag = tag_map[idx_s]
                        out.append({"index": int(idx_s), "time": t, "timestamp": fmt_ts(t, ms=True), "label": tag, "path": res["out"]})
                return out
    except Exception:
        return None
    finally:
        req_file.unlink(missing_ok=True)
    return None


def _run_rust_dsp(rgb_arr, pcm_arr=None, sr: int = 16000) -> dict | None:
    if not _RUST_DSP_BIN.exists() or rgb_arr is None or len(rgb_arr) == 0:
        return None
    import tempfile
    _, hh, ww, _ = rgb_arr.shape
    with tempfile.TemporaryDirectory(prefix="rl_rs_") as td:
        rgb_p = Path(td) / "frames.rgb"
        rgb_p.write_bytes(np.ascontiguousarray(rgb_arr, dtype=np.uint8).tobytes())
        cmd = [str(_RUST_DSP_BIN), "analyze", "--rgb", str(rgb_p), "--w", str(ww), "--h", str(hh)]
        if pcm_arr is not None and len(pcm_arr) > 0:
            pcm_p = Path(td) / "audio.f32"
            pcm_p.write_bytes(np.ascontiguousarray(pcm_arr, dtype=np.float32).tobytes())
            cmd += ["--pcm", str(pcm_p), "--sr", str(sr)]
        try:
            r = run(cmd, timeout=45)
            if r.returncode == 0 and r.stdout:
                data = json.loads(r.stdout)
                if data.get("ok"):
                    return data
        except Exception:
            return None
    return None


def _load_c_dsp():
    global _C_DSP, _DSP_BACKEND
    so_path = _SCRIPT_DIR / "native" / "libreellens_dsp.so"
    if not so_path.exists():
        # Optional auto-compile when gcc is present
        c_src = _SCRIPT_DIR / "native" / "reellens_dsp.c"
        if c_src.exists() and shutil.which("gcc"):
            try:
                subprocess.run(
                    ["gcc", "-O3", "-std=c11", "-fPIC", str(c_src), "-o", str(so_path), "-shared", "-lm"],
                    capture_output=True, timeout=20,
                )
            except Exception:
                return None
    if not so_path.exists():
        return None
    try:
        lib = ctypes.CDLL(str(so_path))
        lib.rl_abi_version.restype = ctypes.c_int
        if lib.rl_abi_version() != 500:
            return None
        fp = ctypes.POINTER(ctypes.c_float)
        u8p = ctypes.POINTER(ctypes.c_uint8)
        lib.rl_rgb_stats.argtypes = [u8p, ctypes.c_int, ctypes.c_int, ctypes.c_int, fp, fp, fp, fp, fp, fp, fp]
        lib.rl_dhash64.argtypes = [u8p, ctypes.c_int, ctypes.c_int]
        lib.rl_dhash64.restype = ctypes.c_uint64
        lib.rl_hamming64.argtypes = [ctypes.c_uint64, ctypes.c_uint64]
        lib.rl_hamming64.restype = ctypes.c_int
        lib.rl_chi2_hist_delta.argtypes = [u8p, u8p, ctypes.c_int, ctypes.c_int]
        lib.rl_chi2_hist_delta.restype = ctypes.c_float
        lib.rl_audio_features.argtypes = [fp, ctypes.c_int, ctypes.c_int, fp, ctypes.c_int, fp, fp, fp, ctypes.c_int, ctypes.c_int]
        _C_DSP = lib
        _DSP_BACKEND = "c11-native"
        return lib
    except Exception:
        return None


_load_c_dsp()


def _find_node() -> str | None:
    for cand in (shutil.which("node"), str(Path.home() / ".local" / "node" / "bin" / "node")):
        if cand and Path(cand).exists():
            return cand
    return None


def _build_dashboard(report_path: Path, out_dir: Path) -> tuple[str | None, str]:
    node = _find_node()
    builder = _SCRIPT_DIR / "ui" / "dashboard_builder.mjs"
    if not node or not builder.exists():
        return None, "none"
    dash_path = out_dir / "dashboard.html"
    try:
        r = run([node, str(builder), str(report_path), str(dash_path)], timeout=20)
        if r.returncode == 0 and dash_path.exists():
            ver = "node"
            try:
                nv = run([node, "--version"], timeout=5)
                if nv.returncode == 0:
                    ver = f"node-{nv.stdout.strip()}"
            except Exception:
                pass
            return str(dash_path), ver
    except Exception:
        pass
    return None, "none"

ALLOWED_HOSTS = (
    "youtube.com",
    "youtu.be",
    "m.youtube.com",
    "www.youtube.com",
    "music.youtube.com",
    "instagram.com",
    "www.instagram.com",
)

STOPWORDS = {
    "the", "a", "an", "and", "or", "but", "in", "on", "at", "to", "for", "of", "with", "by",
    "is", "are", "was", "were", "be", "been", "being", "it", "its", "this", "that", "these",
    "those", "i", "you", "we", "they", "he", "she", "my", "your", "our", "their", "so", "if",
    "as", "from", "up", "out", "about", "just", "like", "can", "will", "do", "don't", "dont",
    "not", "no", "yes", "all", "one", "get", "got", "have", "has", "had", "here", "there",
    "what", "when", "where", "how", "why", "who", "more", "most", "very", "really", "also",
    "into", "than", "then", "now", "going", "know", "make", "made", "want", "need", "let",
    "lets", "gonna", "wanna", "thing", "things", "yeah", "okay", "hey", "guys", "music",
}

CTA_PATTERNS = [
    ("comment", r"\bcomment\b|\bdrop a\b|\btype\b|\bகருத்து\b"),
    ("follow/subscribe", r"\bfollow\b|\bsubscribe\b|\bturn on\b|\bபின்தொடர்\b"),
    ("like/save/share", r"\blike\b|\bsave\b|\bbookmark\b|\bshare\b|\bsend this\b"),
    ("link/bio", r"\blink in bio\b|\bin the description\b|\bbio\b|\bclick the link\b"),
    ("dm/message", r"\bdm\b|\bmessage me\b|\bwhatsapp\b"),
    ("buy/order/shop", r"\bbuy\b|\border\b|\bshop\b|\btry it\b|\bgrab\b|\bget yours\b"),
]


def validate_url(url: str) -> str:
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"Unsupported URL scheme: {parsed.scheme!r} (expected http/https)")
    if parsed.username or parsed.password:
        raise ValueError("URLs with embedded credentials are not allowed.")
    host = (parsed.hostname or "").lower().rstrip(".")
    if not host:
        raise ValueError("URL is missing a hostname.")
    try:
        ipaddress.ip_address(host)
        raise ValueError("Direct IP address URLs are not allowed.")
    except ValueError as exc:
        if "Direct IP" in str(exc):
            raise
    if not any(host == h or host.endswith("." + h) for h in ALLOWED_HOSTS):
        raise ValueError(
            f"Unsupported host: {host!r}. Supported: YouTube & public Instagram Reel/video links."
        )
    return url.strip()


def run(cmd: list[str], timeout: int = 180) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def fmt_ts(sec: float | int | None, ms: bool = False) -> str:
    if sec is None or sec < 0:
        return "00:00"
    total = float(sec)
    h = int(total // 3600)
    m = int((total % 3600) // 60)
    s = total % 60
    if ms:
        return f"{h}:{m:02d}:{s:04.1f}" if h else f"{m:02d}:{s:04.1f}"
    si = int(round(total))
    h, rem = divmod(si, 3600)
    m, si = divmod(rem, 60)
    return f"{h}:{m:02d}:{si:02d}" if h else f"{m:02d}:{si:02d}"


def clean_vtt(vtt_path: Path) -> list[dict]:
    """Parse & deduplicate YouTube rolling 2-line VTT captions with HTML entity unescaping."""
    text = vtt_path.read_text(encoding="utf-8", errors="replace")
    cues: list[dict] = []
    ts_re = re.compile(r"^(\d{2}):(\d{2}):(\d{2}\.\d{3})\s*-->\s*(\d{2}):(\d{2}):(\d{2}\.\d{3})")
    tag_re = re.compile(r"<[^>]+>")
    cur_start, cur_end, buf = None, None, []

    def to_sec(h: str, m: str, s: str) -> float:
        return int(h) * 3600 + int(m) * 60 + float(s)

    def strip_overlap(prev: str, nxt: str) -> str:
        if nxt == prev or prev.endswith(nxt):
            return ""
        if nxt.startswith(prev):
            return nxt[len(prev):].strip()
        # Longest suffix of prev matching prefix of nxt (handles YouTube rolling captions cleanly)
        pw = prev.split()
        nw = nxt.split()
        max_k = min(len(pw), len(nw), 24)
        for k in range(max_k, 1, -1):
            if pw[-k:] == nw[:k]:
                return " ".join(nw[k:]).strip()
        return nxt

    def flush() -> None:
        nonlocal buf
        if cur_start is not None and buf:
            line = " ".join(s.strip() for s in buf if s.strip())
            line = html.unescape(line)
            line = re.sub(r">>\s*", " ", line)
            line = re.sub(r"\s+", " ", line).strip()
            if line:
                if cues:
                    trimmed = strip_overlap(cues[-1]["text"], line)
                    if not trimmed:
                        cues[-1]["end"] = cur_end
                        buf = []
                        return
                    line = trimmed
                cues.append({
                    "start": round(cur_start, 2),
                    "end": round(cur_end, 2),
                    "time": fmt_ts(cur_start),
                    "text": line,
                })
        buf = []

    for raw in text.splitlines():
        m = ts_re.match(raw.strip())
        if m:
            flush()
            cur_start = to_sec(m.group(1), m.group(2), m.group(3))
            cur_end = to_sec(m.group(4), m.group(5), m.group(6))
            continue
        if not raw.strip():
            flush()
            continue
        if raw.startswith(("WEBVTT", "Kind:", "Language:", "NOTE")):
            continue
        cleaned = tag_re.sub("", raw).strip()
        if cleaned:
            buf.append(cleaned)
    flush()
    return cues


def analyze_transcript(cues: list[dict], duration: float) -> dict:
    full_text = " ".join(c["text"] for c in cues).strip()
    words = re.findall(r"[A-Za-z0-9'\u0B80-\u0BFF]+", full_text)
    word_count = len(words)
    wpm = round((word_count / max(1.0, duration)) * 60, 1) if duration > 0 and word_count else 0.0
    hook_lines = [c["text"] for c in cues if c["start"] <= 5.0]
    lower = full_text.lower()
    ctas = [name for name, pat in CTA_PATTERNS if re.search(pat, lower)]
    freq = collections.Counter(
        w.lower() for w in words if len(w) >= 4 and w.lower() not in STOPWORDS and not w.isdigit()
    )
    top_keywords = [{"word": w, "count": n} for w, n in freq.most_common(12)]
    pace_label = (
        "no speech captions" if not word_count else
        "very fast (high-retention edit)" if wpm >= 170 else
        "fast / punchy" if wpm >= 135 else
        "conversational" if wpm >= 95 else
        "calm / deliberate"
    )
    return {
        "word_count": word_count,
        "words_per_minute": wpm,
        "pacing_label": pace_label,
        "hook_0_to_5s": " ".join(hook_lines).strip() or None,
        "cta_signals": ctas,
        "top_keywords": top_keywords,
    }


def probe_media(video_path: Path) -> dict:
    res = run([
        "ffprobe", "-v", "error", "-print_format", "json",
        "-show_format", "-show_streams", str(video_path),
    ], timeout=30)
    if res.returncode != 0:
        return {}
    data = json.loads(res.stdout or "{}")
    vstream = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), {})
    astream = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), None)
    w = int(vstream.get("width") or 0)
    h = int(vstream.get("height") or 0)
    fps = 0.0
    rfr = vstream.get("r_frame_rate") or "0/1"
    if "/" in rfr:
        num, den = rfr.split("/", 1)
        if float(den or 0) > 0:
            fps = round(float(num) / float(den), 2)
    orientation = "vertical (9:16)" if h > w * 1.15 else "horizontal (16:9)" if w > h * 1.15 else "square"
    dur = float((data.get("format") or {}).get("duration") or vstream.get("duration") or 0)
    return {
        "width": w,
        "height": h,
        "aspect_ratio": f"{w}:{h}" if w and h else "unknown",
        "orientation": orientation,
        "fps": fps,
        "video_codec": vstream.get("codec_name"),
        "has_audio": astream is not None,
        "audio_codec": astream.get("codec_name") if astream else None,
        "audio_sample_rate": int(astream.get("sample_rate") or 0) if astream else 0,
        "duration_seconds": round(dur, 2),
        "file_size_mb": round(video_path.stat().st_size / (1024 * 1024), 2),
    }


def detect_scenes(video_path: Path, duration: float, threshold: float = 0.16) -> dict:
    """Fast full-RGB shot detection across the ENTIRE video (downscaled 160px @ 4fps = ~10x faster!)."""
    res = run([
        "ffmpeg", "-hide_banner", "-nostats", "-i", str(video_path),
        "-vf", f"fps=4,scale=160:-2,select='gt(scene,{threshold})',showinfo",
        "-an", "-f", "null", "-",
    ], timeout=120)
    log = res.stderr or ""
    cuts: list[float] = [0.0]
    pat = re.compile(r"pts_time:([0-9]+(?:\.[0-9]+)?)")
    for m in pat.finditer(log):
        t = float(m.group(1))
        if t - cuts[-1] >= 0.35 and t < max(0.5, duration - 0.15):
            cuts.append(round(t, 2))

    # Build shot intervals covering 0 -> duration
    shots = []
    bounds = cuts + [round(duration, 2)]
    for i in range(len(bounds) - 1):
        d = round(bounds[i + 1] - bounds[i], 2)
        if d > 0.05:
            shots.append({"shot": i + 1, "start": bounds[i], "end": bounds[i + 1], "duration": d})

    durations = [s["duration"] for s in shots]
    cpm = round((max(0, len(cuts) - 1) / max(1.0, duration)) * 60, 1)
    hook_cuts = sum(1 for t in cuts[1:] if t <= 3.0)
    return {
        "threshold": threshold,
        "total_shots": len(shots),
        "total_cuts": max(0, len(cuts) - 1),
        "cuts_per_minute": cpm,
        "cuts_in_first_3s": hook_cuts,
        "avg_shot_seconds": round(sum(durations) / len(durations), 2) if durations else round(duration, 2),
        "fastest_shot_seconds": min(durations) if durations else 0.0,
        "longest_shot_seconds": max(durations) if durations else 0.0,
        "cut_timestamps": cuts[1:60],
        "shots": shots[:60],
    }


def analyze_audio(video_path: Path, duration: float, has_audio: bool) -> dict:
    if not has_audio:
        return {"present": False}
    # Integrated loudness + loudness range + true peak via ebur128
    eb = run([
        "ffmpeg", "-hide_banner", "-nostats", "-i", str(video_path),
        "-af", "ebur128=peak=true", "-vn", "-f", "null", "-",
    ], timeout=120)
    eb_log = eb.stderr or ""
    lufs_m = re.findall(r"\bI:\s*(-?[0-9]+(?:\.[0-9]+)?)\s*LUFS", eb_log)
    lra_m = re.findall(r"\bLRA:\s*([0-9]+(?:\.[0-9]+)?)\s*LU", eb_log)
    peak_m = re.findall(r"\bPeak:\s*(-?[0-9]+(?:\.[0-9]+)?)\s*dBFS", eb_log)
    lufs = float(lufs_m[-1]) if lufs_m else None
    lra = float(lra_m[-1]) if lra_m else None
    peak = float(peak_m[-1]) if peak_m else None

    # Silence / pause detection
    si = run([
        "ffmpeg", "-hide_banner", "-nostats", "-i", str(video_path),
        "-af", "silencedetect=noise=-34dB:d=0.35", "-vn", "-f", "null", "-",
    ], timeout=120)
    sil_dur = sum(float(x) for x in re.findall(r"silence_duration:\s*([0-9]+(?:\.[0-9]+)?)", si.stderr or ""))
    sil_count = len(re.findall(r"silence_start:", si.stderr or ""))
    dead_air_pct = round((sil_dur / max(1.0, duration)) * 100, 1)

    energy = (
        "unknown" if lufs is None else
        "loud / punchy (social-optimized)" if lufs >= -13.5 else
        "balanced modern mix" if lufs >= -18.0 else
        "soft / ambient / calm"
    )
    return {
        "present": True,
        "integrated_lufs": lufs,
        "loudness_range_lu": lra,
        "true_peak_dbfs": peak,
        "energy_label": energy,
        "pause_count": sil_count,
        "silence_seconds": round(sil_dur, 2),
        "dead_air_percent": dead_air_pct,
    }


def select_timestamps(duration: float, shots: list[dict], max_frames: int) -> list[tuple[float, str]]:
    """
    Pick representative timestamps across the ENTIRE video:
      - Always capture 0–3s hook beats
      - Capture the midpoint of detected shots
      - Fill any remaining budget evenly across 0%..98% so long shots aren't skipped
    """
    picks: dict[int, tuple[float, str]] = {}

    def add_ts(t: float, tag: str) -> None:
        t = max(0.1, min(max(0.2, duration - 0.15), t))
        bucket = int(round(t * 2))  # 0.5s dedupe bucket
        if bucket not in picks:
            picks[bucket] = (round(t, 2), tag)

    # 1. Hook captures (0–3s)
    if duration >= 1.5:
        add_ts(min(0.25, duration * 0.05), "HOOK")
    if duration >= 3.0:
        add_ts(1.25, "HOOK")
    if duration >= 5.0:
        add_ts(2.6, "HOOK")

    # 2. Scene shots evenly thinned if there are more shots than budget
    if shots:
        shot_budget = max(4, max_frames - 4)
        step = max(1, math.ceil(len(shots) / shot_budget))
        for s in shots[::step]:
            mid = s["start"] + min(s["duration"] * 0.45, max(0.2, s["duration"] * 0.5))
            add_ts(mid, f"S{s['shot']:02d}")

    # 3. Guarantee full coverage start -> end
    fill_n = max(6, max_frames)
    for i in range(fill_n):
        t = duration * (0.04 + 0.92 * (i / max(1, fill_n - 1)))
        add_ts(t, "BEAT")

    ordered = sorted(picks.values(), key=lambda x: x[0])
    # Downsample evenly while always keeping the first hook frame and very last beat
    if len(ordered) > max_frames:
        first = ordered[0]
        last = ordered[-1]
        mid_pool = ordered[1:-1]
        keep = max_frames - 2
        chosen = [mid_pool[int(round(i * (len(mid_pool) - 1) / max(1, keep - 1)))] for i in range(keep)]
        ordered = [first] + chosen + [last]
    return ordered


def _grab_raw_rgb(video_path: Path, fps: float = 4.0, w: int = 160, h: int = 90, ss: float = 0.0, dur: float | None = None):
    """Stream raw RGB frames from ffmpeg into a numpy array (N, h, w, 3)."""
    if not HAS_NP:
        return None
    cmd = ["ffmpeg", "-v", "error"]
    if ss > 0:
        cmd += ["-ss", f"{ss:.2f}"]
    if dur is not None:
        cmd += ["-t", f"{dur:.2f}"]
    cmd += ["-i", str(video_path), "-vf", f"fps={fps},scale={w}:{h}", "-an", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"]
    try:
        res = subprocess.run(cmd, capture_output=True, timeout=90)
    except Exception:
        return None
    n = len(res.stdout) // (w * h * 3)
    if n <= 0:
        return np.zeros((0, h, w, 3), dtype=np.uint8)
    return np.frombuffer(res.stdout[: n * w * h * 3], dtype=np.uint8).reshape(n, h, w, 3)


def _grab_mono_pcm(video_path: Path, sr: int = 16000, max_sec: float = 240.0):
    """Stream mono float32 PCM from ffmpeg into numpy."""
    if not HAS_NP:
        return None
    cmd = ["ffmpeg", "-v", "error", "-t", f"{max_sec:.1f}", "-i", str(video_path), "-vn", "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"]
    try:
        res = subprocess.run(cmd, capture_output=True, timeout=90)
    except Exception:
        return None
    n = len(res.stdout) // 4
    if n <= 0:
        return np.zeros(0, dtype=np.float32)
    return np.frombuffer(res.stdout[: n * 4], dtype=np.float32)


def analyze_beat_sync(video_path: Path, cut_timestamps: list[float], duration: float, has_audio: bool) -> dict:
    """
    Pure-numpy audio rhythm, tempo (BPM), harmonic/percussive split & Cut-on-Beat sync analyzer.
    Adapted from open-source spectral-flux + autocorrelation techniques (MIT/Apache-2.0, zero librosa/scipy).
    """
    if not has_audio or not HAS_NP or duration < 2.0:
        return {"available": False}
    sr = 16000
    x = _grab_mono_pcm(video_path, sr=sr, max_sec=min(240.0, max(10.0, duration)))
    if x is None or len(x) < sr:
        return {"available": False}
    n_fft, hop = 1024, 128  # 125 Hz frame rate
    if len(x) < n_fft * 4:
        return {"available": False}
    n_frames = 1 + (len(x) - n_fft) // hop
    win = np.hanning(n_fft).astype(np.float32)
    # Chunked STFT keeps memory modest even on 4-minute videos
    spec = np.empty((n_frames, n_fft // 2 + 1), dtype=np.float32)
    for s in range(0, n_frames, 512):
        e = min(n_frames, s + 512)
        idx = np.arange(n_fft)[None, :] + hop * np.arange(s, e)[:, None]
        spec[s:e] = np.abs(np.fft.rfft(x[idx] * win[None, :], axis=1)).astype(np.float32)

    # Log-compressed positive spectral flux onset envelope
    log_s = np.log1p(spec * 10.0)
    flux = np.maximum(0.0, np.diff(log_s, axis=0, prepend=log_s[:1])).mean(axis=1)
    # Lightweight percussive vs harmonic energy estimate (high-frequency transient variance proxy)
    hf_energy = float(spec[:, spec.shape[1] // 3 :].mean())
    lf_energy = float(spec[:, : spec.shape[1] // 3].mean())
    perc_ratio = round(hf_energy / max(1e-6, hf_energy + lf_energy), 3)

    env_fps = sr / hop
    if len(flux) < int(env_fps * 3):
        return {"available": False}
    onset = np.minimum(flux, flux.mean() * 6.0)
    onset -= onset.mean()
    corr = np.fft.irfft(np.abs(np.fft.rfft(onset, n=2 * len(onset))) ** 2)
    max_lag = min(len(corr) // 2 - 1, int(env_fps * 1.0))  # down to ~60 BPM
    min_lag = max(2, int(env_fps * 0.32))  # up to ~187 BPM
    if max_lag <= min_lag + 2 or corr[0] <= 0:
        return {"available": False}
    corr = corr[: max_lag * 2 + 2] / corr[0]
    lag = max(range(min_lag, max_lag), key=lambda k: float(corr[k] + (0.45 * corr[2 * k] if 2 * k < len(corr) else 0.0)))
    strength = round(float(corr[lag]), 3)
    if strength < 0.08:
        return {
            "available": True,
            "bpm": None,
            "pulse_strength": strength,
            "percussive_energy_ratio": perc_ratio,
            "beat_count": 0,
            "sync_verdict": "free-cut / speech-driven (weak musical pulse)",
            "cut_on_beat_ratio": None,
            "cut_on_beat_chance": None,
            "beat_timestamps": [],
        }
    # Refine tempo period over up to 4 cycles to minimize drift
    span_lo = max(min_lag, 4 * lag - 8)
    span_hi = min(len(corr), 4 * lag + 9)
    period = (max(range(span_lo, span_hi), key=lambda k: float(corr[k])) / 4.0) if span_hi > span_lo else float(lag)
    bpm = round((60.0 * env_fps) / max(1.0, period), 1)
    # Normalize extreme half/double time into 72–165 BPM
    while bpm < 72.0:
        bpm *= 2.0
        period /= 2.0
    while bpm > 165.0:
        bpm /= 2.0
        period *= 2.0
    bpm = round(bpm, 1)
    grid = np.arange(0, len(onset), period)
    p_int = max(1, round(period))
    phase = max(range(p_int), key=lambda ph: float(onset[(grid[grid + ph < len(onset)] + ph).astype(int)].mean()))
    beats = np.arange(phase, len(onset), period) / env_fps

    # Measure Cut-on-Beat sync within ±90ms tolerance vs random chance baseline
    tol = 0.09
    sync_ratio = None
    chance = None
    if cut_timestamps and len(beats) >= 2:
        c_arr = np.array([c for c in cut_timestamps if c <= duration and c <= 240.0], dtype=np.float32)
        if len(c_arr) > 0:
            dists = np.min(np.abs(c_arr[:, None] - beats[None, :]), axis=1)
            sync_ratio = round(float((dists <= tol).mean()), 3)
            spacing = float(np.median(np.diff(beats)))
            chance = round(min(1.0, (2.0 * tol) / max(spacing, 1e-3)), 3)

    verdict = (
        "tight beat-synced edit" if (sync_ratio is not None and chance is not None and sync_ratio >= max(0.55, chance + 0.18)) else
        "moderate rhythm alignment" if (sync_ratio is not None and chance is not None and sync_ratio >= chance + 0.08) else
        "free-cut / speech-driven"
    )
    return {
        "available": True,
        "bpm": bpm,
        "pulse_strength": strength,
        "percussive_energy_ratio": perc_ratio,
        "beat_count": int(len(beats)),
        "cut_on_beat_ratio": sync_ratio,
        "cut_on_beat_chance": chance,
        "sync_verdict": verdict,
        "beat_timestamps": [round(float(b), 2) for b in beats[:40]],
    }


def analyze_motion_and_hook_score(
    video_path: Path, duration: float, has_audio: bool, pacing: dict
) -> tuple[dict, dict]:
    """
    Honest, pixel- and audio-measured 0–100 Hook & Pacing Score + Motion Profile.
    No fake ML claims — strictly computed from real RGB frames and PCM loudness.
    """
    if not HAS_NP or duration <= 0.3:
        return {"available": False}, {"available": False}
    hook_dur = min(3.0, duration)
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as _pool:
        _f_hook = _pool.submit(_grab_raw_rgb, video_path, fps=8.0, w=160, h=90, ss=0.0, dur=hook_dur)
        _f_full = _pool.submit(_grab_raw_rgb, video_path, fps=2.0, w=160, h=90, ss=0.0, dur=min(180.0, duration))
        _f_pcm = _pool.submit(_grab_mono_pcm, video_path, sr=16000, max_sec=min(180.0, max(3.0, duration))) if has_audio else None
        hook_frames = _f_hook.result()
        full_frames = _f_full.result()
        _prefetched_pcm = _f_pcm.result() if _f_pcm is not None else None
    if hook_frames is None or len(hook_frames) == 0:
        return {"available": False}, {"available": False}

    # 1. Visual motion, brightness punch, edge density (single-pass C11 SIMD kernel when available!)
    dsp_t0 = time.perf_counter()
    c_lib = _C_DSP
    avg_sharpness = None
    audio_bands3 = None
    audio_zcr = None
    motion_curve: list[float] = []

    def _c_rgb_stats(arr):
        nf, hh, ww, _ = arr.shape
        buf = np.ascontiguousarray(arr, dtype=np.uint8)
        diffs = np.zeros(nf, dtype=np.float32)
        luma = np.zeros(nf, dtype=np.float32)
        sharp = np.zeros(nf, dtype=np.float32)
        sat = np.zeros(nf, dtype=np.float32)
        mr = np.zeros(nf, dtype=np.float32)
        mg = np.zeros(nf, dtype=np.float32)
        mb = np.zeros(nf, dtype=np.float32)
        c_lib.rl_rgb_stats(
            buf.ctypes.data_as(ctypes.POINTER(ctypes.c_uint8)),
            nf, ww, hh,
            diffs.ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
            luma.ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
            sharp.ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
            sat.ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
            mr.ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
            mg.ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
            mb.ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
        )
        return diffs, luma, sharp, sat, mr, mg, mb

    if c_lib is not None:
        h_diffs_a, h_luma_a, h_sharp_a, _, _, _, _ = _c_rgb_stats(hook_frames)
        hook_motion = float(np.clip((h_diffs_a[1:].mean() if len(h_diffs_a) > 1 else 0.0) / 8.5, 0.0, 1.0))
        hook_luma = float(np.clip(h_luma_a.mean() / 255.0, 0.0, 1.0))
        text_edge = float(np.clip(h_sharp_a.mean() / 38.0, 0.0, 1.0))
    else:
        h_diffs = np.abs(hook_frames[1:].astype(np.float32) - hook_frames[:-1].astype(np.float32)).mean() if len(hook_frames) > 1 else 0.0
        hook_motion = float(np.clip(h_diffs / 8.5, 0.0, 1.0))
        hook_luma = float(np.clip(hook_frames.astype(np.float32).mean() / 255.0, 0.0, 1.0))
        hook_gray = hook_frames.astype(np.float32).mean(axis=3)
        gx = np.abs(np.diff(hook_gray, axis=2)).mean(axis=(1, 2))
        gy = np.abs(np.diff(hook_gray, axis=1)).mean(axis=(1, 2))
        text_edge = float(np.clip((gx + gy).mean() / 38.0, 0.0, 1.0))

    # Full-video motion curve, sharpness & black/white fade-dip detection
    # Primary engine: Multi-threaded Rust (`reellens-dsp` across all cores); fallback: C11 ctypes -> NumPy
    fade_dips: list[dict] = []
    full_motion_val = 0.0
    peak_motion_t = 0.0
    static_pct = 0.0
    rust_res = None
    active_backend = _DSP_BACKEND
    pcm_for_audio = None
    if has_audio:
        pcm_tmp = _prefetched_pcm
        if pcm_tmp is not None and len(pcm_tmp) >= 1600:
            pcm_for_audio = pcm_tmp

    if full_frames is not None and len(full_frames) >= 2:
        rust_res = _run_rust_dsp(full_frames, pcm_for_audio, sr=16000)
        if rust_res is not None:
            active_backend = rust_res.get("backend") or "rust-mt"
            f_diffs = np.array(rust_res["diffs"][1:], dtype=np.float32)
            luma_seq = np.array(rust_res["luma"], dtype=np.float32)
            avg_sharpness = round(float(rust_res.get("avg_sharpness") or 0.0), 2)
            if pcm_for_audio is not None:
                audio_zcr = round(float(rust_res.get("zcr") or 0.0), 4)
                audio_bands3 = rust_res.get("bands")
        elif c_lib is not None:
            f_diffs_all, luma_seq, sharp_seq, _, _, _, _ = _c_rgb_stats(full_frames)
            f_diffs = f_diffs_all[1:]
            avg_sharpness = round(float(sharp_seq.mean()), 2)
        else:
            f_diffs = np.abs(full_frames[1:].astype(np.float32) - full_frames[:-1].astype(np.float32)).mean(axis=(1, 2, 3))
            luma_seq = full_frames.astype(np.float32).mean(axis=(1, 2, 3))
        full_motion_val = float(np.clip(f_diffs.mean() / 12.0, 0.0, 1.0))
        motion_curve = [round(float(np.clip(v / 12.0, 0.0, 1.0)) * 100.0, 1) for v in f_diffs[:240]]
        peak_idx = int(np.argmax(f_diffs))
        peak_motion_t = round((peak_idx + 1) * 0.5, 1)
        static_pct = round(float((f_diffs < 2.2).mean() * 100.0), 1)
        for i, lm in enumerate(luma_seq):
            if lm < 14.0 or lm > 242.0:
                t = round(i * 0.5, 1)
                if not fade_dips or t - fade_dips[-1]["at"] >= 1.5:
                    fade_dips.append({"at": t, "kind": "fade-black" if lm < 14.0 else "flash-white"})

    # 2. Audio hook punch, 3-band crossover energy (bass/mid/high), ZCR & consistency
    hook_audio = 0.5
    audio_consistency = 0.5
    if pcm_for_audio is not None:
        pcm = pcm_for_audio
        h_seg = pcm[: int(hook_dur * 16000)]
        hook_audio = float(np.clip(np.sqrt(np.mean(h_seg ** 2)) / 0.28, 0.0, 1.0))
        if rust_res is not None:
            audio_consistency = float(rust_res.get("audio_consistency") or 0.5)
        else:
            n_win = max(1, int(len(pcm) // 16000))
            if c_lib is not None:
                pcm_c = np.ascontiguousarray(pcm, dtype=np.float32)
                rms = np.zeros(n_win, dtype=np.float32)
                zcr_arr = np.zeros(1, dtype=np.float32)
                bands = np.zeros(3, dtype=np.float32)
                hop = 512
                n_flux = max(1, len(pcm_c) // hop)
                flux_arr = np.zeros(n_flux, dtype=np.float32)
                c_lib.rl_audio_features(
                    pcm_c.ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
                    len(pcm_c), 16000,
                    rms.ctypes.data_as(ctypes.POINTER(ctypes.c_float)), n_win,
                    zcr_arr.ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
                    bands.ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
                    flux_arr.ctypes.data_as(ctypes.POINTER(ctypes.c_float)), hop, n_flux,
                )
                audio_zcr = round(float(zcr_arr[0]), 4)
                audio_bands3 = {"bass": round(float(bands[0]), 3), "mid": round(float(bands[1]), 3), "high": round(float(bands[2]), 3)}
            else:
                rms = np.array([float(np.sqrt(np.mean(pcm[i * 16000 : (i + 1) * 16000] ** 2))) for i in range(n_win)])
            peak_rms = max(float(rms.max()), 1e-6)
            drops = [(float(rms[i]) - float(rms[i + 1])) / peak_rms for i in range(len(rms) - 1)]
            audio_consistency = float(np.clip(1.0 - max([0.0] + drops), 0.0, 1.0))
    dsp_ms = round(float(rust_res.get("dsp_ms")) if rust_res is not None else (time.perf_counter() - dsp_t0) * 1000.0, 2)

    # 3. Weighted 0–100 score
    cuts_per_10s = (pacing.get("total_cuts", 0) / max(duration, 0.1)) * 10.0
    hook_cut_bonus = float(np.clip(pacing.get("cuts_in_first_3s", 0) / 2.0, 0.0, 1.0))
    hook_sub = round((0.40 * hook_motion + 0.30 * hook_audio + 0.15 * hook_luma + 0.15 * hook_cut_bonus) * 100, 1)
    pacing_sub = round((0.60 * float(np.clip(cuts_per_10s / 6.0, 0.0, 1.0)) + 0.40 * full_motion_val) * 100, 1)
    audio_sub = round(audio_consistency * 100, 1)
    text_sub = round(text_edge * 100, 1)
    total = round(0.40 * hook_sub + 0.30 * pacing_sub + 0.20 * audio_sub + 0.10 * text_sub, 1)

    fixes: list[str] = []
    if hook_motion < 0.35:
        fixes.append("Opening 3s motion is low — add a faster camera push, subject action, or visual cut before 1.5s.")
    if has_audio and hook_audio < 0.35:
        fixes.append("Opening audio energy is soft — open with a punchier sound effect, music hit, or louder voice entry.")
    if pacing.get("cuts_in_first_3s", 0) == 0 and duration >= 6:
        fixes.append("Zero cuts inside the first 3s — test a cold-open B-roll flash or zoom punch.")
    if cuts_per_10s < 1.5 and duration >= 12:
        fixes.append("Overall cut cadence is slow — add pattern-interrupt B-roll or angle shifts every 3–5s.")
    if text_edge < 0.30:
        fixes.append("Low edge density in the opening — test high-contrast hook text overlay for muted scrollers.")
    if has_audio and audio_consistency < 0.40:
        fixes.append("Big audio volume drop detected between 1s windows — tighten pauses or add a subtle music bed.")

    hook_score = {
        "available": True,
        "total": total,
        "hook_0_3s": hook_sub,
        "pacing": pacing_sub,
        "audio_consistency": audio_sub,
        "text_edge_density": text_sub,
        "cuts_per_10s": round(cuts_per_10s, 2),
        "fixes": fixes[:4],
    }
    motion_profile = {
        "available": True,
        "avg_motion_score": round(full_motion_val * 100, 1),
        "hook_motion_score": round(hook_motion * 100, 1),
        "peak_motion_at": fmt_ts(peak_motion_t),
        "peak_motion_seconds": peak_motion_t,
        "static_shot_percent": static_pct,
        "style_hint": (
            "high-energy kinetic / fast action" if full_motion_val >= 0.60 else
            "dynamic creator / mixed B-roll" if full_motion_val >= 0.30 else
            "calm / locked-tripod / talking head"
        ),
        "fade_dips": fade_dips[:15],
        "curve": motion_curve,
        "avg_sharpness": avg_sharpness,
        "audio_band_ratios": audio_bands3,
        "audio_zcr": audio_zcr,
        "dsp_backend": active_backend,
        "dsp_ms": dsp_ms,
        "scene_chi2_max": round(float(max(rust_res["chi2"])), 3) if (rust_res and rust_res.get("chi2")) else None,
    }
    return hook_score, motion_profile


def _compute_dhash_int(im: "Image.Image") -> int:
    """64-bit difference hash (native C11 bilinear kernel when loaded, Pillow fallback)."""
    if _C_DSP is not None and HAS_NP:
        rgb = np.ascontiguousarray(im.convert("RGB"), dtype=np.uint8)
        h, w, _ = rgb.shape
        return int(_C_DSP.rl_dhash64(rgb.ctypes.data_as(ctypes.POINTER(ctypes.c_uint8)), w, h))
    g = im.convert("L").resize((9, 8), Image.Resampling.BILINEAR)
    px = list(g.get_flattened_data() if hasattr(g, "get_flattened_data") else g.getdata())
    bits = 0
    for r in range(8):
        row = px[r * 9 : r * 9 + 9]
        for c in range(8):
            bits = (bits << 1) | (1 if row[c] > row[c + 1] else 0)
    return bits


def dedup_and_filter_frames(frame_entries: list[dict], max_hamming: int = 3, min_rgb_diff: float = 12.0) -> tuple[list[dict], int]:
    """Drop pure-black fade frames and near-duplicate consecutive shots (keeping first & last).

    Combines 64-bit grayscale dHash with mean RGB delta so distinct color-graded shots
    with minimal texture are never mistakenly collapsed together.
    """
    if not HAS_PIL or len(frame_entries) <= 3:
        return frame_entries, 0
    kept: list[dict] = []
    hashes: list[tuple[int, tuple[float, float, float]]] = []
    removed = 0
    for i, fe in enumerate(frame_entries):
        is_edge = i == 0 or i == len(frame_entries) - 1
        try:
            im = Image.open(fe["path"])
            rgb = im.convert("RGB")
            mean_rgb = tuple(float(v) for v in ImageStat.Stat(rgb).mean[:3])
            mean_lum = sum(mean_rgb) / 3.0
            if not is_edge and mean_lum < 8.0:
                removed += 1
                continue
            dh = _compute_dhash_int(im)
            if not is_edge and hashes:
                prev_dh, prev_rgb = hashes[-1]
                rgb_diff = max(abs(mean_rgb[k] - prev_rgb[k]) for k in range(3))
                if (dh ^ prev_dh).bit_count() <= max_hamming and rgb_diff < min_rgb_diff:
                    removed += 1
                    continue
            kept.append(fe)
            hashes.append((dh, mean_rgb))
        except Exception:
            kept.append(fe)
    return kept, removed


def analyze_palette_and_build_sheets(
    frame_entries: list[dict], out_dir: Path, per_sheet: int = 12
) -> tuple[list[str], dict]:
    if not frame_entries:
        return [], {}

    sheets: list[str] = []
    palette_data: dict = {}

    if HAS_PIL:
        # 1. Compute global dominant palette + brightness/saturation/warmth mood across all frames
        small_tiles = []
        lum_vals, sat_vals, warm_vals = [], [], []
        for fe in frame_entries:
            im = Image.open(fe["path"]).convert("RGB")
            thumb = im.resize((64, 64), Image.Resampling.NEAREST)
            small_tiles.append(thumb)
            hsv = thumb.convert("HSV")
            lum_vals.append(ImageStat.Stat(hsv).mean[2] / 255.0)
            sat_vals.append(ImageStat.Stat(hsv).mean[1] / 255.0)
            rgb_m = ImageStat.Stat(thumb).mean
            warm_vals.append((rgb_m[0] - rgb_m[2]) / 255.0)

        # Stitch thumbnails into one mosaic and quantize to 6 dominant brand/film colors
        mosaic = Image.new("RGB", (64 * len(small_tiles), 64))
        for i, t in enumerate(small_tiles):
            mosaic.paste(t, (i * 64, 0))
        quant = mosaic.quantize(colors=6, method=Image.Quantize.MEDIANCUT)
        raw_pal = quant.getpalette()[:18]
        pix_data = quant.get_flattened_data() if hasattr(quant, "get_flattened_data") else quant.getdata()
        counts = collections.Counter(pix_data)
        total_px = sum(counts.values()) or 1
        colors = []
        for idx, cnt in counts.most_common(6):
            r, g, b = raw_pal[idx * 3 : idx * 3 + 3]
            colors.append({
                "hex": f"#{r:02x}{g:02x}{b:02x}",
                "percent": round(cnt * 100 / total_px, 1),
            })

        # Save visual palette swatch card (`palette.png`)
        sw_w, sw_h = 900, 140
        sw = Image.new("RGB", (sw_w, sw_h), (23, 38, 29))
        sd = ImageDraw.Draw(sw)
        x = 0
        label_step = sw_w // max(1, len(colors))
        for i, c in enumerate(colors):
            w_px = (sw_w - x) if i == len(colors) - 1 else max(48, int(round(sw_w * (c["percent"] / 100.0))))
            r, g, b = int(c["hex"][1:3], 16), int(c["hex"][3:5], 16), int(c["hex"][5:7], 16)
            sd.rectangle([x, 0, min(sw_w, x + w_px), 98], fill=(r, g, b))
            sd.text((i * label_step + 10, 108), f"{c['hex'].upper()} ({c['percent']}%)", fill=(245, 240, 230))
            x = min(sw_w, x + w_px)
        pal_path = out_dir / "palette.png"
        sw.save(pal_path)

        # Build chronological visual color barcode (`barcode.png`) showing lighting & act arc at a glance
        bc_w, bc_h = 900, 120
        bc = Image.new("RGB", (bc_w, bc_h), (18, 22, 26))
        n_tiles = max(1, len(small_tiles))
        for i, tile in enumerate(small_tiles):
            x0 = int(round(i * bc_w / n_tiles))
            x1 = max(x0 + 1, int(round((i + 1) * bc_w / n_tiles)))
            col_strip = tile.resize((max(1, x1 - x0), bc_h), Image.Resampling.BILINEAR)
            bc.paste(col_strip, (x0, 0))
        barcode_path = out_dir / "barcode.png"
        bc.save(barcode_path)

        avg_lum = round(sum(lum_vals) / len(lum_vals), 2)
        avg_sat = round(sum(sat_vals) / len(sat_vals), 2)
        avg_warm = round(sum(warm_vals) / len(warm_vals), 2)
        palette_data = {
            "dominant_colors": colors,
            "palette_image": str(pal_path),
            "barcode_image": str(barcode_path),
            "avg_brightness": avg_lum,
            "avg_saturation": avg_sat,
            "mood_lighting": "bright / airy" if avg_lum >= 0.62 else "balanced natural" if avg_lum >= 0.38 else "dark / moody",
            "mood_color_temp": "warm" if avg_warm > 0.05 else "cool" if avg_warm < -0.05 else "neutral",
        }

        # 2. Build crisp timestamped contact sheets (aspect-aware tile height = zero wasted dark bars)
        sample_im = Image.open(frame_entries[0]["path"])
        sample_ratio = sample_im.height / max(1, sample_im.width)
        tile_w = 400
        inner_h = int(round((tile_w - 12) * min(1.85, max(0.50, sample_ratio))))
        tile_h = inner_h + 36
        cols = 3
        for s_idx in range(0, len(frame_entries), per_sheet):
            chunk = frame_entries[s_idx : s_idx + per_sheet]
            rows = math.ceil(len(chunk) / cols)
            sheet = Image.new("RGB", (cols * tile_w, rows * tile_h), (20, 30, 24))
            draw = ImageDraw.Draw(sheet)
            for i, fe in enumerate(chunk):
                im = Image.open(fe["path"]).convert("RGB")
                im.thumbnail((tile_w - 12, inner_h), Image.Resampling.BILINEAR)
                cx = (i % cols) * tile_w + (tile_w - im.width) // 2
                cy = (i // cols) * tile_h + 28 + (inner_h - im.height) // 2
                sheet.paste(im, (cx, cy))
                bx = (i % cols) * tile_w + 8
                by = (i // cols) * tile_h + 6
                label = f"{fmt_ts(fe['time'], ms=True)}  ·  {fe['label']}"
                draw.rectangle([bx - 2, by - 1, bx + len(label) * 7 + 8, by + 16], fill=(12, 22, 16))
                draw.text((bx + 3, by + 2), label, fill=(248, 240, 212))
            sp = out_dir / f"sheet_{(s_idx // per_sheet) + 1:02d}.jpg"
            sheet.save(sp, "JPEG", quality=88)
            sheets.append(str(sp))
    return sheets, palette_data


def build_aligned_timeline(shots: list[dict], cues: list[dict], frames: list[dict]) -> list[dict]:
    timeline = []
    for s in shots[:40]:
        spoken = " ".join(c["text"] for c in cues if c["start"] < s["end"] and c["end"] > s["start"]).strip()
        near_frames = [f["path"] for f in frames if s["start"] <= f["time"] <= s["end"]]
        timeline.append({
            "shot": s["shot"],
            "range": f"{fmt_ts(s['start'], ms=True)} – {fmt_ts(s['end'], ms=True)}",
            "duration_s": s["duration"],
            "spoken": spoken or None,
            "frames": near_frames[:2],
        })
    return timeline


def extract_heatmap_peaks(meta: dict, cues: list[dict], top_n: int = 5) -> dict:
    """Extract real YouTube 'Most Replayed' retention peaks aligned with spoken transcript lines."""
    hm = meta.get("heatmap") or []
    if not hm:
        return {"available": False, "points": 0, "top_peaks": []}
    # Deduplicate adjacent buckets so we report distinct replay moments
    ranked = sorted(hm, key=lambda x: float(x.get("value") or 0), reverse=True)
    peaks: list[dict] = []
    for pt in ranked:
        st = float(pt.get("start_time") or 0)
        en = float(pt.get("end_time") or st)
        val = round(float(pt.get("value") or 0) * 100, 1)
        if any(abs(st - p["start_seconds"]) < 20.0 for p in peaks):
            continue
        spoken = " ".join(c["text"] for c in cues if c["start"] < en and c["end"] > st).strip()
        peaks.append({
            "rank": len(peaks) + 1,
            "range": f"{fmt_ts(st)} – {fmt_ts(en)}",
            "start_seconds": round(st, 1),
            "end_seconds": round(en, 1),
            "replay_score_pct": val,
            "spoken": spoken[:180] or None,
        })
        if len(peaks) >= top_n:
            break
    # Generate a quick sparkline-friendly 10-bin retention curve
    bins = 10
    step = max(1, len(hm) // bins)
    curve = []
    for i in range(0, len(hm), step):
        seg = hm[i : i + step]
        if seg:
            curve.append({
                "at": fmt_ts(float(seg[0].get("start_time") or 0)),
                "pct": round(sum(float(x.get("value") or 0) for x in seg) / len(seg) * 100, 1),
            })
    return {"available": True, "points": len(hm), "top_peaks": peaks, "curve_10bin": curve[:10]}


def fetch_storyboard_frames(meta: dict, out_dir: Path, duration: float, max_frames: int = 24) -> list[dict]:
    """
    Public YouTube storyboard fallback (sb0 320x180 3x3 / sb1 160x90 5x5):
    Gives full-video visual contact sheets & color palette even when MP4 stream returns HTTP 403!
    """
    if not HAS_PIL:
        return []
    fmts = [f for f in (meta.get("formats") or []) if f.get("ext") == "mhtml" and f.get("fragments")]
    if not fmts:
        return []
    # Prefer highest-resolution storyboard (sb0 -> sb1)
    fmts.sort(key=lambda f: int(f.get("width") or 0), reverse=True)
    sb = fmts[0]
    frags = sb.get("fragments") or []
    rows = int(sb.get("rows") or 3)
    cols = int(sb.get("columns") or 3)
    tw = int(sb.get("width") or 320)
    th = int(sb.get("height") or 180)
    total_tiles = len(frags) * rows * cols
    if total_tiles <= 0:
        return []

    # Download sprite sheets in parallel (tiny public JPEGs, ~30KB each)
    def dl_frag(idx_frag: tuple[int, dict]) -> tuple[int, Path | None]:
        idx, frag = idx_frag
        u = frag.get("url")
        if not u:
            return idx, None
        fp = out_dir / f"_sb_{idx:02d}.jpg"
        try:
            req = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                fp.write_bytes(resp.read())
            return idx, fp
        except Exception:
            return idx, None

    # Sample up to 6 sprite sheets evenly across the entire video (Go HTTP/2 pool first!)
    sheet_idxs = (
        list(range(len(frags)))
        if len(frags) <= 6
        else [int(round(i * (len(frags) - 1) / 5)) for i in range(6)]
    )
    go_jobs = [
        {"id": str(i), "url": frags[i]["url"], "out": str(out_dir / f"_sb_{i:02d}.jpg")}
        for i in sheet_idxs if frags[i].get("url")
    ]
    go_res = _go_download_batch(go_jobs, out_dir, timeout_s=8, max_workers=6)
    if go_res is not None:
        fetched = {int(k): v for k, v in go_res.items()}
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            fetched = dict(pool.map(dl_frag, [(i, frags[i]) for i in sheet_idxs]))

    candidates: list[tuple[float, Image.Image]] = []
    for s_idx in sheet_idxs:
        fp = fetched.get(s_idx)
        if not fp or not fp.exists():
            continue
        try:
            grid = Image.open(fp).convert("RGB")
        except Exception:
            continue
        gw, gh = grid.size
        # Handle partial final storyboard sheets cleanly (e.g. 1–2 rows instead of full 3 rows)
        actual_cols = max(1, min(cols, round(gw / tw))) if gw >= tw * 0.8 else 1
        actual_rows = max(1, min(rows, round(gh / th))) if gh >= th * 0.8 else 1
        tile_w = gw // actual_cols
        tile_h = gh // actual_rows
        for r in range(actual_rows):
            for c in range(actual_cols):
                global_idx = s_idx * (rows * cols) + r * actual_cols + c
                t = min(max(1.0, duration), (global_idx / max(1, total_tiles - 1)) * max(1.0, duration))
                box = (c * tile_w, r * tile_h, (c + 1) * tile_w, (r + 1) * tile_h)
                tile = grid.crop(box)
                # Skip trailing solid-black padding tiles on partial YouTube sprite sheets
                stat = ImageStat.Stat(tile)
                if max(stat.mean) < 3.0 and max(stat.stddev) < 2.0:
                    continue
                candidates.append((t, tile))
        fp.unlink(missing_ok=True)

    if not candidates:
        return []
    # Pick evenly spaced tiles covering 0:00 -> end
    step_list = (
        candidates if len(candidates) <= max_frames
        else [candidates[int(round(i * (len(candidates) - 1) / max(1, max_frames - 1)))] for i in range(max_frames)]
    )
    frames: list[dict] = []
    for idx, (t, im) in enumerate(step_list, 1):
        out_fp = out_dir / f"frame_{idx:02d}.jpg"
        im.save(out_fp, "JPEG", quality=88)
        frames.append({
            "index": idx,
            "time": round(t, 2),
            "timestamp": fmt_ts(t, ms=True),
            "label": "SB",
            "path": str(out_fp),
        })
    return frames


def write_markdown_report(report: dict, path: Path) -> None:
    lines = [
        f"# Reel Lens Deep Analysis — {report.get('title') or 'Untitled'}",
        "",
        f"- **URL:** {report['url']}",
        f"- **Platform:** {report.get('platform')} | **Creator:** {report.get('creator')}",
        f"- **Duration:** {report['duration_human']} | **Views:** {report.get('views')} | **Likes:** {report.get('likes')}",
    ]
    tech = report.get("technical") or {}
    if tech:
        lines.append(f"- **Format:** {tech.get('width')}×{tech.get('height')} ({tech.get('orientation')}), {tech.get('fps')} fps, {tech.get('video_codec')} / audio={tech.get('audio_codec')}")
    sc = report.get("pacing") or {}
    if sc:
        lines += [
            "",
            "## Editing & Pacing",
            f"- **Shots detected:** {sc.get('total_shots')} ({sc.get('total_cuts')} cuts, **{sc.get('cuts_per_minute')} cuts/min**)",
            f"- **Hook speed (first 3s):** {sc.get('cuts_in_first_3s')} cuts",
            f"- **Shot length:** avg `{sc.get('avg_shot_seconds')}s` (fastest `{sc.get('fastest_shot_seconds')}s`, longest `{sc.get('longest_shot_seconds')}s`)",
        ]
    au = report.get("audio") or {}
    if au.get("present"):
        lines += [
            "",
            "## Audio & Energy",
            f"- **Loudness:** `{au.get('integrated_lufs')} LUFS` ({au.get('energy_label')}), LRA `{au.get('loudness_range_lu')} LU`, peak `{au.get('true_peak_dbfs')} dBFS`",
            f"- **Pauses / Dead Air:** {au.get('pause_count')} pauses (`{au.get('silence_seconds')}s`, `{au.get('dead_air_percent')}%`)",
        ]
    bs = report.get("beat_sync") or {}
    if bs.get("available"):
        lines += [
            "",
            "## Beat Sync & Rhythm",
            f"- **Tempo:** `{bs.get('bpm')} BPM` (pulse strength `{bs.get('pulse_strength')}`, `{bs.get('beat_count')}` beats)",
            f"- **Edit sync:** `{bs.get('sync_verdict')}` (cuts on beat: `{bs.get('cut_on_beat_ratio')}` vs chance `{bs.get('cut_on_beat_chance')}`)",
            f"- **Percussive energy ratio:** `{bs.get('percussive_energy_ratio')}`",
        ]
    hs = report.get("hook_score") or {}
    if hs.get("available"):
        lines += [
            "",
            "## Hook & Pacing Score (Pixel + Audio Measured)",
            f"- **Total:** **`{hs.get('total')} / 100`** (`hook 0–3s: {hs.get('hook_0_3s')}`, `pacing: {hs.get('pacing')}`, `audio consistency: {hs.get('audio_consistency')}`, `text/edge density: {hs.get('text_edge_density')}`)",
        ]
        for fx in hs.get("fixes") or []:
            lines.append(f"  - Fix: {fx}")
    mp = report.get("motion_profile") or {}
    if mp.get("available"):
        lines += [
            "",
            "## Motion Profile",
            f"- **Style:** {mp.get('style_hint')} (avg `{mp.get('avg_motion_score')}`, hook `{mp.get('hook_motion_score')}`, static `{mp.get('static_shot_percent')}%`, peak at `{mp.get('peak_motion_at')}`)",
        ]
        if mp.get("fade_dips"):
            dips = ", ".join(f"{fmt_ts(d['at'])} ({d['kind']})" for d in mp["fade_dips"][:8])
            lines.append(f"- **Fades / flashes:** {dips}")
    pa = report.get("visual_palette") or {}
    if pa.get("dominant_colors"):
        swatches = ", ".join(f"`{c['hex'].upper()}` ({c['percent']}%)" for c in pa["dominant_colors"])
        lines += [
            "",
            "## Visual Mood & Color Palette",
            f"- **Lighting:** {pa.get('mood_lighting')} (brightness `{pa.get('avg_brightness')}`, saturation `{pa.get('avg_saturation')}`)",
            f"- **Color temp:** {pa.get('mood_color_temp')}",
            f"- **Palette:** {swatches}",
        ]
        if pa.get("barcode_image"):
            lines.append(f"- **Color barcode:** `{pa['barcode_image']}`")
    sa = report.get("script_analysis") or {}
    if sa.get("word_count"):
        kws = ", ".join(f"{k['word']} ({k['count']})" for k in sa.get("top_keywords", [])[:8])
        lines += [
            "",
            "## Script & Retention Signals",
            f"- **Words:** {sa.get('word_count')} (**{sa.get('words_per_minute')} WPM** — {sa.get('pacing_label')})",
            f"- **Hook (0–5s):** {sa.get('hook_0_to_5s') or '—'}",
            f"- **CTA cues:** {', '.join(sa.get('cta_signals') or []) or 'none detected'}",
            f"- **Top keywords:** {kws or '—'}",
        ]
    tl = report.get("timeline") or []
    if tl:
        lines += ["", "## Shot-by-Shot Timeline"]
        for row in tl[:28]:
            sp = f" — “{row['spoken'][:140]}”" if row.get("spoken") else ""
            lines.append(f"- **Shot {row['shot']:02d}** `{row['range']}` ({row['duration_s']}s){sp}")
    hm = report.get("retention_heatmap") or {}
    if hm.get("available") and hm.get("top_peaks"):
        lines += ["", "## Most Replayed Retention Peaks (Real Viewer Data)"]
        for pk in hm["top_peaks"]:
            sp = f" — “{pk['spoken'][:130]}”" if pk.get("spoken") else ""
            lines.append(f"- **#{pk['rank']}** `{pk['range']}` (**{pk['replay_score_pct']}%** replay peak){sp}")
    if report.get("contact_sheets"):
        src_note = " (from public YouTube storyboard sprites)" if report.get("frame_source") == "storyboard" else ""
        lines += ["", f"## Visual Contact Sheets{src_note}"] + [f"- `{s}`" for s in report["contact_sheets"]]
    tel = report.get("engine_telemetry") or {}
    if tel:
        lines += [
            "",
            "## Polyglot Engine Telemetry",
            f"- **DSP Kernel:** `{tel.get('dsp_backend')}` (`{tel.get('dsp_ms')} ms`)",
            f"- **UI Builder:** `{tel.get('ui_builder')}`" + (f" → `{report.get('dashboard_html')}`" if report.get("dashboard_html") else ""),
            f"- **Total runtime:** `{tel.get('total_ms')} ms`",
        ]
    if report.get("warnings"):
        lines += ["", "## Warnings"] + [f"- {w}" for w in report["warnings"]]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description="Deep full-video analyzer for YouTube, Shorts & public Instagram Reels.")
    ap.add_argument("url", help="YouTube/Instagram Reel URL OR path to a local video file (.mp4/.mov/.webm)")
    ap.add_argument("--out-dir", default="/tmp/reel-lens-out", help="Output directory")
    ap.add_argument("--max-frames", type=int, default=24, help="Max timestamped frames across the entire video (up to 36)")
    ap.add_argument("--scene-threshold", type=float, default=0.16, help="ffmpeg RGB scene score threshold (0.08–0.35; lower = more cuts)")
    ap.add_argument("--lang", default="en,ta", help="Comma-separated subtitle language prefixes")
    ap.add_argument("--no-video", action="store_true", help="Metadata + transcript only (fast mode)")
    ap.add_argument("--keep-video", action="store_true", help="Keep downloaded video file")
    ap.add_argument("--fresh", action="store_true", help="Bypass 24h local URL cache")
    args = ap.parse_args()
    t0 = time.perf_counter()

    # Support direct local video files (for downloaded/private Reels!) with the exact same pipeline
    local_input = Path(args.url).expanduser()
    is_local = local_input.exists() and local_input.is_file()
    url = str(local_input.resolve()) if is_local else None
    if not is_local:
        try:
            url = validate_url(args.url)
        except ValueError as e:
            print(json.dumps({"ok": False, "error": str(e)}, indent=2))
            return 2

    for tool in (("ffmpeg", "ffprobe") if is_local else ("yt-dlp", "ffmpeg", "ffprobe")):
        if not shutil.which(tool):
            print(json.dumps({"ok": False, "error": f"Required tool `{tool}` not found in PATH"}, indent=2))
            return 2

    out_dir = Path(args.out_dir).expanduser().resolve()
    cache_key = hashlib.sha1(f"v60|{url}|{args.max_frames}|{args.scene_threshold}|{args.lang}|{args.no_video}".encode()).hexdigest()[:16]
    cache_dir = Path.home() / ".cache" / "reel-lens" / cache_key
    if not args.fresh and (cache_dir / "report.json").exists():
        age_s = time.time() - (cache_dir / "report.json").stat().st_mtime
        if age_s < 86400:
            if out_dir.exists():
                shutil.rmtree(out_dir)
            shutil.copytree(cache_dir, out_dir)
            cached = json.loads((out_dir / "report.json").read_text(encoding="utf-8"))
            cached_sheets = sorted(str(p) for p in out_dir.glob("sheet_*.jpg"))
            cached_palette = str(out_dir / "palette.png") if (out_dir / "palette.png").exists() else None
            cached_barcode = str(out_dir / "barcode.png") if (out_dir / "barcode.png").exists() else None
            cached_dash = str(out_dir / "dashboard.html") if (out_dir / "dashboard.html").exists() else None
            hm_cached = cached.get("retention_heatmap") or {}
            print(json.dumps({
                "ok": True,
                "version": VERSION,
                "cached": True,
                "elapsed_ms": int((time.perf_counter() - t0) * 1000),
                "dsp_backend": (cached.get("engine_telemetry") or {}).get("dsp_backend"),
                "dashboard_html": cached_dash,
                "frame_source": cached.get("frame_source"),
                "heatmap_peaks": len(hm_cached.get("top_peaks") or []),
                "report_json": str(out_dir / "report.json"),
                "report_md": str(out_dir / "report.md"),
                "transcript_txt": str(out_dir / "transcript.txt") if (out_dir / "transcript.txt").exists() else None,
                "thumbnail": str(out_dir / "thumbnail.jpg") if (out_dir / "thumbnail.jpg").exists() else None,
                "title": cached.get("title"),
                "platform": cached.get("platform"),
                "duration": cached.get("duration_human"),
                "wpm": (cached.get("script_analysis") or {}).get("words_per_minute"),
                "shots_detected": (cached.get("pacing") or {}).get("total_shots", 0),
                "cuts_per_minute": (cached.get("pacing") or {}).get("cuts_per_minute", 0),
                "lufs": (cached.get("audio") or {}).get("integrated_lufs"),
                "dead_air_percent": (cached.get("audio") or {}).get("dead_air_percent"),
                "bpm": (cached.get("beat_sync") or {}).get("bpm"),
                "hook_score": (cached.get("hook_score") or {}).get("total"),
                "frames_count": len(cached.get("frames") or []),
                "frames_deduped": cached.get("frames_deduped", 0),
                "contact_sheets": cached_sheets,
                "palette_image": cached_palette,
                "barcode_image": cached_barcode,
                "warnings": cached.get("warnings") or [],
            }, ensure_ascii=False, indent=2))
            return 0

    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    # Optional JS runtime for newer YouTube extraction reliability
    js_flags: list[str] = []
    for candidate in (shutil.which("deno"), shutil.which("node"), str(Path.home() / ".local" / "node" / "bin" / "node")):
        if candidate and Path(candidate).exists():
            rt = "deno" if "deno" in Path(candidate).name else "node"
            js_flags = ["--js-runtimes", f"{rt}:{candidate}"]
            break
    warnings: list[str] = []

    if is_local:
        meta = {"webpage_url": url, "extractor_key": "LocalFile", "title": local_input.stem, "uploader": "local"}
        duration = 0.0
        cues = []
        transcript_source = None
        thumbnail_path = None
        tech = probe_media(local_input)
        duration = tech.get("duration_seconds") or 0.0
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            f_sc = pool.submit(detect_scenes, local_input, duration, args.scene_threshold)
            f_au = pool.submit(analyze_audio, local_input, duration, bool(tech.get("has_audio")))
            pacing, audio = f_sc.result(), f_au.result()
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            f_bs = pool.submit(analyze_beat_sync, local_input, pacing.get("cut_timestamps", []), duration, bool(tech.get("has_audio")))
            f_mh = pool.submit(analyze_motion_and_hook_score, local_input, duration, bool(tech.get("has_audio")), pacing)
            beat_sync = f_bs.result()
            hook_score, motion_profile = f_mh.result()
        max_f = max(4, min(36, args.max_frames))
        picks = select_timestamps(duration, pacing.get("shots", []), max_f)
        raw_frames = _go_grab_frames(local_input, picks, out_dir, max_workers=min(8, os.cpu_count() or 4))
        if raw_frames is None:
            def grab_local(item: tuple[int, tuple[float, str]]) -> dict | None:
                idx, (t, tag) = item
                fp = out_dir / f"frame_{idx:02d}.jpg"
                r = run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", str(local_input), "-frames:v", "1", "-q:v", "3", "-vf", "scale='min(720,iw)':-2", str(fp)], timeout=45)
                return {"index": idx, "time": t, "timestamp": fmt_ts(t, ms=True), "label": tag, "path": str(fp)} if r.returncode == 0 and fp.exists() else None
            with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, os.cpu_count() or 4)) as pool:
                raw_frames = [f for f in pool.map(grab_local, enumerate(picks, 1)) if f is not None]
        frames, frames_deduped = dedup_and_filter_frames(raw_frames)
        sheets, palette = analyze_palette_and_build_sheets(frames, out_dir, per_sheet=12)
        frame_source = "video" if frames else None
        video_file = local_input
        heatmap = {"available": False, "points": 0, "top_peaks": []}
        script_stats = analyze_transcript(cues, duration)
        timeline = build_aligned_timeline(pacing.get("shots", []), cues, frames)
        warnings = []
    else:
        frame_source = None
        # 1. Single fast parallel launch: fetch metadata + captions + thumbnail together (cuts 2 full yt-dlp handshakes!)
        lang_exact = ",".join(
            f"{l.strip()}-orig,{l.strip()}" for l in args.lang.split(",") if l.strip()
        ) or "en-orig,en"
        common_flags = [
            "--no-warnings", "--no-playlist", "--no-progress", "--no-color",
            "--socket-timeout", "8", "--retries", "1",
            "--extractor-args", "youtube:skip=translated_subs",
            *js_flags,
        ]

        def fetch_meta_subs_thumb() -> subprocess.CompletedProcess[str]:
            return run([
                "yt-dlp", *common_flags, "--ignore-errors",
                "--skip-download",
                "--write-info-json",
                "--write-sub", "--write-auto-sub",
                "--sub-langs", lang_exact,
                "--sub-format", "vtt",
                "--write-thumbnail", "--convert-thumbnails", "jpg",
                "-o", str(out_dir / "media.%(ext)s"),
                url,
            ], timeout=60)

        def fetch_video() -> subprocess.CompletedProcess[str] | None:
            if args.no_video:
                return None
            fmt_sel = "bv*[height<=480][ext=mp4]+ba[ext=m4a][abr<=64]/bv*[height<=360][ext=mp4]+ba[ext=m4a]/b[height<=480][ext=mp4]/b[height<=480]/b"
            return run([
                "yt-dlp", *common_flags,
                "--concurrent-fragments", "4",
                "--fragment-retries", "1",
                "-f", fmt_sel,
                "--max-filesize", "160M",
                "--merge-output-format", "mp4",
                "-o", str(out_dir / "video.%(ext)s"),
                url,
            ], timeout=180)

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            f_meta = pool.submit(fetch_meta_subs_thumb)
            f_vid = pool.submit(fetch_video)
            meta_res = f_meta.result()
            dl_res = f_vid.result()

        info_files = sorted(Path(p) for p in glob.glob(str(out_dir / "media*.info.json")))
        if not info_files:
            err = (meta_res.stderr or meta_res.stdout or "yt-dlp failed").strip()
            hint = None
            if any(k in err.lower() for k in ("login", "sign in", "private", "cookies", "challenge", "captcha")):
                hint = (
                    "This link requires login, is private, or triggered a platform verification check. "
                    "Reel Lens does not bypass logins or bot checks — download and upload the video clip directly instead."
                )
            print(json.dumps({"ok": False, "error": err[:600], "hint": hint}, indent=2))
            return 1

        meta = json.loads(info_files[0].read_text(encoding="utf-8", errors="replace"))
        duration = float(meta.get("duration") or 0)

        vtt_files = sorted(Path(p) for p in glob.glob(str(out_dir / "media*.vtt")))
        if not vtt_files and meta_res.stderr and "subtitle" in meta_res.stderr.lower():
            warnings.append(f"captions: {meta_res.stderr.strip()[:220]}")
        cues = []
        transcript_source = None
        if vtt_files:
            vtt_files.sort(key=lambda p: (".en-orig" not in p.name and ".en" not in p.name, p.name))
            cues = clean_vtt(vtt_files[0])
            transcript_source = vtt_files[0].name
            (out_dir / "transcript.txt").write_text(
                "\n".join(f"[{c['time']}] {c['text']}" for c in cues) + "\n", encoding="utf-8"
            )

        thumbs = sorted(Path(p) for p in glob.glob(str(out_dir / "media*.jpg")))
        thumbnail_path = None
        if thumbs:
            dst = out_dir / "thumbnail.jpg"
            shutil.copy2(thumbs[0], dst)
            thumbnail_path = str(dst)

        tech, pacing, audio, palette, frames, sheets, video_file = {}, {}, {}, {}, [], [], None
        beat_sync, hook_score, motion_profile = {"available": False}, {"available": False}, {"available": False}
        frames_deduped = 0

        if not args.no_video and dl_res is not None:
            vids = sorted(Path(p) for p in glob.glob(str(out_dir / "video.*")) if not p.endswith(".part"))
            if not vids and dl_res.stderr:
                warnings.append(f"video: {dl_res.stderr.strip()[:300]}")
            if dl_res.returncode == 0 and vids:
                video_file = vids[0]
                tech = probe_media(video_file)
                if tech.get("duration_seconds"):
                    duration = tech["duration_seconds"]
                with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                    f_sc = pool.submit(detect_scenes, video_file, duration, args.scene_threshold)
                    f_au = pool.submit(analyze_audio, video_file, duration, bool(tech.get("has_audio")))
                    pacing = f_sc.result()
                    audio = f_au.result()
                with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                    f_bs = pool.submit(analyze_beat_sync, video_file, pacing.get("cut_timestamps", []), duration, bool(tech.get("has_audio")))
                    f_mh = pool.submit(analyze_motion_and_hook_score, video_file, duration, bool(tech.get("has_audio")), pacing)
                    beat_sync = f_bs.result()
                    hook_score, motion_profile = f_mh.result()
                max_f = max(4, min(36, args.max_frames))
                picks = select_timestamps(duration, pacing.get("shots", []), max_f)
                raw_frames = _go_grab_frames(video_file, picks, out_dir, max_workers=min(8, os.cpu_count() or 4))
                if raw_frames is None:
                    def grab_frame(item: tuple[int, tuple[float, str]]) -> dict | None:
                        idx, (t, tag) = item
                        fp = out_dir / f"frame_{idx:02d}.jpg"
                        r = run([
                            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                            "-ss", f"{t:.2f}", "-i", str(video_file),
                            "-frames:v", "1", "-q:v", "3",
                            "-vf", "scale='min(720,iw)':-2", str(fp),
                        ], timeout=45)
                        if r.returncode == 0 and fp.exists():
                            return {"index": idx, "time": t, "timestamp": fmt_ts(t, ms=True), "label": tag, "path": str(fp)}
                        return None

                    with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, os.cpu_count() or 4)) as pool:
                        res_frames = list(pool.map(grab_frame, enumerate(picks, 1)))
                    raw_frames = [f for f in res_frames if f is not None]
                frames, frames_deduped = dedup_and_filter_frames(raw_frames)
                sheets, palette = analyze_palette_and_build_sheets(frames, out_dir, per_sheet=12)
                frame_source = "video" if frames else None
                if not args.keep_video:
                    video_file.unlink(missing_ok=True)
                    video_file = None

        # Smart public storyboard fallback (sees 0:00 -> end even when MP4 stream returns HTTP 403!)
        if not args.no_video and not frames:
            sb_frames = fetch_storyboard_frames(meta, out_dir, duration, max_frames=max(4, min(36, args.max_frames)))
            if sb_frames:
                frames, frames_deduped = dedup_and_filter_frames(sb_frames)
                sheets, palette = analyze_palette_and_build_sheets(frames, out_dir, per_sheet=12)
                frame_source = "storyboard"

        heatmap = extract_heatmap_peaks(meta, cues, top_n=5)
        script_stats = analyze_transcript(cues, duration)
        timeline = build_aligned_timeline(pacing.get("shots", []), cues, frames)

    views = meta.get("view_count")
    likes = meta.get("like_count")
    like_rate = round((likes / views) * 100, 2) if views and likes else None

    # Propagate C11-measured audio bands, ZCR, and sharpness into audio / palette summaries
    if motion_profile.get("audio_band_ratios") and audio.get("present"):
        audio["band_ratios"] = motion_profile["audio_band_ratios"]
        audio["zcr"] = motion_profile.get("audio_zcr")
    if motion_profile.get("avg_sharpness") is not None and palette:
        palette["avg_sharpness"] = motion_profile["avg_sharpness"]

    total_ms = int((time.perf_counter() - t0) * 1000)
    effective_dsp = motion_profile.get("dsp_backend") or _DSP_BACKEND
    report = {
        "ok": True,
        "version": VERSION,
        "engine_telemetry": {
            "dsp_backend": effective_dsp,
            "c11_inproc": "active" if _C_DSP is not None else "fallback",
            "go_io": _GO_IO_USED,
            "io_ms": _LAST_IO_MS,
            "dsp_ms": motion_profile.get("dsp_ms"),
            "total_ms": total_ms,
            "ffmpeg_decode": True,
            "ui_builder": "pending",
        },
        "url": meta.get("webpage_url") or url,
        "frame_source": frame_source,
        "retention_heatmap": heatmap,
        "hook_score": hook_score,
        "beat_sync": beat_sync,
        "motion_profile": motion_profile,
        "frames_deduped": frames_deduped,
        "thumbnail": thumbnail_path,
        "transcript_txt": str(out_dir / "transcript.txt") if cues else None,
        "platform": meta.get("extractor_key") or meta.get("extractor"),
        "title": meta.get("title"),
        "creator": meta.get("uploader") or meta.get("channel") or meta.get("uploader_id"),
        "duration_seconds": duration,
        "duration_human": fmt_ts(duration),
        "upload_date": meta.get("upload_date"),
        "views": views,
        "likes": likes,
        "comments": meta.get("comment_count"),
        "like_to_view_percent": like_rate,
        "tags": (meta.get("tags") or [])[:25],
        "chapters": meta.get("chapters") or [],
        "description": (meta.get("description") or "")[:2500],
        "technical": tech,
        "pacing": pacing,
        "audio": audio,
        "visual_palette": palette,
        "transcript_source": transcript_source,
        "script_analysis": script_stats,
        "transcript_lines": len(cues),
        "transcript": cues[:400],
        "timeline": timeline,
        "frames": frames,
        "contact_sheets": sheets,
        "video_kept": str(video_file) if video_file else None,
        "warnings": warnings,
        "out_dir": str(out_dir),
    }
    # Populate ui_builder before rendering dashboard.html so telemetry matches inside the HTML report
    node_bin = _find_node()
    if node_bin:
        try:
            nv = run([node_bin, "--version"], timeout=5)
            report["engine_telemetry"]["ui_builder"] = f"node-{nv.stdout.strip()}" if nv.returncode == 0 else "node"
        except Exception:
            report["engine_telemetry"]["ui_builder"] = "node"
    report_path = out_dir / "report.json"
    md_path = out_dir / "report.md"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    dash_path, ui_ver = _build_dashboard(report_path, out_dir)
    if dash_path:
        report["dashboard_html"] = dash_path
        report["engine_telemetry"]["ui_builder"] = ui_ver
        report["engine_telemetry"]["total_ms"] = int((time.perf_counter() - t0) * 1000)
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        report["engine_telemetry"]["ui_builder"] = "none"
    write_markdown_report(report, md_path)

    # Save to 24h local cache so repeat lookups finish in <10ms
    try:
        if cache_dir.exists():
            shutil.rmtree(cache_dir)
        cache_dir.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(out_dir, cache_dir, ignore=shutil.ignore_patterns("video.*", "media*.info.json", "media*.vtt"))
    except OSError:
        pass

    print(json.dumps({
        "ok": True,
        "version": VERSION,
        "cached": False,
        "elapsed_ms": int((time.perf_counter() - t0) * 1000),
        "dsp_backend": effective_dsp,
        "c11_inproc": "active" if _C_DSP is not None else "fallback",
        "go_io": _GO_IO_USED,
        "io_ms": _LAST_IO_MS,
        "dsp_ms": motion_profile.get("dsp_ms"),
        "ui_builder": ui_ver,
        "dashboard_html": dash_path,
        "frame_source": frame_source,
        "heatmap_peaks": len(heatmap.get("top_peaks") or []),
        "report_json": str(report_path),
        "report_md": str(md_path),
        "transcript_txt": report["transcript_txt"],
        "thumbnail": thumbnail_path,
        "title": report["title"],
        "platform": report["platform"],
        "duration": report["duration_human"],
        "shots_detected": pacing.get("total_shots", 0),
        "cuts_per_minute": pacing.get("cuts_per_minute", 0),
        "lufs": audio.get("integrated_lufs"),
        "dead_air_percent": audio.get("dead_air_percent"),
        "bpm": beat_sync.get("bpm"),
        "hook_score": hook_score.get("total"),
        "wpm": script_stats.get("words_per_minute"),
        "frames_count": len(frames),
        "frames_deduped": frames_deduped,
        "contact_sheets": sheets,
        "palette_image": palette.get("palette_image"),
        "barcode_image": palette.get("barcode_image"),
        "warnings": warnings,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
