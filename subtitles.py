import html
import re
from spoken_captions import mask
_TS = re.compile(r"(\d+):(\d+):(\d+)[.,](\d+)\s*-->\s*(\d+):(\d+):(\d+)[.,](\d+)")
def _sec(g):
    return int(g[0]) * 3600 + int(g[1]) * 60 + int(g[2]) + int(g[3]) / 1000
def parse_vtt(path):
    """Read cues as (start, end, text).

    YouTube automatic captions "roll": every cue repeats the line shown by the
    previous cue and adds one new line, with extra 10 ms cues in between that
    only repeat text. Lines already present in the previous cue are dropped,
    so every phrase appears once.
    """
    with open(path, encoding="utf-8", errors="ignore") as f:
        lines = f.read().splitlines()
    events, i, previous = [], 0, []
    while i < len(lines):
        m = _TS.search(lines[i])
        if not m:
            i += 1
            continue
        s, e = _sec(m.groups()[:4]), _sec(m.groups()[4:])
        i += 1
        buf = []
        # A cue ends at an empty line. YouTube puts lines made of a single
        # space inside cues, so those do not end it.
        while i < len(lines) and lines[i] != "" and not _TS.search(lines[i]):
            line = " ".join(html.unescape(re.sub(r"<[^>]+>", "", lines[i])).split())
            if line:
                buf.append(line)
            elif i + 2 < len(lines) and _TS.search(lines[i + 2]):
                break  # blank-looking separator followed by a cue id
            i += 1
        fresh = [line for line in buf if line not in previous]
        if buf:
            previous = buf
        text = " ".join(fresh)
        if text:
            events.append((s, e, text))
        elif buf and events and s <= events[-1][1] + 0.05:
            # Pure repeat of what is already on screen: just extend it.
            events[-1] = (events[-1][0], max(events[-1][1], e), events[-1][2])
    return events
def _split_text(text, max_len=42):
    words, chunks, cur = text.split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > max_len and cur:
            chunks.append(cur)
            cur = w
        else:
            cur = (cur + " " + w).strip()
    if cur:
        chunks.append(cur)
    return chunks
def _fmt(x):
    h = int(x // 3600); m = int(x % 3600 // 60); s = int(x % 60); ms = int((x - int(x)) * 1000)
    return f"{h:02d}:{m:02d}:{s:02d}.{ms:03d}"
def cues(src, start, dur):
    """Cues of a subtitle file inside [start, start+dur], clip-relative and
    split into short lines."""
    out = []
    for s, e, text in parse_vtt(src):
        if e <= start or s >= start + dur:
            continue
        ns, ne = max(0.0, s - start), min(dur, e - start)
        if ne - ns < 0.2:
            continue
        parts = _split_text(mask(text))
        span = (ne - ns) / len(parts)
        for k, part in enumerate(parts):
            out.append((ns + k * span, ns + (k + 1) * span, part))
    return out


def slice_vtt(src, dst, start, dur):
    with open(dst, "w", encoding="utf-8") as f:
        f.write("WEBVTT\n\n")
        for s, e, t in cues(src, start, dur):
            f.write(f"{_fmt(s)} --> {_fmt(e)}\n{t}\n\n")
