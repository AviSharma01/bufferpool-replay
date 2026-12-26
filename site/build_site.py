"""Build the hosted demo into _site/: a front page, and the viewer and sweep
pages for the committed traces, made by the release engine exactly as the CLI
makes them, then hardened for the web.

    python site/build_site.py           # builds the release engine first
    python site/check_site.py           # then check what was built

Per page:
- hosted names: a names block (`<script id="labels">`) gives the page its
  professional title and wording; the CLI's pages carry none;
- the Google Fonts links are replaced by the font files in site/fonts/, so a
  visitor's browser asks no other site for anything;
- a short script (site/frame.js) fits it into my portfolio's frame, and does
  nothing when the page is on its own;
- a Content-Security-Policy lets only the page's own scripts and styles run
  (by their SHA-256), fonts and images come only from the site, and nothing
  else is fetched, framed or submitted.

The front page (site/index.html) takes its ranges from site/headline.json, which
verify/findings.py writes and checks, its results and curve from the sweeps just
built, and its two pools from the built replay, at the step its link opens
(Playwright). The build stops if a sentence there no longer holds. The grid page
(site/grid.html) takes its numbers and its sentence from site/grid.json, written
and checked the same way.

The local tool is unchanged: pages the CLI writes keep their names and still
load Google Fonts.
"""

from __future__ import annotations

import base64
import functools
import hashlib
import html
import http.server
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(REPO / "verify"))
import compare  # noqa: E402

OUT = REPO / "_site"
FONTS = HERE / "fonts"
FRONT = HERE / "index.html"
NUMBERS = HERE / "headline.json"
GRID = HERE / "grid.html"
GRID_NUMBERS = HERE / "grid.json"
FRAME = HERE / "frame.js"  # what every page does when it is inside a frame
REPO_URL = "https://github.com/AviSharma01/bufferpool-replay"
SITE_URL = "https://avisharma01.github.io/bufferpool-replay/"  # where Pages serves _site/
CARD = HERE / "card.html"  # the picture a shared link shows, made at build time
ICON = HERE / "favicon.svg"
FRONT_ABOUT = (
    "Real SQLite queries replayed page by page through nine buffer-pool eviction policies, "
    "from plain LRU to the rules PostgreSQL and InnoDB use."
)
GRID_ABOUT = "How much each policy saves over LRU as full-table reports run more or less often."


# The simple view's words, for a link with view=simple and these two pools. Each
# line holds from its step on; check_site.py holds every claim to the run.
STORY = {
    "open": "lru",
    "with": "pg",
    "step": 32,  # where it opens
    "table": "orders",  # what the report reads: its pages are tinted
    # in place of "Now: ...", where the last lookup would seem to contradict the story
    "now": [
        {
            "step": 43,
            "text": "Now: look up user 42 again. This time its pages are in memory for both.",
        },
        {
            "step": 45,
            "text": "End of the run. This time, user 42's pages were in memory for both.",
        },
    ],
    "said": [
        {
            "step": 1,
            "text": "LRU and PostgreSQL-style get the same requests, one page at a time.",
        },
        {
            "step": 15,
            "text": "A report is reading the whole orders table. Both pools have to make room "
            "for its pages.",
        },
        {
            "step": 32,
            "text": "A report just read the whole orders table. LRU threw out three pages the "
            "next lookup needs. PostgreSQL-style kept them.",
        },
        {
            "step": 35,
            "text": "That one lookup cost LRU three trips to disk. PostgreSQL-style needed none.",
        },
        {
            "step": 45,
            "text": "That one lookup cost LRU three trips to disk. PostgreSQL-style needed none. "
            "Over this short run it's close, 25 hits to 24.",
            "link": "The gap grows when reports keep running.",
            "href": "../reports/",
        },
    ],
}


@dataclass(frozen=True)
class Page:
    name: str  # folder on the site
    kind: str  # "viewer" or "sweep"
    trace: str  # committed trace, relative to traces/
    label: str  # its title on the site
    about: str  # what it says when its link is shared
    story: dict | None = None  # its simple view
    listed: tuple[str, str] | None = None  # its name and line in the front page's list


