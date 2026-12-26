"""Check the site site/build_site.py wrote to _site/, before it is published.

    python site/check_site.py           # needs Playwright (verify/requirements.txt)

Files: exactly the expected ones, each within its size limit.
Pages: one Content-Security-Policy each, ahead of every script and style, whose
hashes are exactly those of the page's own scripts and styles; no Google Fonts;
no outside address but the repo's, the portfolio's and the SVG namespace; every
link and picture on the site pointing at a file that exists. The front page: no slot left
unfilled, its headline numbers exactly those verify/findings.py checked
(site/headline.json), every sentence with a result in it matching the sweeps on
the site, and its curve theirs. The grid page: no slot left, its sentence
findings.py's own for those numbers, and its table, as built, the numbers in
site/grid.json; the front page's small table and its line on it say the same.
Browser (Chromium, served over local HTTP as Pages serves it), light and dark:
every page loads with no errors, nothing blocked by the policy and no request
leaving the site, while loading and clicking through its controls; both hosted
fonts loaded and no text in another weight; its content drawn under its hosted
name; no sideways scrolling at phone width. "Watch it" opens the replay at the step and
on the pools it names, and the front page shows those pools exactly as the replay
does. On the grid and the front page's small one, every number can be read on its
shade. On the grid, every policy and memory shows its own numbers,
shade and sentence, every number readable on its shade (3:1, large text), and
picking a cell says what it holds; every cell shows the keyboard's focus.
The simple view (check_story.py): its story and every step of it against the run.
In a frame, as on my portfolio (check_frame.py): who hears its messages, Escape,
links, ?theme= and four sizes; and none of it when a page is on its own.

Exits 1 with every problem listed.
"""

from __future__ import annotations

import html
import json
import re
import sys
from pathlib import Path
from urllib.parse import urldefrag

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "verify")]
import compare  # noqa: E402
import findings  # noqa: E402

import build_site  # noqa: E402
import check_frame  # noqa: E402
import check_story  # noqa: E402

PAGE_LIMIT = 1_500_000  # bytes; the viewer pages are ~0.5 MB
PICTURE_LIMIT = 300_000
SITE_LIMIT = 5_000_000
ALLOWED_URLS = (
    build_site.REPO_URL,
    build_site.SITE_URL,
    "http://www.w3.org/2000/svg",
)
# A path on the machine that built the site: never in what it serves.
MACHINE = re.compile(r"/home/|/Users/|/tmp/|/private/var/|/var/folders/|\b[A-Za-z]:\\")
PICTURES = {"card.png": (1200, 630), "favicon-32.png": (32, 32), "apple-touch-icon.png": (180, 180)}
SHARE_TAGS = [
    '<link rel="icon" href="{prefix}favicon.svg" type="image/svg+xml">',
    '<link rel="icon" href="{prefix}favicon-32.png" sizes="32x32" type="image/png">',
    '<link rel="apple-touch-icon" href="{prefix}apple-touch-icon.png">',
    '<meta property="og:url" content="{site}{path}">',
    '<meta property="og:image" content="{site}card.png">',
    '<meta name="twitter:card" content="summary_large_image">',
]
META = re.compile(r'<meta http-equiv="Content-Security-Policy" content="(?P<policy>[^"]*)">\n')
URL = re.compile(r"https?://[A-Za-z0-9./_#?=&%:+~-]+")
# Links and pictures within the site: href, src and srcset attributes, and url() in CSS.
LOCAL = re.compile(r'(?:href|src|srcset)="(?!https?:|#|data:)([^"]+)"|url\((?!data:)([^)]+)\)')


def expected() -> set[str]:
    pages = {f"{p.name}/index.html" for p in build_site.PAGES} | {"index.html", "grid/index.html"}
    fonts = {f"fonts/{file}" for _, file, _ in build_site.FONT_FACES}
    fonts |= {f"fonts/{file}" for file in build_site.FONT_LICENCES}
    return pages | fonts | set(PICTURES) | {"favicon.svg"}


