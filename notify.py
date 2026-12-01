"""Messages to the user's own Telegram bot.

Setup: create a bot with @BotFather, paste its token into the settings and
write anything to the bot — the program finds the chat by itself
(find_chat). Sending runs in a background thread and never blocks the UI;
a failed message is only written to the log.
"""
import json
import threading
import urllib.parse
import urllib.request

API = "https://api.telegram.org/bot{token}/{method}"
EVENTS = {
    "uploaded": "Клип залит",
    "failed": "Ошибка заливки",
    "login": "Нужно войти в аккаунт",
    "rendered": "Клипы готовы",
    "report": "Ежедневный отчёт по каналам",
}


def _call(token, method, params=None, timeout=20):
    data = urllib.parse.urlencode(params or {}).encode() if params else None
    request = urllib.request.Request(API.format(token=token.strip(), method=method), data=data)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            answer = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:  # Telegram explains the problem in the body
        try:
            answer = json.loads(exc.read().decode("utf-8"))
        except ValueError:
            raise RuntimeError(f"Telegram: HTTP {exc.code}") from None
    if not answer.get("ok"):
        raise RuntimeError("Telegram: " + str(answer.get("description") or answer))
    return answer["result"]


def find_chat(token):
    """(chat id, name) of the last person who wrote to the bot, or None."""
    updates = _call(token, "getUpdates", {"limit": 50, "timeout": 0})
    for update in reversed(updates):
        message = update.get("message") or update.get("my_chat_member") or {}
        chat = message.get("chat")
        if chat:
            name = chat.get("title") or " ".join(filter(None, (chat.get("first_name"), chat.get("last_name"))))
            return str(chat["id"]), name or chat.get("username") or str(chat["id"])
    return None


def send_now(token, chat_id, text):
    """Send and wait; raises on any problem (used by the «Проверить» button)."""
    for start in range(0, len(text), 4000):  # Telegram limit is 4096 characters
        _call(token, "sendMessage", {"chat_id": chat_id, "text": text[start:start + 4000],
                                     "disable_web_page_preview": "true"})


def enabled(cfg, event):
    tg = cfg.get("telegram") or {}
    return bool(tg.get("on") and tg.get("token") and tg.get("chat_id") and event in tg.get("events", EVENTS))


def send(cfg, event, text, on_error=None):
    """Send in the background if this event is switched on in the settings."""
    if not enabled(cfg, event):
        return False
    tg = cfg["telegram"]

    def run():
        try:
            send_now(tg["token"], tg["chat_id"], text)
        except Exception as exc:
            if on_error:
                on_error(str(exc))
    threading.Thread(target=run, daemon=True).start()
    return True
