"""The built site inside a frame, as my portfolio shows it (site/frame.js), and
the same pages on their own. Run by check_site.py, in Chromium.

Every page is served at its real address, inside a stand-in for the page that
frames it, so the browser applies its real rules about who hears a message.
"""

from __future__ import annotations

import mimetypes
import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

import build_site

HOSTS = ("https://avisharma.dev", "https://www.avisharma.dev", "http://localhost:4321")
STRANGER = "https://elsewhere.example"
SIZES = ((360, 600), (390, 740), (768, 600), (1000, 650))
READY, CLOSE = "bufferpool:ready", "bufferpool:close"
SITE_ORIGIN = "https://" + urlsplit(build_site.SITE_URL).netloc
PATHS = ["", "grid/", *(f"{p.name}/" for p in build_site.PAGES)]
SIMPLE = build_site.STOPS[0].href  # with a #step=... of its own; my portfolio opens it too
REPLAY = SIMPLE.removesuffix("&view=simple")

OUTER = """<!doctype html><style>body{margin:0}iframe{display:block;border:0}</style>
<script>window.heard = [];
addEventListener("message", e => heard.push([e.data.type, e.origin]));</script>
<iframe id="f" style="width:100vw;height:100vh"></iframe>"""
# How frame.js asks the browser who framed the page; some browsers can't say.
ASKS = "location.ancestorOrigins?.[0]"

# Controls past either edge that nothing scrolls to, and sideways scrolling.
CUT_OFF = """() => {
  const wide = innerWidth, out = [];
  const box = document.querySelector("dialog[open]") || document.documentElement;
  if (box.scrollWidth > box.clientWidth) out.push(`scrolls ${box.scrollWidth - box.clientWidth}px`);
  for (const e of box.querySelectorAll("a,button,select,summary")) {
    const r = e.getBoundingClientRect();
    if (!r.width || !e.checkVisibility({visibilityProperty: true})) continue;
    let p = e.parentElement;
    while (p && p !== box && !["auto", "scroll"].includes(getComputedStyle(p).overflowX))
      p = p.parentElement;
    if (p && p !== box) continue;
    if (r.left < -0.5 || r.right > wide + 0.5) out.push(`${e.id || e.textContent.trim()} cut off`);
  }
  for (const e of box.querySelectorAll(".tools button, .ctrl button, .walknav button")) {
    const words = document.createRange();
    words.selectNodeContents(e);
    const lines = [...words.getClientRects()].filter(r => r.width);
    if (lines.some(r => r.top > lines[0].bottom - 1)) out.push(`${e.id} wraps`);
  }
  return out;
}"""
SAVED = "localStorage.getItem('bpsim.theme')"
SHOWN = "document.documentElement.dataset.theme"
AT = """() => typeof view === "undefined" ? null
  : [view.at + 1, view.focus, [...view.drawn].join()]"""


class Framed:
    """A browser window at one address on the web, holding the site in a frame."""

    def __init__(self, browser, site: Path, host: str, size=(1000, 650), blind=False):
        self.ctx = browser.new_context(
            color_scheme="light", viewport={"width": size[0], "height": size[1]}
        )
        self.site, self.host, self.blind = site, host, blind
        self.log: list[str] = []
        self.ctx.route("**/*", self.answer)
        self.page = self.ctx.new_page()
        self.page.on("console", lambda m: self.log.append(m.text))
        self.page.on("pageerror", lambda e: self.log.append(str(e)))
        self.page.goto(host + "/")

    def answer(self, route) -> None:
        url = route.request.url
        if not url.startswith(build_site.SITE_URL):
            route.fulfill(body=OUTER, content_type="text/html")
            return
        path = self.site / unquote(urlsplit(url).path.removeprefix("/bufferpool-replay/"))
        path = path / "index.html" if path.is_dir() else path
        if not path.is_file():
            route.fulfill(status=404)
            return
        body = path.read_bytes()
        if self.blind and path.suffix == ".html":
            body = without_origins(body.decode()).encode()
        route.fulfill(body=body, content_type=mimetypes.guess_type(path.name)[0] or "font/woff2")

    def open(self, address: str):
        """Show an address of the site in the frame; its messages start afresh."""
        # left first: a new #... alone would not load the page again
        self.page.evaluate("f.src = 'about:blank'")
        self.page.wait_for_function("!f.contentDocument || f.contentDocument.URL === 'about:blank'")
        self.page.wait_for_timeout(50)
        self.page.evaluate("heard.length = 0")
        self.page.evaluate("src => { f.src = src }", build_site.SITE_URL + address)
        return self.settled()

    def settled(self):
        self.page.wait_for_timeout(250)
        frame = self.page.frames[1]
        frame.wait_for_load_state("load")
        self.page.wait_for_timeout(100)
        return frame

    def heard(self) -> list:
        return self.page.evaluate("heard.splice(0)")


