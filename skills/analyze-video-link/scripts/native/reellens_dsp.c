/*
 * Reel Lens v5.0 — Native C11 Video & Audio DSP Kernel
 * Compiled with `gcc -O3 -fPIC -shared -lm` -> `libreellens_dsp.so`
 *
 * Zero external dependencies. Called by `analyze_link.py` via ctypes for
 * blazing-fast single-pass pixel stats, Sobel edge/sharpness scoring,
 * chi-squared color-histogram scene delta, 64-bit perceptual dHash,
 * 3-band biquad audio spectrum (bass/mid/high), ZCR, onset envelope, and BPM.
 */
#include <stdint.h>
#include <stdlib.h>
#include <math.h>
#include <string.h>

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

static inline float clampf(float v, float lo, float hi) {
    return v < lo ? lo : (v > hi ? hi : v);
}

/* Single-pass per-frame RGB analysis:
 *   out_diffs[i] : mean absolute RGB diff vs previous frame (out_diffs[0] = 0)
 *   out_luma[i]  : mean perceived luminance (0..255, Rec.709)
 *   out_sharp[i] : mean edge-gradient magnitude (Sobel-like proxy for sharpness & text overlays)
 *   out_sat[i]   : mean HSV saturation (0..1)
 *   out_r/g/b[i] : mean RGB color (0..255) for chronological color barcode
 */
void rl_rgb_stats(
    const uint8_t *buf,
    int n_frames,
    int w,
    int h,
    float *out_diffs,
    float *out_luma,
    float *out_sharp,
    float *out_sat,
    float *out_r,
    float *out_g,
    float *out_b
) {
    const int n_px = w * h;
    const size_t stride = (size_t)n_px * 3u;
    if (n_frames <= 0 || w < 2 || h < 2) return;

    const float inv_px = 1.0f / (float)n_px;
    const float inv_edge = 1.0f / (float)((w - 1) * (h - 1));

    for (int f = 0; f < n_frames; f++) {
        const uint8_t *cur = buf + (size_t)f * stride;
        const uint8_t *prev = (f > 0) ? (cur - stride) : NULL;

        double sum_r = 0.0, sum_g = 0.0, sum_b = 0.0;
        double sum_luma = 0.0, sum_sat = 0.0, sum_diff = 0.0;

        for (int i = 0; i < n_px; i++) {
            int r = cur[i * 3];
            int g = cur[i * 3 + 1];
            int b = cur[i * 3 + 2];
            sum_r += r;
            sum_g += g;
            sum_b += b;
            sum_luma += 0.2126 * r + 0.7152 * g + 0.0722 * b;

            int mx = r > g ? (r > b ? r : b) : (g > b ? g : b);
            int mn = r < g ? (r < b ? r : b) : (g < b ? g : b);
            if (mx > 0) sum_sat += (double)(mx - mn) / (double)mx;

            if (prev) {
                int dr = r - (int)prev[i * 3];
                int dg = g - (int)prev[i * 3 + 1];
                int db = b - (int)prev[i * 3 + 2];
                sum_diff += (dr < 0 ? -dr : dr) + (dg < 0 ? -dg : dg) + (db < 0 ? -db : db);
            }
        }

        double sum_edge = 0.0;
        for (int y = 0; y < h - 1; y++) {
            const uint8_t *row = cur + (size_t)y * (size_t)w * 3u;
            const uint8_t *nxt = row + (size_t)w * 3u;
            for (int x = 0; x < w - 1; x++) {
                float c0 = 0.299f * row[x * 3] + 0.587f * row[x * 3 + 1] + 0.114f * row[x * 3 + 2];
                float cx = 0.299f * row[(x + 1) * 3] + 0.587f * row[(x + 1) * 3 + 1] + 0.114f * row[(x + 1) * 3 + 2];
                float cy = 0.299f * nxt[x * 3] + 0.587f * nxt[x * 3 + 1] + 0.114f * nxt[x * 3 + 2];
                sum_edge += fabsf(cx - c0) + fabsf(cy - c0);
            }
        }

        out_r[f] = (float)(sum_r * inv_px);
        out_g[f] = (float)(sum_g * inv_px);
        out_b[f] = (float)(sum_b * inv_px);
        out_luma[f] = (float)(sum_luma * inv_px);
        out_sat[f] = (float)(sum_sat * inv_px);
        out_sharp[f] = (float)(sum_edge * inv_edge);
        out_diffs[f] = prev ? (float)(sum_diff * inv_px / 3.0) : 0.0f;
    }
}

