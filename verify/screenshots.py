#!/usr/bin/env python3
"""Take the README's screenshots: the sweep page and the viewer.

    python verify/screenshots.py    # writes docs/sweep.png and docs/viewer.png

Both come from the shipped traces at a fixed width in light mode (the viewer
at its full height, timeline included), so running this again after the pages
change gives comparable pictures. The pages ask Google for their fonts; here they
get the same files from site/fonts, so the pictures don't depend on the network.
Needs Playwright.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "site")]
import compare  # noqa: E402

import build_site  # noqa: E402

DOCS = compare.REPO / "docs"
TRACES = compare.REPO / "traces"
WIDTH = 1280


def page_from(sim: Path, args: list[str], out: Path, name: str) -> Path:
    """Run the engine and return the page it wrote."""
    subprocess.run([str(sim), *args, "--out", str(out)], check=True, capture_output=True)
    return next(out.glob(f"**/{name}"))


def hosted_font(route) -> None:  # noqa: ANN001
    """Answer a Google Fonts request with the site's own copy."""
    url = route.request.url
    if "googleapis" in url:
        css = build_site.font_css("https://fonts.gstatic.com/")
        route.fulfill(content_type="text/css", body=css)
    else:
        file = build_site.FONTS / url.rsplit("/", 1)[-1]
        allow = {"Access-Control-Allow-Origin": "*"}
        route.fulfill(path=file, content_type="font/woff2", headers=allow)


FONTS_IN = """async () => { await document.fonts.ready;
  const loaded = [...document.fonts].filter(f => f.status === "loaded");
  return new Set(loaded.map(f => f.family)).size; }"""


def check_fonts(page) -> None:  # noqa: ANN001
    if page.evaluate(FONTS_IN) != len(build_site.FONT_FACES):
        raise SystemExit("the page's fonts didn't load; the screenshot would be in another font")


def main() -> int:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("Playwright is missing: pip install -r verify/requirements.txt")
        return 1
    sim = compare.build()
    DOCS.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        out = Path(tmp)
        sweep = page_from(
            sim,
            [
                "--trace",
                str(TRACES / "reports.trace.json.gz"),
                "--policy",
                "all",
                "--frames",
                "sweep",
            ],
            out / "sweep",
            "sweep.html",
        )
        viewer = page_from(
            sim,
            ["--trace", str(TRACES / "shop.trace.json"), "--policy", "all", "--frames", "8"],
            out / "viewer",
            "viewer.html",
        )
        browser = pw.chromium.launch()
        page = browser.new_page(
            viewport={"width": WIDTH, "height": 900}, color_scheme="light", device_scale_factor=2
        )
        page.route("https://fonts.g*/**", hosted_font)
        page.goto(sweep.as_uri())
        page.wait_for_selector("#chart polyline")
        page.evaluate("document.fonts.load('16px \"Source Code Pro\"')")
        check_fonts(page)
        clip = page.evaluate(
            """() => {
            const a = document.querySelector('.top').getBoundingClientRect();
            const b = document.querySelector('section.panel').getBoundingClientRect();
            const pad = 20;
            return {x: b.left - pad, y: a.top - pad, width: b.width + 2 * pad,
                    height: b.bottom - a.top + 2 * pad};
        }"""
        )
        page.screenshot(path=DOCS / "sweep.png", clip=clip, full_page=True)
        page.goto(viewer.as_uri())
        page.wait_for_function("() => window.bpsim && bpsim.accesses() > 0")
        page.evaluate("bpsim.jump(Math.floor(bpsim.accesses() * 0.6))")
        check_fonts(page)
        page.wait_for_timeout(300)  # the jump's transition
        # The whole page, so the timeline is in view and the dock steps aside
        # (docked, it would cover the page's bottom edge and clip its labels).
        tall = page.evaluate("document.documentElement.scrollHeight")
        page.set_viewport_size({"width": WIDTH, "height": tall})
        page.wait_for_timeout(400)
        if page.evaluate("bpsim.docked()"):
            raise SystemExit("the timeline is still docked; the screenshot would clip it")
        page.screenshot(path=DOCS / "viewer.png")
        browser.close()
    for name in ("sweep.png", "viewer.png"):
        print(f"wrote docs/{name} ({(DOCS / name).stat().st_size // 1024} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
