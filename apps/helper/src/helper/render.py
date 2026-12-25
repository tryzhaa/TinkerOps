"""HTML to PDF or PNG in a real browser, so what is approved is what is published."""

from playwright.sync_api import sync_playwright

# Poster sizes are fixed in code, never taken from a job (docs/agents.md: enumerated options).
SIZES = {"feed": (1080, 1350), "story": (1080, 1920), "whatsapp": (1080, 1080)}


def render(html: str, fmt: str, size: str | None = None) -> bytes:
    if fmt not in ("pdf", "png"):
        raise ValueError(f"cannot render {fmt}")
    width, height = SIZES.get(size or "", (1080, 1350))
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            page = browser.new_page(viewport={"width": width, "height": height})
            page.set_content(html, wait_until="load")
            if fmt == "pdf":
                return page.pdf(format="A4", print_background=True)
            return page.screenshot(type="png", full_page=False)
        finally:
            browser.close()