PAGES = [
    Page(
        "shop",
        "viewer",
        "shop.trace.json",
        "Online store, one session",
        "Nine queries, every policy, step by step",
        STORY,
    ),
    Page(
        "checkout",
        "viewer",
        "checkout.trace.json",
        "Checkout, write-heavy",
        "Orders placed and stock updated, step by step",
        listed=("Checkout, write-heavy", "orders placed, stock updated"),
    ),
    Page(
        "reports",
        "sweep",
        "reports.trace.json.gz",
        "Online store with reporting",
        "Store queries plus periodic full-table reports",
    ),
    Page(
        "oltp",
        "sweep",
        "oltp.trace.json.gz",
        "Online store (OLTP)",
        "Store queries alone: lookups and short scans",
        listed=("Online store, no reports", "lookups and short scans"),
    ),
    Page(
        "ranges",
        "sweep",
        "ranges.trace.json.gz",
        "Range scans",
        "Short range queries over an index",
        listed=("Range scans", "short ranges over an index"),
    ),
    Page(
        "warehouse",
        "sweep",
        "warehouse.trace.json.gz",
        "Order entry (OLTP)",
        "New orders, payments, deliveries and stock checks",
        listed=("Order entry", "new orders, payments and deliveries"),
    ),
]
VIEWER_FRAMES = "8"


# What "Watch it" on the front page opens: the simple view, at the step pictured there.
WATCH = "shop/#step=32&open=lru&with=pg&view=simple"
NEEDED = 3  # pages the lookup at that step needs, as the front page says

# What the pages load from Google Fonts today; the build refuses to run if the
# templates change, so a new font can't slip through unhosted.
GOOGLE_FONTS = (
    '<link rel="preconnect" href="https://fonts.googleapis.com">\n'
    '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>\n'
    '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Funnel+Display'
    ':wght@400&family=Source+Code+Pro:wght@400&display=swap">\n'
)
# Both are the makers' own WOFF2 files, unchanged. Funnel Display Regular is the
# only weight the pages use (github.com/Dicotype/Funnel, version 1.001). Source
# Code Pro is one variable file (github.com/adobe-fonts/source-code-pro); its
# licence reserves the name "Source", so a subset (a modified version) couldn't
# be served under it.
FONT_FACES = [
    # family, file, weight
    ("Funnel Display", "funnel-display.woff2", "400"),
    ("Source Code Pro", "source-code-pro.woff2", "200 900"),
]
FONT_LICENCES = ["OFL-funnel-display.txt", "OFL-source-code-pro.txt"]
THEMES = ("light", "dark")

SCRIPT = re.compile(r"<script(?P<attrs>[^>]*)>(?P<body>.*?)</script>", re.S)
STYLE = re.compile(r"<style>(?P<body>.*?)</style>", re.S)
CHARSET = '<meta charset="utf-8">\n'
SLOT = re.compile(r"\{\{(\w+)\}\}")


def font_css(prefix: str) -> str:
    """@font-face rules for the hosted fonts; prefix leads from the page to /fonts."""
    return "".join(
        f'@font-face{{font-family:"{family}";font-style:normal;font-weight:{weight};'
        f'font-display:swap;src:url({prefix}fonts/{file}) format("woff2")}}\n'
        for family, file, weight in FONT_FACES
    )


def digest(text: str) -> str:
    return "'sha256-" + base64.b64encode(hashlib.sha256(text.encode()).digest()).decode() + "'"


def runs_as_code(attrs: str) -> bool:
    """A script element the browser executes: anything but a JSON data block."""
    return 'type="application/json"' not in attrs


def policy(page: str) -> str:
    """The Content-Security-Policy for a page: its own scripts and styles only."""
    scripts = [digest(m["body"]) for m in SCRIPT.finditer(page) if runs_as_code(m["attrs"])]
    styles = [digest(m["body"]) for m in STYLE.finditer(page)]
    parts = [
        "default-src 'none'",
        "script-src " + (" ".join(scripts) or "'none'"),
        "style-src " + (" ".join(styles) or "'none'"),
        "font-src 'self'",
        "img-src 'self'",
        "base-uri 'none'",
        "form-action 'none'",
    ]
    return "; ".join(parts)


