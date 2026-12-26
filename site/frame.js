/* For when the page is inside a frame, as on my portfolio. On its own, none of
   this runs. build_site.py puts it in every page's head, after the saved theme
   is applied and before anything is drawn. */
(() => {
  if (window.self === window.top) return;
  const HOSTS = ["https://avisharma.dev", "https://www.avisharma.dev", "http://localhost:4321"];
  const root = document.documentElement;
  root.dataset.framed = ""; // hides the link back to the portfolio

  /* ?theme= wins over the saved theme and is never saved (the theme buttons
     check data-theme-asked). The page's links carry the theme it shows, so a
     click on the theme button carries on from there. */
  const asked = new URLSearchParams(location.search).get("theme");
  if (asked === "light" || asked === "dark") {
    root.dataset.themeAsked = "";
    root.dataset.theme = asked;
    new MutationObserver(() => {
      history.replaceState(history.state, "", themed(location.href)); // for Back and reload
    }).observe(root, {attributeFilter: ["data-theme"]});
  }
  function themed(href) {
    const url = new URL(href);
    url.searchParams.set("theme", root.dataset.theme);
    return url.href; // the query goes before any #step=...
  }

  /* Links are set as they're reached, so ones the page adds later count too. */
  function aim(event) {
    const a = event.target.closest?.("a[href]");
    if (!a || !a.protocol.startsWith("http")) return;
    if (a.origin === location.origin) {
      if ("themeAsked" in root.dataset) a.href = themed(a.href);
    } else {
      a.target = "_blank";
      a.relList.add("noopener");
    }
  }
  for (const type of ["pointerdown", "focusin", "click"]) document.addEventListener(type, aim, true);

  /* Who framed the page: the browser says, or the referrer does on the first
     page. Otherwise every host is tried; the browser delivers only to a match. */
  function hosts() {
    const parent = location.ancestorOrigins?.[0];
    if (parent) return HOSTS.filter(h => h === parent);
    const from = HOSTS.filter(h => document.referrer.startsWith(h + "/"));
    return from.length ? from : HOSTS;
  }
  function tell(type) {
    for (const host of hosts()) window.parent.postMessage({type}, host);
  }

  document.addEventListener("DOMContentLoaded", () => {
    const views = [...document.querySelectorAll("#app,#simple")];
    if (!views.length || views.some(v => !v.hidden)) tell("bufferpool:ready"); // all hidden: the run didn't load
  });

  /* Escape closes what's open on the page first. A held key doesn't count twice. */
  const OPEN = CSS.supports("selector(select:open)") ? "dialog[open],select:open" : "dialog[open]";
  window.addEventListener("keydown", e => {
    if (e.key !== "Escape" || e.repeat || e.defaultPrevented || document.querySelector(OPEN)) return;
    tell("bufferpool:close");
  });
})();
