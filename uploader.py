"""Uploads clips to YouTube Shorts and TikTok through a real browser window.

Every account gets its own browser profile (cookies), so the user signs in
once with "Войти" and later uploads reuse that session. The program never
sees or types passwords. If a site asks to sign in again or shows a check
("I'm not a robot"), the upload stops with an error and the user handles it
in the browser.

Sites change their pages from time to time. All page element lookups are in
SELECTORS below, so a broken step is fixed in one place. On failure a
screenshot of the page is saved to LOG_DIR.
"""
import os
import re
import time
from datetime import datetime
from pathlib import Path

import hashtags

BASE_DIR = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "ClipStudio"
PROFILES_DIR = BASE_DIR / "browser-profiles"
LOG_DIR = BASE_DIR / "upload-logs"

UPLOAD_PAGES = {"youtube": "https://www.youtube.com/upload",
                "tiktok": "https://www.tiktok.com/tiktokstudio/upload"}
LOGIN_URL = re.compile(r"accounts\.google\.com|/signin|/login|ServiceLogin", re.I)

SELECTORS = {
    "youtube": {
        "file": 'input[type="file"]',
        "title": "#title-textarea #textbox",
        "description": "#description-textarea #textbox",
        "not_for_kids": 'tp-yt-paper-radio-button[name="VIDEO_MADE_FOR_KIDS_NOT_MFK"]',
        "next": "#next-button",
        "visibility": {"public": 'tp-yt-paper-radio-button[name="PUBLIC"]',
                       "unlisted": 'tp-yt-paper-radio-button[name="UNLISTED"]',
                       "private": 'tp-yt-paper-radio-button[name="PRIVATE"]'},
        "video_link": "ytcp-video-info a",
        "done": "#done-button",
        "finished": "ytcp-video-share-dialog, ytcp-uploads-still-processing-dialog",
        # Shown instead of publishing: the checks found something or are not done.
        "warning": "ytcp-prechecks-warning-dialog",
        "close": "ytcp-video-share-dialog #close-button, ytcp-uploads-still-processing-dialog #close-button",
    },
    "tiktok": {
        "file": 'input[type="file"]',
        "caption": 'div[contenteditable="true"]',
        "post": 'button[data-e2e="post_video_button"]',
        "post_now": 'div[role="dialog"] button:has-text("Post now"), '
                    'div[role="dialog"] button:has-text("Опубликовать")',
        "posted": re.compile(r"tiktokstudio/content|/manage", re.I),
    },
}


class NeedLogin(RuntimeError):
    pass


def profile_dir(account):
    path = PROFILES_DIR / account["id"]
    path.mkdir(parents=True, exist_ok=True)
    return path


def _launch(playwright, account):
    """Persistent browser for the account: installed Edge, else Chrome,
    else Playwright's own Chromium."""
    last = None
    for channel in ("msedge", "chrome", None):
        try:
            return playwright.chromium.launch_persistent_context(
                str(profile_dir(account)), channel=channel, headless=False,
                viewport={"width": 1280, "height": 860}, args=["--start-maximized"])
        except Exception as exc:
            last = exc
    raise RuntimeError("Не удалось открыть браузер (нужен Microsoft Edge или Google Chrome).\n" + str(last))


def open_for_login(account):
    """Opens the account's browser on the upload page and waits until the
    user closes the window. Used once to sign in."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        context = _launch(p, account)
        page = context.pages[0] if context.pages else context.new_page()
        page.goto(UPLOAD_PAGES[account["platform"]])
        while context.pages:
            time.sleep(.5)
        context.close()


def _check_login(page):
    if LOGIN_URL.search(page.url):
        raise NeedLogin("Нужно войти в аккаунт. Нажми «Войти» у этого канала, войди в открывшемся окне "
                        "и закрой его.")


def _type_into(page, selector, text):
    box = page.locator(selector).first
    box.click()
    page.keyboard.press("Control+A")
    page.keyboard.press("Delete")
    page.keyboard.insert_text(text)


def tag_line(account, tags=()):
    """Clip tags (topic + project) followed by the channel's own tags."""
    return " ".join(hashtags.combine(list(tags), hashtags.split_tags(account.get("hashtags")), limit=10))


def caption(account, title, tags=()):
    return f"{title} {tag_line(account, tags)}".strip()


