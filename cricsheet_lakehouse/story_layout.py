"""A2.2 treatments for structured findings."""

from html import escape

from .story_graphics import STYLE, graphic

CSS = """<style>
.card .viz{font-size:23px;--number:36px;--rail:20px;overflow-wrap:break-word}
.card .viz .hero{font-size:125px}
.card .credit{font-size:17px}
.card .mast span{font-size:19px}
.card .duo{display:grid;grid-template-columns:1fr 1fr;gap:12px}
.duo .side{background:var(--track);padding:16px 9px;border-top:6px solid var(--ink);text-align:center}
.duo .side.emphasis{border-color:var(--red)}
.duo b{display:block;font-size:56px;letter-spacing:-.05em;margin-top:10px}
.duo .side.emphasis b,.redtext{color:var(--label)}
.card .viz .cell b{font-size:40px}
.card .viz .cell:nth-child(even){border-color:var(--red)}
.units{display:grid;grid-template-columns:repeat(var(--cols),1fr);gap:10px;margin:20px 0}
.units i{aspect-ratio:1;background:var(--ink);border-radius:50%}
.units .new{background:var(--red)}
.viz .result{display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid var(--credit);padding:6px 0}
.result b{font-size:30px}
.card .viz.tight{--number:28px;--rail:14px;--gap:6px}
.card .tight .measure{margin-bottom:6px}
.card .tight .axis{margin-top:7px}
.card .viz .cut{gap:0}
.card .viz .cut b{flex-basis:0}
</style>"""

DARK = """<style>
.card{background:#1c1917;--ink:#faf4e8;--track:#38332e;--credit:#eee4d6;--label:#ff8676;--red:#ff6756;color:var(--ink)}
.card .mast img,.card .credit img{filter:brightness(0) invert(95%)}
.card h2,.card p,.card .mast span,.card .credit{color:var(--ink)}
.card label{color:var(--label)}
</style>"""


def visual(c):
    k = c["layout"]
    v = c["values"]
    lab = list(map(escape, c["labels"]))
    nums = list(map(escape, c["display"]))
    title = f'<div class="measure">{escape(c["unit"])}</div>'
    body = ""
    if k == "venue":
        body = f'<div class="duo"><div class="side">{lab[v.index(0)]}<b style="font-size:40px">Debut</b></div><div class="side emphasis">{lab[v.index(max(v))]}<b style="font-size:40px">{max(v)}</b></div></div>'
    elif k in ("change", "paired"):
        body = '<div class="duo">'
        for i in [0, -1]:
            accent = (
                "emphasis"
                if (k == "change" and i == -1) or (k == "paired" and v[i] > min(v))
                else ""
            )
            body += f'<div class="side {accent}">{lab[i]}<b>{nums[i]}</b></div>'
        body += "</div>"
        if k == "change" and len(v) > 2:
            body += (
                '<div class="data">'
                + "".join(
                    f"<span>{a} · {b}</span>" for a, b in zip(lab[1:-1], nums[1:-1])
                )
                + "</div>"
            )
    elif k == "results":
        body = "".join(
            f'<div class="result">{a}<b>{b}</b></div>' for a, b in zip(lab, nums)
        )
    elif k == "units":
        n = sum(v)
        cols = next((i for i in range(min(n, 10), 3, -1) if n % i == 0), min(8, n))
        body = (
            f'<div class="units" style="--cols:{cols}">'
            + "".join(
                '<i class="new"></i>' if j < v[0] else "<i></i>" for j in range(n)
            )
            + "</div>"
        )
        body += f'<div class="data"><span class="redtext">{lab[0]} · {nums[0]}</span><span>{lab[1]} · {nums[1]}</span></div>'
    elif k == "signed":
        y = lambda x: 138 - 89 * (x - min(v)) / (max(v) - min(v))
        pts = [(60 + i * 420 / (len(v) - 1), y(x)) for i, x in enumerate(v)]
        path = " ".join(f"{x},{h}" for x, h in pts)
        body = f'<div style="position:relative"><svg viewBox="0 0 540 232" style="width:100%;display:block"><path d="M0 {y(0)}H510" stroke="var(--credit)" stroke-dasharray="6 5" stroke-width="2"/><polyline points="{path}" stroke="var(--ink)" stroke-width="4" fill="none"/>'
        overlay = f'<span style="position:absolute;right:0;top:{y(0) - 15}px">0</span>'
        for (x, h), a, b in zip(pts, lab, nums):
            year, _, event = a.partition(" · ")
            color = "var(--label)" if event else "var(--ink)"
            body += f'<circle cx="{x}" cy="{h}" r="8" fill="{color}"/>'
            for top, text, size in [(h - 54, b, 28), (157, year, 23), (187, event, 22)]:
                if text:
                    overlay += f'<b style="position:absolute;left:{x / 5.4}%;transform:translateX(-50%);top:{top}px;color:{color};font-size:{size}px">{text}</b>'
        body += "</svg>" + overlay + "</div>"
    elif k == "chase":
        return graphic(
            dict(
                c,
                chart="bars",
                labels=lab[:2],
                values=v[:2],
                display=nums[:2],
                unit="Results by batting order",
            )
        )
    else:
        g = graphic(dict(c, chart="stack" if k == "stack" else c["chart"]))
        if k == "stack":
            g = graphic(dict(c, chart="stack", values=[100 * x / sum(v) for x in v]))
        return (
            g.replace('class="viz"', 'class="viz tight"')
            if k == "diverging" and len(v) == 4
            else g
        )
    return '<div class="viz">' + title + body + "</div>"


def frame(theme, data, c, index):
    registry = c["layout"] == "units" or c["finding"].startswith("Venues/")
    source = (
        data["competition"]
        + " · "
        + data["period"]
        + (" / League registry" if registry else " / Match archive")
    )
    page = theme.frame(
        f"{index:02} / {len(data['slides']):02}",
        data["campaign"] + " · " + data["topic"],
        c["title"],
        visual(c),
        c["detail"],
        source,
    )
    return page.replace(
        "</style>",
        "</style>" + STYLE + CSS + (DARK if c["variant"] == "charcoal" else ""),
        1,
    )