@dataclass(frozen=True)
class Share:
    """How a page introduces itself when its link is shared, and its tab icon."""

    path: str  # on the site, as "" or "grid/"
    title: str
    description: str


def head_tags(share: Share, prefix: str, page: str) -> str:
    """The tab icons, and the title, words and picture a shared link shows (the
    picture's address must be absolute)."""
    esc = html.escape
    tags = [
        f'<link rel="icon" href="{prefix}favicon.svg" type="image/svg+xml">',
        f'<link rel="icon" href="{prefix}favicon-32.png" sizes="32x32" type="image/png">',
        f'<link rel="apple-touch-icon" href="{prefix}apple-touch-icon.png">',
        '<meta property="og:type" content="website">',
        '<meta property="og:site_name" content="Bufferpool Replay">',
        f'<meta property="og:title" content="{esc(share.title)}">',
        f'<meta property="og:description" content="{esc(share.description)}">',
        f'<meta property="og:url" content="{SITE_URL}{share.path}">',
        f'<meta property="og:image" content="{SITE_URL}card.png">',
        '<meta property="og:image:width" content="1200">',
        '<meta property="og:image:height" content="630">',
        '<meta property="og:image:alt" content="Which pages should a database keep in memory? '
        'Real SQLite queries, replayed page by page through nine eviction policies.">',
        '<meta name="twitter:card" content="summary_large_image">',
    ]
    if '<meta name="description"' not in page:
        tags.insert(0, f'<meta name="description" content="{esc(share.description)}">')
    return "\n".join(tags) + "\n"


def lock(page: str, prefix: str, share: Share) -> str:
    """Host the fonts, add the icons, share tags and frame script, then the
    policy, computed last from the page as served, so every hash matches."""
    if page.count(CHARSET) != 1:
        raise ValueError("the page's head changed: update CHARSET in build_site.py")
    if page.count("</head>") != 1:
        raise ValueError("the page needs exactly one </head>")
    frame = f"<script>\n{FRAME.read_text(encoding='utf-8')}</script>\n"
    page = page.replace("</head>", head_tags(share, prefix, page) + frame + "</head>", 1)
    page = page.replace("<style>", "<style>\n" + font_css(prefix), 1)
    meta = f'<meta http-equiv="Content-Security-Policy" content="{policy(page)}">\n'
    return page.replace(CHARSET, CHARSET + meta, 1)


def json_block(data: dict) -> str:
    """JSON a page reads but never runs; '<' escaped so it can't close the tag."""
    return json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")


def harden(page: str, prefix: str, share: Share, labels: dict | None = None) -> str:
    """An engine-made page, ready for the web: Google Fonts swapped for the
    hosted files, the names block added, then the policy."""
    if page.count(GOOGLE_FONTS) != 1:
        raise ValueError("the page's head changed: update GOOGLE_FONTS in build_site.py")
    if "<script src" in page or '<link rel="stylesheet"' in page.replace(GOOGLE_FONTS, ""):
        raise ValueError("the page loads an outside script or style; the policy allows none")
    page = page.replace(GOOGLE_FONTS, "")
    if labels:
        block = f'<script id="labels" type="application/json">{json_block(labels)}</script>\n'
        page = page.replace("</head>", block + "</head>", 1)
    return lock(page, prefix, share)


def fill(template: str, slots: dict[str, str], what: str = "front page") -> str:
    """Fill every {{name}}; refuse a slot left empty or a name not in the template."""
    names = set(SLOT.findall(template))
    if names != set(slots):
        raise ValueError(f"{what} slots differ: template {sorted(names)}, given {sorted(slots)}")
    return SLOT.sub(lambda m: slots[m[1]], template)


def embedded(page: str, name: str) -> dict:
    """The data block a built page carries, by its id."""
    blocks = [m["body"] for m in SCRIPT.finditer(page) if f'id="{name}"' in m["attrs"]]
    if len(blocks) != 1:
        raise ValueError(f"expected one {name!r} data block in the page, found {len(blocks)}")
    return json.loads(blocks[0])


