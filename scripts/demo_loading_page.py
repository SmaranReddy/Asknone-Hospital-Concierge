"""Image build step (Dockerfile): give Streamlit's own first page an AskNone loading screen.

Streamlit draws its dark placeholder, "Stop" and menu before app.py has run, so nothing in app.py can hide them. This adds a few lines to
the installed index.html: a plain AskNone screen until the first AskNone page (or a message from it) is there, 15 seconds at most. It holds
no data and decides nothing. It changes only the Streamlit copy inside the image, and the build fails if a new version no longer fits.
"""
import sys
from pathlib import Path

READY = ".mh-page, .an-landing, .an-brandbar, .st-key-model-widget, [data-testid=stAlert], [data-testid=stException], [role=dialog]"
HEAD = """<style>
html.an-boot, html.an-boot body { background:#f7faf8; }
html.an-boot #root { opacity:0; }
html.an-boot body::before { content:"AskNone"; position:fixed; left:0; right:0; top:42%; text-align:center; color:#14231d; font:600 1.7rem Poppins, system-ui, sans-serif; }
html.an-boot body::after { content:"Opening the demonstration"; position:fixed; left:0; right:0; top:calc(42% + 2.8rem); text-align:center; color:#53635d; font:400 1rem Poppins, system-ui, sans-serif; }
</style>
<script>
(function () {
  var h = document.documentElement, seen = new MutationObserver(function () { if (document.querySelector('""" + READY + """')) done(); });
  function done() { seen.disconnect(); h.classList.remove('an-boot'); }
  h.classList.add('an-boot'); seen.observe(h, {childList: true, subtree: true}); setTimeout(done, 15000);
})();
</script>
"""
TITLE = "<title>Streamlit</title>"


def patch(page: str) -> str:
    if page.count(TITLE) != 1 or page.count("</head>") != 1 or 'id="root"' not in page:
        raise SystemExit("Streamlit's index.html has changed: check scripts/demo_loading_page.py")
    return page.replace(TITLE, "<title>AskNone</title>").replace("</head>", HEAD + "</head>")


if __name__ == "__main__":
    import streamlit
    target = Path(streamlit.__file__).parent / "static" / "index.html"
    if "an-boot" not in target.read_text(encoding="utf-8"):
        target.write_text(patch(target.read_text(encoding="utf-8")), encoding="utf-8")
    sys.exit(0)