def check_files(site: Path) -> list[str]:
    found = {p.relative_to(site).as_posix() for p in site.rglob("*") if p.is_file()}
    problems = [f"unexpected file: {f}" for f in sorted(found - expected())]
    problems += [f"missing file: {f}" for f in sorted(expected() - found)]
    total = 0
    for name in sorted(found & expected()):
        size = (site / name).stat().st_size
        total += size
        limit = PAGE_LIMIT if name.endswith(".html") else PICTURE_LIMIT
        if name.endswith((".html", ".png")) and size > limit:
            problems.append(f"{name}: {size:,} bytes, over {limit:,}")
    if total > SITE_LIMIT:
        problems.append(f"site is {total:,} bytes, over {SITE_LIMIT:,}")
    return problems


def check_page(name: str, page: str) -> list[str]:
    """The policy is present once, comes first, and matches the page exactly."""
    metas = list(META.finditer(page))
    if len(metas) != 1:
        return [f"{name}: {len(metas)} Content-Security-Policy tags, expected 1"]
    meta = metas[0]
    problems = []
    first = min(i for i in (page.find("<script"), page.find("<style")) if i >= 0)
    if meta.start() > first:
        problems.append(f"{name}: the policy comes after a script or style")
    if meta["policy"] != build_site.policy(page[: meta.start()] + page[meta.end() :]):
        problems.append(f"{name}: the policy's hashes don't match the page's scripts and styles")
    if "fonts.googleapis" in page or "fonts.gstatic" in page:
        problems.append(f"{name}: still loads Google Fonts")
    for url in sorted(set(URL.findall(page))):
        if not url.startswith(ALLOWED_URLS) and url not in check_frame.HOSTS:
            problems.append(f"{name}: outside address {url}")
    return problems


def check_links(site: Path, name: str, page: str) -> list[str]:
    """Every link and picture within the site points at a file that exists,
    including the share tags' absolute addresses on the site."""
    problems = []
    absolute = [
        (u, "../" * name.count("/") + u.removeprefix(build_site.SITE_URL))
        for u in URL.findall(page)
        if u.startswith(build_site.SITE_URL)
    ]
    local = [(None, html.unescape(m[1] or m[2]).strip("'\"")) for m in LOCAL.finditer(page)]
    for shown, link in absolute + local:
        target = urldefrag(link)[0]
        path = (site / name).parent / target
        if target.endswith("/") or target == "":
            path = path / "index.html"
        if not path.resolve().is_relative_to(site.resolve()) or not path.is_file():
            problems.append(f"{name}: link to {shown or target or './'} leads nowhere")
    return problems


def check_share(name: str, page: str) -> list[str]:
    """The tab icons and the share tags, pointing at this page and the card."""
    path = name.removesuffix("index.html")
    want = [
        t.format(prefix="../" * path.count("/"), site=build_site.SITE_URL, path=path)
        for t in SHARE_TAGS
    ]
    missing = [t for t in want if t not in page]
    titled = re.search(r'<meta property="og:title" content="[^"]+">', page)
    return [f"{name}: no {t}" for t in missing] + ([] if titled else [f"{name}: no og:title"])


def png_size(path: Path) -> tuple[int, int]:
    head = path.read_bytes()[16:24]
    return int.from_bytes(head[:4], "big"), int.from_bytes(head[4:], "big")


def check_served_text(site: Path) -> list[str]:
    """No machine path in anything served; the sweeps say the command a reader runs;
    the card and icons at their sizes."""
    problems = []
    for f in sorted(site.rglob("*")):
        if f.suffix in (".html", ".txt", ".svg", ".json", ".css", ".js"):
            for hit in sorted(set(MACHINE.findall(f.read_text(encoding="utf-8")))):
                problems.append(f"{f.relative_to(site)}: contains a machine path ({hit})")
    for p in build_site.PAGES:
        page = site / p.name / "index.html"
        if p.kind == "sweep" and page.is_file():
            said = re.findall(r'"command":"([^"]*)"', page.read_text(encoding="utf-8"))
            if said != [build_site.public_command(p)]:
                problems.append(f"{p.name}/index.html: 'Made with' says {said}")
    for name, size in PICTURES.items():
        if (site / name).is_file() and png_size(site / name) != size:
            problems.append(f"{name}: {png_size(site / name)}, expected {size}")
    return problems


def check_front(page: str, numbers: dict[str, str]) -> list[str]:
    """No slot left, and the numbers are the ones findings.py checked."""
    problems = [
        f"index.html: slot {{{{{s}}}}} left unfilled" for s in build_site.SLOT.findall(page)
    ]
    strip = re.findall(r'<ul class="strip".*?</ul>', page, re.S)
    shown = re.findall(r"<b>([^<]+)</b>", strip[0]) if strip else []
    want = [html.escape(numbers[k]) for k in ("scan_saving", "scan_memory", "sieve_saving")]
    if shown != want:
        problems.append(f"index.html: headline numbers {shown}, findings say {want}")
    return problems


