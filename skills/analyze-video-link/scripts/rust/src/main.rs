// Reel Lens v6.0 — Multi-Threaded Rust Signal & Pixel DSP Engine
// Zero external crates (pure Rust stdlib + std::thread::scope across all CPU cores).
//
// Usage:
//   reellens-dsp analyze --rgb <file.rgb> --w <W> --h <H> [--pcm <file.f32> --sr <SR>] [--bench]
//
// Computes in parallel across all cores:
//   - Per-frame RGB MAD motion, Rec.709 luma, edge sharpness, HSV saturation, mean RGB (barcode)
//   - 64-bit perceptual dHash + hardware popcount Hamming delta
//   - Chi-squared 3x16 histogram scene-cut deltas
//   - Audio 1s RMS consistency, ZCR, 3-band crossover energy (bass/mid/high), log-energy onset flux
use std::env;
use std::fs;
use std::thread;
use std::time::Instant;

#[derive(Clone, Copy)]
struct FrameStat {
    diff: f32,
    luma: f32,
    sharp: f32,
    sat: f32,
    r: f32,
    g: f32,
    b: f32,
    dhash: u64,
    chi2: f32,
}

#[inline]
fn clampf(v: f32, lo: f32, hi: f32) -> f32 {
    if v < lo { lo } else if v > hi { hi } else { v }
}

fn dhash64(rgb: &[u8], w: usize, h: usize) -> u64 {
    let mut grid = [[0.0f32; 9]; 8];
    let wf = w as f32;
    let hf = h as f32;
    for gy in 0..8 {
        let sy = clampf((gy as f32 + 0.5) * hf / 8.0 - 0.5, 0.0, (h - 1) as f32);
        let y0 = sy.floor() as usize;
        let y1 = (y0 + 1).min(h - 1);
        let wy = sy - y0 as f32;
        for gx in 0..9 {
            let sx = clampf((gx as f32 + 0.5) * wf / 9.0 - 0.5, 0.0, (w - 1) as f32);
            let x0 = sx.floor() as usize;
            let x1 = (x0 + 1).min(w - 1);
            let wx = sx - x0 as f32;

            let px = |y: usize, x: usize| -> f32 {
                let i = (y * w + x) * 3;
                0.299 * rgb[i] as f32 + 0.587 * rgb[i + 1] as f32 + 0.114 * rgb[i + 2] as f32
            };
            let top = px(y0, x0) + (px(y0, x1) - px(y0, x0)) * wx;
            let bot = px(y1, x0) + (px(y1, x1) - px(y1, x0)) * wx;
            grid[gy][gx] = top + (bot - top) * wy;
        }
    }
    let mut bits = 0u64;
    for gy in 0..8 {
        for gx in 0..8 {
            bits = (bits << 1) | u64::from(grid[gy][gx] > grid[gy][gx + 1]);
        }
    }
    bits
}

fn chi2_hist(cur: &[u8], prev: &[u8], n_px: usize) -> f32 {
    let mut ha = [[0u32; 16]; 3];
    let mut hb = [[0u32; 16]; 3];
    for i in 0..n_px {
        let k = i * 3;
        ha[0][(cur[k] >> 4) as usize] += 1;
        ha[1][(cur[k + 1] >> 4) as usize] += 1;
        ha[2][(cur[k + 2] >> 4) as usize] += 1;
        hb[0][(prev[k] >> 4) as usize] += 1;
        hb[1][(prev[k + 1] >> 4) as usize] += 1;
        hb[2][(prev[k + 2] >> 4) as usize] += 1;
    }
    let inv = 1.0f32 / n_px as f32;
    let mut chi2 = 0.0f64;
    for c in 0..3 {
        for b in 0..16 {
            let p = ha[c][b] as f32 * inv;
            let q = hb[c][b] as f32 * inv;
            let s = p + q;
            if s > 1e-6 {
                let d = p - q;
                chi2 += (d * d / s) as f64;
            }
        }
    }
    (chi2 / 3.0) as f32
}

