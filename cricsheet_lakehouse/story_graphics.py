"""Small, mobile-first set of relationship-based A2.2 chart layouts."""

from html import escape
from math import isfinite

STYLE = """<style>
.card{--label-size:21px;--number:32px;--gap:12px;--rail:18px}
.card h2{text-wrap:balance;font-size:46px;line-height:1.07}
.card p{font:530 23px/1.32 Inter;text-wrap:pretty}
.card .viz{font-size:var(--label-size);font-weight:640}
.viz .measure{font-weight:730;color:var(--credit);margin-bottom:16px}
.viz .hero{color:var(--red);font:840 106px/1 Inter;letter-spacing:-.065em;margin-bottom:14px}
.viz .rail{height:var(--rail);background:var(--track);position:relative}
.viz .rail b,.viz .rail i{position:absolute;display:block;height:100%;background:var(--ink)}
.viz .rail i{left:50%;top:0;width:3px;height:100%}
.viz .rail .focus,.viz .focus{background:var(--red);color:var(--ivory)}
.viz .axis{font-size:19px;display:flex;justify-content:space-between;margin-top:16px}
.viz .data{display:flex;align-items:center;justify-content:space-between;gap:var(--gap);margin-top:var(--gap)}
.viz .data b{font-size:var(--number)}
.viz .cols{display:grid;gap:6px}
.viz .cell{text-align:center;padding:14px 0;background:var(--track);border-top:4px solid}
.viz .cell b{display:block;font-size:var(--number);margin-top:9px}
.viz .cell.best{color:var(--label);border-color:var(--red)}
.viz .cut{display:flex;height:42px;gap:3px;margin:14px 0}
.viz .cut b{background:var(--ink)}.viz .cut b:first-child{background:var(--red)}
.card.compact .viz{--gap:8px;--number:29px}
</style>"""


def choose(f, width=540):
    labels = f["comparison_group"]
    v = f["values"]
    if not f["eligible"] or any(x is None or not isfinite(x) for x in v):
        raise ValueError("Unqualified chart")
    if len(v) == 1:
        return "hero"
    if len(v) > 5 or max(len(str(x)) for x in labels) > 26:
        return "summary"
    if len(v) > 4 and (f["unit"] == "net RPO" or min(v) < 0):
        return "summary"
    if f["relationship"] == "composition" and min(v) >= 0 and sum(v) > 0:
        return "stack"
    if f["unit"] == "net RPO" or min(v) < 0:
        return "diverging"
    if (
        f["relationship"] == "series"
        and len(v) >= 3
        and all(len(str(k)) <= 5 for k in labels)
        and width / len(v) >= 100
    ):
        return "line"
    return "bars"


def number(v, unit):
    if unit == "net RPO":
        return f"{v:+.2f}" if round(v, 2) else "0.00"
    if unit == "RPO":
        return f"{v:.2f}"
    if unit == "%":
        return f"{v:.1f}%"
    if unit == "runs":
        return f"{v:.1f}"
    return str(v)


def slide(f, title, label, note, *, context, hero=None, timeline=None, pairs=None):
    chart = choose(f)
    labels = list(map(str, f["comparison_group"]))
    values = f["values"]
    display = [number(v, f["unit"]) for v in values]
    focus = [i for i, r in enumerate(f["rank"]) if r == 1]
    if len(focus) == len(values):
        focus = []
    if timeline:
        labels = [str(y) for y, t in timeline]
        display = [t for y, t in timeline]
        chart = "timeline" if len(labels) <= 5 else "summary"
        focus = []
    if hero is not None:
        chart = "hero"
    if pairs:
        chart = "pairs"
        display = [" / ".join(f"{x:.2f}" for x in col) for col in zip(*pairs)]
    if chart == "summary":
        idx = focus[0] if focus else len(labels) - 1
        hero = display[idx]
        label += " · " + labels[idx]
    detail = ", ".join(f"{k} {v}" for k, v in zip(labels, display))
    if chart in ("summary", "hero"):
        detail = hero or display[0]
    copy = f"{label} — {detail}. {note}"
    return {
        "finding": f["id"],
        "chart": chart,
        "title": title,
        "unit": label,
        "detail": note,
        "value": hero or display[0],
        "labels": labels,
        "values": values,
        "display": display,
        "focus": focus,
        "context": context,
        "copy": copy,
        "alt": f"{title}. {copy}".replace("?.", "?"),
    }


