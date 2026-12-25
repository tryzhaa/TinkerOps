"""Poster layouts, colours and the three-size HTML templates.

The model only ever picks from `LAYOUTS` and `PALETTE` and writes a short headline;
it never produces imagery or markup (docs/agents.md). The HTML is built here, from the
brief and the pick, with every value escaped.
"""

from dataclasses import dataclass
from datetime import datetime
from html import escape
from typing import Any
from zoneinfo import ZoneInfo

HEADLINE_MAX = 60
LAYOUTS: dict[str, str] = {
    "bold-band": "Large title across a coloured band at the top",
    "split": "Colour panel on the left, details on the right",
    "frame": "Centred title inside a coloured frame",
}
PALETTE: dict[str, tuple[str, str]] = {
    # name: (background, text) - each pair keeps a contrast ratio above 4.5.
    "midnight": ("#14213d", "#ffffff"),
    "forest": ("#1b4332", "#ffffff"),
    "crimson": ("#9d0208", "#ffffff"),
    "amber": ("#ffb703", "#1a1a1a"),
    "sky": ("#caf0f8", "#1a1a1a"),
    "slate": ("#343a40", "#ffffff"),
}
SIZES = {"feed": (1080, 1350), "story": (1080, 1920), "whatsapp": (1080, 1080)}
_DEFAULT_COLOUR = {"study_jam": "forest", "workshop": "midnight", "talk": "crimson"}


@dataclass(frozen=True)
class PosterChoice:
    layout: str
    colour: str
    headline: str

    def as_content(self) -> dict[str, str]:
        return {"layout": self.layout, "colour": self.colour, "headline": self.headline}


def default_choice(event_type: str, title: str) -> PosterChoice:
    return PosterChoice(
        "bold-band", _DEFAULT_COLOUR.get(event_type, "midnight"), title[:HEADLINE_MAX].strip()
    )


def check_choice(layout: str, colour: str, headline: str) -> list[str]:
    problems = []
    if layout not in LAYOUTS:
        problems.append(f"Unknown layout {layout!r}; choose one of {', '.join(LAYOUTS)}.")
    if colour not in PALETTE:
        problems.append(f"Unknown colour {colour!r}; choose one of {', '.join(PALETTE)}.")
    if not headline.strip():
        problems.append("The headline is empty.")
    if len(headline) > HEADLINE_MAX:
        problems.append(f"{len(headline)} characters; the headline limit is {HEADLINE_MAX}.")
    if "<" in headline or ">" in headline:
        problems.append("The headline must be plain text.")
    return problems


def poster_html(brief: dict[str, Any], choice: dict[str, str], size: str, timezone: str) -> str:
    """One poster at one size. Unknown values fall back to the defaults, never to raw input."""
    width, height = SIZES[size]
    background, ink = PALETTE.get(choice.get("colour", ""), PALETTE["midnight"])
    layout = choice.get("layout") if choice.get("layout") in LAYOUTS else "bold-band"
    start: datetime = brief["starts_at"].astimezone(ZoneInfo(timezone))
    when = f"{start:%A, %d %B} · {start:%I:%M %p}".replace(" 0", " ").replace("· 0", "· ")
    where = brief.get("venue_text") or "Online"
    e = escape
    headline = e(choice.get("headline") or brief["title"])
    details = (
        f"<p>{e(when)}</p><p>{e(str(where))}</p>"
        f"<p>With {e(brief['mentor_text'])}</p>"
        f"<p class='aud'>{e(', '.join(brief['target_departments']))} · "
        f"year {e(', '.join(brief['target_years']))}</p>"
    )
    scale = height / 1350
    css = f"""
*{{box-sizing:border-box}}body{{margin:0;width:{width}px;height:{height}px;
font-family:Helvetica,Arial,sans-serif;background:{background};color:{ink};overflow:hidden}}
h1{{font-size:{int(96 * scale)}px;line-height:1.05;margin:0}}
p{{font-size:{int(44 * scale)}px;margin:.4em 0}}.aud{{opacity:.85}}
.band{{padding:{int(90 * scale)}px 80px}}.body{{padding:0 80px}}
.split{{display:flex;height:100%}}.split .l{{flex:1;padding:80px;display:flex;align-items:center}}
.split .r{{flex:1;padding:80px;background:{ink};color:{background};display:flex;
flex-direction:column;justify-content:center}}
.frame{{height:100%;padding:60px}}.frame .in{{height:100%;border:12px solid {ink};padding:80px;
display:flex;flex-direction:column;justify-content:center;text-align:center}}
.tag{{font-size:{int(32 * scale)}px;letter-spacing:.2em;text-transform:uppercase}}"""
    if layout == "split":
        inner = (
            f"<div class='split'><div class='l'><h1>{headline}</h1></div>"
            f"<div class='r'>{details}</div></div>"
        )
    elif layout == "frame":
        inner = f"<div class='frame'><div class='in'><h1>{headline}</h1>{details}</div></div>"
    else:
        inner = f"<div class='band'><h1>{headline}</h1></div><div class='body'>{details}</div>"
    return (
        f"<!doctype html><html><head><meta charset='utf-8'><style>{css}</style></head>"
        f"<body>{inner}</body></html>"
    )
