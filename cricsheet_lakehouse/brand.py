"""Optional private A2.2 brand pack for the local Playwright exporters."""

import base64
import hashlib
import json
import re
from html import escape
from pathlib import Path


def local_theme(explicit=None):
    config = Path("data/brand-dir.txt")
    if explicit is None and config.exists():
        explicit = Path(config.read_text(encoding="utf-8-sig").strip())
        if not explicit.is_absolute():
            raise ValueError("Expected an absolute path in data/brand-dir.txt")
    return Brand(explicit) if explicit is not None else None


def image_hashes(folder):
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.glob("*.png")}


def mark_export(folder, theme):
    if theme:
        (folder / ".a2-images").write_text(json.dumps(image_hashes(folder)), encoding="utf8")


def has_brand(folder):
    marker = folder / ".a2-images"
    if not marker.is_file() or marker.is_symlink():
        return False
    try:
        expected = json.loads(marker.read_text(encoding="utf8"))
        return bool(expected) and expected == image_hashes(folder)
    except (ValueError, OSError):
        return False


def option(parser):
    parser.add_argument(
        "--brand-dir",
        type=Path,
        help="Trusted extracted A2.2 production folder (optional)",
    )


_KICKER_PAIR = re.compile(
    r"\b(?:(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{4}|Throwback\s+\(\d{4}\))",
    re.IGNORECASE,
)
_KICKER_HYPHEN = re.compile(r"(?<=[A-Za-z])-(?=[A-Za-z])")


def fmt(value):
    return escape(str(value))


def fmt_label(value):
    text = _KICKER_PAIR.sub(lambda m: m.group(0).replace(" ", "\u00a0"), str(value))
    text = _KICKER_HYPHEN.sub("\u2011", text)
    return escape(text)


def fmt_note(value):
    return "<br>".join(fmt(line) for line in str(value).split("\n"))


def comparison(rows):
    return (
        "<div>"
        + "".join(
            '<div class="row">'
            + "".join(f"<span>{fmt(v)}</span>" for v in row)
            + "</div>"
            for row in rows
        )
        + "</div>"
    )


def chart(items):
    peak = max((v for _, v in items), default=0)
    return (
        "<div>"
        + "".join(
            f'<div class="line"><span>{fmt(name)}</span><b>{v:,}</b></div><div class="bar"><div style="width:{100 * v / peak if peak else 0}%"></div></div>'
            for name, v in items
        )
        + "</div>"
    )


def title_strip(seasons, callout=""):
    cols = "".join(
        f'<div class="tcol"><span class="tyr">{fmt(s["year"])}</span>'
        f'<b class="twin">{fmt(s["winner"])}</b>'
        f'<span class="trun">{fmt(s["sub"]) if "sub" in s else "vs " + fmt(s["runner"])}</span></div>'
        for s in seasons
    )
    note = f'<div class="tcall">{fmt(callout)}</div>' if callout else ""
    return f'<div class="tstrip"><div class="tgrid">{cols}</div>{note}</div>'


def split_bar(left_label, left_val, right_label, right_val):
    total = (left_val + right_val) or 1
    lp = 100.0 * left_val / total
    rp = 100.0 - lp
    return (
        '<div class="sbar">'
        '<div class="strack">'
        f'<div class="sleft" style="width:{lp:.1f}%">{fmt(left_label)}</div>'
        f'<div class="sright" style="width:{rp:.1f}%">{fmt(right_label)}</div>'
        "</div></div>"
    )


