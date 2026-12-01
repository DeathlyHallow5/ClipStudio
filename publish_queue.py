"""Upload queue and schedule.

Accounts (channels) live in the app config:
    {"id", "name", "platform": "youtube"|"tiktok", "enabled",
     "mode": "interval"|"per_day", "interval_min", "per_day", "start": "HH:MM", "end": "HH:MM",
     "offset_min", "visibility": "public"|"unlisted"|"private", "hashtags"}

Two kinds of schedule:
  * "interval" — one video every `interval_min` minutes inside the active
    hours: every 2 h from 10:00 to 22:00 gives 10:00, 12:00 … 22:00.
    Start == end means round the clock; end before start crosses midnight.
  * "per_day"  — `per_day` videos evenly spread inside the active hours:
    3 a day from 10:00 to 22:00 gives 12:00, 16:00, 20:00.
`offset_min` shifts all times of a channel, so channels of one project do
not post at the same minute (0, 20, 40 min…).

Projects (groups) — e.g. one podcast — are lists of channels; every clip of
the project goes to each of its channels, each on its own schedule.

A new clip takes the next free slot of its channel. If the app was closed
and slots were missed, the waiting clips move to the next free slots
instead of being uploaded all at once.
"""
import json
import os
import uuid
from datetime import datetime, timedelta
from pathlib import Path

QUEUE_FILE = Path(os.path.expanduser("~")) / ".clipstudio2_queue.json"
PLATFORMS = {"youtube": "YouTube Shorts", "tiktok": "TikTok"}
WAITING, UPLOADING, DONE, ERROR = "waiting", "uploading", "done", "error"
STATUS_TEXT = {WAITING: "Ждёт", UPLOADING: "Заливается", DONE: "Залито", ERROR: "Ошибка"}
LATE = timedelta(minutes=30)  # a slot missed by more than this is moved


def new_account(platform="youtube", name=""):
    return {"id": uuid.uuid4().hex[:8], "name": name or PLATFORMS[platform], "platform": platform,
            "mode": "interval", "interval_min": 120, "per_day": 3, "start": "10:00", "end": "22:00",
            "offset_min": 0, "enabled": True, "visibility": "public",
            "hashtags": "#shorts" if platform == "youtube" else "#fyp"}


def new_group(name="Новый проект"):
    return {"id": uuid.uuid4().hex[:8], "name": name, "accounts": [], "hashtags": ""}


def describe(account):
    """Schedule in words, for tables."""
    hours = "круглосуточно" if account["start"] == account["end"] else f"{account['start']}–{account['end']}"
    if account.get("mode", "per_day") == "interval":
        m = int(account.get("interval_min") or 120)
        every = f"{m // 60} ч" + (f" {m % 60} мин" if m % 60 else "") if m >= 60 else f"{m} мин"
        text = f"каждые {every}, {hours}"
    else:
        text = f"{account['per_day']} в день, {hours}"
    offset = int(account.get("offset_min") or 0)
    return text + (f", сдвиг {offset} мин" if offset else "")


def _minutes(hhmm):
    h, m = (int(x) for x in hhmm.split(":"))
    return h * 60 + m


def day_slots(account, day):
    """Posting times of the account whose active hours begin on `day`."""
    a, b = _minutes(account["start"]), _minutes(account["end"])
    if b <= a:
        b += 24 * 60  # crosses midnight; equal means round the clock
    a += int(account.get("offset_min") or 0)
    base = datetime.combine(day, datetime.min.time())
    if account.get("mode", "per_day") == "interval":
        step = max(5, int(account.get("interval_min") or 120))
        minutes = range(a, b + 1 if account["start"] != account["end"] else b, step)
    else:
        n = max(1, int(account.get("per_day") or 1))
        width = (b - (a - int(account.get("offset_min") or 0))) / n
        minutes = [round(a + width * (k + .5)) for k in range(n)]
    return [base + timedelta(minutes=m) for m in minutes]


def is_slot(account, moment):
    day = moment.date()
    return moment in day_slots(account, day) or moment in day_slots(account, day - timedelta(days=1))


def next_free_slot(account, taken, after):
    """First slot of the account later than `after` that is not in `taken`."""
    day = after.date() - timedelta(days=1)  # yesterday's hours may run past midnight
    for _ in range(3660):  # ten years ahead is plenty
        for slot in day_slots(account, day):
            if slot > after and slot not in taken:
                return slot
        day += timedelta(days=1)
    raise ValueError("Не нашлось свободного времени в расписании.")


class Queue:
    def __init__(self, path=QUEUE_FILE):
        self.path = Path(path)
        try:
            self.items = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.items = []
        for item in self.items:  # an upload cut off by closing the app is retried
            if item["status"] == UPLOADING:
                item["status"] = WAITING

    def save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.items, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    def _taken(self, account_id):
        return {datetime.fromisoformat(i["due"]) for i in self.items
                if i["account"] == account_id and i["status"] != DONE}

    def add(self, account, file, title, now=None, tags=(), group=""):
        now = now or datetime.now()
        due = next_free_slot(account, self._taken(account["id"]), now)
        item = {"id": uuid.uuid4().hex[:10], "file": str(file), "title": title, "tags": list(tags),
                "account": account["id"], "group": group or "", "due": due.isoformat(timespec="minutes"),
                "status": WAITING, "error": "", "url": "", "done_at": ""}
        self.items.append(item)
        self.save()
        return item

    def remove(self, item_id):
        self.items = [i for i in self.items if i["id"] != item_id]
        self.save()

    def retry(self, item, account, now=None):
        item["status"], item["error"] = WAITING, ""
        taken = self._taken(account["id"]) - {datetime.fromisoformat(item["due"])}
        item["due"] = next_free_slot(account, taken, now or datetime.now()).isoformat(timespec="minutes")
        self.save()

    def reschedule(self, accounts, now=None):
        """Move waiting clips whose slot was missed (or whose account's
        schedule changed) to the next free slots, keeping their order."""
        now = now or datetime.now()
        by_id = {a["id"]: a for a in accounts}
        changed = False
        for account_id, account in by_id.items():
            waiting = sorted((i for i in self.items if i["account"] == account_id and i["status"] == WAITING),
                             key=lambda i: i["due"])
            taken = {datetime.fromisoformat(i["due"]) for i in self.items
                     if i["account"] == account_id and i["status"] == UPLOADING}
            after = now - LATE
            for item in waiting:
                due = datetime.fromisoformat(item["due"])
                if due < now - LATE or not is_slot(account, due) or due in taken:
                    due = next_free_slot(account, taken, max(after, now))
                    item["due"] = due.isoformat(timespec="minutes")
                    changed = True
                taken.add(due)
                after = due
        if changed:
            self.save()
        return changed

    def due_item(self, accounts, now=None):
        """The waiting clip whose time has come, for an enabled account."""
        now = now or datetime.now()
        enabled = {a["id"] for a in accounts if a.get("enabled")}
        ready = [i for i in self.items if i["status"] == WAITING and i["account"] in enabled
                 and datetime.fromisoformat(i["due"]) <= now and Path(i["file"]).is_file()]
        return min(ready, key=lambda i: i["due"]) if ready else None

    def missing_files(self):
        return [i for i in self.items if i["status"] == WAITING and not Path(i["file"]).is_file()]