def check_results(page: str, sweeps: dict[str, dict]) -> list[str]:
    """Every sentence with a result in it, worked out again from the sweeps on the
    site; the claims with no figure in them; and the curve's own numbers."""
    reads: dict[str, dict[str, dict[int, dict]]] = {}
    for name, s in sweeps.items():
        for p in s["points"]:
            reads.setdefault(name, {}).setdefault(p["policy"], {})[p["frames"]] = p
    half = {n: max(f for f in s["sizes"] if 2 * f <= s["pages"]) for n, s in sweeps.items()}

    def cut(policy: str, key: str = "disk_reads") -> str:
        lru, other = (reads["reports"][p][half["reports"]][key] for p in ("lru", policy))
        return f"{round((lru - other) / lru * 100)}%"

    sieve = reads["reports"]["sieve"][half["reports"]]
    text = " ".join(text_of(page).split())
    problems = [
        f"index.html doesn't say {line!r}"
        for line in [
            f"PostgreSQL-style reads {cut('pg')} fewer pages from disk than LRU. "
            f"SIEVE, a newer method, reads {cut('sieve')} fewer.",
            f"For PostgreSQL-style, that's about {cut('pg', 'hdd_ms_per_query')} less time on a "
            f"hard drive, but only {cut('pg', 'ssd_ms_per_query')} on an SSD.",
            "All with half the database in memory. Page counts leave out read-ahead. "
            "Times are estimated, not measured on real drives.",
            f"LRU needs {sieve['lru_frames'] / half['reports']:.1f}× the memory to match SIEVE",
            f"Optimal, which knows what comes next, reads {cut('opt')} less than LRU",
            "Both on the store with reports, with half the database in memory.",
            "A separate Python model of all nine methods agrees on the small replays, and on "
            "the store with reports at one memory size. For Optimal, only the hits are compared.",
        ]
        if line not in text
    ]
    tied = {p[half["warehouse"]]["disk_reads"] for p in reads["warehouse"].values()}
    if "all nine methods read exactly the same number of pages" in text and (
        len(tied) != 1 or len(reads["warehouse"]) != 9
    ):
        problems.append(f"index.html: the order entry reads aren't all the same: {sorted(tied)}")
    for name in ("reports", "oltp"):
        for c in sweeps[name]["sqlite_cache"]:
            ours = reads[name]["lru"][c["pages"]]["disk_reads"]
            if abs(ours - c["reads"]) > 0.01 * c["reads"]:
                problems.append(f"index.html: LRU isn't within 1% of SQLite on {name}")
    small = {p.trace for p in build_site.PAGES if p.kind == "viewer"}
    if not small <= {f"{t}.trace.json" for t in compare.TRACES}:
        problems.append("index.html: the model doesn't replay every small replay on the site")
    if compare.SWEEP_TRACE.name != "reports.trace.json.gz":
        problems.append("index.html: the model's sweep isn't the store with reports")
    return problems + check_curve(page, reads["reports"])


def check_curve(page: str, reads: dict[str, dict[int, dict]]) -> list[str]:
    """Each line, turned back into disk reads, is that policy's at every size; its
    bottom is zero reads and the sizes run left to right."""
    problems = []
    most = max(p["disk_reads"] for q in ("lru", "sieve", "opt") for p in reads[q].values())
    for policy in ("lru", "sieve", "opt"):
        path = re.search(rf'<path class="{policy}" d="M([\d., ]+)"/>', page)
        spots = [tuple(map(float, s.split(","))) for s in path[1].split()] if path else []
        want = [reads[policy][f]["disk_reads"] for f in sorted(reads[policy])]
        shown = [(144 - y) / 136 * most for _, y in spots]
        if (
            len(shown) != len(want)
            or any(abs(a - b) > 0.002 * most for a, b in zip(shown, want, strict=False))
            or [x for x, _ in spots] != sorted(x for x, _ in spots)
        ):
            problems.append(f"index.html: the curve's {policy} line isn't the sweep's")
    return problems


def text_of(fragment: str) -> str:
    """What a reader sees of an HTML fragment."""
    return html.unescape(re.sub(r"<[^>]+>", "", fragment))