/* 64-bit perceptual difference hash (9x8 bilinear grayscale horizontal gradients). */
uint64_t rl_dhash64(const uint8_t *rgb, int w, int h) {
    float grid[8][9];
    for (int gy = 0; gy < 8; gy++) {
        float sy = ((float)gy + 0.5f) * (float)h / 8.0f - 0.5f;
        int y0 = (int)floorf(sy);
        if (y0 < 0) y0 = 0;
        int y1 = y0 + 1 < h ? y0 + 1 : h - 1;
        float wy = clampf(sy - (float)y0, 0.0f, 1.0f);
        for (int gx = 0; gx < 9; gx++) {
            float sx = ((float)gx + 0.5f) * (float)w / 9.0f - 0.5f;
            int x0 = (int)floorf(sx);
            if (x0 < 0) x0 = 0;
            int x1 = x0 + 1 < w ? x0 + 1 : w - 1;
            float wx = clampf(sx - (float)x0, 0.0f, 1.0f);

            const uint8_t *p00 = rgb + ((size_t)y0 * w + x0) * 3u;
            const uint8_t *p01 = rgb + ((size_t)y0 * w + x1) * 3u;
            const uint8_t *p10 = rgb + ((size_t)y1 * w + x0) * 3u;
            const uint8_t *p11 = rgb + ((size_t)y1 * w + x1) * 3u;

            float v00 = 0.299f * p00[0] + 0.587f * p00[1] + 0.114f * p00[2];
            float v01 = 0.299f * p01[0] + 0.587f * p01[1] + 0.114f * p01[2];
            float v10 = 0.299f * p10[0] + 0.587f * p10[1] + 0.114f * p10[2];
            float v11 = 0.299f * p11[0] + 0.587f * p11[1] + 0.114f * p11[2];
            float top = v00 + (v01 - v00) * wx;
            float bot = v10 + (v11 - v10) * wx;
            grid[gy][gx] = top + (bot - top) * wy;
        }
    }
    uint64_t bits = 0;
    for (int gy = 0; gy < 8; gy++) {
        for (int gx = 0; gx < 8; gx++) {
            bits = (bits << 1) | (grid[gy][gx] > grid[gy][gx + 1] ? 1ULL : 0ULL);
        }
    }
    return bits;
}

int rl_hamming64(uint64_t a, uint64_t b) {
    return __builtin_popcountll(a ^ b);
}

/* Chi-squared 3-channel 16-bin histogram distance (0..2 normalized) — robust for graded scene cuts. */
float rl_chi2_hist_delta(const uint8_t *a, const uint8_t *b, int w, int h) {
    const int n_px = w * h;
    if (n_px <= 0) return 0.0f;
    float ha[3][16];
    float hb[3][16];
    memset(ha, 0, sizeof(ha));
    memset(hb, 0, sizeof(hb));
    for (int i = 0; i < n_px; i++) {
        ha[0][a[i * 3] >> 4] += 1.0f;
        ha[1][a[i * 3 + 1] >> 4] += 1.0f;
        ha[2][a[i * 3 + 2] >> 4] += 1.0f;
        hb[0][b[i * 3] >> 4] += 1.0f;
        hb[1][b[i * 3 + 1] >> 4] += 1.0f;
        hb[2][b[i * 3 + 2] >> 4] += 1.0f;
    }
    double chi2 = 0.0;
    const float inv = 1.0f / (float)n_px;
    for (int c = 0; c < 3; c++) {
        for (int bin = 0; bin < 16; bin++) {
            float p = ha[c][bin] * inv;
            float q = hb[c][bin] * inv;
            float s = p + q;
            if (s > 1e-6f) {
                float d = p - q;
                chi2 += (double)(d * d) / (double)s;
            }
        }
    }
    return (float)(chi2 / 3.0);
}

