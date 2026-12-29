#!/usr/bin/env node
/**
 * Reel Lens v5.0 — Zero-Dependency Interactive HTML5 Dashboard Builder (Node.js ESM)
 * Reads `<out-dir>/report.json` and emits self-contained `<out-dir>/dashboard.html`
 * with interactive Hook Score gauge, Motion Curve, Audio 3-Band Split, Most Replayed
 * Heatmap, Chronological Color Barcode, Palette Swatch copy, Searchable Transcript,
 * Contact-Sheet viewer, and Engine Telemetry badges.
 */
import fs from "node:fs";
import path from "node:path";

const reportPath = process.argv[2];
const outPath = process.argv[3];
if (!reportPath || !outPath) {
  console.error("Usage: node dashboard_builder.mjs <report.json> <dashboard.html>");
  process.exit(2);
}

const r = JSON.parse(fs.readFileSync(reportPath, "utf8"));
const baseDir = path.dirname(path.resolve(reportPath));
const rel = (p) => (p ? path.basename(p) : null);

const safeJson = JSON.stringify({
  title: r.title || "Untitled Video",
  url: r.url || "",
  platform: r.platform || "",
  creator: r.creator || "",
  duration: r.duration_human || "00:00",
  views: r.views ?? null,
  likes: r.likes ?? null,
  likeRate: r.like_to_view_percent ?? null,
  version: r.version || "5.0.0",
  frameSource: r.frame_source || null,
  thumbnail: rel(r.thumbnail),
  paletteImage: rel(r.visual_palette?.palette_image),
  barcodeImage: rel(r.visual_palette?.barcode_image || r.visual_palette?.color_barcode),
  sheets: (r.contact_sheets || []).map(rel),
  palette: r.visual_palette?.dominant_colors || [],
  lighting: r.visual_palette?.mood_lighting || "",
  temp: r.visual_palette?.mood_color_temp || "",
  sharpness: r.visual_palette?.avg_sharpness ?? null,
  hook: r.hook_score || {},
  motion: r.motion_profile || {},
  pacing: r.pacing || {},
  audio: r.audio || {},
  beat: r.beat_sync || {},
  script: r.script_analysis || {},
  heatmap: r.retention_heatmap || {},
  transcript: (r.transcript || []).slice(0, 350),
  telemetry: r.engine_telemetry || {},
  warnings: r.warnings || [],
}).replace(/</g, "\\u003c");

