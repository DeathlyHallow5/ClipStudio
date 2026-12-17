"""Each channel can have its own look: caption style, position and size,
hook title colours, a colour grade and the channel's name in the corner.
Channels of one project then look like different brands, not copies.

How it works: when some channel has its own look, the render keeps a
"clean" copy of every clip (framed, no captions) in <session>/.clean and
saves the caption timing in titles.json. Right before a clip goes to such
a channel, its variant is made from the clean copy (only captions are
drawn again, about 10–20 s per clip) and cached in <session>/.variants/<channel>.
"""
from pathlib import Path

import banners
import clipper
import library
import spoken_captions

KEYS = ("caption_style", "caption_position", "caption_size", "hook_look", "colour", "sign")
CLEAN_DIR, VARIANT_DIR = ".clean", ".variants"
COLOURS = {"": "Как у клипа", "Контраст": "Контраст", "Тёплый": "Тёплый", "Ч/Б": "Ч/Б"}


def look(account):
    """The channel's own look, or None if it uses the common settings."""
    data = account.get("look") or {}
    return data if data.get("own") or (data.get("sign") or "").strip() else None


def needed(accounts):
    """Whether the render has to keep clean copies (some enabled channel has its own look)."""
    return any(look(a) for a in accounts if a.get("enabled", True))


def describe(account, cfg):
    data = look(account)
    if not data:
        return "общее"
    if not data.get("own"):
        return f"общее + {data['sign']}"
    parts = [data.get("caption_style") or cfg["caption_style"], data.get("hook_look") or cfg["hook_look"]]
    if data.get("sign"):
        parts.append(data["sign"])
    return " · ".join(parts)


def clean_path(clip):
    clip = Path(clip)
    return clip.parent / CLEAN_DIR / clip.name


def caption_file(path, captions, cfg, data=None):
    """Write the .ass for a clip from saved caption data, in the channel's look."""
    data = data or {}
    own = data.get("own")
    pick = (lambda key: data.get(key) or cfg[key]) if own else (lambda key: cfg[key])
    style = spoken_captions.resolve(pick("caption_style"), pick("caption_position"), pick("caption_size"))
    hook = captions.get("hook")
    if hook:
        hook = dict(hook, look=pick("hook_look"))
    duration = captions["duration"]
    sign = data.get("sign")
    if captions.get("words") is not None:
        spoken_captions.write_ass(path, [tuple(w) for w in captions["words"]], duration, style, hook, sign,
                                  captions.get("centre"))
    else:
        spoken_captions.write_ass_cues(path, [tuple(c) for c in captions.get("cues") or []], duration,
                                       style, hook, sign, captions.get("centre"))
    return path


def clip_for(clip, account, cfg, log=print):
    """The file to upload to this channel: its own variant when the channel
    has its own look and the clip was made with a clean copy, else the clip."""
    data = look(account)
    if not data:
        return clip
    clip = Path(clip)
    meta = library.meta_for(clip)
    clean, captions = clean_path(clip), meta.get("captions")
    if not clean.is_file() or not captions:
        log("у клипа нет чистой копии (сделан до включения своего стиля) — заливаю как есть")
        return str(clip)
    out = clip.parent / VARIANT_DIR / account["id"] / clip.name
    if out.is_file() and out.stat().st_mtime >= max(clean.stat().st_mtime, account.get("look_changed", 0)):
        return str(out)
    log("делаю версию клипа в стиле канала…")
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.stem + ".tmp.mp4")
    ass = out.with_name(out.stem + ".ass")
    caption_file(ass, captions, cfg, data)
    colour = data.get("colour", "") if data.get("own") else ""
    clipper.burn(clean, tmp, ass, colour)
    ass.unlink(missing_ok=True)
    banner = meta.get("banner")
    if banner and Path(banner).is_file():
        final = out.with_name(out.stem + ".banner.tmp.mp4")
        banners.add_banner(tmp, banner, final, fps=int(meta.get("fps") or 30))
        tmp.unlink(missing_ok=True)
        tmp = final
    tmp.replace(out)
    return str(out)


# Ready-made distinct looks handed out to the channels of a project.
PRESETS = [
    dict(caption_style="Крупный TikTok", caption_position="По центру", caption_size=100, hook_look="Чёрный на жёлтом",
         colour="Контраст"),
    dict(caption_style="Плашка", caption_position="Снизу", caption_size=100, hook_look="Белый на красном",
         colour=""),
    dict(caption_style="Неон", caption_position="Снизу", caption_size=110, hook_look="Белый на синем",
         colour="Тёплый"),
    dict(caption_style="Классика", caption_position="Сверху", caption_size=100, hook_look="Белый на чёрном",
         colour=""),
    dict(caption_style="Минимал", caption_position="По центру", caption_size=120, hook_look="Чёрный на жёлтом",
         colour="Ч/Б"),
]


def spread(accounts, now=0):
    """Give every channel a different preset (keeps their corner names)."""
    for k, a in enumerate(accounts):
        sign = (a.get("look") or {}).get("sign", "")
        a["look"] = dict(PRESETS[k % len(PRESETS)], own=True, sign=sign)
        a["look_changed"] = now
