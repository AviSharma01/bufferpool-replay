"""site/build_site.py hardens pages for the web, and site/check_site.py's
static checks catch a page that isn't. (The browser checks run in
site/check_site.py itself, on the built site.)
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "site"))
import build_site  # noqa: E402
import check_frame  # noqa: E402
import check_site  # noqa: E402

HEAD = '<html><head>\n<meta charset="utf-8">\n' + build_site.GOOGLE_FONTS
PAGE = (
    HEAD + "<style>body{color:red}</style>\n</head><body>\n"
    '<script id="run" type="application/json">{"a": 1}</script>\n'
    "<script>console.log(1)</script>\n</body></html>\n"
)


SHARE = build_site.Share("x/", "A page · Bufferpool Replay", "What it shows")


def sha(text: str) -> str:
    return "'sha256-" + base64.b64encode(hashlib.sha256(text.encode()).digest()).decode() + "'"


def test_fonts_are_hosted_not_fetched() -> None:
    out = build_site.harden(PAGE, "../", SHARE)
    assert "fonts.googleapis" not in out and "fonts.gstatic" not in out
    for family, file, _ in build_site.FONT_FACES:
        assert f'font-family:"{family}"' in out
        assert f"url(../fonts/{file})" in out
        assert (build_site.FONTS / file).is_file()
    for file in build_site.FONT_LICENCES:
        assert "Open Font License" in (build_site.FONTS / file).read_text()


# The makers' own files, unchanged. Funnel Display Regular 1.001 is from
# github.com/Dicotype/Funnel at 5f3a46a (fonts/Funnel_Display/webfonts). Source
# Code Pro is from github.com/adobe-fonts/source-code-pro at 803b7e2
# (WOFF2/VF/SourceCodeVF-Upright.ttf.woff2): its licence reserves the name
# "Source", which a modified copy (a subset, say) may not use.
ORIGINALS = {
    "funnel-display.woff2": "da4218de9e2e47564cb4bc320fe4f77056e68dbe9e7c5b87da1f59011fd8ab7f",
    "source-code-pro.woff2": "d95dc751b4d82141259f5c00c9838addaadd3b4eac30dd7db4a0da4921d77792",
}


def test_the_fonts_are_the_originals_with_their_licences() -> None:
    assert {file for _, file, _ in build_site.FONT_FACES} == set(ORIGINALS)
    for file, digest in ORIGINALS.items():
        assert hashlib.sha256((build_site.FONTS / file).read_bytes()).hexdigest() == digest, file
    makers = {"OFL-funnel-display.txt": "The Funnel Project", "OFL-source-code-pro.txt": "Adobe"}
    assert set(build_site.FONT_LICENCES) == set(makers)
    for file, maker in makers.items():
        text = (build_site.FONTS / file).read_text()
        assert maker in text and "Open Font License" in text


TEMPLATES = [
    "viewer/index.html",
    "viewer/sweep.html",
    "site/index.html",
    "site/grid.html",
    "site/card.html",
]


RESET = "h1,h2,h3,b,strong,th{font-weight:400}"  # the browser's own rules make these bold


def other_weights(text: str) -> list[str]:
    """Every font weight but 400, in font-weight, the font shorthand or a script."""
    values = re.findall(r"\bfont(?:-weight)?\s*[:=]\s*([^;}]*)", text)
    weight = re.compile(r"(?<![\w.#/-])(\d{1,4}|bold(?:er)?|lighter)(?![\w.%/-])")
    return [w for value in values for w in weight.findall(value) if w != "400"]


@pytest.mark.parametrize(
    ("css", "found"),
    [
        ("font-weight:400", []),
        ("font:400 13px/1.5 var(--f-mono)", []),
        ("font-weight: 650", ["650"]),
        ("font:italic 600 13px/2 serif", ["600"]),
        ("font-weight:bold", ["bold"]),
        ('ctx.font = "700 12px x"', ["700"]),
    ],
)
def test_a_weight_is_found_however_it_is_written(css: str, found: list[str]) -> None:
    assert other_weights(css) == found


@pytest.mark.parametrize("page", TEMPLATES)
def test_pages_use_the_one_weight_that_is_hosted(page: str) -> None:
    """Any other weight would be a thickened imitation, and a symbol the font
    lacks would come from whatever font the reader has."""
    text = (REPO / page).read_text()
    assert other_weights(text) == [], page
    if page == "site/card.html":  # one heading, which sets its own font
        assert "h1{margin:0;font:400 " in text
    else:
        assert RESET in text, page
    assert "fontWeight" not in text
    assert not set("▶◀▸▾◆✕\u00b5") & set(text), page


def test_the_policy_allows_exactly_the_pages_own_code() -> None:
    out = build_site.harden(PAGE, "../", SHARE)
    policy = check_site.META.search(out)["policy"]
    style = build_site.STYLE.search(out)["body"]  # with the font rules added
    frame = sha("\n" + build_site.FRAME.read_text())  # for when the page is in a frame
    assert f"script-src {frame} {sha('console.log(1)')};" in policy
    assert f"style-src {sha(style)};" in policy
    assert sha('{"a": 1}') not in policy, "data blocks don't run, so they get no hash"
    assert "unsafe-inline" not in policy and "unsafe-eval" not in policy
    for part in ["default-src 'none'", "font-src 'self'", "base-uri 'none'", "form-action 'none'"]:
        assert part in policy
    assert out.index("Content-Security-Policy") < out.index("<style>") < out.index("<script")


@pytest.mark.parametrize(
    "page, error",
    [
        (PAGE.replace(build_site.GOOGLE_FONTS, ""), "head changed"),
        (
            PAGE.replace(
                "<script>console", '<script src="https://x.example/a.js"></script><script>console'
            ),
            "outside",
        ),
        (
            PAGE.replace(
                "</head>", '<link rel="stylesheet" href="https://x.example/a.css"></head>'
            ),
            "outside",
        ),
    ],
)
def test_harden_refuses_pages_it_cant_lock_down(page: str, error: str) -> None:
    with pytest.raises(ValueError, match=error):
        build_site.harden(page, "../", SHARE)


def sweep(reads: dict[str, list[int]], sqlite: int = 0) -> dict:
    """A made-up sweep of 100 pages at 25, 50 and 100 frames; each policy's times fall
    half as far below LRU's as its reads do."""
    sizes = [25, 50, 100]
    points = [
        {
            "policy": policy,
            "frames": f,
            "disk_reads": n,
            "ssd_ms_per_query": 1 + n / reads["lru"][i],
            "hdd_ms_per_query": n / reads["lru"][i],
            "lru_frames": 80,
        }
        for policy, row in reads.items()
        for i, (f, n) in enumerate(zip(sizes, row, strict=True))
    ]
    cache = [{"pages": 50, "reads": sqlite}] if sqlite else []
    return {"pages": 100, "sizes": sizes, "points": points, "sqlite_cache": cache}