def at_half(sweep: dict) -> dict[str, dict]:
    """Every policy's point at the biggest pool holding at most half the database."""
    frames = max(f for f in sweep["sizes"] if f <= sweep["pages"] / 2)
    return {p["policy"]: p for p in sweep["points"] if p["frames"] == frames}


def results(sweeps: dict[str, dict]) -> dict[str, str]:
    """The front page's figures for one workload each, at half the database. Refuses
    to build if a sentence that has no figure in it stops being true."""
    half = at_half(sweeps["reports"])

    def less(policy: str, key: str) -> str:
        return f"{100 * (1 - half[policy][key] / half['lru'][key]):.0f}%"

    if len({p["disk_reads"] for p in at_half(sweeps["warehouse"]).values()}) != 1:
        raise ValueError("order entry: the nine methods no longer read the same number of pages")
    for name in ("reports", "oltp"):
        lru = {p["frames"]: p["disk_reads"] for p in sweeps[name]["points"] if p["policy"] == "lru"}
        for c in sweeps[name]["sqlite_cache"]:
            if abs(c["reads"] / lru[c["pages"]] - 1) > 0.01:
                raise ValueError(f"{name}: LRU isn't within 1% of SQLite's own cache any more")
    return {
        "pg_reads": less("pg", "disk_reads"),
        "pg_hdd": less("pg", "hdd_ms_per_query"),
        "pg_ssd": less("pg", "ssd_ms_per_query"),
        "sieve_reads": less("sieve", "disk_reads"),
        "opt_reads": less("opt", "disk_reads"),
        "sieve_memory": f"{half['sieve']['lru_frames'] / half['sieve']['frames']:.1f}×",
    }


CURVES = [("lru", "LRU", 190), ("sieve", "SIEVE", 236), ("opt", "Optimal", 292)]  # legend x


def curve_svg(sweep: dict) -> str:
    """The reports workload's disk reads per query against memory (each step to the
    right is as many times bigger), from zero up, for three of the nine."""
    left, right, top, bottom = 4, 356, 8, 144
    sizes = sorted(sweep["sizes"])
    reads = {(p["policy"], p["frames"]): p["disk_reads"] for p in sweep["points"]}
    most = max(reads[p, f] for p, _, _ in CURVES for f in sizes)

    def x(f: float) -> float:
        return left + (right - left) * math.log(f / sizes[0]) / math.log(sizes[-1] / sizes[0])

    half = f"{x(sweep['pages'] / 2):.1f}"
    lines = [
        '        <svg class="curve" viewBox="0 0 360 166" role="img" aria-label="Pages read from '
        "disk against memory: they fall as memory grows, LRU highest, then SIEVE, then "
        'Optimal lowest">',
        f'          <path class="axis" d="M{left},{bottom}H{right}M{half},36V{bottom}"/>',
    ]
    for p, _, _ in CURVES:
        spots = (f"{x(f):.1f},{bottom - (bottom - top) * reads[p, f] / most:.1f}" for f in sizes)
        lines.append(f'          <path class="{p}" d="M{" ".join(spots)}"/>')
    lines.append(f'          <text x="{left}" y="160">less memory</text>')
    lines.append(f'          <text x="{half}" y="160" text-anchor="middle">half</text>')
    for p, name, at in CURVES:
        dash = "- -" if p == "opt" else "—"
        lines.append(f'          <text class="t-{p}" x="{at}" y="22">{dash} {name}</text>')
    return "\n".join([*lines, "        </svg>"])


def small_grid(data: dict) -> str:
    """The grid page's opening view as a plain table: InnoDB-style, half the database."""
    heads = {**SKEW_WORDS, "1.3": "a few dominate"}
    top = "".join(f'<th scope="col">{heads[k]}</th>' for k in data["skew"])
    rows = "\n".join(
        f'          <tr><th scope="row">every {e:,}</th>'
        + "".join(f'<td class="{shade(mid)}">{mid}%</td>' for mid, _, _ in row)
        + "</tr>"
        for e, row in zip(data["every"], data["cells"]["innodb"]["1/2"], strict=True)
    )
    return (
        "        <table>\n"
        f'          <thead><tr><th scope="col">Sales report</th>{top}</tr></thead>\n'
        f"          <tbody>\n{rows}\n          </tbody>\n        </table>"
    )