def check_grid(page: str, front: str, data: dict) -> list[str]:
    """The grid page as built, and the front page's small table and the line under
    it, against grid.json."""
    problems = [
        f"grid/index.html: slot {{{{{s}}}}} left unfilled" for s in build_site.SLOT.findall(page)
    ]
    cells = data["cells"]["innodb"]["1/2"]
    want = findings.grid_sentence("innodb", "1/2", cells)
    if data["sentence"] != want:
        problems.append(f"grid.json's sentence isn't findings.py's: {data['sentence']!r}")
    lede = re.search(r'<p class="lede" id="sentence">(.*?)</p>', page, re.S)
    if not lede or text_of(lede[1]) != want:
        problems.append("grid/index.html: its sentence isn't the one for its numbers")
    shown = re.findall(r'<button class="cell (s\d+)[^"]*"[^>]*>(-?\d+)%</button>', page)
    flat = [c for row in cells for c in row]
    if shown != [(build_site.shade(c[0]), str(c[0])) for c in flat]:
        problems.append(f"grid/index.html: table {shown}, grid.json says {[c[0] for c in flat]}")
    spans = build_site.grid_spans(data)
    line = (
        f"InnoDB-style reads {spans['often']} fewer pages than LRU with a report every "
        f"1,000 queries, and {spans['rare']} fewer with one every 10,000."
    )
    if line not in " ".join(text_of(front).split()):
        problems.append("index.html: its line on the grid doesn't quote grid.json")
    small = re.findall(r'<td class="(s\d+)">(-?\d+)%</td>', front)
    if small != [(build_site.shade(c[0]), str(c[0])) for c in flat]:
        problems.append(f"index.html: small table {small}, grid.json says {[c[0] for c in flat]}")
    return problems


def check_static(site: Path) -> list[str]:
    problems = check_files(site)
    for name in sorted(expected()):
        if name.endswith(".html") and (site / name).is_file():
            page = (site / name).read_text(encoding="utf-8")
            problems += check_page(name, page) + check_links(site, name, page)
            problems += check_share(name, page)
    problems += check_served_text(site)
    if (site / "index.html").is_file():
        numbers = json.loads(build_site.NUMBERS.read_text(encoding="utf-8"))
        front = (site / "index.html").read_text(encoding="utf-8")
        problems += check_front(front, numbers)
        sweeps = {
            p.name: build_site.embedded(
                (site / p.name / "index.html").read_text(encoding="utf-8"), "sweep"
            )
            for p in build_site.PAGES
            if p.kind == "sweep" and (site / p.name / "index.html").is_file()
        }
        problems += check_results(front, sweeps)
    if (site / "grid" / "index.html").is_file() and (site / "index.html").is_file():
        problems += check_grid(
            (site / "grid" / "index.html").read_text(encoding="utf-8"),
            (site / "index.html").read_text(encoding="utf-8"),
            json.loads(build_site.GRID_NUMBERS.read_text(encoding="utf-8")),
        )
    if (story := site / check_story.PAGE.name / "index.html").is_file():
        problems += check_story.check_facts(
            story.read_text(encoding="utf-8"),
            json.loads(build_site.GRID_NUMBERS.read_text(encoding="utf-8")),
        )
    return problems