def without_origins(page: str) -> str:
    """The page for a browser that doesn't say who framed it, its policy to match."""
    for script in build_site.SCRIPT.finditer(page):
        if ASKS in script["body"]:
            changed = script["body"].replace(ASKS, "undefined")
            page = page.replace(script["body"], changed)
            return page.replace(
                build_site.digest(script["body"]).strip("'"), build_site.digest(changed).strip("'")
            )
    raise ValueError("frame.js no longer asks for location.ancestorOrigins: update ASKS")


def check_messages(browser, site: Path) -> list[str]:
    """Each host hears "ready" on every page, once; a stranger hears nothing,
    whether or not the browser says who framed the page."""
    problems = []
    ready = [[READY, SITE_ORIGIN]]
    for blind in (False, True):
        for host in HOSTS:
            w = Framed(browser, site, host, blind=blind)
            what = f"framed by {host}{', which the browser hides' if blind else ''}"
            for path in [SIMPLE, *PATHS] if host == HOSTS[0] else [SIMPLE]:
                w.open(path)
                if (got := w.heard()) != ready:
                    problems.append(f"{path or 'front page'} {what}: said {got}")
            if w.log:  # a message tried on the wrong host logs a warning
                problems.append(f"{what}: {w.log[0]}")
            frame = w.open("")
            frame.click(f'a[href="{SIMPLE}"]')  # now the site itself is the referrer
            w.settled()
            if (got := w.heard()) != ready * 2:
                problems.append(f"{what}: after a link within the site, said {got}")
            w.ctx.close()
        w = Framed(browser, site, STRANGER, blind=blind)
        frame = w.open(REPLAY)
        frame.click("h1")
        w.page.keyboard.press("Escape")
        w.page.wait_for_timeout(100)
        if got := w.heard():
            problems.append(f"framed by a stranger: said {got}")
        w.ctx.close()
    return problems


def check_escape(browser, site: Path) -> list[str]:
    """Escape closes what's open on the page first, and only then says "close"."""
    problems = []
    close = [[CLOSE, SITE_ORIGIN]]
    w = Framed(browser, site, HOSTS[0])

    def escape(frame, want, when, focus=None):
        # keys go to the frame in use
        frame.focus(focus) if focus else frame.click(".story:visible, h1:not(.sr):visible")
        w.heard()
        w.page.keyboard.press("Escape")
        w.page.wait_for_timeout(100)
        if (got := w.heard()) != want:
            problems.append(f"Escape {when}: said {got}, not {want}")

    for path in [SIMPLE, *PATHS]:
        escape(w.open(path), close, f"on {path or 'the front page'}")
    frame = w.open(REPLAY)
    frame.click("#howBtn")
    w.heard()
    w.page.keyboard.down("Escape")  # held: the repeats are not a second Escape
    w.page.keyboard.down("Escape")
    w.page.keyboard.up("Escape")
    w.page.wait_for_timeout(100)
    if frame.evaluate("document.getElementById('how').open") or w.heard():
        problems.append("Escape with 'How it works' open: didn't just close it")
    escape(frame, close, "after 'How it works' closed", "#howBtn")
    frame.select_option("#speed", index=2)
    escape(frame, close, "on the closed speed menu", "#speed")
    w.ctx.close()
    return problems