def graphic(f):
    kind = f["chart"]
    v = f["values"]
    focus = f["focus"]
    labels = list(map(escape, f["labels"]))
    nums = list(map(escape, f["display"]))
    label = f'<div class="measure">{escape(f["unit"])}</div>'
    if kind in ("hero", "summary"):
        return f'<div class="viz"><div class="hero">{escape(f["value"])}</div>{label}</div>'
    parts = ['<div class="viz">', label]
    if kind == "timeline":
        parts.append(
            f'<div class="cols" style="grid-template-columns:repeat({len(labels)},1fr)">'
        )
        for k, n in zip(labels, nums):
            parts.append(f'<div class="cell">{k}<b>{n}</b></div>')
        parts.append("</div>")
    elif kind == "line":
        # Direct labels and an explicit local scale. Keep points away from the frame.
        low, high = (
            (0, 100) if f["finding"].endswith("/League wins") else (min(v), max(v))
        )
        span = high - low
        xy = [
            (52 + i * 436 / (len(v) - 1), 135 - (x - low) * 82 / span if span else 90)
            for i, x in enumerate(v)
        ]
        points = " ".join(f"{x},{y}" for x, y in xy)
        parts.append(
            f'<div class="plot" style="position:relative;height:210px"><svg style="height:200px" viewBox="0 0 540 200"><path d="M4 153 H536" stroke="var(--credit)"/><polyline points="{points}" stroke="var(--ink)" stroke-width="4" fill="none"/>'
        )
        for i, (x, y) in enumerate(xy):
            color = "var(--label)" if i in focus else "var(--ink)"
            parts.append(
                f'<circle cx="{x}" cy="{y}" r="{9 if i in focus else 6}" fill="{color}"/>'
            )
        parts.append("</svg>")
        for i, (x, y) in enumerate(xy):
            color = "var(--label)" if i in focus else "var(--ink)"
            parts.append(
                f'<b style="white-space:nowrap;position:absolute;left:{x / 5.4}%;transform:translateX(-50%);top:{y - 48}px;color:{color};font-size:26px">{nums[i]}</b><span style="white-space:nowrap;position:absolute;left:{x / 5.4}%;transform:translateX(-50%);top:162px">{labels[i]}</span>'
            )
        parts.append("</div>")
    else:
        peak = f.get("scale", max(map(abs, v))) or 1
        signed = kind == "diverging"
        if kind == "stack":
            parts.append(
                '<div class="cut">'
                + "".join(f'<b style="flex:{x}"></b>' for x in v)
                + "</div>"
            )
        for i, (k, n, x) in enumerate(zip(labels, nums, v)):
            parts.append(f'<div class="data">{k}<b>{n}</b></div>')
            if kind in ("stack", "pairs"):
                continue
            width = abs(x) / peak * (50 if signed else 100)
            left = (50 - width if x < 0 else 50) if signed else 0
            accent = "focus" if i in focus else ""
            parts.append(
                f'<div class="rail"><b class="{accent}" style="left:{left}%;width:{width}%"></b>'
                + ("<i></i>" if signed else "")
                + "</div>"
            )
        if signed:
            parts.append(
                '<div class="axis" style="display:grid;grid-template-columns:1fr auto 1fr"><span>Behind</span><span>0</span><span style="text-align:right">Ahead</span></div>'
            )
    html="".join(parts)+"</div>"
    if f.get("axis"):
        html=html.replace(">Behind<",">Decrease<").replace(">Ahead<",">Increase<")
    return html


def frame(theme, data, f, index):
    page = theme.frame(
        f"{index:02} / {len(data['slides']):02}",
        data["campaign"] + " · " + data["topic"],
        f["title"],
        graphic(f),
        f["detail"],
        data["competition"]
        + " · "
        + data["period"]
        + " / "
        + (
            data["competition"] + " registry"
            if f["chart"] == "stack" or data["wpl_draft"]["deck_id"] == "venues"
            else "Match archive"
        ),
    )
    return page.replace("</style>", "</style>" + STYLE, 1)