NINE = ["fifo", "lru", "clock", "pg", "innodb", "opt", "sieve", "s3fifo", "arc"]
SWEEPS = {
    "reports": sweep(
        {"lru": [900, 800, 100], "pg": [850, 600, 100], "sieve": [700, 500, 100]}
        | {"opt": [500, 200, 100]},
        sqlite=801,
    ),
    "oltp": sweep({"lru": [900, 800, 100]}, sqlite=798),
    "warehouse": sweep({p: [70 + i, 50, 50] for i, p in enumerate(NINE)}),
}
POOLS = [
    {
        "name": "LRU",
        "kind": "miss",
        "gone": 2,
        "tiles": [["p1", "need miss"], ["p80", "tint"], ["p79", "tint"]],
    },
    {
        "name": "PostgreSQL-style",
        "kind": "hit",
        "gone": 0,
        "tiles": [["p1", "need hit"], ["p2", "need"], ["p5", "need"]],
    },
]


def test_the_real_templates_harden_and_pass_the_static_check() -> None:
    for template in ["index.html", "sweep.html"]:
        page = build_site.harden(
            (REPO / "viewer" / template).read_text(), "../", SHARE, {"title": "T"}
        )
        assert check_site.check_page(template, page) == []
    front = build_site.lock(build_site.front_page(SWEEPS, POOLS), "", SHARE)
    assert check_site.check_page("index.html", front) == []
    numbers = json.loads(build_site.NUMBERS.read_text())
    assert check_site.check_front(front, numbers) == []
    grid = build_site.lock(build_site.grid_page(), "../", SHARE)
    assert check_site.check_page("grid/index.html", grid) == []
    data = json.loads(build_site.GRID_NUMBERS.read_text())
    assert check_site.check_grid(grid, front, data) == []