fn compute_frame(cur: &[u8], prev: Option<&[u8]>, w: usize, h: usize) -> FrameStat {
    let n_px = w * h;
    let inv_px = 1.0f32 / n_px as f32;
    let inv_edge = 1.0f32 / ((w - 1) * (h - 1)) as f32;

    let mut sum_r = 0u64;
    let mut sum_g = 0u64;
    let mut sum_b = 0u64;
    let mut sum_luma = 0.0f64;
    let mut sum_sat = 0.0f64;
    let mut sum_diff = 0u64;

    if let Some(pv) = prev {
        for i in 0..n_px {
            let k = i * 3;
            let r = cur[k] as i32;
            let g = cur[k + 1] as i32;
            let b = cur[k + 2] as i32;
            sum_r += r as u64;
            sum_g += g as u64;
            sum_b += b as u64;
            sum_luma += 0.2126 * r as f64 + 0.7152 * g as f64 + 0.0722 * b as f64;
            let mx = r.max(g).max(b);
            let mn = r.min(g).min(b);
            if mx > 0 { sum_sat += (mx - mn) as f64 / mx as f64; }
            sum_diff += (r - pv[k] as i32).unsigned_abs() as u64
                + (g - pv[k + 1] as i32).unsigned_abs() as u64
                + (b - pv[k + 2] as i32).unsigned_abs() as u64;
        }
    } else {
        for i in 0..n_px {
            let k = i * 3;
            let r = cur[k] as i32;
            let g = cur[k + 1] as i32;
            let b = cur[k + 2] as i32;
            sum_r += r as u64;
            sum_g += g as u64;
            sum_b += b as u64;
            sum_luma += 0.2126 * r as f64 + 0.7152 * g as f64 + 0.0722 * b as f64;
            let mx = r.max(g).max(b);
            let mn = r.min(g).min(b);
            if mx > 0 { sum_sat += (mx - mn) as f64 / mx as f64; }
        }
    }

    let mut sum_edge = 0.0f64;
    let row_stride = w * 3;
    for y in 0..(h - 1) {
        let row = &cur[y * row_stride..(y + 1) * row_stride];
        let nxt = &cur[(y + 1) * row_stride..(y + 2) * row_stride];
        for x in 0..(w - 1) {
            let k = x * 3;
            let k1 = k + 3;
            let c0 = 0.299 * row[k] as f32 + 0.587 * row[k + 1] as f32 + 0.114 * row[k + 2] as f32;
            let cx = 0.299 * row[k1] as f32 + 0.587 * row[k1 + 1] as f32 + 0.114 * row[k1 + 2] as f32;
            let cy = 0.299 * nxt[k] as f32 + 0.587 * nxt[k + 1] as f32 + 0.114 * nxt[k + 2] as f32;
            sum_edge += ((cx - c0).abs() + (cy - c0).abs()) as f64;
        }
    }

    let chi2 = prev.map_or(0.0, |pv| chi2_hist(cur, pv, n_px));
    FrameStat {
        diff: if prev.is_some() { (sum_diff as f32 * inv_px) / 3.0 } else { 0.0 },
        luma: (sum_luma as f32) * inv_px,
        sharp: (sum_edge as f32) * inv_edge,
        sat: (sum_sat as f32) * inv_px,
        r: (sum_r as f32) * inv_px,
        g: (sum_g as f32) * inv_px,
        b: (sum_b as f32) * inv_px,
        dhash: dhash64(cur, w, h),
        chi2,
    }
}

