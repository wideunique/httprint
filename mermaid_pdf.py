"""Render Mermaid diagrams offline for embedding in a printed document."""

import asyncio
import logging
from pathlib import Path

logger = logging.getLogger(__name__)
MERMAID_SCRIPT = Path(__file__).with_name('vendor') / 'mermaid' / 'mermaid.min.js'
DEVICE_SCALE = 2
PAGE = """<!doctype html>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy"
      content="default-src 'none'; style-src 'unsafe-inline'; img-src data:;
               base-uri 'none'; form-action 'none'">
<style>
body { margin: 0; background: white; }
#diagram { display: inline-block; }
#diagram > svg { display: block; }
</style>
<div id="diagram"></div>
"""
INITIALIZE = """() => mermaid.initialize({
    startOnLoad: false,
    suppressErrorRendering: true,
    securityLevel: 'stricter',
    theme: 'neutral',
    fontFamily: '"Noto Sans CJK SC", "WenQuanYi Micro Hei", Arial, sans-serif'
})"""
RENDER = """async ({source, index}) => {
    const container = document.getElementById('diagram');
    container.replaceChildren();
    let result;
    try {
        result = await mermaid.render('mermaid-' + index, source);
    } catch {
        return false;
    }
    container.innerHTML = result.svg;
    const svg = container.querySelector('svg');
    if (!svg) return false;
    const {width, height} = svg.viewBox.baseVal;
    if (!(width > 0 && height > 0)) return false;

    // Limit the screenshot canvas and keep the diagram's original aspect ratio.
    const scale = Math.min(1, 1440 / width, 1800 / height);
    svg.style.setProperty('width', Math.ceil(width * scale) + 'px', 'important');
    svg.style.setProperty('height', Math.ceil(height * scale) + 'px', 'important');
    svg.style.setProperty('max-width', 'none', 'important');
    await document.fonts.ready;
    return true;
}"""


def render_mermaid_diagrams(sources):
    """Render each distinct source and leave failed blocks available as raw text."""
    try:
        from playwright.async_api import Error, async_playwright
    except ImportError:
        logger.warning('Playwright is unavailable; preserving Mermaid source.')
        return {}

    images = {}

    async def capture():
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(
                channel='chromium', chromium_sandbox=True,
            )
            async with browser:
                context = await browser.new_context(
                    offline=True, service_workers='block', accept_downloads=False,
                    viewport={'width': 1500, 'height': 1850}, device_scale_factor=DEVICE_SCALE,
                )
                await context.route('**/*', lambda route: route.abort())
                page = await context.new_page()
                await page.set_content(PAGE)
                # Evaluate only the bundled program. Diagram source travels as data.
                await page.evaluate(MERMAID_SCRIPT.read_text(encoding='utf-8'))
                await page.evaluate(INITIALIZE)
                for index, source in enumerate(dict.fromkeys(sources), start=1):
                    rendered = await page.evaluate(RENDER, {'source': source, 'index': index})
                    if rendered:
                        images[source] = await page.locator('#diagram > svg').screenshot(
                            animations='disabled', timeout=5000,
                        )

    async def render_with_timeout():
        try:
            await asyncio.wait_for(capture(), timeout=30)
        except (Error, OSError, TimeoutError) as exc:
            logger.warning('Mermaid rendering stopped (%s); preserving remaining source.',
                           type(exc).__name__)

    asyncio.run(render_with_timeout())
    return images