def test_the_grid_check_catches_a_page_that_disagrees_with_its_numbers() -> None:
    front = build_site.front_page(SWEEPS, POOLS)
    grid = build_site.grid_page()
    data = json.loads(build_site.GRID_NUMBERS.read_text())
    mid = data["cells"]["innodb"]["1/2"][0][0][0]
    wrong_cell = grid.replace(f">{mid}%</button>", f">{mid + 1}%</button>", 1)
    assert "grid.json says" in check_site.check_grid(wrong_cell, front, data)[0]
    wrong_words = grid.replace('id="sentence">With half', 'id="sentence">With all', 1)
    assert wrong_words != grid
    assert "isn't the one for its numbers" in check_site.check_grid(wrong_words, front, data)[0]
    stale = dict(data, sentence="With half the database in memory, all is well.")
    assert "isn't findings.py's" in check_site.check_grid(grid, front, stale)[0]
    old_front = front.replace(build_site.grid_spans(data)["often"], "50–60%")
    assert "doesn't quote grid.json" in check_site.check_grid(grid, old_front, data)[0]
    old_cell = front.replace(f">{mid}%</td>", f">{mid + 1}%</td>", 1)
    assert "small table" in check_site.check_grid(grid, old_cell, data)[0]


def test_the_front_pages_results_are_the_sweeps() -> None:
    page = build_site.front_page(SWEEPS, POOLS)
    assert check_site.check_results(page, SWEEPS) == []
    text = check_site.text_of(page)
    assert "PostgreSQL-style reads 25% fewer pages" in text
    assert "about 25% less time on a hard drive, but only 12% on an SSD" in text
    assert "SIEVE, a newer method, reads 38% fewer" in text and "LRU needs 1.6×" in text
    for old, new in [("reads 25% fewer", "reads 26% fewer"), ("only 12% on", "only 11% on")]:
        assert "doesn't say" in check_site.check_results(page.replace(old, new), SWEEPS)[0]
    moved = re.sub(r'(<path class="sieve" d="M[\d.]+,)[\d.]+', r"\g<1>99.0", page)
    assert check_site.check_results(moved, SWEEPS) == [
        "index.html: the curve's sieve line isn't the sweep's"
    ]


def test_the_front_page_refuses_a_sentence_that_stopped_being_true() -> None:
    untied = dict(SWEEPS, warehouse=sweep({p: [70, 50 + (p == "arc"), 50] for p in NINE}))
    drifted = dict(SWEEPS, oltp=sweep({"lru": [900, 800, 100]}, sqlite=780))
    for sweeps, why in [(untied, "same number of pages"), (drifted, "within 1%")]:
        with pytest.raises(ValueError, match=why):
            build_site.front_page(sweeps, POOLS)
        page = build_site.front_page(SWEEPS, POOLS)
        assert check_site.check_results(page, sweeps), "the check sees it too"
    kept = [dict(POOLS[0], gone=1), POOLS[1]]
    with pytest.raises(ValueError, match="no longer shows"):
        build_site.front_page(SWEEPS, kept)
    short = [POOLS[0], dict(POOLS[1], tiles=POOLS[1]["tiles"][:2])]
    with pytest.raises(ValueError, match="three pages"):
        build_site.front_page(SWEEPS, short)


