import asyncio
import json
import math
import os
import re
import socket
import subprocess
import time
from urllib.parse import quote_plus
from urllib.request import urlopen

from mcp.server import MCPServer
from playwright.async_api import async_playwright

from carvy.core.audit import record as audit_record
from carvy.core.config import get_settings
from carvy.core.uploads import resolve_upload_path

mcp = MCPServer("Browser Tools")

CDP_PORT_START = 9222
CDP_PORT_END = 9232
PERMISSIONS_FILE = os.path.join(os.path.dirname(__file__), "permissions.json")
PROFILE_DIR = os.path.join(os.path.dirname(__file__), ".carvy_browser_profile")

BROWSER_PATHS = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]


_last_active_url: str | None = None


def _is_blank_url(url: str | None) -> bool:
    """True when a tab is an untouched new-tab/blank page we can safely reuse."""
    if not url:
        return True
    return url.startswith(
        (
            "about:blank",
            "chrome://newtab",
            "chrome://new-tab-page",
            "chrome-search://",
            "edge://newtab",
            "edge://new-tab-page",
            "brave://newtab",
            "brave://new-tab-page",
        )
    )


def _is_browser_control_permitted() -> bool:
    if not os.path.exists(PERMISSIONS_FILE):
        return False
    try:
        with open(PERMISSIONS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data.get("browserControl") is True
    except Exception:
        return False


def _is_cdp_up(port: int) -> bool:
    try:
        with urlopen(f"http://127.0.0.1:{port}/json/version", timeout=0.6) as resp:
            if resp.status != 200:
                return False
            info = json.loads(resp.read().decode("utf-8", errors="replace"))
            return "webSocketDebuggerUrl" in info or "Browser" in info
    except Exception:
        return False


def _is_port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.2)
        return s.connect_ex(("127.0.0.1", port)) != 0


def _find_existing_cdp_port() -> int | None:
    for port in range(CDP_PORT_START, CDP_PORT_END + 1):
        if _is_cdp_up(port):
            return port
    return None


