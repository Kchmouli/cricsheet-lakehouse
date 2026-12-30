"""Phase 13 Interactive Strategic Research Explorer & SVG Chart Generator.

Zero external dependencies. Produces crisp editorial SVG charts matching
CricByNumbers' ivory/ink/crimson aesthetic and a self-contained offline
interactive dashboard (dashboard.html) with all 13 strategic research sections,
interactive filters, inspectable methodology, and one-click CSV/JSON export.
"""

import json
from html import escape
from pathlib import Path

PALETTE = {
    "bg": "#fff9ef",
    "card": "#ffffff",
    "ink": "#181612",
    "muted": "#5d564c",
    "red": "#c82516",
    "teal": "#156a62",
    "amber": "#b86b11",
    "slate": "#3d556b",
    "grid": "#e8dfd1",
}


def svg_line_chart(title, subtitle, x_labels, series_list, *, y_label="", marker_x=None, width=820, height=340):
    """Render a multi-series editorial trend line chart as clean standalone SVG."""
    pad_l, pad_r, pad_t, pad_b = 64, 28, 62, 54
    pw = width - pad_l - pad_r
    ph = height - pad_t - pad_b
    all_y = [v for s in series_list for v in s["values"] if v is not None]
    if not all_y or not x_labels:
        return f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="120"><text x="20" y="60">No data</text></svg>'
    y_min = min(all_y)
    y_max = max(all_y)
    margin = max((y_max - y_min) * 0.12, 0.5)
    lo, hi = y_min - margin, y_max + margin
    n = len(x_labels)

    def x_pos(i):
        return pad_l + (pw * i / max(1, n - 1))

    def y_pos(v):
        return pad_t + ph - (ph * (v - lo) / max(1e-9, hi - lo))

    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
        f'style="background:{PALETTE["bg"]};font-family:system-ui,Segoe UI,sans-serif">',
        f'<text x="{pad_l}" y="26" font-size="18" font-weight="700" fill="{PALETTE["ink"]}">{escape(title)}</text>',
        f'<text x="{pad_l}" y="44" font-size="12" fill="{PALETTE["muted"]}">{escape(subtitle)}</text>',
    ]
    # Horizontal grid + y ticks
    for k in range(5):
        yv = lo + (hi - lo) * k / 4.0
        yp = y_pos(yv)
        out.append(f'<line x1="{pad_l}" y1="{yp:.1f}" x2="{width - pad_r}" y2="{yp:.1f}" stroke="{PALETTE["grid"]}" stroke-width="1"/>')
        out.append(f'<text x="{pad_l - 8}" y="{yp + 4:.1f}" text-anchor="end" font-size="11" fill="{PALETTE["muted"]}">{yv:.1f}</text>')
    if y_label:
        out.append(f'<text x="16" y="{pad_t + ph / 2:.1f}" transform="rotate(-90 16 {pad_t + ph / 2:.1f})" text-anchor="middle" font-size="11" fill="{PALETTE["muted"]}">{escape(y_label)}</text>')

    # Optional vertical rule-change / change-point marker
    if marker_x and marker_x in x_labels:
        mi = x_labels.index(marker_x)
        mx = x_pos(mi)
        out.append(f'<line x1="{mx:.1f}" y1="{pad_t}" x2="{mx:.1f}" y2="{pad_t + ph}" stroke="{PALETTE["amber"]}" stroke-width="1.5" stroke-dasharray="5,4"/>')
        out.append(f'<text x="{mx + 4:.1f}" y="{pad_t + 14}" font-size="11" font-weight="600" fill="{PALETTE["amber"]}">{escape(str(marker_x))} shift</text>')

    # X labels (thin out if many seasons)
    step = max(1, (n + 9) // 10)
    for i, lbl in enumerate(x_labels):
        if i % step == 0 or i == n - 1:
            out.append(f'<text x="{x_pos(i):.1f}" y="{height - 28}" text-anchor="middle" font-size="11" fill="{PALETTE["muted"]}">{escape(str(lbl))}</text>')

    # Series polylines + points + legend
    colors = (PALETTE["red"], PALETTE["teal"], PALETTE["amber"], PALETTE["slate"])
    lx = width - pad_r
    for si, s in enumerate(series_list):
        col = s.get("color") or colors[si % len(colors)]
        pts = []
        for i, v in enumerate(s["values"]):
            if v is not None:
                pts.append((x_pos(i), y_pos(v), v))
        if len(pts) >= 2:
            d = " ".join(f"{x:.1f},{y:.1f}" for x, y, _ in pts)
            dash = ' stroke-dasharray="5,3"' if s.get("dashed") else ""
            out.append(f'<polyline fill="none" stroke="{col}" stroke-width="2.5"{dash} points="{d}"/>')
        for x, y, v in pts:
            out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.2" fill="{col}"><title>{escape(s["name"])}: {v}</title></circle>')

    # Legend at bottom
    leg_x = pad_l
    for si, s in enumerate(series_list):
        col = s.get("color") or colors[si % len(colors)]
        out.append(f'<rect x="{leg_x}" y="{height - 15}" width="12" height="4" fill="{col}"/>')
        out.append(f'<text x="{leg_x + 17}" y="{height - 10}" font-size="11" fill="{PALETTE["ink"]}">{escape(s["name"])}</text>')
        leg_x += 28 + len(s["name"]) * 6.8

    out.append(f'<text x="{width - pad_r}" y="{height - 8}" text-anchor="end" font-size="10" fill="{PALETTE["muted"]}">CricByNumbers · Data: Cricsheet (ODC-By 1.0)</text>')
    out.append("</svg>")
    return "\n".join(out)


def svg_horizontal_bars(title, subtitle, items, *, value_suffix="", baseline=None, ci_key=None, width=820):
    """Render horizontal bar chart (supports negative values and optional 95% CI whiskers)."""
    row_h = 30
    pad_l, pad_r, pad_t, pad_b = 240, 80, 62, 34
    height = pad_t + pad_b + max(1, len(items)) * row_h
    pw = width - pad_l - pad_r
    vals = [x["value"] for x in items if x["value"] is not None]
    if not vals:
        return f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="100"><text x="20" y="50">No data</text></svg>'
    lo = min(0.0, min(vals))
    hi = max(0.0, max(vals))
    if ci_key:
        for x in items:
            ci = x.get(ci_key)
            if ci and ci[0] is not None and ci[1] is not None:
                lo = min(lo, ci[0])
                hi = max(hi, ci[1])
    if baseline is not None:
        lo = min(lo, baseline)
        hi = max(hi, baseline)
    span = max(hi - lo, 1.0)
    hi += span * 0.08
    if lo < 0:
        lo -= span * 0.08

    def x_pos(v):
        return pad_l + pw * (v - lo) / (hi - lo)

    z_x = x_pos(0.0)
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
        f'style="background:{PALETTE["bg"]};font-family:system-ui,Segoe UI,sans-serif">',
        f'<text x="20" y="26" font-size="18" font-weight="700" fill="{PALETTE["ink"]}">{escape(title)}</text>',
        f'<text x="20" y="44" font-size="12" fill="{PALETTE["muted"]}">{escape(subtitle)}</text>',
        f'<line x1="{z_x:.1f}" y1="{pad_t - 6}" x2="{z_x:.1f}" y2="{height - pad_b + 4}" stroke="{PALETTE["ink"]}" stroke-width="1"/>',
    ]
    if baseline is not None:
        bx = x_pos(baseline)
        out.append(f'<line x1="{bx:.1f}" y1="{pad_t - 6}" x2="{bx:.1f}" y2="{height - pad_b + 4}" stroke="{PALETTE["teal"]}" stroke-width="1.5" stroke-dasharray="4,3"/>')
        out.append(f'<text x="{bx + 4:.1f}" y="{pad_t - 8}" font-size="10" font-weight="600" fill="{PALETTE["teal"]}">Baseline {baseline:.1f}{escape(value_suffix)}</text>')

    for idx, x in enumerate(items):
        y = pad_t + idx * row_h
        lbl = str(x["label"])[:36]
        v = x["value"]
        out.append(f'<text x="{pad_l - 10}" y="{y + 18}" text-anchor="end" font-size="12" fill="{PALETTE["ink"]}">{escape(lbl)}</text>')
        if v is None:
            continue
        x0 = min(z_x, x_pos(v))
        bw = max(2.0, abs(x_pos(v) - z_x))
        col = x.get("color") or (PALETTE["red"] if v >= 0 else PALETTE["slate"])
        out.append(f'<rect x="{x0:.1f}" y="{y + 5}" width="{bw:.1f}" height="18" rx="3" fill="{col}" opacity="0.88"/>')
        if ci_key and x.get(ci_key) and x[ci_key][0] is not None and x[ci_key][1] is not None:
            c_lo, c_hi = x_pos(x[ci_key][0]), x_pos(x[ci_key][1])
            ym = y + 14
            out.append(f'<line x1="{c_lo:.1f}" y1="{ym}" x2="{c_hi:.1f}" y2="{ym}" stroke="{PALETTE["ink"]}" stroke-width="1.5"/>')
            out.append(f'<line x1="{c_lo:.1f}" y1="{ym - 4}" x2="{c_lo:.1f}" y2="{ym + 4}" stroke="{PALETTE["ink"]}" stroke-width="1.5"/>')
            out.append(f'<line x1="{c_hi:.1f}" y1="{ym - 4}" x2="{c_hi:.1f}" y2="{ym + 4}" stroke="{PALETTE["ink"]}" stroke-width="1.5"/>')
            tx = max(x_pos(v), c_hi) + 6
        else:
            tx = (x_pos(v) + 6) if v >= 0 else (x_pos(v) - 6)
        anchor = "start" if v >= 0 else "end"
        note = f" ({x['note']})" if x.get("note") else ""
        out.append(f'<text x="{tx:.1f}" y="{y + 18}" text-anchor="{anchor}" font-size="11" font-weight="600" fill="{PALETTE["ink"]}">{v:.1f}{escape(value_suffix)}{escape(note)}</text>')

    out.append(f'<text x="{width - 16}" y="{height - 10}" text-anchor="end" font-size="10" fill="{PALETTE["muted"]}">CricByNumbers · Data: Cricsheet (ODC-By 1.0)</text>')
    out.append("</svg>")
    return "\n".join(out)