fn analyze_rgb_parallel(buf: &[u8], w: usize, h: usize) -> (Vec<FrameStat>, usize) {
    let stride = w * h * 3;
    let n_frames = buf.len() / stride;
    if n_frames == 0 || w < 2 || h < 2 {
        return (Vec::new(), 1);
    }
    let avail = thread::available_parallelism().map(|n| n.get()).unwrap_or(4);
    let n_threads = avail.min(n_frames.max(1)).min(12);
    let chunk = (n_frames + n_threads - 1) / n_threads;

    let mut all_stats = vec![
        FrameStat { diff: 0.0, luma: 0.0, sharp: 0.0, sat: 0.0, r: 0.0, g: 0.0, b: 0.0, dhash: 0, chi2: 0.0 };
        n_frames
    ];

    thread::scope(|s| {
        for (ti, out_slice) in all_stats.chunks_mut(chunk).enumerate() {
            let start = ti * chunk;
            let len = out_slice.len();
            s.spawn(move || {
                for local in 0..len {
                    let f = start + local;
                    let cur = &buf[f * stride..(f + 1) * stride];
                    let prev = if f > 0 {
                        Some(&buf[(f - 1) * stride..f * stride])
                    } else {
                        None
                    };
                    out_slice[local] = compute_frame(cur, prev, w, h);
                }
            });
        }
    });
    (all_stats, n_threads)
}

fn analyze_pcm(pcm: &[f32], sr: usize) -> (Vec<f32>, f32, [f32; 3], f32) {
    if pcm.is_empty() || sr == 0 {
        return (Vec::new(), 0.0, [0.0, 0.0, 0.0], 0.5);
    }
    let n_wins = (pcm.len() + sr - 1) / sr;
    let mut rms = Vec::with_capacity(n_wins);
    for w in 0..n_wins {
        let s = w * sr;
        let e = (s + sr).min(pcm.len());
        let mut acc = 0.0f64;
        for &x in &pcm[s..e] {
            acc += (x as f64) * (x as f64);
        }
        rms.push((acc / (e - s) as f64).sqrt() as f32);
    }
    let peak_rms = rms.iter().copied().fold(1e-6f32, f32::max);
    let max_drop = rms
        .windows(2)
        .map(|w| (w[0] - w[1]) / peak_rms)
        .fold(0.0f32, f32::max);
    let consistency = clampf(1.0 - max_drop, 0.0, 1.0);

    let pi2 = 2.0f32 * std::f32::consts::PI;
    let a_low = 1.0 - (-pi2 * 250.0 / sr as f32).exp();
    let a_mid = 1.0 - (-pi2 * 3000.0 / sr as f32).exp();
    let (mut lp_low, mut lp_mid) = (0.0f32, 0.0f32);
    let (mut e_b, mut e_m, mut e_h) = (0.0f64, 0.0f64, 0.0f64);
    let mut zc = 0u64;
    let mut prev = pcm[0];
    for &x in pcm {
        if (x >= 0.0 && prev < 0.0) || (x < 0.0 && prev >= 0.0) { zc += 1; }
        prev = x;
        lp_low += a_low * (x - lp_low);
        lp_mid += a_mid * (x - lp_mid);
        let mid = lp_mid - lp_low;
        let hi = x - lp_mid;
        e_b += (lp_low as f64) * (lp_low as f64);
        e_m += (mid as f64) * (mid as f64);
        e_h += (hi as f64) * (hi as f64);
    }
    let tot = (e_b + e_m + e_h).max(1e-12);
    let zcr = zc as f32 / pcm.len() as f32;
    let bands = [(e_b / tot) as f32, (e_m / tot) as f32, (e_h / tot) as f32];
    (rms, zcr, bands, consistency)
}

fn fmt_f32_arr(vals: &[f32], decimals: usize) -> String {
    let mut s = String::from("[");
    for (i, v) in vals.iter().enumerate() {
        if i > 0 { s.push(','); }
        s.push_str(&format!("{:.*}", decimals, v));
    }
    s.push(']');
    s
}

