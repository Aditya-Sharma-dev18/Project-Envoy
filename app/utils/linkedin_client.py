import os
import random
import time
from datetime import datetime
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

from app.config import settings

os.makedirs("logs/screenshots", exist_ok=True)


class LinkedInCheckpointError(Exception):
    """Raised when LinkedIn triggers a login wall, CAPTCHA, or account restriction."""
    pass


def _save_debug_screenshot(page, tag: str):
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    page.screenshot(path=f"logs/screenshots/{tag}_{ts}.png")


def _first_visible(page, selectors: list[str], timeout: int = 6000):
    """Returns the first visible Playwright locator matching any of the selectors, or None."""
    for sel in selectors:
        loc = page.locator(sel).first
        try:
            loc.wait_for(state="visible", timeout=timeout)
            return loc
        except PlaywrightTimeoutError:
            continue
    return None


def _dismiss_overlays(page):
    """Closes any open modal, popover, or floating UI portal before interacting."""
    try:
        page.keyboard.press("Escape")
        time.sleep(0.4)
        close_btn = _first_visible(
            page,
            [
                "button[aria-label='Dismiss']",
                "button[data-test-modal-close-btn]",
                "div[data-floating-ui-portal] button[aria-label*='Close']",
            ],
            timeout=1000,
        )
        if close_btn:
            close_btn.click(force=True)
            time.sleep(0.4)
    except Exception:
        pass


def _navigate_logged_in(page, target_url: str, warmup_feed: bool = True):
    """Navigates reliably on LinkedIn by warming /feed/ first and waiting for <main>."""
    page.set_default_navigation_timeout(60000)
    if warmup_feed:
        page.goto("https://www.linkedin.com/feed/", wait_until="commit")
        page.wait_for_timeout(random.randint(2500, 4000))
        _check_for_checkpoint(page, "warmup")

    page.goto(target_url, wait_until="commit")
    try:
        page.locator("main").first.wait_for(state="visible", timeout=30000)
    except PlaywrightTimeoutError:
        pass
    page.wait_for_timeout(random.randint(2500, 4000))


def _get_browser_context(p, li_at_cookie: str, proxy_url: str | None = None):
    launch_args = {
        "headless": settings.PLAYWRIGHT_HEADLESS,
        "args": [
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--disable-gpu",
            "--disable-blink-features=AutomationControlled",
        ],
    }
    if proxy_url:
        launch_args["proxy"] = {"server": proxy_url}

    browser = p.chromium.launch(**launch_args)
    context = browser.new_context(
        user_agent=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
        ),
        viewport={"width": 1280, "height": 800},
    )
    context.add_cookies([{
        "name": "li_at",
        "value": li_at_cookie,
        "domain": ".linkedin.com",
        "path": "/",
        "httpOnly": True,
        "secure": True,
        "sameSite": "None",
    }])
    return browser, context


def _check_for_checkpoint(page, tag: str):
    """Raises LinkedInCheckpointError if LinkedIn redirected to a login/checkpoint page."""
    if "login" in page.url or "checkpoint" in page.url or "/uas/" in page.url:
        _save_debug_screenshot(page, f"checkpoint_{tag}")
        raise LinkedInCheckpointError("Session expired or checkpoint triggered.")


def extract_profile_slug(url: str) -> str:
    """Extracts the LinkedIn profile slug from a full URL.

    Example: 'https://www.linkedin.com/in/john-doe-123/' -> 'john-doe-123'
    """
    url = url.rstrip("/").split("?")[0]
    return url.split("/in/")[-1] if "/in/" in url else url.split("/")[-1]


# ---------------------------------------------------------------------------
# Connection Request Fallback
# ---------------------------------------------------------------------------
def _try_connect_with_note(page, message_text: str) -> bool:
    """Fallback for 2nd/3rd-degree profiles: sends a connection request with a note (<= 300 chars)."""
    _dismiss_overlays(page)

    # 1. Check for a direct Connect link/button first (without matching suggested-profile buttons first)
    connect_btn = _first_visible(page, [
        "main a[aria-label^='Invite'][aria-label*='connect']",
        "main a:has-text('Connect')",
    ], timeout=2500)

    # 2. On Follow/Creator profiles, Connect is tucked inside the 'More' menu
    if not connect_btn:
        more_btn = _first_visible(page, [
            "main button:has-text('More')",
            "main button[aria-label*='More actions']",
        ], timeout=4000)
        if more_btn:
            more_btn.click(force=True)
            time.sleep(random.uniform(1.0, 2.0))
            connect_btn = _first_visible(page, [
                "div[role='menu'] a:has-text('Connect')",
                "div[role='menu'] button:has-text('Connect')",
                "div[role='menu'] [role='menuitem']:has-text('Connect')",
                "div[role='menu'] div[role='button']:has-text('Connect')",
                "div[role='menu'] span:has-text('Connect')",
                "div[data-floating-ui-portal] a:has-text('Connect')",
                "div[data-floating-ui-portal] button:has-text('Connect')",
                "div[data-floating-ui-portal] [role='menuitem']:has-text('Connect')",
                "div[data-floating-ui-portal] div[role='button']:has-text('Connect')",
                "div[data-floating-ui-portal] span:has-text('Connect')",
            ], timeout=3500)

    # 3. Last-resort fallback if Connect is a top-level button
    if not connect_btn:
        connect_btn = _first_visible(page, [
            "main button[aria-label^='Invite'][aria-label*='connect']",
            "main button:has-text('Connect')",
        ], timeout=2500)

    if not connect_btn:
        return False

    connect_btn.click(force=True)
    time.sleep(random.uniform(1.5, 2.5))

    add_note_btn = _first_visible(page, ["button:has-text('Add a note')"], timeout=4000)
    if not add_note_btn:
        return False

    add_note_btn.click(force=True)
    time.sleep(random.uniform(1.0, 2.0))

    note_box = _first_visible(
        page,
        ["textarea[name='message']", "textarea#custom-message"],
        timeout=4000,
    )
    if not note_box:
        return False

    # LinkedIn strictly caps connection notes at 300 characters
    if len(message_text) > 290:
        short_note = message_text[:290].rsplit(" ", 1)[0] + "..."
    else:
        short_note = message_text

    note_box.click(force=True)
    note_box.type(short_note, delay=random.randint(35, 75))
    time.sleep(random.uniform(1.0, 2.0))

    send_invite_btn = _first_visible(page, ["button:has-text('Send')"], timeout=4000)
    if not send_invite_btn:
        return False

    send_invite_btn.click(force=True)
    time.sleep(random.uniform(2.0, 3.5))
    return True

