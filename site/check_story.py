"""The simple view (view=simple on a replay's link): its story against the run,
its page against the run at every step, and its controls. Run by check_site.py.
"""

from __future__ import annotations

import json
import re

import build_site
import check_frame

PAGE = next(p for p in build_site.PAGES if p.story)
STORY = PAGE.story
LINK = f"{PAGE.name}/#step={STORY['step']}&open={STORY['open']}&with={STORY['with']}&view=simple"
RUN = re.compile(r'<script id="run" type="application/json">(.*?)</script>', re.S)


def check_facts(page: str, grid: dict) -> list[str]:
    """Every claim the story makes, recounted from the run in the page."""
    run = json.loads(RUN.search(page)[1])
    lru, pg = (
        next(r["events"] for r in run["runs"] if r["policy"] == STORY[k]) for k in ("open", "with")
    )
    steps = [s["step"] for s in STORY["said"]]
    words = " ".join(f"{s['text']} {s.get('link', '')}" for s in STORY["said"])
    first, scan, lookup, after, last = (s - 1 for s in steps)
    asked = [e["page"] for e in lru[lookup:after]]
    held = [{f["page"] for f in run_[scan - 1]["frames"]} for run_ in (lru, pg)]
    orders = {p["page"] for p in run["pages"] if p["object"] == "orders"}
    hits = [sum(e["kind"] == "hit" for e in events) for events in (lru, pg)]
    spans = [q["accesses"] for q in run["queries"]]
    out = {e["evicted"]["page"] for e in lru[scan:lookup] if e.get("evicted")}
    out |= {v["page"] for e in lru[scan:lookup] for v in e.get("ahead_evicted") or []}
    saves = grid["cells"][STORY["with"]]
    claims = {
        "it starts at the first request and ends at the last": (first, last) == (0, len(lru) - 1),
        "it opens on the lookup": lookup == STORY["step"] - 1,
        "the report and the lookup are whole queries, one after the other": [scan, lookup] in spans
        and [lookup, after] in spans,
        "the report reads the whole orders table": orders <= {e["page"] for e in lru[scan:lookup]},
        "both pools make room": all(
            any(e.get("evicted") for e in r[scan:lookup]) for r in (lru, pg)
        ),
        "the lookup needs three pages": len(set(asked)) == len(asked) == 3,
        "LRU held them before the report and threw them out during it": set(asked) <= held[0] & out,
        "PostgreSQL-style kept them": all(
            set(asked) <= {f["page"] for f in e["frames"]} for e in pg[scan - 1 : after]
        ),
        "the lookup cost LRU three requests": sum(bool(e.get("read")) for e in lru[lookup:after])
        == 3,
        "and PostgreSQL-style none": not any(e.get("read") for e in pg[lookup:after]),
        "at the end the same lookup hits in both": run["queries"][-1]["title"]
        == run["queries"][lru[lookup]["query"]]["title"]
        and [s["step"] - 1 for s in STORY["now"]] == [spans[-1][0], last]
        and all(e["kind"] == "hit" for r in (lru, pg) for e in r[spans[-1][0] :]),
        "only the report reads the tinted table": orders
        == {p["page"] for p in run["pages"] if p["object"] == STORY["table"]}
        and not orders & {e["page"] for e in lru[:scan] + lru[lookup:]},
        "the hits at the end": f"{hits[1]} hits to {hits[0]}" in words,
        "more reports, a wider gap": all(
            often > rare
            for pool in saves.values()
            for (often, *_), (rare, *_) in zip(pool[0], pool[-1], strict=True)
        ),
    }
    return [f"the simple view's story isn't true: {c}" for c, true in claims.items() if not true]