def _youtube(page, account, file, title, tags, publish, log):
    s = SELECTORS["youtube"]
    log("Открываю YouTube Studio…")
    page.goto(UPLOAD_PAGES["youtube"], wait_until="domcontentloaded")
    page.wait_for_load_state("networkidle", timeout=60000)
    _check_login(page)
    page.locator(s["file"]).first.set_input_files(str(file))
    log("Файл отправлен, заполняю название…")
    page.locator(s["title"]).first.wait_for(timeout=120000)
    _type_into(page, s["title"], re.sub("[<>]", "", title or Path(file).stem)[:100])  # YouTube refuses < and >
    line = tag_line(account, tags)
    if line:
        _type_into(page, s["description"], line)
    page.locator(s["not_for_kids"]).first.click()
    for _ in range(3):
        page.locator(s["next"]).first.click()
        page.wait_for_timeout(1200)
    page.locator(s["visibility"][account.get("visibility", "public")]).first.click()
    url = ""
    link = page.locator(s["video_link"]).first
    if link.count():
        url = link.get_attribute("href") or ""
    if not publish:
        return url
    log("Публикую…")
    done = page.locator(s["done"]).first
    for _ in range(600):  # the button stays disabled while the file uploads
        if done.get_attribute("aria-disabled") != "true":
            break
        page.wait_for_timeout(1000)
    else:
        raise RuntimeError("YouTube за 10 минут не принял файл, клип не опубликован.")
    done.click()
    log("Жду, пока YouTube примет видео…")
    shown = ", ".join(f"{part.strip()}:visible" for part in f'{s["finished"]}, {s["warning"]}'.split(","))
    page.locator(shown).first.wait_for(timeout=30 * 60 * 1000)
    if page.locator(s["warning"] + ":visible").count():
        raise RuntimeError("YouTube показал предупреждение проверки (например, об авторских правах). Клип не "
                           "опубликован, он лежит в черновиках YouTube Studio — посмотри его там.")
    return url


def _tiktok(page, account, file, title, tags, publish, log):
    s = SELECTORS["tiktok"]
    log("Открываю TikTok Studio…")
    page.goto(UPLOAD_PAGES["tiktok"], wait_until="domcontentloaded")
    page.wait_for_timeout(3000)
    _check_login(page)
    page.locator(s["file"]).first.set_input_files(str(file))
    log("Файл отправлен, заполняю описание…")
    page.locator(s["caption"]).first.wait_for(timeout=120000)
    page.wait_for_timeout(1500)
    _type_into(page, s["caption"], caption(account, title, tags)[:2000])
    page.keyboard.press("Escape")  # close the hashtag suggestions
    if not publish:
        return ""
    post = page.locator(s["post"]).first
    log("Жду окончания загрузки файла…")
    for _ in range(600):
        if post.is_enabled() and post.get_attribute("data-disabled") != "true" \
                and post.get_attribute("aria-disabled") != "true":
            break
        page.wait_for_timeout(1000)
    else:
        raise RuntimeError("TikTok за 10 минут не принял файл, клип не опубликован.")
    post.click()
    page.wait_for_timeout(1500)
    confirm = page.locator(s["post_now"]).first
    if confirm.count() and confirm.is_visible():
        confirm.click()
    log("Жду подтверждения от TikTok…")
    page.wait_for_url(s["posted"], timeout=10 * 60 * 1000)
    return ""


def upload(account, file, title, log=print, publish=True, tags=()):
    """Upload one clip. publish=False fills everything in but does not press
    the final button and leaves the window open for a minute (test run).
    Returns the video link when the site shows it."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        context = _launch(p, account)
        page = context.pages[0] if context.pages else context.new_page()
        try:
            steps = _youtube if account["platform"] == "youtube" else _tiktok
            url = steps(page, account, file, title, tags, publish, log)
            if not publish:
                log("Тест: форма заполнена, публикация не нажата. Окно закроется через минуту.")
                page.wait_for_timeout(60000)
            return url
        except Exception as exc:
            LOG_DIR.mkdir(parents=True, exist_ok=True)
            shot = LOG_DIR / f"{datetime.now():%Y%m%d-%H%M%S}-{account['platform']}.png"
            try:
                page.screenshot(path=str(shot))
                note = f"\nСнимок страницы: {shot}"
            except Exception:
                note = ""
            if isinstance(exc, NeedLogin):
                raise
            raise RuntimeError(f"{type(exc).__name__}: {str(exc).splitlines()[0][:300]}{note}") from exc
        finally:
            context.close()