def check_links(browser, site: Path) -> list[str]:
    """Links off the site open a new tab that can't reach back; the site's own
    stay in the frame. The link to the portfolio is hidden."""
    problems = []
    w = Framed(browser, site, HOSTS[0])
    seen = set()
    for path in PATHS:
        frame = w.open(path)
        if frame.query_selector(".by") and frame.is_visible(".by"):
            problems.append("the link to the portfolio shows inside the portfolio")
        frame.evaluate("for (const d of document.querySelectorAll('details')) d.open = true")
        away = frame.query_selector_all(f'a[href^="http"]:not(.by):not([href^="{SITE_ORIGIN}"])')
        for a in filter(lambda a: a.is_visible(), away):
            seen.add(path)
            with w.ctx.expect_page(timeout=3000) as tab:
                a.click()
            if tab.value.evaluate("window.opener !== null"):
                problems.append(f"{path}: {a.get_attribute('href')} can reach back to the site")
            tab.value.close()
        if w.page.frames[1].url != build_site.SITE_URL + path:
            problems.append(f"{path}: a link off the site moved the frame")
    if not {"", "grid/"} <= seen:
        problems.append(f"links off the site found only on {sorted(seen)}")
    frame = w.open(build_site.PAGES[0].name + "/")  # its Sources link is made when asked for
    frame.click("#howBtn")
    frame.evaluate("for (const d of document.querySelectorAll('details')) d.open = true")
    with w.ctx.expect_page(timeout=3000) as tab:
        frame.click('#how a[href*="github.com"]')
    if tab.value.evaluate("window.opener !== null"):
        problems.append("the replay's Sources link can reach back to the site")
    w.ctx.close()
    return problems


def check_theme(browser, site: Path) -> list[str]:
    """?theme= wins over the saved theme without changing it, goes with every
    link ahead of its #step=..., and gives way to the theme button."""
    problems = []

    def need(what, got, want):
        if got != want:
            problems.append(f"?theme= in a frame: {what}: {got}, not {want}")

    step, at = SIMPLE.split("#")[1], dict(p.split("=") for p in REPLAY.split("#")[1].split("&"))
    here = [int(at["step"]), at["open"], at["with"]]
    replay = build_site.SITE_URL + REPLAY.split("#")[0]

    w = Framed(browser, site, HOSTS[0])
    frame = w.open("")
    frame.evaluate("localStorage.setItem('bpsim.theme', 'light')")
    for path in PATHS:
        frame = w.open(path + "?theme=dark")
        need(f"{path} shows", frame.evaluate(SHOWN), "dark")
        need(f"{path} saved", frame.evaluate(SAVED), "light")
    for link in (REPLAY, SIMPLE):
        frame = w.open(link.replace("#", "?theme=dark#"))
        need("a link with a step opens at", frame.evaluate(AT), here)
    frame = w.open("?theme=dark")
    frame.click(f'a[href="{SIMPLE}"]')
    frame = w.settled()
    need("a link with a step goes to", frame.url, f"{replay}?theme=dark#{step}")
    need("and opens at", frame.evaluate(AT), here)
    need("in", frame.evaluate(SHOWN), "dark")
    frame.click("#sTheme")  # the simple view's own button
    need("after its button, shows", frame.evaluate(SHOWN), "light")
    need("after its button, reloads as", frame.url, f"{replay}?theme=light#{step}")
    frame.click("#sTheme")
    need("which its button didn't save", frame.evaluate(SAVED), "light")
    frame.click("#sAll")
    full = frame.url.split("#")[1]
    need("the full view reloads as", frame.url, f"{replay}?theme=dark#{full}")
    frame.click("#themeBtn")
    need("after the button, shows", frame.evaluate(SHOWN), "light")
    need("after the button, reloads as", frame.url, f"{replay}?theme=light#{full}")
    frame.evaluate("localStorage.setItem('bpsim.theme', 'dark')")
    frame.click("#home")
    frame = w.settled()
    need("then a link goes to", frame.url, build_site.SITE_URL + "?theme=light")
    need("and shows", frame.evaluate(SHOWN), "light")
    need("which the button's choice didn't save", frame.evaluate(SAVED), "dark")
    frame.focus('a[href^="grid/"]')  # by keyboard
    w.page.keyboard.press("Enter")
    frame = w.settled()
    need("a link by keyboard goes to", frame.url, build_site.SITE_URL + "grid/?theme=light")
    for path in PATHS:  # each page's own button
        frame = w.open(path + "?theme=light")
        frame.click("#themeBtn")
        frame.click("#themeBtn")
        frame.click("#themeBtn")
        need(f"{path}'s button saved", frame.evaluate(SAVED), "dark")
        need(f"{path}'s button shows", frame.evaluate(SHOWN), "dark")
        frame.evaluate("localStorage.setItem('bpsim.theme', 'light')")
        frame.click("#themeBtn")
        need(f"{path}'s button saved", frame.evaluate(SAVED), "light")
        frame.evaluate("localStorage.setItem('bpsim.theme', 'dark')")
    for query in ("", "?theme=blue"):  # nothing usable asked for: as on its own
        frame = w.open(query)
        need(f"{query or 'without it'}, shows", frame.evaluate(SHOWN), "dark")
        frame.click(f'a[href="{SIMPLE}"]')
        frame = w.settled()
        need(f"{query or 'without it'}, a link goes to", frame.url, f"{replay}#{step}")
        frame.click("#sAll")
        frame.click("#themeBtn")
        need("without it, the button saves", frame.evaluate(SAVED), "light")
        frame.evaluate("localStorage.setItem('bpsim.theme', 'dark')")
    if w.log:
        problems.append(f"?theme= in a frame: {w.log[0]}")
    w.ctx.close()
    return problems