def sparkline(points, unit="", fmt_str="{:.2f}"):
    """Clean 4-point editorial slope/line chart: no gridlines, no legend, last point in red."""
    vals = [float(p["value"]) for p in points]
    vmin, vmax = min(vals), max(vals)
    span = (vmax - vmin) or 1.0
    pad = span * 0.28
    lo, hi = vmin - pad, vmax + pad
    w, h = 520, 138
    x0, x1, y_top, y_bot = 54, w - 54, 34, h - 30
    n = len(points)
    coords = []
    for i, p in enumerate(points):
        x = x0 + (x1 - x0) * (i / max(1, n - 1))
        y = y_bot - (float(p["value"]) - lo) / (hi - lo) * (y_bot - y_top)
        coords.append((x, y, p))
    pts_str = " ".join(f"{x:.1f},{y:.1f}" for x, y, _ in coords)
    dots = []
    for i, (x, y, p) in enumerate(coords):
        is_last = i == n - 1
        color = "#c4371d" if is_last else "#6e685f"
        r = 6.5 if is_last else 5
        weight = "800" if is_last else "700"
        val_txt = fmt_str.format(float(p["value"]))
        dots.append(
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="{color}" stroke="#f7f3eb" stroke-width="2.5"/>'
            f'<text x="{x:.1f}" y="{y - 12:.1f}" text-anchor="middle" fill="{color}" '
            f'font-family="Inter,sans-serif" font-size="17" font-weight="{weight}">{fmt(val_txt)}</text>'
            f'<text x="{x:.1f}" y="{h - 6}" text-anchor="middle" fill="{color if is_last else "#5d5850"}" '
            f'font-family="Inter,sans-serif" font-size="14" font-weight="{weight}">{fmt(p["label"])}</text>'
        )
    sub = f'<div class="spark-unit">{fmt(unit)}</div>' if unit else ""
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">'
        f'<polyline points="{pts_str}" fill="none" stroke="#8a8278" stroke-width="3" stroke-linejoin="round" stroke-linecap="round"/>'
        f'<line x1="{coords[-2][0]:.1f}" y1="{coords[-2][1]:.1f}" x2="{coords[-1][0]:.1f}" y2="{coords[-1][1]:.1f}" '
        f'stroke="#c4371d" stroke-width="3.8" stroke-linecap="round"/>'
        + "".join(dots)
        + "</svg>"
    )
    src = "data:image/svg+xml;base64," + base64.b64encode(svg.encode("utf-8")).decode("ascii")
    return f'<div class="spark">{sub}<img class="spark-img" src="{src}" alt="4-season trend"></div>'


def versus_split(left, right):
    def _col(side, accent=False):
        cls = "vcol vright" if accent else "vcol vleft"
        rows = "".join(
            f'<div class="vstat"><b>{fmt(k)}</b><span>{fmt(v)}</span></div>'
            for k, v in side.get("stats", [])
        )
        return (
            f'<div class="{cls}">'
            f'<div class="vhead">{fmt(side["name"])}</div>'
            f'<div class="vsub">{fmt(side["sub"])}</div>'
            f'<div class="vhero">{fmt(side["hero"])}</div>'
            f'<div class="vunit">{fmt(side["unit"])}</div>'
            f'{rows}</div>'
        )
    return f'<div class="vsplit">{_col(left, False)}{_col(right, True)}</div>'


def diverging_phases(left_name, right_name, phases):
    """3-row phase-by-phase diverging bar comparison (net RPO)."""
    peak = max(
        (max(abs(float(p["left"])), abs(float(p["right"]))) for p in phases),
        default=1.0,
    ) or 1.0
    header = (
        '<div class="dphead">'
        f'<span>{fmt(left_name)}</span><b>Phase (Net RPO)</b><span>{fmt(right_name)}</span>'
        "</div>"
    )
    rows = []
    for p in phases:
        lv, rv = float(p["left"]), float(p["right"])
        lw = min(100.0, abs(lv) / peak * 100.0)
        rw = min(100.0, abs(rv) / peak * 100.0)
        lcls = "dpbar pos" if lv >= 0 else "dpbar neg"
        rcls = "dpbar pos" if rv >= 0 else "dpbar neg"
        rows.append(
            '<div class="dprow">'
            f'<div class="dpl"><span class="dpval {"pos" if lv >= 0 else "neg"}">{lv:+.2f}</span>'
            f'<div class="dptrack left"><div class="{lcls}" style="width:{lw:.1f}%"></div></div></div>'
            f'<div class="dplab">{fmt(p["label"])}</div>'
            f'<div class="dpr"><div class="dptrack right"><div class="{rcls}" style="width:{rw:.1f}%"></div></div>'
            f'<span class="dpval {"pos" if rv >= 0 else "neg"}">{rv:+.2f}</span></div>'
            "</div>"
        )
    return f'<div class="dphases">{header}{"".join(rows)}</div>'