def render_dashboard(payload, out_path):
    """Generate the self-contained interactive Strategic Research Explorer (13 sections + CSV/JSON exports)."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    data_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")

    html = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>CricByNumbers — Strategic Cricket Research Explorer</title>
<style>
:root{{--bg:#fff9ef;--card:#fff;--ink:#181612;--muted:#5c554b;--red:#c82516;--teal:#156a62;--line:#e6dccd;--amber:#b86b11}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,-apple-system,Segoe UI,sans-serif}}
header{{background:#181612;color:#fff9ef;padding:18px 28px;display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:12px}}
header h1{{margin:0;font-family:Georgia,serif;font-size:24px;letter-spacing:-.02em}}
header h1 em{{color:#e04736;font-style:italic}}
header small{{color:#cbbda8;display:block;font-size:12px}}
.bar{{display:flex;flex-wrap:wrap;gap:10px;align-items:center;padding:14px 28px;background:#f5ecdc;border-bottom:1px solid var(--line)}}
.bar select,.bar input,.bar button{{font:inherit;padding:6px 10px;border:1px solid #cfc2ae;border-radius:6px;background:#fff;color:var(--ink)}}
.bar button{{background:var(--ink);color:#fff;cursor:pointer;border:none}}
.bar button.sec{{background:#fff;color:var(--ink);border:1px solid #cfc2ae}}
.wrap{{display:grid;grid-template-columns:230px 1fr;min-height:calc(100vh - 120px)}}
nav{{border-right:1px solid var(--line);padding:14px 12px;background:#faf2e4}}
nav button{{display:block;width:100%;text-align:left;padding:9px 12px;margin:2px 0;border:none;border-radius:6px;background:transparent;cursor:pointer;font:14px/1.3 system-ui;color:var(--ink)}}
nav button:hover{{background:#efe4d1}}
nav button.active{{background:var(--red);color:#fff;font-weight:600}}
main{{padding:22px 28px;max-width:1180px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:14px;margin:14px 0}}
.kpi{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px}}
.kpi b{{display:block;font-size:26px;color:var(--red);line-height:1.15;margin-top:4px}}
.kpi small{{color:var(--muted);font-size:12px}}
.panel{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:18px 20px;margin:16px 0}}
.panel h2{{margin:0 0 8px;font-family:Georgia,serif;font-size:22px}}
.panel h3{{margin:14px 0 6px;font-size:16px}}
table{{width:100%;border-collapse:collapse;font-size:13px;margin-top:10px}}
th,td{{padding:7px 9px;border-bottom:1px solid var(--line);text-align:left}}
th{{background:#faf2e4;font-weight:600;position:sticky;top:0}}
.num{{text-align:right;font-variant-numeric:tabular-nums}}
.badge{{display:inline-block;padding:2px 8px;border-radius:99px;font-size:11px;font-weight:600;background:#efe4d1;margin:2px 4px 2px 0}}
.badge.strong{{background:#d9efe9;color:#0e4f49}}
.badge.mod{{background:#f9ebd2;color:#7a4708}}
.badge.weak{{background:#ece8e1;color:#5c554b}}
.badge.opp{{background:#fadcd9;color:#8c190e}}
.svgbox{{overflow-x:auto;margin:12px 0;border:1px solid var(--line);border-radius:8px;padding:6px;background:var(--bg)}}
.heat-cell{{text-align:center;font-weight:600;border-radius:4px}}
details{{margin-top:8px}}
summary{{cursor:pointer;font-weight:600;color:var(--teal)}}
@media(max-width:840px){{.wrap{{grid-template-columns:1fr}}nav{{display:flex;overflow-x:auto;border-right:none;border-bottom:1px solid var(--line)}}nav button{{white-space:nowrap}}}}
</style>
</head>
<body>
<header>
  <div>
    <h1>Cric<em>By</em>Numbers — Strategic Research Explorer</h1>
    <small>Every ball tells a story · Reusable Gold datasets, phase differentials, player evolution, scenarios, correlations &amp; hypothesis testing</small>
  </div>
  <div id="metaStamp" style="font-size:12px;color:#e8dfd1"></div>
</header>
<div class="bar">
  <label>Competition <select id="fComp"></select></label>
  <label>Season <select id="fSeason"><option value="">All seasons</option></select></label>
  <label>Team <select id="fTeam"><option value="">All teams</option></select></label>
  <label>Phase <select id="fPhase"><option value="all">All phases</option><option value="powerplay">Powerplay</option><option value="middle">Middle</option><option value="death">Death</option></select></label>
  <input id="fSearch" type="search" placeholder="Filter player, team, or question…">
  <button id="btnCsv" class="sec" type="button">Export active CSV</button>
  <button id="btnJson" type="button">Export full JSON</button>
</div>
<div class="wrap">
  <nav id="nav"></nav>
  <main id="view"></main>
</div>
<script>
const DATA = {data_json};
const SECTIONS = [
  ['team_perf', 'Team performance'],
  ['player_evo', 'Player evolution'],
  ['team_dep', 'Team dependency'],
  ['openers', 'Opening partnerships'],
  ['phases', 'Phase analysis'],
  ['bat_vs_bowl', 'Batting vs bowling'],
  ['scenarios', 'Scenario analysis'],
  ['correlations', 'Correlation explorer'],
  ['championships', 'Championship research'],
  ['identity', 'Team identity'],
  ['trends', 'Historical trends'],
  ['hypotheses', 'Hypothesis research'],
  ['stories', 'Connected stories & briefs'],
];
let activeSection = 'team_perf';
let activeExportRows = [];
const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}}[c]));
const fmt = (v, d=2) => (v === null || v === undefined || Number.isNaN(v)) ? '—' : Number(v).toFixed(d);

function initFilters() {{
  $('metaStamp').textContent = `Generated ${{DATA.generated_at}} · Catalog v${{DATA.catalog_version}} · ${{DATA.benchmark.matches_analyzed}} matches`;
  const comps = Object.keys(DATA.competitions);
  $('fComp').innerHTML = comps.map(c => `<option value="${{esc(c)}}">${{esc(c)}}</option>`).join('');
  updateSubFilters();
  $('nav').innerHTML = SECTIONS.map(([id, lbl]) => `<button data-sec="${{id}}" class="${{id===activeSection?'active':''}}">${{esc(lbl)}}</button>`).join('');
  $('nav').onclick = e => {{
    const btn = e.target.closest('button[data-sec]');
    if (!btn) return;
    activeSection = btn.dataset.sec;
    [...$('nav').children].forEach(b => b.classList.toggle('active', b === btn));
    render();
  }};
  $('fComp').onchange = () => {{ updateSubFilters(); render(); }};
  ['fSeason','fTeam','fPhase'].forEach(id => $(id).onchange = render);
  $('fSearch').oninput = render;
  $('btnCsv').onclick = () => downloadCsv(activeSection + '.csv', activeExportRows);
  $('btnJson').onclick = () => downloadBlob('strategic-research.json', JSON.stringify(DATA, null, 2), 'application/json');
}}

function updateSubFilters() {{
  const C = DATA.competitions[$('fComp').value];
  const seasons = (C.evolution.seasons || []).map(s => s.season);
  $('fSeason').innerHTML = '<option value="">All seasons</option>' + seasons.map(s => `<option value="${{esc(s)}}">${{esc(s)}}</option>`).join('');
  const teams = [...new Set((C.season_performance || []).map(r => r.team))].sort();
  $('fTeam').innerHTML = '<option value="">All teams</option>' + teams.map(t => `<option value="${{esc(t)}}">${{esc(t)}}</option>`).join('');
}}

function downloadBlob(name, text, mime) {{
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([text], {{type: mime}}));
  a.download = name;
  a.click();
}}
function downloadCsv(name, rows) {{
  if (!rows || !rows.length) return;
  const cols = Object.keys(rows[0]);
  const lines = [cols.join(',')].concat(rows.map(r => cols.map(c => JSON.stringify(r[c] ?? '')).join(',')));
  downloadBlob(name, lines.join('\\n'), 'text/csv');
}}

function verdictClass(v) {{
  if (!v) return 'weak';
  if (v.startsWith('Strong')) return 'strong';
  if (v.startsWith('Moderate')) return 'mod';
  if (v.startsWith('Opposite')) return 'opp';
  return 'weak';
}}

function makeTable(rows, cols) {{
  activeExportRows = rows;
  if (!rows.length) return '<p>No matching rows for current filters.</p>';
  return '<div style="overflow-x:auto"><table><thead><tr>' +
    cols.map(([k, lbl, num]) => `<th class="${{num?'num':''}}">${{esc(lbl)}}</th>`).join('') +
    '</tr></thead><tbody>' +
    rows.map(r => '<tr>' + cols.map(([k, _, num, fn]) => `<td class="${{num?'num':''}}">${{fn ? fn(r[k], r) : esc(r[k] ?? '—')}}</td>`).join('') + '</tr>').join('') +
    '</tbody></table></div>';
}}

function render() {{
  const compName = $('fComp').value;
  const C = DATA.competitions[compName];
  const season = $('fSeason').value;
  const team = $('fTeam').value;
  const phase = $('fPhase').value;
  const q = ($('fSearch').value || '').toLowerCase();
  const matchQ = obj => !q || JSON.stringify(obj).toLowerCase().includes(q);
  const el = $('view');

  if (activeSection === 'team_perf') {{
    const rows = (C.season_performance || []).filter(r => (!season || r.season===season) && (!team || r.team===team) && matchQ(r));
    const champs = rows.filter(r => r.champion);
    el.innerHTML = `<div class="panel"><h2>Team Performance — ${{esc(compName)}}</h2>
      <div class="grid">
        <div class="kpi"><small>Team-Seasons</small><b>${{rows.length}}</b></div>
        <div class="kpi"><small>Verified Champions</small><b>${{champs.length}}</b></div>
        <div class="kpi"><small>Avg League Bat RR</small><b>${{fmt(rows.reduce((a,r)=>a+(r.bat_rr_league||0),0)/Math.max(1,rows.length))}}</b></div>
        <div class="kpi"><small>Avg League Bowl RR</small><b>${{fmt(rows.reduce((a,r)=>a+(r.bowl_rr_league||0),0)/Math.max(1,rows.length))}}</b></div>
      </div>` +
      makeTable(rows.slice().reverse(), [
        ['season','Season',0],['team','Team',0],['league_wins','W',1],['league_losses','L',1],
        ['league_win_pct','Win %',1,v=>fmt(v,1)],['league_nrr','NRR',1,v=>fmt(v,3)],
        ['bat_rr_league','Bat RR',1,v=>fmt(v,2)],['bowl_rr_league','Bowl RR',1,v=>fmt(v,2)],
        ['pp_rr_diff','PP Diff',1,v=>fmt(v,2)],['mid_rr_diff','Mid Diff',1,v=>fmt(v,2)],['death_rr_diff','Death Diff',1,v=>fmt(v,2)],
        ['champion','Title',0,(v,r)=>v?'Champion':r.finalist?'Runner-up':r.playoff_qualified?'Playoffs':'League']
      ]) + '</div>';
  }} else if (activeSection === 'player_evo') {{
    const ev = C.flagship_player_evolution;
    const rows = (C.player_evolution_rows || []).filter(r => (!season || r.season===season) && (!team || r.team===team) && matchQ(r));
    el.innerHTML = `<div class="panel"><h2>Player Evolution &amp; Transformation</h2>
      ${{C.charts.kohli_evolution ? `<div class="svgbox">${{C.charts.kohli_evolution}}</div>` : ''}}
      ${{ev ? `<p><strong>Spotlight (${{esc(ev.player)}}):</strong> ${{ev.career_innings}} innings, ${{ev.career_runs}} runs (SR ${{ev.career_sr}}). Raw SR change point: <strong>${{esc(ev.change_point_raw_sr?.split_season || '—')}}</strong> (${{ev.change_point_raw_sr?.before_mean}} → ${{ev.change_point_raw_sr?.after_mean}}). Note: ${{esc(ev.pace_vs_spin_status)}}</p>` : ''}}
      ${{makeTable(rows.slice(0, 120), [
        ['player','Player',0],['season','Season',0],['team','Team',0],['innings','Inn',1],['runs','Runs',1],
        ['strike_rate','SR',1,v=>fmt(v,1)],['league_avg_sr','Lg SR',1,v=>fmt(v,1)],['sr_vs_league','vs Lg',1,v=>fmt(v,1)],
        ['pp_sr','PP SR',1,v=>fmt(v,1)],['mid_sr','Mid SR',1,v=>fmt(v,1)],['b1_10_sr','B1-10',1,v=>fmt(v,1)],['evolution_tag','Signal',0]
      ])}}</div>`;
  }} else if (activeSection === 'team_dep') {{
    const rows = (C.player_dependency || []).filter(r => (!season || r.season===season) && (!team || r.team===team) && matchQ(r));
    el.innerHTML = `<div class="panel"><h2>Team &amp; Player Dependency</h2>
      <p>Top individual run and wicket concentrations per season, alongside team win rates with vs without impact outings (30+ runs / 2+ wickets).</p>
      ${{makeTable(rows.slice(0, 120), [
        ['season','Season',0],['team','Team',0],['player','Player',0],['role','Role',0],
        ['run_share','Run %',1,v=>fmt(v,1)],['wicket_share','Wkt %',1,v=>fmt(v,1)],
        ['win_rate_with_impact','Win% Impact',1,v=>fmt(v,1)],['win_rate_without_impact','Win% Non-Imp',1,v=>fmt(v,1)],
        ['win_rate_delta_pp','Delta pp',1,v=>fmt(v,1)],['team_rr_on_crease','Team RR On',1,v=>fmt(v,2)]
      ])}}</div>`;
  }} else if (activeSection === 'openers') {{
    const op = C.flagship_opening_pair;
    const peers = (op?.peer_opening_pairs || []).filter(r => (!team || r.team===team) && matchQ(r));
    el.innerHTML = `<div class="panel"><h2>Opening Partnerships &amp; Dependency Benchmarks</h2>
      ${{C.charts.srh_scenarios ? `<div class="svgbox">${{C.charts.srh_scenarios}}</div>` : ''}}
      <h3>Top Opening Pairs Ranked by Both-Out-in-Powerplay Win-Rate Drop (min 15 matches)</h3>
      ${{makeTable(peers, [
        ['team','Team',0],['pair','Opening Pair',0],['matches','M',1],['avg_stand','Avg Stand',1,v=>fmt(v,1)],
        ['overall_win_pct','Overall Win%',1,v=>fmt(v,1)],['both_out_pp_n','Both Out PP (n)',1],
        ['both_out_pp_win_pct','Win% Both Out PP',1,v=>fmt(v,1)],['at_least_one_survives_pp_win_pct','Win% ≥1 Survives',1,v=>fmt(v,1)],
        ['dependency_gap_pp','Gap (pp)',1,v=>fmt(v,1)]
      ])}}</div>`;
  }} else if (activeSection === 'phases') {{
    const ph = phase === 'all' ? 'powerplay' : phase;
    const batRows = (C.team_phases.leaderboards['batting_' + ph] || []).filter(r => (!team || r.team===team) && matchQ(r));
    const bowlRows = (C.team_phases.leaderboards['bowling_' + ph] || []).filter(r => (!team || r.team===team) && matchQ(r));
    el.innerHTML = `<div class="panel"><h2>Phase Analysis — ${{esc(ph.toUpperCase())}}</h2>
      <h3>Batting Leaderboard (vs contemporary league baseline)</h3>
      ${{makeTable(batRows, [
        ['team','Team',0],['innings','Inn',1],['run_rate','RR',1,v=>fmt(v,2)],['rr_vs_league','vs Lg',1,v=>fmt(v,3)],
        ['wickets_per_inn','Wkts/Inn',1,v=>fmt(v,2)],['boundary_pct','Bnd %',1,v=>fmt(v,1)],['six_freq','6s/100b',1,v=>fmt(v,2)],
        ['dot_pct','Dot %',1,v=>fmt(v,1)],['strike_rotation_pct','Rot %',1,v=>fmt(v,1)],['win_pct','Win %',1,v=>fmt(v,1)]
      ])}}
      <h3>Bowling Leaderboard (bowler economy kept separate from total team RR)</h3>
      ${{makeTable(bowlRows, [
        ['team','Team',0],['innings','Inn',1],['run_rate','Team RR',1,v=>fmt(v,2)],['bowler_economy','Bowler Econ',1,v=>fmt(v,2)],
        ['rr_vs_league','Saved vs Lg',1,v=>fmt(v,3)],['wickets_per_inn','Wkts/Inn',1,v=>fmt(v,2)],['bowling_sr','Bowl SR',1,v=>fmt(v,1)],
        ['dot_pct','Dot %',1,v=>fmt(v,1)],['boundary_free_over_pct','Bnd-Free Ov%',1,v=>fmt(v,1)],['multi_wicket_over_pct','2+W Ov%',1,v=>fmt(v,1)]
      ])}}</div>`;
  }} else if (activeSection === 'bat_vs_bowl') {{
    const pd = C.phase_differentials;
    const conv = Object.entries(pd.phase_winner_conversion || {{}}).map(([p, v]) => ({{phase: p, ...v}}));
    const bias = Object.entries(pd.selection_bias_diagnostic || {{}}).map(([p, v]) => ({{phase: p, ...v}}));
    el.innerHTML = `<div class="panel"><h2>Batting vs Bowling — Phase Differentials &amp; Selection Bias</h2>
      ${{C.charts.phase_drivers ? `<div class="svgbox">${{C.charts.phase_drivers}}</div>` : ''}}
      <div class="grid">
        <div class="kpi"><small>Win ≥2 of 3 Phases → Match Win</small><b>${{fmt(pd.win_two_of_three_phases.win_pct,1)}}%</b><small>n=${{pd.win_two_of_three_phases.matches}} (95% CI ${{pd.win_two_of_three_phases.ci95.join('–')}}%)</small></div>
        ${{conv.map(c => `<div class="kpi"><small>Win ${{esc(c.phase)}} → Match Win</small><b>${{fmt(c.win_pct,1)}}%</b><small>n=${{c.matches_compared}} (95% CI ${{c.ci95.join('–')}}%)</small></div>`).join('')}}
      </div>
      <h3>Completed-Phase Selection Bias Diagnostic</h3>
      ${{makeTable(bias, [
        ['phase','Phase',0],['all_entered_matches','All Entered',1],['completed_both_matches','Completed Both',1],
        ['dropped_incomplete_pct','Dropped %',1,v=>fmt(v,1)],['all_entered_win_pct','Win% All',1,v=>fmt(v,1)],
        ['completed_both_win_pct','Win% Completed',1,v=>fmt(v,1)],['selection_bias_pp','Bias (pp)',1,v=>fmt(v,2)]
      ])}}
      <h3>Franchise Multi-Season Phase Advantages (Net RR Diff)</h3>
      ${{makeTable((pd.team_phase_advantages || []).filter(r => (!team || r.team===team) && matchQ(r)), [
        ['team','Team',0],['powerplay_rr_diff','PP Diff',1,v=>fmt(v,3)],['middle_rr_diff','Mid Diff',1,v=>fmt(v,3)],
        ['death_rr_diff','Death Diff',1,v=>fmt(v,3)],['strongest_phase','Strongest',0],['weakest_phase','Weakest',0],['phases_positive','Positive Phases',1]
      ])}}</div>`;
  }} else if (activeSection === 'scenarios') {{
    const rows = (C.scenario_rows || []).filter(r => (!team || r.team===team) && matchQ(r));
    el.innerHTML = `<div class="panel"><h2>Configurable Scenario Analysis</h2>
      <p>Win rates with 95% Wilson confidence intervals, phase run rates, and remaining batting contribution across opening-pair survival and partnership scenarios.</p>
      ${{makeTable(rows, [
        ['team','Team',0],['scope_label','Pair / Scope',0],['scenario_name','Scenario',0],
        ['matches','M',1],['wins','W',1],['win_pct','Win%',1,v=>fmt(v,1)],
        ['ci_low','CI Low',1,v=>fmt(v,1)],['ci_high','CI High',1,v=>fmt(v,1)],['win_rate_diff_pp','vs Base pp',1,v=>fmt(v,1)],
        ['avg_pp_score','Avg PP',1,v=>fmt(v,1)],['avg_mid_rr','Mid RR',1,v=>fmt(v,2)],['avg_remaining_bat_runs','Rem Bat',1,v=>fmt(v,1)],['sample_warning','Note',0]
      ])}}</div>`;
  }} else if (activeSection === 'correlations') {{
    const rows = (C.relationships.relationships || []).filter(matchQ);
    const ols = C.relationships.multivariable_season_phase_ols;
    const logi = C.relationships.multivariable_match_logistic;
    el.innerHTML = `<div class="panel"><h2>Correlation &amp; Statistical Relationship Explorer</h2>
      <p>Match-level correlations use one deterministic side per standard match (no duplicate-match inflation). All p-values are adjusted via Benjamini–Hochberg FDR (q) and checked for split-era stability.</p>
      <div class="grid">
        <div class="kpi"><small>Match Logistic Accuracy</small><b>${{logi ? (logi.accuracy*100).toFixed(1)+'%' : '—'}}</b><small>McFadden R²=${{logi?.mcfadden_r2}} (n=${{logi?.n}})</small></div>
        <div class="kpi"><small>Season 6-Phase OLS R²</small><b>${{ols ? ols.r2.toFixed(3) : '—'}}</b><small>Adj R²=${{ols?.adj_r2}} (n=${{ols?.n}} team-seasons)</small></div>
      </div>
      ${{makeTable(rows, [
        ['grain','Grain',0],['metric_x','Predictor X',0],['metric_y','Outcome Y',0],['n','n',1],
        ['pearson_r','Pearson r',1,v=>`<span class="heat-cell" style="padding:2px 6px;background:${{v>0?'rgba(21,106,98,'+Math.min(.65,Math.abs(v))+')':'rgba(200,37,22,'+Math.min(.65,Math.abs(v))+')'}}">${{fmt(v,3)}}</span>`],
        ['spearman_rho','Spearman ρ',1,v=>fmt(v,3)],['win_rate_diff_pp','Win Diff pp',1,v=>fmt(v,1)],
        ['fdr_q','FDR q',1,v=>fmt(v,4)],['early_period_r','Early r',1,v=>fmt(v,3)],['late_period_r','Late r',1,v=>fmt(v,3)],
        ['verdict','Verdict',0,v=>`<span class="badge ${{verdictClass(v)}}">${{esc(v)}}</span>`]
      ])}}</div>`;
  }} else if (activeSection === 'championships') {{
    const ch = C.championships;
    const kr = ch.key_rates || {{}};
    el.innerHTML = `<div class="panel"><h2>Championship &amp; Tournament Research (League-Stage Predictors Only)</h2>
      ${{C.charts.championship_profiles ? `<div class="svgbox">${{C.charts.championship_profiles}}</div>` : ''}}
      <div class="grid">
        <div class="kpi"><small>Verified Seasons</small><b>${{ch.verified_seasons}}</b></div>
        <div class="kpi"><small>#1 League Batting Won</small><b>${{kr.strongest_batting_team_won?.pct ?? '—'}}%</b><small>${{kr.strongest_batting_team_won?.count}}/${{ch.verified_seasons}}</small></div>
        <div class="kpi"><small>#1 League Bowling Won</small><b>${{kr.strongest_bowling_team_won?.pct ?? '—'}}%</b><small>${{kr.strongest_bowling_team_won?.count}}/${{ch.verified_seasons}}</small></div>
        <div class="kpi"><small>Top-4 in Both Bat &amp; Bowl Won</small><b>${{kr.balanced_top4_both_won?.pct ?? '—'}}%</b><small>${{kr.balanced_top4_both_won?.count}}/${{ch.verified_seasons}}</small></div>
        <div class="kpi"><small>Table-Topper Won Title</small><b>${{kr.table_topper_won?.pct ?? '—'}}%</b><small>${{kr.table_topper_won?.count}}/${{ch.verified_seasons}}</small></div>
      </div>
      ${{makeTable(ch.cohorts || [], [
        ['cohort','Cohort',0],['team_seasons','Team-Seasons',1],['avg_league_win_pct','Win %',1,v=>fmt(v,1)],
        ['avg_league_nrr','NRR',1,v=>fmt(v,3)],['avg_bat_rr','Bat RR',1,v=>fmt(v,2)],['avg_bowl_rr','Bowl RR',1,v=>fmt(v,2)],
        ['avg_pp_rr_diff','PP Diff',1,v=>fmt(v,3)],['avg_mid_rr_diff','Mid Diff',1,v=>fmt(v,3)],['avg_death_rr_diff','Death Diff',1,v=>fmt(v,3)],
        ['pct_top2_bat_rank','Top-2 Bat%',1,v=>fmt(v,1)],['pct_top2_bowl_rank','Top-2 Bowl%',1,v=>fmt(v,1)]
      ])}}
      <p><small>${{esc(ch.limitation || '')}}</small></p></div>`;
  }} else if (activeSection === 'identity') {{
    const rows = (C.identities || []).filter(r => (!season || r.season===season) && (!team || r.team===team) && matchQ(r));
    el.innerHTML = `<div class="panel"><h2>Team Identity &amp; Playing Style Classifications</h2>
      <p>Transparent overlapping z-score definitions (≥ +0.75 SD within season; min 8 matches).</p>
      ${{makeTable(rows.slice().reverse(), [
        ['season','Season',0],['team','Team',0],['matches','M',1],
        ['identities','Verified Playing Styles',0,v=>(v||[]).map(t=>`<span class="badge">${{esc(t)}}</span>`).join('') || 'League-average'],
        ['pp_bat_z','PP Bat z',1,v=>fmt(v,2)],['mid_bat_z','Mid Bat z',1,v=>fmt(v,2)],['death_bat_z','Death Bat z',1,v=>fmt(v,2)],
        ['pp_bowl_z','PP Bowl z',1,v=>fmt(v,2)],['death_bowl_z','Death Bowl z',1,v=>fmt(v,2)],['top_heavy_z','Top-Heavy z',1,v=>fmt(v,2)]
      ])}}</div>`;
  }} else if (activeSection === 'trends') {{
    const rows = (C.evolution.seasons || []).filter(r => (!season || r.season===season) && matchQ(r));
    const ec = C.evolution.era_comparison;
    el.innerHTML = `<div class="panel"><h2>Historical Evolution of Strategy — ${{esc(compName)}}</h2>
      ${{C.charts.ipl_evolution ? `<div class="svgbox">${{C.charts.ipl_evolution}}</div>` : ''}}
      ${{ec ? `<p><strong>Era Shift (${{esc(ec.pre_seasons[0])}}–${{esc(ec.pre_seasons.at(-1))}} vs ${{esc(ec.post_seasons[0])}}–${{esc(ec.post_seasons.at(-1))}}):</strong> Overall RPO ${{ec.metrics.overall_rr?.pre}} → <strong>${{ec.metrics.overall_rr?.post}}</strong> (${{ec.metrics.overall_rr?.delta>0?'+':''}}${{ec.metrics.overall_rr?.delta}}), Sixes/100b ${{ec.metrics.sixes_per_100_balls?.pre}} → <strong>${{ec.metrics.sixes_per_100_balls?.post}}</strong>, Avg 1st-Innings ${{ec.metrics.avg_inn1_score?.pre}} → <strong>${{ec.metrics.avg_inn1_score?.post}}</strong>. <small>${{esc(ec.note)}}</small></p>` : ''}}
      ${{makeTable(rows, [
        ['season','Season',0],['standard_matches','M',1],['overall_rr','Overall RR',1,v=>fmt(v,2)],
        ['pp_rr','PP RR',1,v=>fmt(v,2)],['mid_rr','Mid RR',1,v=>fmt(v,2)],['death_rr','Death RR',1,v=>fmt(v,2)],
        ['sixes_per_100_balls','6s/100b',1,v=>fmt(v,2)],['dot_pct','Dot %',1,v=>fmt(v,1)],
        ['avg_inn1_score','Avg 1st Inn',1,v=>fmt(v,1)],['avg_opening_stand','Avg Open',1,v=>fmt(v,1)],
        ['lower_order_sr','Lower Ord SR',1,v=>fmt(v,1)],['avg_successful_chase_target','Avg Chase Target',1,v=>fmt(v,1)]
      ])}}</div>`;
  }} else if (activeSection === 'hypotheses') {{
    const hs = (C.hypotheses || []).filter(matchQ);
    activeExportRows = hs.map(h => ({{id:h.id, category:h.category, question:h.research_question, verdict:h.verdict, n:h.sample_check.n, answer:h.short_answer}}));
    el.innerHTML = `<div class="panel"><h2>Automatic 12-Step Hypothesis Research</h2>` +
      hs.map(h => `<div class="panel" style="margin:12px 0">
        <span class="badge">${{esc(h.category)}}</span>
        <span class="badge ${{verdictClass(h.verdict)}}">${{esc(h.verdict)}}</span>
        <span class="badge">n=${{h.sample_check.n}} (${{esc(h.sample_check.status)}})</span>
        <h3>${{esc(h.research_question)}}</h3>
        <p>${{esc(h.short_answer)}}</p>
        <details><summary>Inspect methodology, uncertainty &amp; competing explanations</summary>
          <p><strong>Population:</strong> ${{esc(h.qualifying_population)}}</p>
          <p><strong>Method:</strong> ${{esc(h.method)}}</p>
          <p><strong>Competing explanations:</strong> ${{h.competing_explanations.map(esc).join(' · ')}}</p>
          <pre style="font-size:12px;overflow-x:auto">${{esc(JSON.stringify({{metrics:h.metrics, uncertainty:h.uncertainty, stability:h.historical_stability}}, null, 2))}}</pre>
        </details></div>`).join('') + '</div>';
  }} else if (activeSection === 'stories') {{
    const briefs = (C.editorial?.briefs || []).filter(matchQ);
    activeExportRows = briefs.map(b => ({{series:b.series, category:b.research_category, verdict:b.verdict, headline:b.headline, x_post:b.potential_x_post}}));
    el.innerHTML = `<div class="panel"><h2>Connected Stories &amp; CricByNumbers Editorial Briefs</h2>
      <p><small>${{esc(C.editorial?.approval_policy || '')}}</small></p>` +
      briefs.map(b => `<div class="panel" style="margin:12px 0">
        <span class="badge">${{esc(b.series)}}</span>
        <span class="badge">${{esc(b.research_category)}}</span>
        <span class="badge ${{verdictClass(b.verdict)}}">${{esc(b.verdict)}}</span>
        <h3>${{esc(b.headline)}}</h3>
        <p><strong>Question:</strong> ${{esc(b.research_question)}}</p>
        <p><strong>Short answer:</strong> ${{esc(b.short_answer)}}</p>
        <p><strong>Suggested visual:</strong> ${{esc(b.suggested_visual)}}</p>
        <details><summary>X post, Instagram carousel &amp; YouTube outline (pending owner approval)</summary>
          <p><strong>X draft:</strong><br><pre style="white-space:pre-wrap">${{esc(b.potential_x_post)}}</pre></p>
          <p><strong>Instagram carousel:</strong></p><ul>${{b.potential_instagram_carousel.map(s=>`<li><b>Slide ${{s.slide}} (${{esc(s.role)}}):</b> ${{esc(s.copy)}}</li>`).join('')}}</ul>
          <p><strong>YouTube analysis (${{esc(b.potential_youtube_analysis.title)}}):</strong></p><ul>${{b.potential_youtube_analysis.chapters.map(c=>`<li>${{esc(c)}}</li>`).join('')}}</ul>
          <p><small>Limitations: ${{esc(b.statistical_limitations)}}</small></p>
        </details></div>`).join('') + '</div>';
  }}
}}
initFilters();
render();
</script>
</body>
</html>"""
    out_path.write_text(html, encoding="utf-8")
    return out_path