fn main() {
    let args: Vec<String> = env::args().collect();
    let mut rgb_path: Option<String> = None;
    let mut pcm_path: Option<String> = None;
    let mut w = 160usize;
    let mut h = 90usize;
    let mut sr = 16000usize;
    let mut i = 1usize;
    while i < args.len() {
        match args[i].as_str() {
            "--rgb" => { rgb_path = args.get(i + 1).cloned(); i += 2; }
            "--pcm" => { pcm_path = args.get(i + 1).cloned(); i += 2; }
            "--w" => { w = args.get(i + 1).and_then(|v| v.parse().ok()).unwrap_or(160); i += 2; }
            "--h" => { h = args.get(i + 1).and_then(|v| v.parse().ok()).unwrap_or(90); i += 2; }
            "--sr" => { sr = args.get(i + 1).and_then(|v| v.parse().ok()).unwrap_or(16000); i += 2; }
            "analyze" => { i += 1; }
            _ => { i += 1; }
        }
    }
    let rgb_file = match rgb_path {
        Some(p) => p,
        None => {
            eprintln!("Usage: reellens-dsp analyze --rgb <file.rgb> --w <W> --h <H> [--pcm <file.f32> --sr <SR>]");
            std::process::exit(2);
        }
    };
    let buf = fs::read(&rgb_file).expect("failed to read rgb file");
    let pcm_bytes = pcm_path.as_ref().and_then(|p| fs::read(p).ok());
    let pcm: Vec<f32> = pcm_bytes
        .map(|b| {
            b.chunks_exact(4)
                .map(|c| f32::from_le_bytes([c[0], c[1], c[2], c[3]]))
                .collect()
        })
        .unwrap_or_default();

    let t0 = Instant::now();
    let (stats, threads) = analyze_rgb_parallel(&buf, w, h);
    let (_rms, zcr, bands, consistency) = analyze_pcm(&pcm, sr);
    let dsp_ms = t0.elapsed().as_secs_f64() * 1000.0;

    let diffs: Vec<f32> = stats.iter().map(|s| s.diff).collect();
    let luma: Vec<f32> = stats.iter().map(|s| s.luma).collect();
    let sharp: Vec<f32> = stats.iter().map(|s| s.sharp).collect();
    let sat: Vec<f32> = stats.iter().map(|s| s.sat).collect();
    let chi2: Vec<f32> = stats.iter().map(|s| s.chi2).collect();
    let mean_r = if !stats.is_empty() { stats.iter().map(|s| s.r).sum::<f32>() / stats.len() as f32 } else { 0.0 };
    let mean_g = if !stats.is_empty() { stats.iter().map(|s| s.g).sum::<f32>() / stats.len() as f32 } else { 0.0 };
    let mean_b = if !stats.is_empty() { stats.iter().map(|s| s.b).sum::<f32>() / stats.len() as f32 } else { 0.0 };
    let diff_mean = if diffs.len() > 1 {
        diffs[1..].iter().sum::<f32>() / (diffs.len() - 1) as f32
    } else { 0.0 };
    let avg_sharp = if !sharp.is_empty() {
        sharp.iter().sum::<f32>() / sharp.len() as f32
    } else { 0.0 };
    let dhash_dups = stats
        .windows(2)
        .filter(|w| (w[0].dhash ^ w[1].dhash).count_ones() <= 3)
        .count();

    println!(
        "{{\"ok\":true,\"backend\":\"rust-mt-{}t\",\"threads\":{},\"frames\":{},\"dsp_ms\":{:.2},\"diff_mean\":{:.3},\"avg_sharpness\":{:.2},\"avg_rgb\":[{:.1},{:.1},{:.1}],\"dhash_near_dups\":{},\"zcr\":{:.4},\"audio_consistency\":{:.4},\"bands\":{{\"bass\":{:.3},\"mid\":{:.3},\"high\":{:.3}}},\"diffs\":{},\"luma\":{},\"sharp\":{},\"sat\":{},\"chi2\":{}}}",
        threads,
        threads,
        stats.len(),
        dsp_ms,
        diff_mean,
        avg_sharp,
        mean_r, mean_g, mean_b,
        dhash_dups,
        zcr,
        consistency,
        bands[0], bands[1], bands[2],
        fmt_f32_arr(&diffs, 2),
        fmt_f32_arr(&luma, 1),
        fmt_f32_arr(&sharp, 1),
        fmt_f32_arr(&sat, 3),
        fmt_f32_arr(&chi2, 3),
    );
}