class Brand:
    def __init__(self, root):
        config = json.loads(
            (root / "brand-tokens.json").read_text(encoding="utf-8-sig")
        )
        if (
            not isinstance(config, dict)
            or config.get("version") != "A2.2"
            or config.get("name") != "CricByNumbers"
        ):
            raise ValueError("Expected the CricByNumbers A2.2 production pack")

        def uri(path, mime):
            return (
                "data:"
                + mime
                + ";base64,"
                + base64.b64encode((root / path).read_bytes()).decode("ascii")
            )

        self.word = uri("logos/wordmark.svg", "image/svg+xml")
        self.mark = uri("logos/symbol.svg", "image/svg+xml")
        css = (root / "brand.css").read_text(encoding="utf-8")
        for font in ("Inter", "PlayfairDisplay"):
            path = f"fonts/{font}.ttf"
            css = css.replace(path, uri(path, "font/ttf"))
        self.css = (
            css
            + """
        body{zoom:1.8;background:var(--ivory)}
        .card{height:var(--height);gap:12px;overflow-wrap:anywhere}
        .mast span{max-width:44%;text-align:right}
        .row:not(:first-child) span:nth-child(3){color:var(--red)}
        .score{font:800 78px/1.24 Inter;color:var(--red);letter-spacing:-.04em}
        .score small{display:block;font:700 26px/1.25 Inter;letter-spacing:0;color:var(--ink)}
        .seq{display:grid;grid-template-columns:repeat(10,1fr);gap:6px;margin:8px 0 14px}
        .seq b{background:var(--track);padding:9px 0;text-align:center}
        .seq .hit{background:var(--green);color:var(--ivory)}
        .card .bar{margin-bottom:10px;height:12px}
        .card .credit div{padding-right:12px}
        .card .credit img{width:53px}
        .card h2{font-size:50px}
        .card .row{grid-template-columns:1.45fr 1fr 1fr 1fr}
        .card .row span:first-child{overflow-wrap:normal}
        .card.compact{gap:8px;padding-block:21px}
        .compact h2{font-size:39px}
        .compact .score{font-size:62px}
        .compact .row{font-size:23px;padding:11px 0}
        .compact p,.compact .line{font-size:19px}
        .compact label{font-size:16px;margin-bottom:9px;letter-spacing:2px}
        .compact .seq b{padding:4px 0}
        .compact .credit{font-size:16px}
        .tstrip{margin:6px 0}
        .tgrid{display:grid;grid-template-columns:repeat(4,1fr);gap:8px}
        .tcol{background:var(--track);border-top:4px solid var(--ink);padding:10px 8px;text-align:center}
        .tcol:last-child{border-top-color:var(--red)}
        .tyr{display:block;font:700 14px/1.2 Inter;color:var(--muted)}
        .twin{display:block;font:800 26px/1.25 Inter;color:var(--ink);margin:2px 0}
        .tcol:last-child .twin{color:var(--red)}
        .trun{display:block;font:600 13px/1.2 Inter;color:var(--muted)}
        .tcall{margin-top:8px;padding:7px 12px;border-left:4px solid var(--red);background:rgba(196,55,29,.08);font:700 16px/1.3 Inter;color:var(--ink)}
        .sbar{margin:8px 0 4px}
        .strack{display:flex;border-radius:4px;overflow:hidden;font:700 15px/1.2 Inter}
        .sleft{background:var(--ink);color:var(--ivory);padding:10px 10px;text-align:center}
        .sright{background:var(--red);color:var(--ivory);padding:10px 10px;text-align:center}
        .spark{margin:4px 0}
        .spark-img{display:block;width:100%;height:auto}
        .spark-wrap .score{font-size:60px;line-height:1.12}
        .spark-wrap .score small{font-size:21px}
        .spark-unit{font:700 15px/1.2 Inter;color:var(--muted);margin:6px 0 2px}
        .vsplit{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin:2px 0}
        .vcol{min-width:0;background:var(--track);padding:11px 12px;border-top:4px solid var(--ink);display:flex;flex-direction:column;gap:4px}
        .vcol.vright{border-top-color:var(--red);background:rgba(196,55,29,.07)}
        .vhead{font:800 18px/1.2 Inter;color:var(--ink)}
        .vsub{font:600 13px/1.2 Inter;color:var(--muted)}
        .vhero{font:800 40px/1.22 Inter;color:var(--ink);letter-spacing:-.02em;margin-top:2px}
        .vright .vhero{color:var(--red)}
        .vunit{font:700 14px/1.2 Inter;color:var(--ink);margin-bottom:2px}
        .vstat{display:flex;justify-content:space-between;border-top:1px solid rgba(0,0,0,.1);padding-top:4px;font:600 13px/1.2 Inter;color:var(--ink)}
        .vstat b{font-weight:700;color:var(--muted)}
        .dphases{margin:4px 0;display:flex;flex-direction:column;gap:10px}
        .dphead{display:grid;grid-template-columns:1fr 124px 1fr;font:700 14px/1.2 Inter;color:var(--muted);padding-bottom:6px;border-bottom:2px solid var(--ink)}
        .dphead b{text-align:center;color:var(--ink)}
        .dphead span:last-child{text-align:right}
        .dprow{display:grid;grid-template-columns:1fr 104px 1fr;align-items:center;gap:6px;padding:6px 0;border-bottom:1px solid rgba(0,0,0,.09)}
        .dpl,.dpr{min-width:0;display:flex;align-items:center;gap:6px}
        .dpl{justify-content:flex-end}
        .dplab{text-align:center;font:700 15px/1.2 Inter;color:var(--ink)}
        .dptrack{flex:1;min-width:0;height:14px;background:var(--track);display:flex}
        .dptrack.left{justify-content:flex-end}
        .dpbar{height:100%}
        .dpbar.pos{background:var(--ink)}
        .dpbar.neg{background:var(--red)}
        .dpval{font:800 16px/1.2 Inter;min-width:48px}
        .dpl .dpval{text-align:right}
        .dpval.pos{color:var(--ink)}
        .dpval.neg{color:var(--red)}
        """
        )

    def frame(self, stamp, topic, title, content, note, source, height=1350):
        return f"""<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:"><style>{self.css}</style>
        <article class="card" style="--height:{height / 1.8}px">
        <div class="mast"><img src="{self.word}" alt="CricByNumbers"><span>{fmt(stamp)}</span></div>
        <div><label>{fmt_label(topic)}</label><h2>{fmt(title)}</h2></div>{content}
        <p>{fmt_note(note)}</p><div class="credit"><div>{fmt(source)}<br>Cricsheet.org &nbsp; / &nbsp; ODC-By 1.0</div><img src="{self.mark}" alt=""></div></article>"""

    def match(self, data):
        if "sides" in data:
            table = comparison(
                [["Team", "After 15", "Last 5", "Final"]]
                + [
                    [
                        s["team"],
                        f"{s['after15']}/{s['down']}",
                        f"+{s['last5']}",
                        f"{s['final']}/{s['wickets']}",
                    ]
                    for s in data["sides"]
                ]
            )
            return self.frame(
                data["gender"] + " / T20",
                "Turning point",
                "Where the chase slipped away",
                table,
                data["slides"][0]["title"],
                data["event"] + " · " + data["date"],
            )
        mode = data["mode"]
        heading = {
            "bat": "Batting acceleration",
            "running": "Ten balls faced",
            "dots": "Dot-ball pressure",
        }[mode]
        rows = []
        for row in data["rows"]:
            cells = "".join(
                f'<b class="{"hit" if x >= (2 if mode == "running" else 4) else ""}">{x}</b>'
                for x in row["runs"]
            )
            rows.append(
                f'<div class="line"><span>{fmt(row["label"])}</span><span>{sum(row["runs"])} runs</span></div><div class="seq">{cells}</div>'
            )
        return self.frame(
            {"male": "Men", "female": "Women"}.get(data["gender"], data["gender"])
            + " / "
            + data["format"],
            heading,
            data["slides"][0]["title"],
            "<div>" + "".join(rows) + "</div>",
            data["detail"] + ". " + data["note"],
            data["fixture"] + " · " + data["date"],
        )

    def stat(self, parts, dates, label, height):
        topic, name, value, measure, detail, _ = parts
        return self.frame(
            label, topic, name, score(value, measure), detail, dates, height
        )

    def slide(self, data, f, index):
        if data.get("wpl_draft", {}).get("engine")==6:
            from .strategy_views import frame
            topic = data["topic"]
            if "production" in data:
                topic = "WPL 2027 preview · " + topic.split(" · ")[0]
            return frame(self,data["competition"],data["scope"],topic,data["slides"],index-1)
        if "layout" in f and data.get("wpl_draft", {}).get("engine") == "5.1":
            from .story_layout import frame
            return frame(self, data, f, index)
        if "finding" in f:
            from .story_graphics import frame

            return frame(self, data, f, index)
        bars = f.get("bars")
        value = f["value"]
        title = f["title"] if f["title"] != data["competition"] else f["unit"]
        content = score(value, "" if title == f["unit"] else f["unit"])
        period = f.get("period", "")
        if "windows" in f:
            content = comparison(
                [["Overs", "Scored", "Net", "Against"]]
                + [
                    [label, row["runs"], f"{row['margin']:+}", row["conceded"]]
                    for label, row in zip(("1–6", "7–12"), f["windows"], strict=True)
                ]
            )
        elif bars:
            period = f"{bars[0][0]} – {bars[-1][0]}"
            content = "<div>" + content + chart(bars) + "</div>"
        elif f.get("sparkline"):
            spec = f["sparkline"]
            content = (
                '<div class="spark-wrap">'
                + (score(value, "" if title == f["unit"] else f["unit"]) if value else "")
                + sparkline(spec["points"], spec.get("unit", ""), spec.get("fmt", "{:.2f}"))
                + "</div>"
            )
        elif f.get("title_strip"):
            ts = f["title_strip"]
            content = (
                "<div>"
                + (score(value, "" if title == f["unit"] else f["unit"]) if value else "")
                + title_strip(ts["seasons"], ts.get("callout", ""))
                + "</div>"
            )
        elif f.get("split_bar"):
            sb = f["split_bar"]
            content = (
                "<div>"
                + (score(value, "" if title == f["unit"] else f["unit"]) if value else "")
                + split_bar(sb["left_label"], sb["left_val"], sb["right_label"], sb["right_val"])
                + "</div>"
            )
        elif f.get("versus_split"):
            vs = f["versus_split"]
            content = versus_split(vs["left"], vs["right"])
        elif f.get("diverging_phases"):
            dp = f["diverging_phases"]
            content = diverging_phases(dp["left_name"], dp["right_name"], dp["phases"])
        elif f["title"] in ("Team share", "Boundary share") and value.endswith("%"):
            percent = float(value[:-1])
            if not 0 <= percent <= 100:
                raise ValueError("Invalid percentage")
            content = f'<div>{content}<div class="bar"><div style="width:{percent}%"></div></div></div>'
        return self.frame(
            f"{index:02} / {len(data['slides']):02}",
            data["competition"],
            title,
            content,
            f"{len(bars)} seasons" if bars else f["detail"],
            " · ".join(filter(None, [f.get("scope_label", data["name"]), period])),
        )


def score(value, unit):
    return f'<div class="score">{fmt(value)}<small>{fmt(unit)}</small></div>'


def show(page, html):
    page.set_content(html)
    ok = page.evaluate("""async () => {
        await document.fonts.ready;
        await Promise.all([...document.images].map(i=>i.decode()));
        if(![...document.fonts].every(f=>f.status==='loaded'))return false;
        const card=document.querySelector('.card');
        const fits=()=>[...card.querySelectorAll(".plot b,.plot span")].every(el=>el.getClientRects().length===1 && el.getBoundingClientRect().height<65) && [card,...card.querySelectorAll('*')].every(e=>{
            const r=e.getBoundingClientRect();
            return r.right<=innerWidth+1 && r.bottom<=innerHeight+1 &&
              e.scrollWidth<=e.clientWidth+2 && e.scrollHeight<=e.clientHeight+2;
        });
        if(fits())return true;
        card.classList.add('compact');
        return fits();
    }""")
    if not ok:
        raise ValueError(
            "A2 font or layout check failed. Review the content before export."
        )