def pools_html(pools: list[dict]) -> str:
    """The two pools as the replay shows them; refuses any other story than the one
    the words beside them tell."""
    lru, pg = pools
    if [lru["kind"], lru["gone"], pg["kind"], pg["gone"]] != ["miss", NEEDED - 1, "hit", 0]:
        raise ValueError(f"the replay no longer shows what the front page says: {pools}")
    if sum("need" in c for _, c in pg["tiles"]) != NEEDED:
        raise ValueError("the lookup no longer needs three pages, all in PostgreSQL-style")
    said = {"miss": "All three pages had been dropped.", "hit": "All three are still in memory."}
    out = []
    for p in pools:
        tiles = "".join(
            f'<span class="{c}">{t}</span>' if c else f"<span>{t}</span>" for t, c in p["tiles"]
        )
        holds = ", ".join(t for t, _ in p["tiles"])
        out.append(
            f"    <div>\n      <h2>{html.escape(p['name'])}</h2>\n"
            f'      <div class="tiles" role="img" aria-label="In memory: {holds}">{tiles}</div>\n'
            f'      <p class="small"><span class="k {p["kind"]}">{p["kind"].title()}.</span> '
            f"{said[p['kind']]}</p>\n    </div>"
        )
    return "\n".join(out)


def front_page(sweeps: dict[str, dict], pools: list[dict]) -> str:
    """The front page, from the built sweeps and the replay's two pools."""
    numbers = json.loads(NUMBERS.read_text(encoding="utf-8"))
    grid = json.loads(GRID_NUMBERS.read_text(encoding="utf-8"))
    listed = "\n".join(
        f'      <li><a href="{p.name}/">{html.escape(p.listed[0])}</a> · '
        f"{html.escape(p.listed[1])}</li>"
        for p in PAGES
        if p.listed
    )
    words = {**numbers, **results(sweeps), **grid_spans(grid), "watch": WATCH}
    return fill(
        FRONT.read_text(encoding="utf-8"),
        {
            **{k: html.escape(v) for k, v in words.items()},
            "pools": pools_html(pools),
            "curve": curve_svg(sweeps["reports"]),
            "grid": small_grid(grid),
            "pages": listed,
            "findings": f"{REPO_URL}/blob/main/FINDINGS.md",
            "sources": f"{REPO_URL}/blob/main/FINDINGS.md#sources",
            "repo": REPO_URL,
        },
    )


def span(values: list[int]) -> str:
    """A range of whole percents, written as findings.py writes them."""
    lo, hi = min(values), max(values)
    if lo == hi:
        return f"{lo}%"
    return f"{lo}% to {hi}%" if lo < 0 else f"{lo}–{hi}%"


def grid_spans(data: dict) -> dict[str, str]:
    """The front page's line on the grid: InnoDB-style at half the database, with the
    most and the fewest reports."""
    rows = data["cells"]["innodb"]["1/2"]
    return {"often": span([c[0] for c in rows[0]]), "rare": span([c[0] for c in rows[-1]])}


SKEW_WORDS = {"0.9": "users spread out", "1.1": "as captured", "1.3": "a few users dominate"}
POOL_WORDS = {"1/8": "an eighth of the database", "1/4": "a quarter", "1/2": "half"}


def shade(v: int) -> str:
    """The cell's shade class, as the page's script picks it."""
    return f"s{min(10, max(0, round(v / 5)))}"


def grid_detail(data: dict, policy: str, pool: str, every: int, skew: str) -> str:
    """The line under the table for one cell, as the page's script writes it (HTML)."""
    mid, lo, hi = data["cells"][policy][pool][data["every"].index(every)][data["skew"].index(skew)]
    what = f"{-mid}% more pages than LRU" if mid < 0 else f"{mid}% fewer pages than LRU"
    runs = "the same in all three runs" if lo == hi else f"{span([lo, hi])} across the three runs"
    text = html.escape(
        f"Sales report every {every:,} queries, user skew {skew}: "
        f"{data['policies'][policy]} reads {what} ({runs})."
    )
    if (every, skew) == (data["home"]["every"], data["home"]["skew"]):
        text += ' <a href="../reports/">This is the reports workload: see its memory curve</a>'
    return text