@pytest.mark.parametrize(
    ("value", "shade"),
    [(-3, "s0"), (0, "s0"), (2, "s0"), (3, "s1"), (24, "s5"), (50, "s10"), (70, "s10")],
)
def test_a_cell_is_shaded_by_its_saving_on_a_fixed_scale(value: int, shade: str) -> None:
    assert build_site.shade(value) == shade


def test_a_grid_line_says_more_reads_for_a_loss_and_links_the_home_cell() -> None:
    data = {
        "every": [1000, 3000],
        "skew": ["1.1"],
        "home": {"every": 3000, "skew": "1.1"},
        "policies": {"arc": "ARC"},
        "cells": {"arc": {"1/2": [[[-1, -2, 0]], [[4, 4, 4]]]}},
    }
    line = build_site.grid_detail(data, "arc", "1/2", 1000, "1.1")
    assert line == (
        "Sales report every 1,000 queries, user skew 1.1: ARC reads 1% more pages than LRU "
        "(-2% to 0% across the three runs)."
    )
    home = build_site.grid_detail(data, "arc", "1/2", 3000, "1.1")
    assert "4% fewer pages than LRU (the same in all three runs)." in home
    assert home.endswith(
        '<a href="../reports/">This is the reports workload: see its memory curve</a>'
    )


def test_only_the_portfolio_hears_from_a_framed_page() -> None:
    script = build_site.FRAME.read_text()
    hosts = re.search(r"const HOSTS = \[(.*?)\]", script, re.S)[1]
    assert tuple(re.findall(r'"([^"]+)"', hosts)) == check_frame.HOSTS
    assert script.count("postMessage(") == 1 and 'postMessage({type}, "*")' not in script
    lookalike = build_site.harden(PAGE, "../", SHARE).replace(
        "<body>", '<body><a href="https://avisharma.dev.example/">x</a>'
    )
    assert "outside address" in check_site.check_page("p", lookalike)[0]


def test_the_names_block_is_data_not_code() -> None:
    out = build_site.harden(
        PAGE, "../", SHARE, {"title": "Shop </script><script>alert(1)", "hosted": True}
    )
    block = re.search(r'<script id="labels" type="application/json">(.*?)</script>', out, re.S)
    assert block and "</script>" not in block[1], "a '<' in a name can't close the tag"
    assert json.loads(block[1]) == {"title": "Shop </script><script>alert(1)", "hosted": True}
    assert sha(block[1]) not in check_site.META.search(out)["policy"], "data gets no hash"
    assert '<script id="labels"' not in build_site.harden(PAGE, "../", SHARE), "no names, no block"


def test_the_front_page_refuses_a_missing_or_unknown_slot() -> None:
    assert build_site.fill("a {{x}} b", {"x": "1"}) == "a 1 b"
    with pytest.raises(ValueError, match="slots differ"):
        build_site.fill("a {{x}} {{y}}", {"x": "1"})
    with pytest.raises(ValueError, match="slots differ"):
        build_site.fill("a {{x}}", {"x": "1", "z": "2"})


def test_the_front_page_shows_the_checked_numbers() -> None:
    numbers = {"scan_saving": "16–35%", "scan_memory": "1.4–1.6×", "sieve_saving": "25–40%"}
    good = (
        '<ul class="strip"><li><b>16–35%</b></li><li><b>1.4–1.6×</b></li>'
        "<li><b>25–40%</b></li></ul>"
    )
    assert check_site.check_front(good, numbers) == []
    stale = good.replace("1.4–1.6×", "1.5×")
    assert "findings say" in check_site.check_front(stale, numbers)[0]
    assert "left unfilled" in check_site.check_front(good + "{{pages}}", numbers)[0]