# What the page says at a step, and what the run says it should.
ON_SCREEN = """() => ({
  story: [...document.querySelectorAll("#story p")].filter(p => p.checkVisibility(
    {visibilityProperty: true})).map(p => p.textContent),
  need: sNeed.textContent, at: sAt.textContent, slider: +sScrub.value,
  pools: [...document.querySelectorAll(".spool")].map(p => ({
    tiles: [...p.querySelectorAll(".stiles span")].map(t => t.textContent).filter(Boolean),
    touched: p.querySelector(".stiles .hit,.stiles .miss")?.textContent,
    marked: [...p.querySelectorAll(".stiles .need")].map(t => t.textContent),
    tinted: [...p.querySelectorAll(".stiles .tint")].map(t => t.textContent),
    colours: new Set([...p.querySelectorAll(".stiles span:not(.free)")]
      .map(t => getComputedStyle(t).backgroundColor + t.classList.contains("tint"))).size,
    what: p.querySelector(".what").textContent, gone: p.querySelector(".gone").textContent})),
  buttons: [sPrev.disabled, sPlay.textContent, sNext.disabled]})"""

# The timeline's cells as drawn: the colour in the middle of each one's foot.
CELLS = """() => { const g = sCanvas.getContext("2d"), n = bpsim.accesses();
  return Array.from({length: n}, (_, i) => [...g.getImageData(
    Math.floor((i + .45) * sCanvas.width / n), sCanvas.height - 4, 1, 1).data].join()); }"""
# Where the theme button sits, and everything from the "Now" line down.
PLACES = """() => ["sTheme", "sNeed", "sPair", "sWrap", "sAt", "sPrev", "sPlay", "sNext",
  "sAll"].map(i => {
  const r = document.getElementById(i).getBoundingClientRect();
  return [i, r.x, r.y, i === "sNeed" ? 0 : r.width].map(v => v.toFixed?.(1) ?? v).join(" "); })"""


def names(pages: list[int]) -> str:
    each = [f"p{p}" for p in pages]
    return " and ".join([", ".join(each[:-1]), each[-1]] if len(each) > 1 else each)


def expected(run: dict, at: int) -> dict:
    said = [s for s in STORY["said"] if s["step"] <= at + 1][-1]
    events = {r["policy"]: r["events"] for r in run["runs"]}
    query = run["queries"][events[STORY["open"]][at]["query"]]
    a, b = query["accesses"]
    asked = list(dict.fromkeys(e["page"] for e in events[STORY["open"]][a:b]))
    few = len(asked) <= 5
    report = {p["page"] for p in run["pages"] if p["object"] == STORY["table"]}
    pools = []
    for policy in (STORY["open"], STORY["with"]):
        e = events[policy][at]
        frames = [f for f in e["frames"] if f["page"] is not None]
        if policy == "lru":
            frames.sort(key=lambda f: -f["state"]["rank"])
        inside = [f["page"] for f in frames]
        page, seen = e["page"], e["page"] in [x["page"] for x in events[policy][:at]]
        later = {x["page"] for x in events[policy][at + 1 : b]}
        gone = [p for p in asked if few and p in later and p not in inside]
        what = (
            f"Miss on p{page}. It has to be read from disk{' again' if seen else ''}."
            if e["kind"] == "miss"
            else f"Hit on p{page}. "
            + ("It was read ahead of time." if e.get("read_ahead_hit") else "It's still in memory.")
        )
        pools.append(
            {
                "tiles": [f"p{p}" for p in inside],
                "touched": f"p{page}",
                "marked": [f"p{p}" for p in inside if p == page or (few and p in asked)],
                "tinted": [f"p{p}" for p in inside if p in report],
                "colours": len({p in report for p in inside}),
                "what": what,
                "gone": f"Still missing: {names(gone)}." if gone else "",
            }
        )
    instead = [s["text"] for s in STORY["now"] if s["step"] <= at + 1]
    title = query["title"][0].lower() + query["title"][1:]
    total = len(events[STORY["open"]])
    return {
        "story": [said["text"] + (f" {said['link']}" if "link" in said else "")],
        "need": instead[-1]
        if instead
        else f"Now: {title}. It needs {names(asked) if few else f'{len(asked)} pages'}.",
        "at": f"LRU, read {at + 1} of {total}",
        "slider": at,
        "pools": pools,
        "buttons": [at == 0, "Play again" if at == total - 1 else "Play", at == total - 1],
    }