# Run in each page before its own scripts: record what the policy blocks.
LISTEN = """
window.__blocked = [];
document.addEventListener("securitypolicyviolation",
  e => window.__blocked.push(e.violatedDirective + " " + (e.blockedURI || "inline")));
"""
# Ask for every hosted face, then report which loaded.
FONTS_LOADED = """async () => {
  await Promise.allSettled(%s.map(f => document.fonts.load(f)));
  return [...document.fonts].filter(f => f.status === "loaded")
    .map(f => f.family.replaceAll('"', '') + " " + f.weight);
}"""
WANTED_FONTS = [f'{w.split()[0]} 16px "{family}"' for family, _, w in build_site.FONT_FACES]
DRAWN = {
    "viewer": "document.querySelectorAll('.srow').length >= 9 && $('drop').hidden",
    "sweep": "document.querySelectorAll('#chart polyline').length >= 9"
    " && $('answer').textContent !== ''",
    "grid": "document.querySelectorAll('.cell').length === 9"
    " && document.querySelectorAll('[data-policy]').length >= 5 && !$('themeBtn').hidden",
    "index": "document.querySelectorAll('.tiles span').length === 16"
    " && document.querySelectorAll('.curve path').length === 4"
    " && document.querySelectorAll('td').length === 9 && !$('themeBtn').hidden"
    " && document.querySelectorAll('.pages a').length"
    f" === {sum(p.listed is not None for p in build_site.PAGES)}",
}
# What a hosted page says about itself: its name, and the viewer's wording.
NAMED = {
    "viewer": "$('title').textContent === %s && $('sub').textContent.includes('page requests')"
    " && $('sub').textContent.includes('prefetch') && document.title === %s",
    "sweep": "$('title').textContent === %s && document.title === %s",
}
# Use the controls, so code that runs only on a click runs under the policy too.
CONTROLS = {
    "viewer": [
        "#next",
        "#next",
        "#prev",
        "#themeBtn",
        "#themeBtn",
        "#soundBtn",
        "#soundBtn",
        "#allBtn",
        "#mRace",
        "#play",
        "#play",
        "#mStep",
        "#sHdd",
        "#sSsd",
        "#howBtn",
        "#walkNext",
        "#walkNext",
        "#walkBack",
        "#howClose",
    ],
    "sweep": ["#mTime", "#sHdd", "#sSsd", "#mReads", "#themeBtn", "#themeBtn"],
    "index": ["#themeBtn", "#themeBtn"],
    "grid": ["#themeBtn", "#themeBtn"],
}
LINKED = """([at, open, drawn]) => view.at === at && view.focus === open
  && view.drawn.size === drawn.length && drawn.every(p => view.drawn.has(p))"""
PHONE = {"width": 390, "height": 844}


# Each view's cells as drawn: number, shade class, text and background colour.
GRID_VIEW = """([policy, pool]) => {
  document.querySelector(`[data-policy="${policy}"]`).click();
  document.querySelector(`[data-pool="${pool}"]`).click();
  return {sentence: document.getElementById("sentence").textContent,
    cells: [...document.querySelectorAll(".cell")].map(b => {
      const st = getComputedStyle(b);
      const shade = (b.className.match(/\\bs\\d+\\b/) || [""])[0];
      return [b.textContent, shade, st.color, st.backgroundColor];
    })};
}"""
COLOUR = re.compile(r"(?:rgba?\(|color\(srgb )([\d.]+)[ ,]+([\d.]+)[ ,]+([\d.]+)")


def luminance(css: str) -> float:
    """Relative luminance of a computed colour: rgb(...) or color(srgb ...)."""
    m = COLOUR.match(css)
    if not m:
        raise ValueError(f"unreadable colour {css!r}")
    scale = 1 if css.startswith("color(") else 255
    channels = [float(x) / scale for x in m.groups()]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a: str, b: str) -> float:
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def check_cell_focus(page, name: str) -> list[str]:
    """Every cell reached by keyboard shows the focus ring, the outlined one too."""
    ring = """b => { b.focus(); const s = getComputedStyle(b), probe = document.createElement('i');
      probe.style.color = 'var(--accent)'; document.body.append(probe);
      const accent = getComputedStyle(probe).color; probe.remove();
      return s.outlineStyle === 'solid' && s.outlineWidth === '2px' &&
        s.outlineColor === accent; }"""
    page.keyboard.press("Tab")  # the page is now being used by keyboard
    cells = page.query_selector_all(".cell")
    return [
        f"{name}: cell {c.inner_text()} shows no focus ring" for c in cells if not c.evaluate(ring)
    ]


def check_grid_views(page, name: str) -> list[str]:
    """Every policy and memory: the numbers, shades and sentence findings.py
    wrote, each number readable on its shade; then a picked cell's line."""
    data = json.loads(build_site.GRID_NUMBERS.read_text(encoding="utf-8"))
    problems = []
    bg = page.evaluate("getComputedStyle(document.body).backgroundColor")
    for policy in data["policies"]:
        for pool in data["pools"]:
            cells = data["cells"][policy][pool]
            got = page.evaluate(GRID_VIEW, [policy, pool])
            if got["sentence"] != findings.grid_sentence(policy, pool, cells):
                problems.append(f"{name}: {policy} at {pool}: sentence {got['sentence']!r}")
            want = [(f"{c[0]}%", build_site.shade(c[0])) for row in cells for c in row]
            if [(t, s) for t, s, _, _ in got["cells"]] != want:
                problems.append(f"{name}: {policy} at {pool}: cells don't match grid.json")
            for text, _, ink, fill in got["cells"]:
                behind = bg if fill in ("rgba(0, 0, 0, 0)", "transparent") else fill
                if contrast(ink, behind) < 3:
                    problems.append(f"{name}: {policy} at {pool}: {text} hard to read")
    every, skew = data["every"][0], data["skew"][0]
    page.click(f'.cell[data-every="{every}"][data-skew="{skew}"]')
    line = page.evaluate("document.getElementById('detail').textContent")
    if line != text_of(build_site.grid_detail(data, "arc", "1/2", every, skew)):
        problems.append(f"{name}: picking a cell says {line!r}")
    return problems