def test_links_must_lead_to_a_file_on_the_site(tmp_path: Path) -> None:
    (tmp_path / "shop").mkdir()
    (tmp_path / "shop" / "index.html").write_text("x")
    (tmp_path / "fonts").mkdir()
    (tmp_path / "fonts" / "a.woff2").write_text("x")
    page = (
        '<a href="shop/#step=3">x</a><img src="fonts/a.woff2">'
        '<a href="https://github.com/x">y</a><a href="#top">z</a>'
    )
    assert check_site.check_links(tmp_path, "index.html", page) == []
    for bad in ['<a href="sho/">', '<img src="none.png">']:
        assert "leads nowhere" in check_site.check_links(tmp_path, "index.html", bad)[0]
    (tmp_path.parent / "outside.txt").write_text("x")  # exists, but not on the site
    outside = '<a href="../outside.txt">'
    assert "leads nowhere" in check_site.check_links(tmp_path, "index.html", outside)[0]
    css = "src:url(../fonts/a.woff2)"
    assert check_site.check_links(tmp_path, "shop/index.html", css) == []
    assert check_site.check_links(tmp_path, "shop/index.html", "src:url(../fonts/b.woff2)")


def test_the_static_check_catches_a_page_that_isnt_locked_down() -> None:
    good = build_site.harden(PAGE, "../", SHARE)
    assert check_site.check_page("p", good) == []
    changed = good.replace("console.log(1)", "console.log(2)")
    assert "hashes don't match" in check_site.check_page("p", changed)[0]
    assert "0 Content-Security-Policy" in check_site.check_page("p", PAGE)[0]
    late = check_site.META.sub("", good).replace(
        "</body>", check_site.META.search(good)[0] + "</body>"
    )
    assert "comes after" in check_site.check_page("p", late)[0]
    outside = good.replace("<body>", '<body><a href="https://elsewhere.example/">x</a>')
    assert "outside address https://elsewhere.example/" in check_site.check_page("p", outside)[0]


def test_the_file_check_wants_exactly_the_site(tmp_path: Path) -> None:
    for name in check_site.expected():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("x")
    assert check_site.check_files(tmp_path) == []
    (tmp_path / "secret.txt").write_text("x")
    (tmp_path / "fonts" / "funnel-display.woff2").unlink()
    (tmp_path / "shop" / "index.html").write_text("x" * (check_site.PAGE_LIMIT + 1))
    problems = check_site.check_files(tmp_path)
    assert "unexpected file: secret.txt" in problems
    assert "missing file: fonts/funnel-display.woff2" in problems
    assert any(p.startswith("shop/index.html:") and "over" in p for p in problems)