/* Single-pass PCM audio analyzer:
 *   - 1-second RMS envelope (out_rms_1s)
 *   - Zero-crossing rate (speech/sibilance vs tonal music proxy)
 *   - 3-band energy ratios via cascaded 1-pole crossover filters: bass (<250 Hz), mid (250–3000 Hz), high (>3000 Hz)
 *   - Half-wave rectified energy-flux onset envelope for fast native BPM fallback
 */
void rl_audio_features(
    const float *pcm,
    int n_samples,
    int sr,
    float *out_rms_1s,
    int n_wins,
    float *out_zcr,
    float *out_bands3,
    float *out_flux,
    int hop,
    int n_flux
) {
    if (n_samples <= 0 || sr <= 0) return;

    /* 1-second RMS windows */
    for (int w = 0; w < n_wins; w++) {
        int s = w * sr;
        int e = s + sr;
        if (e > n_samples) e = n_samples;
        double acc = 0.0;
        int cnt = e - s;
        for (int i = s; i < e; i++) {
            double v = pcm[i];
            acc += v * v;
        }
        out_rms_1s[w] = cnt > 0 ? (float)sqrt(acc / (double)cnt) : 0.0f;
    }

    /* Zero-crossing rate & 3-band crossover energy (one pass!) */
    const float a_low = 1.0f - expf(-2.0f * (float)M_PI * 250.0f / (float)sr);
    const float a_mid = 1.0f - expf(-2.0f * (float)M_PI * 3000.0f / (float)sr);
    float lp_low = 0.0f, lp_mid = 0.0f;
    double e_bass = 0.0, e_mid = 0.0, e_high = 0.0;
    int zc = 0;
    float prev_s = pcm[0];

    for (int i = 0; i < n_samples; i++) {
        float x = pcm[i];
        if ((x >= 0.0f && prev_s < 0.0f) || (x < 0.0f && prev_s >= 0.0f)) zc++;
        prev_s = x;

        lp_low += a_low * (x - lp_low);
        lp_mid += a_mid * (x - lp_mid);
        float mid = lp_mid - lp_low;
        float hi = x - lp_mid;

        e_bass += (double)lp_low * (double)lp_low;
        e_mid += (double)mid * (double)mid;
        e_high += (double)hi * (double)hi;
    }
    double e_tot = e_bass + e_mid + e_high;
    if (e_tot < 1e-12) e_tot = 1e-12;
    out_zcr[0] = (float)zc / (float)n_samples;
    out_bands3[0] = (float)(e_bass / e_tot);
    out_bands3[1] = (float)(e_mid / e_tot);
    out_bands3[2] = (float)(e_high / e_tot);

    /* Fast log-energy half-wave onset flux envelope */
    float prev_e = 0.0f;
    for (int f = 0; f < n_flux; f++) {
        int s = f * hop;
        int e = s + hop;
        if (e > n_samples) e = n_samples;
        double acc = 0.0;
        int cnt = e - s;
        for (int i = s; i < e; i++) {
            double v = pcm[i];
            acc += v * v;
        }
        float cur_e = cnt > 0 ? logf(1.0f + 40.0f * (float)sqrt(acc / (double)cnt)) : 0.0f;
        float df = cur_e - prev_e;
        out_flux[f] = df > 0.0f ? df : 0.0f;
        prev_e = cur_e;
    }
}

/* Version probe so Python verifies loaded ABI cleanly. */
int rl_abi_version(void) {
    return 500;
}