# Text the browser would thicken itself: only the regular weight is hosted.
OTHER_WEIGHTS = """() => [...new Set([...document.body.querySelectorAll("*")]
  .filter(e => getComputedStyle(e).fontWeight !== "400")
  .map(e => e.tagName.toLowerCase() + " " + getComputedStyle(e).fontWeight))]"""


SMALL_CELLS = """() => [...document.querySelectorAll("td")].map(c => {
  const st = getComputedStyle(c); return [c.textContent, st.color, st.backgroundColor]; })"""


def visit(page, url: str, kind: str, name: str, label: str | None) -> list[str]:
    problems = []
    page.goto(url, wait_until="networkidle")
    loaded = page.evaluate(FONTS_LOADED % WANTED_FONTS)
    for family, _, weight in build_site.FONT_FACES:
        if f"{family} {weight}" not in loaded:
            problems.append(f"{name}: font {family} {weight} not loaded")
    test = DRAWN[kind] + (
        f" && {NAMED[kind] % (json.dumps(label), json.dumps(label))}" if label else ""
    )
    if not page.evaluate(
        f"() => {{ const $ = id => document.getElementById(id); return {test}; }}"
    ):
        problems.append(f"{name}: content not drawn, or not under its hosted name")
    home = {"viewer": "#home", "sweep": "#home", "grid": ".eyebrow a"}.get(kind)
    if home and not page.evaluate(
        """s => { const a = document.querySelector(s);
        return !!a && a.checkVisibility() && a.textContent === "← Bufferpool Replay"
          && a.getAttribute("href") === "../"; }""",
        home,
    ):
        problems.append(f"{name}: no '← Bufferpool Replay' link to the front page")
    said = [page.inner_text("#answer")] if kind == "sweep" else []
    for selector in CONTROLS.get(kind, []):
        page.click(selector)
        page.wait_for_timeout(150)
        said += [page.inner_text("#answer")] if kind == "sweep" else []
    for line in said:  # a saving beside two numbers that rounding made the same
        if re.search(r"(?<![\d.])1× the memory|\(([\d.]+ ms) vs \1\)", line):
            problems.append(f"{name}: contradicts itself: {line}")
    if other := page.evaluate(OTHER_WEIGHTS):
        problems.append(f"{name}: text in a weight that isn't hosted: {', '.join(other)}")
    if kind == "grid":
        problems += check_grid_views(page, name)
        problems += check_cell_focus(page, name)
    if kind == "index":
        for text, ink, fill in page.evaluate(SMALL_CELLS):
            if contrast(ink, fill) < 4.5:
                problems.append(f"{name}: {text} in the small table is hard to read")
    return problems + [f"{name}: blocked {b}" for b in page.evaluate("window.__blocked")]


# The theme a page shows, and what its button offers.
THEME_NOW = """() => ({theme: getComputedStyle(document.body).backgroundColor,
  offer: document.getElementById('themeBtn').getAttribute('aria-label')})"""


def check_theme_button(browser, base: str) -> list[str]:
    """On a dark Mac, the front page's button turns it light; the grid and a replay
    then open light too."""
    problems: list[str] = []
    errors: list[str] = []
    ctx, page = open_page(browser, "dark", {"width": 1280, "height": 900}, errors, base)
    page.goto(base, wait_until="networkidle")
    dark = page.evaluate(THEME_NOW)
    if dark["offer"] != "Switch to light":
        problems.append(f"index.html on a dark system: {dark}")
    page.click("#themeBtn")
    page.wait_for_timeout(300)
    light = page.evaluate(THEME_NOW)
    if light["offer"] != "Switch to dark" or light["theme"] == dark["theme"]:
        problems.append(f"index.html's theme button didn't turn it light: {light}")
    for path in ("grid/", build_site.PAGES[0].name + "/"):
        page.goto(base + path, wait_until="networkidle")
        if page.evaluate("document.documentElement.dataset.theme") != "light":
            problems.append(f"{path}: didn't keep the theme picked on the front page")
    ctx.close()
    return problems + [f"theme button: {e}" for e in errors]