def lightness(hex_colour: str) -> tuple[float, float]:
    """WCAG relative luminance and CIELAB L* (0 to 100) of an sRGB colour."""
    rgb = [int(hex_colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    y = 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]
    return y, 116 * y ** (1 / 3) - 16 if y > 0.008856 else 903.3 * y


def contrast(a: str, b: str) -> float:
    hi, lo = sorted((lightness(a)[0], lightness(b)[0]), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def tokens(page: str) -> list[dict[str, str]]:
    """The colour tokens of each theme block (light first, then dark)."""
    blocks = re.findall(r"\{([^{}]*--bg:#[0-9a-f]{6}[^{}]*)\}", page)
    return [dict(re.findall(r"--([a-z0-9-]+):(#[0-9a-f]{6})\b", b)) for b in blocks]


@pytest.mark.parametrize(
    "page", ["viewer/index.html", "viewer/sweep.html", "site/index.html", "site/grid.html"]
)
def test_colours_stay_readable_for_everyone(page: str) -> None:
    themes = tokens((REPO / page).read_text())
    assert len(themes) == 3, "light, dark by the system, dark by the button"
    for t in themes:
        for name in ("ink", "ink-2", "muted", "accent", "hit-text"):
            if name in t:
                assert contrast(t[name], t["bg"]) >= 4.5, f"{page}: text --{name} too faint"
        # The dialog and the preview frames.
        for name in ("ink", "ink-2", "muted", "accent"):
            assert contrast(t[name], t["surface"]) >= 4.5, f"{page}: --{name} on --surface"
        if "hit" in t:
            for name in ("hit", "miss"):
                assert contrast(t[name], t["bg"]) >= 3, f"{page}: --{name} too faint to see"
            # Apart by lightness, not only hue, so colour-blind readers tell them apart.
            assert abs(lightness(t["hit"])[1] - lightness(t["miss"])[1]) >= 10, page


def mixed(share: float, over: str, under: str) -> str:
    """color-mix(in srgb, over share, under), as a hex colour."""
    pairs = zip(bytes.fromhex(over[1:]), bytes.fromhex(under[1:]), strict=True)
    return "#" + "".join(f"{round(a * share + b * (1 - share)):02x}" for a, b in pairs)


@pytest.mark.parametrize("page", ["viewer/index.html", "viewer/sweep.html", "site/grid.html"])
def test_a_switched_on_button_stands_out_and_stays_readable(page: str) -> None:
    text = (REPO / page).read_text()
    mix = r"color-mix\(in srgb,var\(--ink\) ([\d.]+)%,var\(--bg\)\)"
    (on,) = re.findall(r'\[aria-pressed="true"\]\{background:' + mix, text)
    off = re.search(r"(?:--panel:|\.seg\{display:inline-flex;background:)" + mix, text)[1]
    for t in tokens(text):
        fill = mixed(float(on) / 100, t["ink"], t["bg"])
        assert contrast(fill, mixed(float(off) / 100, t["ink"], t["bg"])) >= 1.5, page
        assert contrast(t["ink"], fill) >= 4.5, page


def test_every_page_gets_its_icons_and_share_tags() -> None:
    page = build_site.harden(
        PAGE, "../", build_site.Share("shop/", "Shop · Bufferpool Replay", "D")
    )
    assert check_site.check_share("shop/index.html", page) == []
    assert '<meta name="description" content="D">' in page
    assert f'<meta property="og:url" content="{build_site.SITE_URL}shop/">' in page
    no_icon = page.replace('<link rel="apple-touch-icon" href="../apple-touch-icon.png">\n', "")
    assert (
        'no <link rel="apple-touch-icon"' in check_site.check_share("shop/index.html", no_icon)[0]
    )
    front = build_site.lock(
        "<html><head>\n" + build_site.CHARSET + "<style></style></head></html>", "", SHARE
    )
    assert '<link rel="icon" href="favicon.svg" type="image/svg+xml">' in front


def test_share_text_is_escaped() -> None:
    share = build_site.Share("x/", 'A "quoted" <title>', "D & E")
    tags = build_site.head_tags(share, "", "<head>")
    assert 'content="A &quot;quoted&quot; &lt;title&gt;"' in tags and "D &amp; E" in tags


def test_a_sweep_says_the_command_a_reader_runs() -> None:
    reports = next(p for p in build_site.PAGES if p.name == "reports")
    assert build_site.public_command(reports) == (
        "sim --trace traces/reports.trace.json.gz --policy all --frames sweep"
    )


def test_the_served_files_carry_no_machine_path(tmp_path: Path) -> None:
    (tmp_path / "reports").mkdir()
    reports = next(p for p in build_site.PAGES if p.name == "reports")
    good = f'<script>{{"command":"{build_site.public_command(reports)}"}}</script>'
    (tmp_path / "reports" / "index.html").write_text(good)
    assert check_site.check_served_text(tmp_path) == []
    leaky = good.replace("traces/", "/home/runner/work/bufferpool-replay/traces/")
    (tmp_path / "reports" / "index.html").write_text(leaky)
    found = check_site.check_served_text(tmp_path)
    assert "contains a machine path (/home/)" in found[0] and "'Made with' says" in found[1]
    (tmp_path / "reports" / "index.html").write_text(good)
    (tmp_path / "x.txt").write_text("C:\\Users\\avi\\site")
    assert check_site.check_served_text(tmp_path) == ["x.txt: contains a machine path (C:\\)"]