def grid_page() -> str:
    """The grid page as built: InnoDB-style at half the database, the reports
    workload's cell picked; the script switches the rest."""
    data = json.loads(GRID_NUMBERS.read_text(encoding="utf-8"))
    policy, pool = "innodb", "1/2"
    home = (data["home"]["every"], data["home"]["skew"])
    rows = []
    for e, row in zip(data["every"], data["cells"][policy][pool], strict=True):
        label = f"every {e:,} queries" if e == data["every"][0] else f"every {e:,}"
        tds = "".join(
            f'<td><button class="cell {shade(mid)}{" home" if (e, k) == home else ""}" '
            f'data-every="{e}" data-skew="{k}" '
            f'aria-pressed="{"true" if (e, k) == home else "false"}">{mid}%</button></td>'
            for k, (mid, _, _) in zip(data["skew"], row, strict=True)
        )
        rows.append(f'      <tr><th scope="row">{label}</th>{tds}</tr>')
    seg = '<button type="button" data-{key}="{value}" aria-pressed="{on}"{extra}>{label}</button>'
    policies = "".join(
        seg.format(
            key="policy", value=p, on=str(p == policy).lower(), extra="", label=html.escape(n)
        )
        for p, n in data["policies"].items()
    )
    pools = "".join(
        seg.format(
            key="pool",
            value=p,
            on=str(p == pool).lower(),
            extra=f' aria-label="{POOL_WORDS[p]}"',
            label=p,
        )
        for p in data["pools"]
    )
    columns = "".join(
        f'<th scope="col">skew {k}<small>{SKEW_WORDS[k]}</small></th>' for k in data["skew"]
    )
    seeds = data["seeds"]
    return fill(
        GRID.read_text(encoding="utf-8"),
        {
            "data": json_block(data),
            "sentence": html.escape(data["sentence"]),
            "policies": policies,
            "pools": pools,
            "columns": columns,
            "rows": "\n".join(rows),
            "detail": grid_detail(data, policy, pool, *home),
            "seeds": ", ".join(map(str, seeds[:-1])) + f" and {seeds[-1]}",
            "findings": f"{REPO_URL}/blob/main/FINDINGS.md",
            "repo": REPO_URL,
        },
        "grid page",
    )


def public_command(page: Page) -> str:
    """The command a reader runs from the repository to make this page."""
    frames = VIEWER_FRAMES if page.kind == "viewer" else "sweep"
    return f"sim --trace traces/{page.trace} --policy all --frames {frames}"


def render(sim: Path, page: Page, work: Path) -> str:
    """The page as the CLI writes it for this trace, its "Made with" command the
    one a reader can run (the engine records this machine's paths)."""
    out = work / page.name
    frames = VIEWER_FRAMES if page.kind == "viewer" else "sweep"
    args = ["--trace", str(REPO / "traces" / page.trace), "--policy", "all"]
    args += ["--frames", frames, "--out", str(out)]
    subprocess.run([str(sim), *args], check=True, capture_output=True)
    found = list(out.rglob("viewer.html" if page.kind == "viewer" else "sweep.html"))
    if len(found) != 1:
        raise RuntimeError(f"{page.name}: expected one page from the engine, found {len(found)}")
    text = found[0].read_text(encoding="utf-8")
    made = json.dumps("sim " + " ".join(args))[1:-1]  # as the engine writes it (command_line)
    if page.kind == "sweep":
        if text.count(made) != 1:
            raise RuntimeError(f"{page.name}: the engine's command isn't in the page as expected")
        text = text.replace(made, json.dumps(public_command(page))[1:-1])
    return text


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args: object) -> None:
        pass