def check_page(browser, base: str, run: dict) -> list[str]:
    problems = []

    def need(what, got, want):
        if got != want:
            problems.append(f"simple view, {what}: {got}, not {want}")

    ctx = browser.new_context(color_scheme="light", viewport={"width": 1000, "height": 650})
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    total = len(run["runs"][0]["events"])
    shown = "[bpsim.simple(), app.hidden, simple.hidden, bpsim.docked()]"

    def go(address: str) -> None:
        page.goto("about:blank")
        page.goto(base + address, wait_until="networkidle")

    # a link that doesn't ask, or asks where there is no such story, opens the full view
    plain = LINK.removesuffix("&view=simple")
    others = [plain, LINK.replace("open=lru", "open=arc"), LINK.replace("with=pg", "with=pg,arc")]
    others += [LINK.replace("simple", "other"), f"{PAGE.name}/#view=simple"]
    others += [LINK.replace(PAGE.name, "checkout")]
    for address in others:
        go(address)
        need(f"{address} opens it", page.evaluate(shown)[:3], [False, False, True])

    go(LINK)
    need("its own link", page.evaluate(shown), [True, True, False, False])
    need("it opens at", page.evaluate("bpsim.at()") + 1, STORY["step"])
    nine = "Compare all nine methods"
    need("the way out", [page.inner_text("#sAll"), len(run["runs"])], [nine, 9])
    for at in range(total):  # by the slider, so every step is shown from scratch
        page.evaluate("i => bpsim.jump(i)", at)
        got, want = page.evaluate(ON_SCREEN), expected(run, at)
        for key in want:
            need(f"step {at + 1}'s {key}", got[key], want[key])
    cells = page.evaluate(CELLS)  # at the last step, so none is faded
    kinds = [e["kind"] for r in run["runs"] if r["policy"] == STORY["open"] for e in r["events"]]
    drawn = set(zip(kinds, cells, strict=True))
    need("the timeline's colours, one for hits and one for misses", len(drawn), 2)
    link = page.get_attribute("#story .on a", "href")
    if not link or link not in [f"../{p.name}/" for p in build_site.PAGES]:
        problems.append(f"simple view: the story's last link goes to {link}")

    # light or dark, with the timeline redrawn, and remembered by the full view
    go(LINK)
    bg = "getComputedStyle(document.body).backgroundColor"
    offers = "sTheme.getAttribute('aria-label')"
    before = [page.evaluate(x) for x in (offers, bg, CELLS)]
    page.click("#sTheme")
    now = [page.evaluate(x) for x in (offers, bg, CELLS)]
    need("the theme button offers", (before[0], now[0]), ("Switch to dark", "Switch to light"))
    if before[1] == now[1] or before[2] == now[2]:
        problems.append("simple view: the theme button left the page or its timeline as it was")
    go(plain)
    need("the full view then shows", page.evaluate("bpsim.theme()"), "dark")
    page.evaluate("localStorage.removeItem('bpsim.theme')")

    # by hand: buttons, arrow keys, the slider with a focus ring, a drag
    go(LINK)
    page.click("#sNext")
    need("Next goes to", page.evaluate("bpsim.at()"), STORY["step"])
    page.click("#sPrev")
    page.click("#sPrev")
    need("Previous goes to", page.evaluate("bpsim.at()"), STORY["step"] - 2)
    page.keyboard.press("ArrowRight")
    need("the right arrow goes to", page.evaluate("bpsim.at()"), STORY["step"] - 1)
    quiet = page.locator("#sWrap").evaluate("e => getComputedStyle(e).outlineStyle")
    page.keyboard.press("Shift+Tab")  # from Previous back to the slider
    need("the slider takes focus", page.evaluate("document.activeElement.id"), "sScrub")
    ring = page.locator("#sWrap").evaluate("e => getComputedStyle(e).outlineStyle")
    need("the slider's focus ring", (quiet, ring), ("none", "solid"))
    page.keyboard.press("End")
    need("End on the slider goes to", page.evaluate("bpsim.at()"), total - 1)
    box = page.locator("#sWrap").bounding_box()
    page.mouse.click(box["x"] + 1, box["y"] + 5)
    need("a click at the timeline's start goes to", page.evaluate("bpsim.at()"), 0)

    # Play runs to the end; then "Play again" runs it all from the first request
    page.clock.install()
    go(LINK)
    for lap in (1, 2):
        page.click("#sPlay")
        need(f"lap {lap}, the button", page.inner_text("#sPlay"), "Pause")
        for _ in range(60):
            page.clock.run_for(1000)
        need(
            f"lap {lap} ends at", page.evaluate("[bpsim.at(), bpsim.playing()]"), [total - 1, False]
        )
        need(f"lap {lap}, the button at the end", page.inner_text("#sPlay"), "Play again")
        page.click("#sPlay")
        need(f"lap {lap}, playing again starts at", page.evaluate("bpsim.at()"), 0)
        page.click("#sPlay")
        page.keyboard.press("End")
        page.evaluate("i => bpsim.jump(i)", STORY["step"] - 1)
    go(LINK)
    page.click("#sPlay")  # pausing and playing again mustn't start a second run
    page.click("#sPlay")
    page.click("#sPlay")
    page.clock.run_for(50)
    here = page.evaluate("bpsim.at()")
    page.clock.run_for(1200)
    need("steps in a second after Pause, Play", page.evaluate("bpsim.at()") - here, 1)

    # the full view, at the same step, for good
    go(LINK)
    page.click("#sNext")
    page.click("#sAll")
    need("the full view shows", page.evaluate(shown)[:3], [False, False, True])
    need("at the same step", page.evaluate("bpsim.at()"), STORY["step"])
    at_top = page.inner_text("#pos").split(" · ")[0]
    need("and says so", at_top, f"{STORY['step'] + 1} of {total}")
    need("with every pool", len(page.evaluate("bpsim.pools()")), len(run["runs"]))
    page.reload(wait_until="networkidle")
    need("and still after a reload", page.evaluate(shown)[:3], [False, False, True])
    need("at that step", page.evaluate("bpsim.at()"), STORY["step"])
    problems += [f"simple view: {e}" for e in errors]
    ctx.close()
    return problems