# ---------------------------------------------------------------------------
# Outbound: Send a Direct Message (or fall back to Connect + Note)
# ---------------------------------------------------------------------------
def send_message_playwright(
    li_at_cookie: str,
    profile_url: str,
    message_text: str,
    proxy_url: str | None = None,
) -> str:
    """
    Sends a DM if 1st-degree connected.
    Falls back to 'Connect + Add a note' if Message is unavailable or locked behind InMail.
    Returns 'SENT_DM' or 'SENT_CONNECT_NOTE'.
    """
    with sync_playwright() as p:
        browser, context = _get_browser_context(p, li_at_cookie, proxy_url)
        page = context.new_page()
        try:
            _navigate_logged_in(page, profile_url, warmup_feed=True)
            _check_for_checkpoint(page, "send")
            _dismiss_overlays(page)

            # --- Try direct Message button first ---
            msg_btn = _first_visible(page, [
                "main button:has-text('Message')",
                "main a[href*='/messaging/compose']",
                "a[href*='/messaging/compose']",
            ], timeout=4000)

            if msg_btn:
                msg_btn.click(force=True)
                time.sleep(random.uniform(1.5, 3.0))

                input_box = _first_visible(page, [
                    "div.msg-form__contenteditable[role='textbox']",
                    "div[role='textbox'][aria-label*='Write a message']",
                ], timeout=4000)

                if input_box:
                    input_box.click(force=True)
                    input_box.type(message_text, delay=random.randint(35, 85))
                    time.sleep(random.uniform(1.0, 2.5))

                    send_btn = _first_visible(page, [
                        "button.msg-form__send-button[type='submit']",
                        "button[type='submit']:has-text('Send')",
                    ], timeout=5000)

                    if send_btn:
                        send_btn.click(force=True)
                        time.sleep(random.uniform(2.0, 4.0))
                        return "SENT_DM"

                _dismiss_overlays(page)

            # --- Fallback: connection request with a note ---
            if _try_connect_with_note(page, message_text):
                return "SENT_CONNECT_NOTE"

            _save_debug_screenshot(page, "no_send_path")
            raise RuntimeError(f"Could not find a way to message profile: {profile_url}")

        finally:
            context.close()
            browser.close()


# ---------------------------------------------------------------------------
# Inbound: Scrape Unread Replies from Messaging Inbox
# ---------------------------------------------------------------------------
def fetch_unread_replies_playwright(
    li_at_cookie: str,
    proxy_url: str | None = None,
) -> list[dict]:
    """
    Scrapes unread LinkedIn messages from the messaging inbox.
    Returns a list of dicts: [{"profile_url": "...", "text": "..."}]
    """
    replies: list[dict] = []

    with sync_playwright() as p:
        browser, context = _get_browser_context(p, li_at_cookie, proxy_url)
        page = context.new_page()
        try:
            _navigate_logged_in(page, "https://www.linkedin.com/messaging/", warmup_feed=False)
            _check_for_checkpoint(page, "inbox_poll")
            _dismiss_overlays(page)

            # Find unread conversation threads
            unread_threads = page.locator(
                "li.msg-conversation-listitem--is-unread, "
                "li.msg-conversation-card--is-unread, "
                "li[class*='unread']"
            ).all()

            # Cap at 10 per poll to avoid rate-limit detection
            for thread in unread_threads[:10]:
                try:
                    thread.click(force=True)
                    time.sleep(random.uniform(1.5, 3.0))

                    # Extract the profile URL from the conversation header
                    profile_link = _first_visible(page, [
                        "a.msg-thread__link-to-profile",
                        ".msg-entity-lockup a[href*='/in/']",
                        "a[href*='/in/']",
                    ], timeout=4000)

                    if not profile_link:
                        continue

                    href = profile_link.get_attribute("href") or ""
                    if "/in/" not in href:
                        continue

                    # Normalize URL
                    profile_url = href.split("?")[0].rstrip("/")
                    if not profile_url.startswith("http"):
                        profile_url = f"https://www.linkedin.com{profile_url}"

                    # Get the last message in the conversation
                    messages = page.locator(
                        "li.msg-s-message-list__event p.msg-s-event-listitem__body, "
                        "div.msg-s-event-listitem__body, "
                        "p[class*='msg-s-event-listitem__body']"
                    ).all()

                    if not messages:
                        continue

                    last_message_text = messages[-1].inner_text().strip()
                    if not last_message_text:
                        continue

                    replies.append({
                        "profile_url": profile_url,
                        "text": last_message_text,
                    })

                except PlaywrightTimeoutError:
                    continue
                except Exception:
                    continue

            return replies

        finally:
            context.close()
            browser.close()