def open_page(browser, theme: str, viewport: dict, errors: list[str], base: str):
    ctx = browser.new_context(color_scheme=theme, viewport=viewport)
    page = ctx.new_page()
    page.add_init_script(LISTEN)
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda x: errors.append(str(x)))

    def outside(route):
        errors.append(f"request left the site: {route.request.url}")
        route.abort()

    page.route(re.compile(r"^(?!" + re.escape(base) + ")"), outside)
    return ctx, page


# The front page's pools, in the shape build_site.POOLS_NOW reads the replay's.
FRONT_POOLS = """() => [...document.querySelectorAll(".pools > div")].map(d => [
  d.querySelector("h2").textContent,
  d.querySelector(".k").classList.contains("hit") ? "hit" : "miss",
  [...d.querySelectorAll(".tiles span")].map(t => [t.textContent, t.className])])"""


def check_browser(site: Path) -> list[str]:
    from playwright.sync_api import sync_playwright

    server = build_site.serve(site)
    base = f"http://127.0.0.1:{server.server_address[1]}/"
    pages = [("", "index", None), ("grid/", "grid", None)]
    pages += [(f"{p.name}/", p.kind, p.label) for p in build_site.PAGES]
    problems: list[str] = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for theme in build_site.THEMES:
            for path, kind, label in pages:
                errors: list[str] = []
                ctx, page = open_page(browser, theme, {"width": 1280, "height": 900}, errors, base)
                name = f"{path or 'index.html'} ({theme})"
                try:
                    problems += visit(page, base + path, kind, name, label)
                except Exception as e:  # report it with the rest, don't stop at one page
                    problems.append(f"{name}: {type(e).__name__}: {e}")
                problems += [f"{name}: {e}" for e in errors]
                ctx.close()
        for path, _, _ in pages:
            errors = []
            ctx, page = open_page(browser, "light", PHONE, errors, base)
            page.goto(base + path, wait_until="networkidle")
            wide = page.evaluate("document.documentElement.scrollWidth - innerWidth")
            if wide > 0:
                problems.append(
                    f"{path or 'index.html'}: {wide}px of sideways scrolling on a phone"
                )
            problems += [f"{path or 'index.html'} (phone): {e}" for e in errors]
            ctx.close()
        problems += check_theme_button(browser, base)
        problems += check_frame.check(browser, site)
        story = (site / check_story.PAGE.name / "index.html").read_text(encoding="utf-8")
        problems += check_story.check(browser, base, story)
        errors = []
        ctx, page = open_page(browser, "light", {"width": 1280, "height": 900}, errors, base)
        page.goto(base, wait_until="networkidle")
        front = page.evaluate(FRONT_POOLS)
        page.click(".watch a")
        page.wait_for_function("() => window.bpsim && bpsim.accesses() > 0")
        watch = build_site.WATCH
        if page.url != base + watch:
            problems.append(f"Watch it opened {page.url}, not {watch}")
        shown = page.evaluate(build_site.POOLS_NOW)
        if front != [[p["name"], p["kind"], p["tiles"]] for p in shown]:
            problems.append(f"the front page's pools {front} aren't the replay's {shown}")
        link = dict(part.split("=") for part in watch.split("#")[1].split("&"))
        want = [int(link["step"]) - 1, link["open"], link["with"].split(",")]
        if not page.evaluate(LINKED, want):
            problems.append(f"{watch}: doesn't open where its link says")
        problems += [f"{watch}: {e}" for e in errors]
        ctx.close()
        browser.close()
    server.shutdown()
    return problems


def main() -> int:
    site = build_site.OUT
    if not site.is_dir():
        print(f"no site at {site}: run site/build_site.py first")
        return 1
    problems = check_static(site)
    if not problems:
        problems = check_browser(site)
    for p in problems:
        print(p)
    print("site OK" if not problems else f"{len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