const html = `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>Reel Lens v5 — ${(r.title || "Analysis").replace(/[<>&"]/g, "")}</title>
<style>
  :root{--bg:#0d1712;--card:#13231b;--line:#234031;--ink:#f4f0e4;--muted:#9cb2a4;--gold:#d7b86e;--mint:#5fd49d;--rust:#e07a5f;--cyan:#5cc8df}
  *{box-sizing:border-box}
  body{margin:0;background:radial-gradient(circle at top right,#193528 0%,var(--bg) 48%);color:var(--ink);font:14px/1.5 ui-sans-serif,system-ui,-apple-system,Segoe UI,Roboto,sans-serif;padding:24px 18px 60px}
  .wrap{max-width:1180px;margin:0 auto;display:grid;gap:16px}
  .hero{display:grid;grid-template-columns:1fr auto;gap:20px;background:var(--card);border:1px solid var(--line);border-radius:20px;padding:22px 24px;align-items:center}
  .eyebrow{display:flex;flex-wrap:wrap;gap:8px;align-items:center;font-size:11px;font-weight:700;letter-spacing:.12em;text-transform:uppercase;color:var(--gold);margin-bottom:8px}
  .pill{padding:3px 9px;border-radius:99px;background:#1c3327;border:1px solid var(--line);color:var(--mint);font-size:10.5px;letter-spacing:.06em}
  h1{margin:0 0 6px;font-size:clamp(1.25rem,2.6vw,1.9rem);line-height:1.15}
  .meta{color:var(--muted);font-size:13px;display:flex;flex-wrap:wrap;gap:14px}
  .meta a{color:var(--gold);text-decoration:none}
  .gauge{position:relative;width:132px;height:132px;display:grid;place-items:center}
  .gauge svg{width:132px;height:132px;transform:rotate(-90deg)}
  .gauge-val{position:absolute;text-align:center}
  .gauge-val b{display:block;font-size:28px;line-height:1}
  .gauge-val small{font-size:10px;text-transform:uppercase;letter-spacing:.1em;color:var(--muted)}
  .grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:14px}
  .grid-2{display:grid;grid-template-columns:1.2fr .8fr;gap:14px}
  @media(max-width:860px){.hero,.grid-2{grid-template-columns:1fr}.gauge{margin:0 auto}}
  .card{background:var(--card);border:1px solid var(--line);border-radius:18px;padding:18px 20px}
  .card h2{margin:0 0 12px;font-size:12px;text-transform:uppercase;letter-spacing:.12em;color:var(--gold)}
  .kpis{display:grid;grid-template-columns:repeat(2,1fr);gap:10px}
  .kpi{background:#0f1c15;border:1px solid #1d3528;border-radius:12px;padding:10px 12px}
  .kpi b{display:block;font-size:18px;color:var(--ink)}
  .kpi small{font-size:11px;color:var(--muted)}
  .bar-row{margin-bottom:9px}
  .bar-top{display:flex;justify-content:space-between;font-size:12px;margin-bottom:4px;color:var(--muted)}
  .bar-top b{color:var(--ink)}
  .bar{height:8px;border-radius:99px;background:#0d1912;overflow:hidden;border:1px solid #1e3729}
  .bar i{display:block;height:100%;border-radius:99px;background:linear-gradient(90deg,var(--mint),var(--gold))}
  .swatches{display:flex;border-radius:12px;overflow:hidden;border:1px solid var(--line);height:54px;margin-bottom:10px}
  .sw{flex:1;cursor:pointer;position:relative;transition:flex .18s ease}
  .sw:hover{flex:1.6}
  .sw-legend{display:flex;flex-wrap:wrap;gap:6px}
  .sw-chip{padding:4px 8px;border-radius:8px;background:#0f1c15;border:1px solid #20392b;font:11px ui-monospace,monospace;color:var(--ink);cursor:pointer}
  canvas{width:100%;height:170px;display:block;background:#0e1913;border-radius:12px;border:1px solid #1e3729}
  .barcode{width:100%;height:42px;object-fit:fill;border-radius:10px;border:1px solid var(--line);display:block;margin-top:8px}
  .peaks{display:grid;gap:8px;margin-top:10px}
  .peak{background:#0f1c15;border:1px solid #20392b;border-radius:12px;padding:9px 12px}
  .peak b{color:var(--gold);font-family:ui-monospace,monospace}
  .peak p{margin:3px 0 0;color:var(--muted);font-size:12.5px}
  .search{width:100%;padding:9px 12px;border-radius:10px;border:1px solid var(--line);background:#0d1912;color:var(--ink);margin-bottom:10px;font:inherit}
  .tx{max-height:320px;overflow:auto;display:grid;gap:6px;padding-right:4px}
  .cue{display:grid;grid-template-columns:56px 1fr;gap:8px;padding:6px 8px;border-radius:8px;background:#0f1c15}
  .cue time{color:var(--mint);font:12px ui-monospace,monospace}
  .sheets{display:grid;gap:12px}
  .sheets img{width:100%;border-radius:12px;border:1px solid var(--line);display:block}
  .fixes{margin:10px 0 0;padding-left:18px;color:var(--muted);font-size:12.5px}
  .fixes li{margin-bottom:4px}
  .toast{position:fixed;bottom:18px;right:18px;background:var(--gold);color:#101c15;font-weight:700;padding:8px 14px;border-radius:99px;opacity:0;transition:opacity .2s}
  .toast.on{opacity:1}
  .warn{color:var(--rust);font-size:12px;margin-top:8px}
</style>
</head>
<body>
<div class="wrap" id="app"></div>
<div class="toast" id="toast">Copied!</div>
<script>
const D = ${safeJson};
const app = document.getElementById("app");
const fmt = n => n == null ? "—" : Number(n).toLocaleString();
const toast = m => { const t = document.getElementById("toast"); t.textContent = m; t.classList.add("on"); setTimeout(()=>t.classList.remove("on"), 1200); };
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));

const hs = D.hook.available ? D.hook.total : null;
const dash = 326.7, offset = hs == null ? dash : dash * (1 - Math.max(0, Math.min(100, hs)) / 100);
const backend = D.telemetry.dsp_backend || "numpy-fallback";

app.innerHTML = \`
  <section class="hero">
    <div>
      <div class="eyebrow">
        <span>Reel Lens v\${esc(D.version)}</span>
        <span class="pill">\${esc(backend.toUpperCase())} DSP</span>
        \${D.telemetry.c11_inproc === "active" ? \`<span class="pill">C11 DHASH</span>\` : ""}
        \${D.telemetry.go_io && D.telemetry.go_io.startsWith("go") ? \`<span class="pill">\${esc(D.telemetry.go_io.toUpperCase())}</span>\` : ""}
        \${D.telemetry.ui_builder && D.telemetry.ui_builder !== "none" ? \`<span class="pill">\${esc(D.telemetry.ui_builder.toUpperCase())}</span>\` : ""}
        \${D.frameSource ? \`<span class="pill">FRAMES: \${esc(D.frameSource.toUpperCase())}</span>\` : ""}
        \${D.telemetry.total_ms != null ? \`<span class="pill">\${D.telemetry.total_ms} ms</span>\` : ""}
      </div>
      <h1>\${esc(D.title)}</h1>
      <div class="meta">
        <span>\${esc(D.creator)} · \${esc(D.platform)}</span>
        <span>\${esc(D.duration)}</span>
        \${D.views != null ? \`<span>\${fmt(D.views)} views</span>\` : ""}
        \${D.likes != null ? \`<span>\${fmt(D.likes)} likes (\${D.likeRate ?? "—"}%)</span>\` : ""}
        \${D.url.startsWith("http") ? \`<a href="\${esc(D.url)}" target="_blank" rel="noreferrer">Open source ↗</a>\` : ""}
      </div>
      \${D.warnings.length ? \`<div class="warn">\${esc(D.warnings.join(" · "))}</div>\` : ""}
    </div>
    <div class="gauge">
      <svg viewBox="0 0 120 120">
        <circle cx="60" cy="60" r="52" fill="none" stroke="#1e3729" stroke-width="11"/>
        <circle cx="60" cy="60" r="52" fill="none" stroke="\${hs >= 70 ? '#5fd49d' : hs >= 45 ? '#d7b86e' : '#e07a5f'}"
          stroke-width="11" stroke-linecap="round" stroke-dasharray="\${dash}" stroke-dashoffset="\${offset}"/>
      </svg>
      <div class="gauge-val"><b>\${hs ?? "—"}</b><small>Hook Score</small></div>
    </div>
  </section>

  <section class="grid">
    <div class="card">
      <h2>Editing & Pacing</h2>
      <div class="kpis">
        <div class="kpi"><b>\${D.pacing.total_shots ?? "—"}</b><small>Shots detected</small></div>
        <div class="kpi"><b>\${D.pacing.cuts_per_minute ?? "—"}</b><small>Cuts / min</small></div>
        <div class="kpi"><b>\${D.pacing.avg_shot_seconds != null ? D.pacing.avg_shot_seconds+"s" : "—"}</b><small>Avg shot</small></div>
        <div class="kpi"><b>\${D.pacing.cuts_in_first_3s ?? "—"}</b><small>0–3s hook cuts</small></div>
      </div>
    </div>
    <div class="card">
      <h2>Audio, Rhythm & Bands</h2>
      <div class="kpis">
        <div class="kpi"><b>\${D.audio.integrated_lufs != null ? D.audio.integrated_lufs+" LUFS" : "—"}</b><small>\${esc(D.audio.energy_label || "Loudness")}</small></div>
        <div class="kpi"><b>\${D.beat.bpm ? D.beat.bpm+" BPM" : "—"}</b><small>\${esc(D.beat.sync_verdict || "No musical pulse")}</small></div>
        <div class="kpi"><b>\${D.audio.dead_air_percent != null ? D.audio.dead_air_percent+"%" : "—"}</b><small>Dead air (\${D.audio.pause_count ?? 0} pauses)</small></div>
        <div class="kpi"><b>\${D.script.words_per_minute ?? 0} WPM</b><small>\${esc(D.script.pacing_label || "Speech pace")}</small></div>
      </div>
      \${D.audio.band_ratios ? \`<div style="margin-top:10px" id="bands"></div>\` : ""}
    </div>
    <div class="card">
      <h2>Hook Breakdown</h2>
      <div id="hookBars"></div>
      \${(D.hook.fixes || []).length ? \`<ul class="fixes">\${D.hook.fixes.map(f=>\`<li>\${esc(f)}</li>\`).join("")}</ul>\` : ""}
    </div>
  </section>

  <section class="grid-2">
    <div class="card">
      <h2>\${D.heatmap.available ? "Most Replayed Retention Curve (Real Viewer Data)" : "Motion & Energy Curve"}</h2>
      <canvas id="curveChart" width="760" height="190"></canvas>
      \${(D.heatmap.top_peaks || []).length ? \`<div class="peaks">\${D.heatmap.top_peaks.map(p=>\`<div class="peak"><b>#\${p.rank} · \${esc(p.range)} (\${p.replay_score_pct}%)</b>\${p.spoken ? \`<p>“\${esc(p.spoken)}”</p>\` : ""}</div>\`).join("")}</div>\` : ""}
    </div>
    <div class="card">
      <h2>Color Palette & Barcode</h2>
      <div class="swatches">\${D.palette.map(c=>\`<div class="sw" style="background:\${esc(c.hex)}" title="\${esc(c.hex)} (\${c.percent}%)" data-hex="\${esc(c.hex)}"></div>\`).join("")}</div>
      <div class="sw-legend">\${D.palette.map(c=>\`<button class="sw-chip" data-hex="\${esc(c.hex)}">\${esc(c.hex.toUpperCase())} · \${c.percent}%</button>\`).join("")}</div>
      <p style="color:var(--muted);font-size:12px;margin:10px 0 4px">Lighting: <b style="color:var(--ink)">\${esc(D.lighting || "—")}</b> · Temp: <b style="color:var(--ink)">\${esc(D.temp || "—")}</b>\${D.sharpness != null ? \` · Sharpness: <b style="color:var(--ink)">\${D.sharpness}</b>\` : ""}</p>
      \${D.barcodeImage ? \`<img class="barcode" src="\${esc(D.barcodeImage)}" alt="Chronological color barcode"/>\` : ""}
    </div>
  </section>

  <section class="grid-2">
    <div class="card">
      <h2>Visual Contact Sheets</h2>
      <div class="sheets">\${D.sheets.length ? D.sheets.map(s=>\`<img src="\${esc(s)}" alt="\${esc(s)}"/>\`).join("") : (D.thumbnail ? \`<img src="\${esc(D.thumbnail)}" alt="Thumbnail"/>\` : "<p style='color:var(--muted)'>No frames extracted.</p>")}</div>
    </div>
    <div class="card">
      <h2>Searchable Transcript (\${D.transcript.length} lines)</h2>
      <input class="search" id="txSearch" placeholder="Filter transcript words…" />
      <div class="tx" id="txList"></div>
    </div>
  </section>
\`;

document.querySelectorAll("[data-hex]").forEach(el => el.onclick = () => {
  navigator.clipboard?.writeText(el.dataset.hex.toUpperCase());
  toast("Copied " + el.dataset.hex.toUpperCase());
});

const bar = (label, val, max=100, color) => \`<div class="bar-row"><div class="bar-top"><span>\${esc(label)}</span><b>\${val ?? "—"}</b></div><div class="bar"><i style="width:\${Math.max(0,Math.min(100,(val||0)/max*100))}%;\${color?('background:'+color):''}"></i></div></div>\`;
document.getElementById("hookBars").innerHTML = D.hook.available ? (
  bar("0–3s Hook Punch", D.hook.hook_0_3s) +
  bar("Pacing Cadence", D.hook.pacing) +
  bar("Audio Consistency", D.hook.audio_consistency) +
  bar("Text Edge Density", D.hook.text_edge_density)
) : "<p style='color:var(--muted);font-size:12.5px'>Raw video unavailable — Hook Score skipped without guessing.</p>";

if (D.audio.band_ratios) {
  const b = D.audio.band_ratios;
  document.getElementById("bands").innerHTML =
    bar("Bass (<250 Hz)", +(b.bass*100).toFixed(1), 100, "#e07a5f") +
    bar("Mid (250–3k Hz)", +(b.mid*100).toFixed(1), 100, "#d7b86e") +
    bar("High (>3k Hz)", +(b.high*100).toFixed(1), 100, "#5cc8df");
}

// Draw interactive curve on crisp HiDPI canvas
const cv = document.getElementById("curveChart"), cx = cv.getContext("2d");
const pts = (D.heatmap.available && (D.heatmap.curve_10bin || []).length)
  ? D.heatmap.curve_10bin.map(x => ({ x: x.at, y: x.pct }))
  : (D.motion.curve || []).map((v, i) => ({ x: (i*0.5).toFixed(1)+"s", y: v }));
if (pts.length >= 2) {
  const W = cv.width, H = cv.height, pad = 26;
  const maxY = Math.max(10, ...pts.map(p => p.y));
  cx.strokeStyle = "#1f392b"; cx.lineWidth = 1;
  for (let i = 0; i <= 3; i++) { const y = pad + (H - 2*pad) * i/3; cx.beginPath(); cx.moveTo(pad, y); cx.lineTo(W-pad, y); cx.stroke(); }
  const grad = cx.createLinearGradient(0, pad, 0, H-pad);
  grad.addColorStop(0, D.heatmap.available ? "rgba(215,184,110,.38)" : "rgba(95,212,157,.38)");
  grad.addColorStop(1, "rgba(19,35,27,0)");
  cx.beginPath();
  pts.forEach((p,i) => {
    const x = pad + (W - 2*pad) * i/(pts.length-1);
    const y = (H - pad) - (p.y / maxY) * (H - 2*pad);
    i ? cx.lineTo(x,y) : cx.moveTo(x,y);
  });
  cx.lineTo(W-pad, H-pad); cx.lineTo(pad, H-pad); cx.closePath(); cx.fillStyle = grad; cx.fill();
  cx.beginPath();
  pts.forEach((p,i) => {
    const x = pad + (W - 2*pad) * i/(pts.length-1);
    const y = (H - pad) - (p.y / maxY) * (H - 2*pad);
    i ? cx.lineTo(x,y) : cx.moveTo(x,y);
  });
  cx.strokeStyle = D.heatmap.available ? "#d7b86e" : "#5fd49d"; cx.lineWidth = 3; cx.stroke();
  cx.fillStyle = "#9cb2a4"; cx.font = "11px ui-monospace,monospace";
  cx.fillText(pts[0].x, pad, H - 7);
  cx.fillText(pts[Math.floor(pts.length/2)].x, W/2 - 16, H - 7);
  cx.fillText(pts[pts.length-1].x, W - pad - 38, H - 7);
} else {
  cx.fillStyle = "#9cb2a4"; cx.font = "13px ui-sans-serif,sans-serif";
  cx.fillText("No curve data available for this run.", 24, 98);
}

const txList = document.getElementById("txList");
const renderTx = (q="") => {
  const f = q.toLowerCase();
  const rows = D.transcript.filter(c => !f || c.text.toLowerCase().includes(f));
  txList.innerHTML = rows.length ? rows.map(c => \`<div class="cue"><time>\${esc(c.time)}</time><span>\${esc(c.text)}</span></div>\`).join("") : "<p style='color:var(--muted);font-size:12.5px'>No matching lines.</p>";
};
renderTx();
document.getElementById("txSearch").addEventListener("input", e => renderTx(e.target.value));
</script>
</body>
</html>`;

fs.writeFileSync(outPath, html, "utf8");
console.log(JSON.stringify({ ok: true, dashboard_html: path.resolve(outPath), bytes: html.length }));