def check_first_screen(browser, base: str) -> list[str]:
    """On the first screen at every framed size: both pools with their hit or
    miss, the timeline and Play, none of them over another."""
    problems = []
    parts = "#sTheme, #story .on, #sNeed, .stiles, .what, #sWrap, #sAt, #sPlay"
    for width, height in check_frame.SIZES:
        for step in (STORY["step"], STORY["said"][-1]["step"]):
            page = browser.new_page(viewport={"width": width, "height": height})
            page.goto(f"{base}{LINK.replace(str(STORY['step']), str(step), 1)}")
            page.wait_for_timeout(200)
            boxes = page.eval_on_selector_all(
                parts, "es => es.map(e => { const r = e.getBoundingClientRect();"
                " return [e.id || e.className, r.left, r.top, r.right, r.bottom]; })"
            )  # fmt: skip
            where = f"simple view at {width}x{height}, step {step}"
            problems += [f"{where}: {b[0]} is off the first screen" for b in boxes if b[4] > height]
            for i, a in enumerate(boxes):
                for b in boxes[i + 1 :]:
                    if a[1] < b[3] and b[1] < a[3] and a[2] < b[4] - 1 and b[2] < a[4] - 1:
                        problems.append(f"{where}: {a[0]} and {b[0]} overlap")
            page.close()
    return problems


def check_still(browser, base: str) -> list[str]:
    """Nothing below the story moves from one step to the next, at any width."""
    problems = []
    page = browser.new_page()
    for width in (320, 360, 390, 480, 481, 600, 720, 721, 768, 1000, 1280):
        page.set_viewport_size({"width": width, "height": 700})
        page.goto("about:blank")
        page.goto(base + LINK, wait_until="networkidle")
        first = page.evaluate(PLACES)
        for at in range(page.evaluate("bpsim.accesses()")):
            page.evaluate("i => bpsim.jump(i)", at)
            moved = [p for p, was in zip(page.evaluate(PLACES), first, strict=True) if p != was]
            if moved:
                problems.append(f"simple view, {width}px wide: at step {at + 1} {moved[0]} moved")
                break
    page.close()
    return problems


def check(browser, base: str, page: str) -> list[str]:
    run = json.loads(RUN.search(page)[1])
    return (
        check_page(browser, base, run)
        + check_first_screen(browser, base)
        + check_still(browser, base)
    )
