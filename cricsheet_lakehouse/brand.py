"""Optional private A2.2 brand pack for the local Playwright exporters."""

import base64
import json
import hashlib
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
        const fits=()=>[card,...card.querySelectorAll('*')].every(e=>{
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