def serve(site: Path) -> http.server.ThreadingHTTPServer:
    """The site over local HTTP, as Pages serves it (the policy applies there)."""
    handler = functools.partial(QuietHandler, directory=str(site))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def take_card_and_icons(site: Path) -> None:
    """The picture a shared link shows (card.png, 1200 x 630, from card.html: the
    question and what the site holds, in type) and the tab icons (favicon.svg, and
    PNGs for browsers that don't take SVG). card.html itself isn't published."""
    from playwright.sync_api import sync_playwright

    shutil.copyfile(ICON, site / "favicon.svg")
    card = fill(CARD.read_text(encoding="utf-8"), {}, "card")
    work = site / "_card"
    work.mkdir()
    (work / "index.html").write_text(
        card.replace("<style>", "<style>\n" + font_css("../"), 1), encoding="utf-8"
    )
    server = serve(site)
    base = f"http://127.0.0.1:{server.server_address[1]}/"
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 1200, "height": 630})
            page.goto(base + "_card/", wait_until="networkidle")
            page.evaluate("document.fonts.ready")
            page.screenshot(path=str(site / "card.png"))
            # The tab icon keeps its round corners; iOS rounds its own, so its icon is square.
            for name, px, square in [
                ("favicon-32.png", 32, False),
                ("apple-touch-icon.png", 180, True),
            ]:
                page.set_viewport_size({"width": px, "height": px})
                page.goto(base + "favicon.svg")
                if square:
                    page.evaluate("document.documentElement.style.background = '#1f4f7a'")
                page.screenshot(path=str(site / name), omit_background=not square)
            browser.close()
    finally:
        server.shutdown()
        shutil.rmtree(work)


# The simple view's two pools as drawn: each page's name and marks, and how its step went.
POOLS_NOW = """() => [...document.querySelectorAll("#sPair .spool")].map(s => ({
  name: s.querySelector("h2").textContent,
  kind: s.querySelector(".what .k").classList.contains("hit") ? "hit" : "miss",
  gone: (s.querySelector(".gone").textContent.match(/p\\d+/g) || []).length,
  tiles: [...s.querySelectorAll(".stiles span")].map(t => [t.textContent, t.className]),
}))"""


def replay_pools(site: Path) -> list[dict]:
    """The two pools at the step "Watch it" opens, read from the built replay."""
    from playwright.sync_api import sync_playwright

    server = serve(site)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 1280, "height": 900})
            page.goto(
                f"http://127.0.0.1:{server.server_address[1]}/{WATCH}", wait_until="networkidle"
            )
            pools = page.evaluate(POOLS_NOW)
            browser.close()
    finally:
        server.shutdown()
    return pools


def build(out: Path = OUT) -> list[Path]:
    """Write the whole site to out (replacing it) and return the files written."""
    sim = compare.build()
    if out.exists():
        shutil.rmtree(out)
    (out / "fonts").mkdir(parents=True)
    for _, file, _ in FONT_FACES:
        shutil.copyfile(FONTS / file, out / "fonts" / file)
    for file in FONT_LICENCES:
        shutil.copyfile(FONTS / file, out / "fonts" / file)
    sweeps = {}
    with tempfile.TemporaryDirectory() as tmp:
        for page in PAGES:
            (out / page.name).mkdir()
            labels = {"title": page.label, "hosted": True}
            if page.story:
                labels["story"] = page.story
            share = Share(f"{page.name}/", f"{page.label} · Bufferpool Replay", page.about)
            served = harden(render(sim, page, Path(tmp)), "../", share, labels)
            if page.kind == "sweep":
                sweeps[page.name] = embedded(served, "sweep")
            (out / page.name / "index.html").write_text(served, encoding="utf-8")
    (out / "grid").mkdir()
    grid = Share("grid/", "Reports and users, varied · Bufferpool Replay", GRID_ABOUT)
    (out / "grid" / "index.html").write_text(lock(grid_page(), "../", grid), encoding="utf-8")
    take_card_and_icons(out)
    front = Share("", "Bufferpool Replay", FRONT_ABOUT)
    (out / "index.html").write_text(
        lock(front_page(sweeps, replay_pools(out)), "", front), encoding="utf-8"
    )
    return sorted(p for p in out.rglob("*") if p.is_file())


def main() -> None:
    files = build()
    size = sum(f.stat().st_size for f in files)
    print(f"{len(files)} files, {size / 1e6:.1f} MB -> {OUT.relative_to(REPO)}/")


if __name__ == "__main__":
    main()