def _pick_free_port() -> int:
    for port in range(CDP_PORT_START, CDP_PORT_END + 1):
        if _is_port_free(port):
            return port
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _ensure_browser_running() -> str:
    existing = _find_existing_cdp_port()
    if existing is not None:
        return f"http://127.0.0.1:{existing}"

    candidates = [p for p in BROWSER_PATHS if os.path.exists(p)]
    if not candidates:
        raise RuntimeError("Neither Google Chrome nor Microsoft Edge was found.")

    os.makedirs(PROFILE_DIR, exist_ok=True)
    popen_kwargs: dict = {
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if os.name == "nt":
        popen_kwargs["creationflags"] = (
            subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        )

    last_error = "Timed out waiting for browser remote debugging port."
    for exe in candidates:
        port = _pick_free_port()
        process = subprocess.Popen(
            [
                exe,
                f"--remote-debugging-port={port}",
                f"--user-data-dir={PROFILE_DIR}",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-gpu",
            ],
            **popen_kwargs,
        )
        for _ in range(30):
            if _is_cdp_up(port):
                return f"http://127.0.0.1:{port}"
            if process.poll() is not None:
                last_error = (
                    f"{os.path.basename(exe)} exited before remote debugging "
                    "became available."
                )
                break
            time.sleep(0.2)
        if process.poll() is None:
            try:
                process.terminate()
            except OSError:
                pass
    raise RuntimeError(last_error)


async def _pick_active_page(pages):
    """Return the tab that is actually in the foreground.

    Playwright's ``ctx.pages`` order is not guaranteed to follow the most
    recently opened/focused tab, so relying on ``pages[-1]`` can return a
    stale tab (e.g. chrome://new-tab-page/). We prefer the tab the browser
    reports as visible, then fall back to the URL we last acted on.
    """
    visible: list = []
    for page in pages:
        try:
            if await page.evaluate("document.visibilityState") == "visible":
                visible.append(page)
        except Exception:
            continue

    if _last_active_url:
        for page in visible:
            try:
                if page.url == _last_active_url:
                    return page
            except Exception:
                continue
    if visible:
        return visible[-1]

    if _last_active_url:
        for page in reversed(pages):
            try:
                if page.url == _last_active_url:
                    return page
            except Exception:
                continue
    return pages[-1]


def _remember_page(page) -> None:
    """Track the page a tool worked with so later calls target the same tab."""
    global _last_active_url
    try:
        if page is not None and not _is_blank_url(page.url):
            _last_active_url = page.url
    except Exception:
        pass


async def _get_active_page(pw, new_tab: bool = False):
    cdp_url = _ensure_browser_running()
    browser = await pw.chromium.connect_over_cdp(cdp_url)
    contexts = browser.contexts
    if not contexts:
        ctx = await browser.new_context(no_viewport=True)
        page = await ctx.new_page()
        _remember_page(page)
        return browser, page
    ctx = contexts[0]
    pages = ctx.pages
    if not pages:
        page = await ctx.new_page()
        _remember_page(page)
        return browser, page

    active = await _pick_active_page(pages)
    if new_tab and not _is_blank_url(active.url):
        page = await ctx.new_page()
        await page.bring_to_front()
        _remember_page(page)
        return browser, page

    await active.bring_to_front()
    _remember_page(active)
    return browser, active


@mcp.tool()
async def open_search(query: str) -> str:
    """Search Google for the given query in the controlled browser."""
    if not _is_browser_control_permitted():
        return "Browser control is disabled in Carvy Settings. Enable 'Browser Control & Automation' first."

    search_url = f"https://www.google.com/search?q={quote_plus(query)}"
    async with async_playwright() as pw:
        browser, page = await _get_active_page(pw, new_tab=False)
        await page.goto(search_url, wait_until="domcontentloaded")
        await page.bring_to_front()
        _remember_page(page)
        title = await page.title()
        return f"Searched Google for '{query}'. Page title: {title} ({page.url})"


@mcp.tool()
async def open_website(url: str) -> str:
    """Open a website URL in the controlled browser."""
    if not _is_browser_control_permitted():
        return "Browser control is disabled in Carvy Settings. Enable 'Browser Control & Automation' first."

    if not url.startswith(("http://", "https://")):
        url = "https://" + url

    async with async_playwright() as pw:
        browser, page = await _get_active_page(pw, new_tab=False)
        await page.goto(url, wait_until="domcontentloaded")
        await page.bring_to_front()
        _remember_page(page)
        title = await page.title()
        return f"Opened {page.url} — Title: {title}"


@mcp.tool()
async def close_browser() -> str:
    """Close the controlled Chrome or Edge browser only when explicitly requested."""
    if not _is_browser_control_permitted():
        return "Browser control is disabled in Carvy Settings. Enable 'Browser Control & Automation' first."

    return await _close_controlled_browser()


async def _close_controlled_browser() -> str:
    port = _find_existing_cdp_port()
    if port is None:
        return "No controlled browser is currently open."

    async with async_playwright() as pw:
        browser = await pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
        await browser.close()
    return "Closed the controlled browser."


@mcp.tool()
async def shutdown_browser() -> str:
    """Internal cleanup used when Carvy shuts down."""
    return await _close_controlled_browser()


def _parse_view_count(label: str) -> int:
    match = re.search(r"([\d.,]+)\s*([kmb])?", label or "", re.IGNORECASE)
    if not match:
        return 0
    try:
        value = float(match.group(1).replace(",", "."))
    except ValueError:
        return 0
    multiplier = {"k": 1_000, "m": 1_000_000, "b": 1_000_000_000}.get(
        (match.group(2) or "").lower(), 1
    )
    return int(value * multiplier)


def _youtube_rank(query: str, candidates: list[dict]) -> list[dict]:
    query_l = (query or "").strip().lower()
    tokens = [token for token in re.findall(r"[a-z0-9]+", query_l) if len(token) > 1]
    ranked: list[dict] = []
    seen: set[str] = set()
    for item in candidates:
        title = str(item.get("title") or "").strip()
        url = str(item.get("url") or "").strip()
        if not title or not url or url in seen:
            continue
        seen.add(url)
        title_l = title.lower()
        channel = str(item.get("channel") or "").strip()
        channel_l = channel.lower()
        score = 0
        if query_l and query_l in title_l:
            score += 40
        for token in tokens:
            if token in title_l:
                score += 12
            if token in channel_l:
                score += 3
        views = _parse_view_count(str(item.get("views") or ""))
        if views:
            score += min(20, int(math.log10(views + 1) * 3))
        age = str(item.get("age") or "").lower()
        if "hour" in age or "day" in age:
            score += 6
        elif "week" in age or "month" in age:
            score += 3
        reasons = []
        matched = sum(1 for token in tokens if token in title_l)
        if tokens:
            reasons.append(f"{matched}/{len(tokens)} query terms in title")
        if views:
            reasons.append(f"{views:,} views")
        if age:
            reasons.append(age)
        ranked.append({**item, "score": score, "reason": ", ".join(reasons)})
    ranked.sort(
        key=lambda entry: (
            entry["score"],
            _parse_view_count(str(entry.get("views") or "")),
        ),
        reverse=True,
    )
    return ranked[:5] if ranked else []


@mcp.tool()
async def youtube_search_and_play(query: str, play_first: bool = False) -> str:
    """Search YouTube for a query. Only set play_first=True when the user explicitly asks to play or watch a video."""
    if not _is_browser_control_permitted():
        return "Browser control is disabled in Carvy Settings. Enable 'Browser Control & Automation' first."

    search_url = f"https://www.youtube.com/results?search_query={quote_plus(query)}"
    async with async_playwright() as pw:
        browser, page = await _get_active_page(pw, new_tab=False)
        await page.goto(search_url, wait_until="domcontentloaded")
        await page.bring_to_front()
        _remember_page(page)

        video_selector = (
            "ytd-video-renderer a#video-title, a#video-title, a[href^='/watch']"
        )
        try:
            await page.wait_for_selector(video_selector, timeout=12000)
        except Exception:
            return f"Opened YouTube search for '{query}', but no video results loaded yet."

        try:
            raw_candidates = await page.evaluate(
                """() => {
                    const seen = new Set();
                    const results = [];
                    const nodes = document.querySelectorAll('ytd-video-renderer, ytd-rich-item-renderer');
                    for (const node of nodes) {
                        const link = node.querySelector('a#video-title, a#video-title-link, a[href^="/watch"]');
                        if (!link) continue;
                        const title = (link.textContent || '').trim();
                        const href = link.getAttribute('href') || '';
                        if (!title || !href || !href.includes('/watch')) continue;
                        const url = new URL(href, location.origin).href;
                        if (seen.has(url)) continue;
                        seen.add(url);
                        const channel = node.querySelector('#channel-name a, #channel-name yt-formatted-string, .ytd-channel-name a');
                        const metadata = [...node.querySelectorAll('#metadata-line span, .inline-metadata-item')]
                            .map(el => (el.textContent || '').trim()).filter(Boolean);
                        const views = metadata.find(text => /view|watching/i.test(text)) || '';
                        const age = metadata.find(text => /ago/i.test(text)) || '';
                        const duration = (node.querySelector('ytd-thumbnail-overlay-time-status-renderer span, .badge-shape-wiz__text')?.textContent || '').trim();
                        results.push({
                            title,
                            url,
                            channel: (channel?.textContent || '').trim(),
                            views,
                            age,
                            duration,
                        });
                        if (results.length >= 20) break;
                    }
                    return results;
                }"""
            )
        except Exception:
            raw_candidates = []

        candidates = _youtube_rank(query, raw_candidates or [])
        if not candidates:
            return f"Opened YouTube search for '{query}', but no video results loaded yet."

        winner = candidates[0]
        lines = [f"Ranked YouTube results for '{query}':"]
        for index, item in enumerate(candidates, start=1):
            meta = " | ".join(
                value
                for value in (
                    item.get("channel"),
                    item.get("views"),
                    item.get("age"),
                    item.get("duration"),
                )
                if value
            )
            lines.append(
                f"{index}. {item['title']} — {item['url']}"
                + (f" ({meta})" if meta else "")
                + (f" [score {item['score']}: {item['reason']}]" if item.get("reason") else "")
            )

        if not play_first:
            return "\n".join(lines)

        await page.goto(winner["url"], wait_until="domcontentloaded")
        try:
            await page.wait_for_url("**/watch**", timeout=10000)
        except Exception:
            pass
        await asyncio.sleep(1.2)
        try:
            await page.wait_for_selector("video", timeout=8000)
            playing = await page.evaluate(
                """async () => {
                    const video = document.querySelector('video');
                    if (!video) return false;
                    if (video.paused) {
                        try { await video.play(); } catch (e) {}
                    }
                    if (!video.paused) return true;
                    const btn = document.querySelector('.ytp-play-button');
                    if (btn) btn.click();
                    await new Promise(r => setTimeout(r, 600));
                    return !video.paused;
                }"""
            )
        except Exception:
            playing = False
        _remember_page(page)
        state = "playing" if playing else "opened"
        return (
            f"Searched YouTube for '{query}' and {state} the top-ranked video: "
            f"{winner['title']} ({page.url})\n" + "\n".join(lines[1:])
        )


@mcp.tool()
async def click_element(target: str) -> str:
    """Click a button, link, or element on the current page by visible text or CSS selector."""
    if not _is_browser_control_permitted():
        return "Browser control is disabled in Carvy Settings. Enable 'Browser Control & Automation' first."

    async with async_playwright() as pw:
        browser, page = await _get_active_page(pw)
        await page.bring_to_front()

        # Try exact/partial text first, then CSS selector
        try:
            loc = page.get_by_text(target, exact=False).first
            if await loc.count() > 0 and await loc.is_visible():
                await loc.click(timeout=5000)
                await asyncio.sleep(0.8)
                _remember_page(page)
                return f"Clicked element matching text '{target}'. Current URL: {page.url}"
        except Exception:
            pass

        try:
            loc = page.locator(target).first
            await loc.click(timeout=5000)
            await asyncio.sleep(0.8)
            _remember_page(page)
            return f"Clicked selector '{target}'. Current URL: {page.url}"
        except Exception as e:
            return f"Could not click '{target}': {e}"


@mcp.tool()
async def type_text(selector: str, text: str, press_enter: bool = True) -> str:
    """Type text into an input, textarea, or contenteditable editor (for example ChatGPT's #prompt-textarea) by CSS selector, placeholder, or label. Presses Enter by default; pass press_enter=false to only type."""
    if not _is_browser_control_permitted():
        return "Browser control is disabled in Carvy Settings. Enable 'Browser Control & Automation' first."

    async with async_playwright() as pw:
        browser, page = await _get_active_page(pw)
        await page.bring_to_front()

        locator = None
        for candidate in (
            page.locator(selector).first,
            page.locator("#prompt-textarea").first,
            page.get_by_placeholder(selector, exact=False).first,
            page.get_by_label(selector, exact=False).first,
            page.get_by_role("textbox").first,
            page.locator(
                "textarea, input[type='search'], input[name='search_query'], "
                "input[name='q'], input:not([type])"
            ).first,
            page.locator("[contenteditable='true'], [contenteditable='']").first,
        ):
            try:
                if await candidate.count() > 0 and await candidate.is_visible():
                    locator = candidate
                    break
            except Exception:
                continue

        if locator is None:
            return f"Could not find input matching '{selector}' on {page.url}"

        await locator.click(timeout=4000)
        try:
            await locator.fill(text, timeout=4000)
        except Exception:
            await page.keyboard.press("Control+A")
            await page.keyboard.type(text)
        if press_enter:
            await locator.press("Enter")
            await asyncio.sleep(1.0)
        _remember_page(page)
        return f"Typed '{text}' into '{selector}'. Current URL: {page.url}"


@mcp.tool()
async def scroll_page(direction: str = "down", amount: int = 600) -> str:
    """Scroll the current browser page up or down."""
    if not _is_browser_control_permitted():
        return "Browser control is disabled in Carvy Settings. Enable 'Browser Control & Automation' first."

    delta = -abs(amount) if direction.lower() == "up" else abs(amount)
    async with async_playwright() as pw:
        browser, page = await _get_active_page(pw)
        await page.mouse.wheel(0, delta)
        return f"Scrolled {direction} by {abs(delta)}px on {page.url}"


@mcp.tool()
async def go_back() -> str:
    """Navigate back to the previous page in the controlled browser."""
    if not _is_browser_control_permitted():
        return "Browser control is disabled in Carvy Settings. Enable 'Browser Control & Automation' first."

    async with async_playwright() as pw:
        browser, page = await _get_active_page(pw)
        await page.go_back(wait_until="domcontentloaded")
        _remember_page(page)
        return f"Navigated back to {page.url} — Title: {await page.title()}"


@mcp.tool()
async def press_key(key: str = "Enter") -> str:
    """Press a keyboard key (e.g. Enter, Escape, Tab, PageDown) on the active browser page."""
    if not _is_browser_control_permitted():
        return "Browser control is disabled in Carvy Settings. Enable 'Browser Control & Automation' first."

    async with async_playwright() as pw:
        browser, page = await _get_active_page(pw)
        await page.keyboard.press(key)
        await asyncio.sleep(0.5)
        return f"Pressed '{key}' on {page.url}"


@mcp.tool()
async def read_page_content(max_chars: int = 4500) -> str:
    """Read the current browser page URL, title, visible text, and top interactive links/buttons."""
    if not _is_browser_control_permitted():
        return "Browser control is disabled in Carvy Settings. Enable 'Browser Control & Automation' first."

    async with async_playwright() as pw:
        browser, page = await _get_active_page(pw)
        title = await page.title()
        data = await page.evaluate(
            """(limit) => {
                const text = (document.body ? document.body.innerText : '').slice(0, limit);
                const links = [];
                const seen = new Set();
                for (const el of document.querySelectorAll('a[href], button')) {
                    const rect = el.getBoundingClientRect();
                    if (rect.width === 0 || rect.height === 0) continue;
                    const label = (el.innerText || el.getAttribute('aria-label') || '').replace(/\\s+/g, ' ').trim();
                    const href = el.tagName === 'A' ? el.href : '';
                    if (!label || label.length > 100) continue;
                    const key = label + '|' + href;
                    if (seen.has(key)) continue;
                    seen.add(key);
                    links.push(href ? `- ${label} -> ${href}` : `- [Button] ${label}`);
                    if (links.length >= 25) break;
                }
                return { text, links: links.join('\\n') };
            }""",
            max_chars,
        )
        return (
            f"URL: {page.url}\n"
            f"Title: {title}\n\n"
            f"Visible Text:\n{data['text'].strip()}\n\n"
            f"Interactive Links & Buttons:\n{data['links']}"
        )


@mcp.tool()
async def inspect_form_fields() -> str:
    """List visible form fields and editors (inputs, textareas, selects, contenteditable editors, and buttons) on the current page."""
    if not _is_browser_control_permitted():
        return "Browser control is disabled in Carvy Settings. Enable 'Browser Control & Automation' first."

    async with async_playwright() as pw:
        browser, page = await _get_active_page(pw)
        fields = await page.evaluate(
            """() => {
                const items = [];
                const els = document.querySelectorAll('input:not([type="hidden"]), textarea, select, [contenteditable="true"], [contenteditable=""], button[type="submit"], button');
                for (const el of els) {
                    const rect = el.getBoundingClientRect();
                    const style = getComputedStyle(el);
                    if (rect.width === 0 || rect.height === 0) continue;
                    if (style.visibility === 'hidden' || style.display === 'none') continue;
                    const tag = el.tagName.toLowerCase();
                    const isEditable = el.isContentEditable;
                    const type = isEditable
                        ? 'contenteditable'
                        : (el.getAttribute('type') || (tag === 'textarea' ? 'textarea' : tag));
                    const name = el.getAttribute('name') || '';
                    const id = el.getAttribute('id') || '';
                    const placeholder = el.getAttribute('placeholder') || '';
                    const aria = el.getAttribute('aria-label') || '';
                    let labelText = '';
                    if (id) {
                        const lbl = document.querySelector(`label[for="${CSS.escape(id)}"]`);
                        if (lbl) labelText = lbl.innerText.trim();
                    }
                    const text = (el.innerText || '').replace(/\\s+/g, ' ').trim();
                    if (tag === 'button' && !text && !aria) continue;
                    items.push({
                        tag,
                        type,
                        label: labelText || aria || placeholder || text || name || id || '(unlabeled)',
                        selector: id ? `#${CSS.escape(id)}` : (name ? `${tag}[name="${CSS.escape(name)}"]` : ''),
                    });
                    if (items.length >= 40) break;
                }
                return items;
            }"""
        )
        if not fields:
            return f"No visible form fields found on {page.url}"
        lines = [f"Form fields on {page.url}:"]
        for f in fields:
            sel = f" (selector: {f['selector']})" if f["selector"] else ""
            lines.append(f"- [{f['type']}] {f['label']}{sel}")
        return "\n".join(lines)


@mcp.tool()
async def extract_structured_data(kind: str = "all") -> str:
    """Extract structured data (headings, tables, lists, or links) from the current browser page."""
    if not _is_browser_control_permitted():
        return "Browser control is disabled in Carvy Settings. Enable 'Browser Control & Automation' first."

    kind_l = (kind or "all").lower()
    async with async_playwright() as pw:
        browser, page = await _get_active_page(pw)
        result = await page.evaluate(
            """(mode) => {
                const out = {};
                if (mode === 'all' || mode === 'headings') {
                    out.headings = Array.from(document.querySelectorAll('h1, h2, h3'))
                        .map(h => h.innerText.replace(/\\s+/g, ' ').trim())
                        .filter(Boolean)
                        .slice(0, 20);
                }
                if (mode === 'all' || mode === 'tables') {
                    out.tables = Array.from(document.querySelectorAll('table')).slice(0, 3).map(tbl =>
                        Array.from(tbl.querySelectorAll('tr')).slice(0, 15).map(tr =>
                            Array.from(tr.querySelectorAll('th, td')).map(td => td.innerText.replace(/\\s+/g, ' ').trim())
                        )
                    );
                }
                if (mode === 'all' || mode === 'lists') {
                    out.lists = Array.from(document.querySelectorAll('ul, ol')).slice(0, 5).map(lst =>
                        Array.from(lst.querySelectorAll('li')).slice(0, 10).map(li => li.innerText.replace(/\\s+/g, ' ').trim()).filter(Boolean)
                    ).filter(l => l.length > 0);
                }
                if (mode === 'all' || mode === 'links') {
                    const seen = new Set();
                    out.links = [];
                    for (const el of document.querySelectorAll('a[href]')) {
                        const rect = el.getBoundingClientRect();
                        if (rect.width === 0 || rect.height === 0) continue;
                        const label = (el.innerText || el.getAttribute('aria-label') || '').replace(/\\s+/g, ' ').trim();
                        const href = el.href;
                        if (!label || label.length > 100 || !href || seen.has(href)) continue;
                        seen.add(href);
                        out.links.push(`${label} -> ${href}`);
                        if (out.links.length >= 30) break;
                    }
                }
                return out;
            }""",
            kind_l,
        )
        return f"Structured data from {page.url}:\n{json.dumps(result, indent=2, ensure_ascii=False)[:4500]}"


@mcp.tool()
async def upload_file(selector: str, file_path: str) -> str:
    """Upload a local file to a file input element on the current browser page."""
    if not _is_browser_control_permitted():
        return "Browser control is disabled in Carvy Settings. Enable 'Browser Control & Automation' first."

    settings = get_settings()
    decision = resolve_upload_path(
        file_path, settings.upload_roots, settings.max_upload_bytes
    )
    if not decision.allowed:
        audit_record("upload_denied", reason=decision.reason)
        return f"Upload blocked: {decision.reason}"

    async with async_playwright() as pw:
        browser, page = await _get_active_page(pw)
        locator = page.locator(selector).first
        await locator.set_input_files(str(decision.path), timeout=5000)
        audit_record(
            "upload_allowed",
            file=decision.path.name,
            size=decision.size,
        )
        return (
            f"Uploaded '{decision.path.name}' to '{selector}' on {page.url}"
        )


if __name__ == "__main__":
    mcp.run()