def check_sizes(browser, site: Path) -> list[str]:
    """Nothing scrolls sideways or is cut off, on the page or in the dialog, at
    any step of its worked example."""
    problems = []
    for size in SIZES:
        w = Framed(browser, site, HOSTS[0], size)
        for path in [REPLAY, SIMPLE, *PATHS]:
            frame = w.open(path)
            found = frame.evaluate(CUT_OFF)
            if frame.query_selector("#howBtn") and frame.is_visible("#howBtn"):
                frame.click("#howBtn")
                for _ in range(frame.evaluate("EXAMPLE.runs[0].events.length")):
                    found += frame.evaluate(CUT_OFF)
                    frame.click("#walkNext")
            problems += [f"{path or 'front page'} framed at {size}: {f}" for f in set(found)]
        w.ctx.close()
    return problems


def check_alone(browser, site: Path) -> list[str]:
    """On its own, a page does none of this: ?theme= is ignored, links are left
    as written, the portfolio link shows and Escape says nothing."""
    problems = []
    w = Framed(browser, site, HOSTS[0])
    page = w.page
    page.add_init_script("window.said = []; addEventListener('message', e => said.push(e.data));")
    for path in PATHS:
        page.goto(build_site.SITE_URL + path + "?theme=dark")
        page.keyboard.press("Escape")
        links = """() => [...document.querySelectorAll("a[href]")].map(a => a.outerHTML)"""
        before = page.evaluate(links)
        page.evaluate("""() => { for (const a of document.querySelectorAll("a[href]")) {
          a.focus(); a.dispatchEvent(new PointerEvent("pointerdown", {bubbles: true})); } }""")
        now = page.evaluate("[said.length, document.documentElement.outerHTML.slice(0, 200)]")
        if now[0] or re.search(r"data-(framed|theme)", now[1].split(">")[0] + now[1]):
            problems.append(f"{path or 'front page'} on its own acts as if framed: {now}")
        if page.evaluate(links) != before:
            problems.append(f"{path or 'front page'} on its own changes its links")
    page.goto(build_site.SITE_URL)
    if not page.is_visible(".by"):
        problems.append("the front page on its own hides the link to the portfolio")
    page.click("#themeBtn")
    if page.evaluate(SAVED) != "dark":
        problems.append("the front page on its own doesn't save the theme picked")
    w.ctx.close()
    return problems


def check(browser, site: Path) -> list[str]:
    parts = (check_messages, check_escape, check_links, check_theme, check_sizes, check_alone)
    return [problem for part in parts for problem in part(browser, site)]
