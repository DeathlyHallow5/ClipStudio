"""Word-timed captions for the exported clip. All times are clip-relative."""
import re
import subprocess
from pathlib import Path

# Match whole Russian word forms. Prefixes are explicit to avoid touching
# words such as «страхуй», «команда» and «употреблять».
_PREFIX = r'(?:(?:на|по|пере|при|за|вы|до|про|разъ?|отъ?|подъ?|съ|въ|объ|у|изъ|рас|о|взъ))?'
_OBSCENE = re.compile(
    rf'(?:{_PREFIX}(?:ху(?:й|я|ю|е|ё|и)\w*|пизд\w*|[её]б(?:а|л|н|у|ё|е|и|ок|к|ы|т|аш)\w*)'
    r'|хули|хуле|хуйн\w*|[её]б|ебись|бля(?:д(?:ь|и|ей|ям|ями|ях|ск\w*|ин\w*|ств\w*)?|т(?:ь|ский|ская|ское|ские)?)?'
    r'|(?:долбо|сказочно|мозго|трахо)[её]б\w*|муд(?:ак|ач|ил|озвон)\w*)',
    re.IGNORECASE)
_LETTERS = re.compile('[А-Яа-яЁё]+')


def mask(text):
    def replace(match):
        word = match.group()
        if not _OBSCENE.fullmatch(word):
            return word
        hidden = (len(word) + 1) // 2
        left = (len(word) - hidden + 1) // 2
        return word[:left] + '*' * hidden + word[left + hidden:]
    return _LETTERS.sub(replace, text)


def recognize(model, media, start, duration, work, language):
    wav = work / 'caption-audio.wav'
    result = subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-y', '-ss', str(start),
                             '-i', str(media), '-t', str(duration), '-map', '0:a:0',
                             '-ac', '1', '-ar', '16000', str(wav)], capture_output=True)
    if result.returncode:
        raise ValueError('Не удалось прочитать звук для субтитров. ' +
                         result.stderr.decode(errors='replace')[-350:])
    segments, _ = model.transcribe(str(wav), language=language, beam_size=5,
                                   word_timestamps=True, condition_on_previous_text=False,
                                   vad_filter=False)
    return [(word.start, word.end, word.word.strip())
            for segment in segments for word in (segment.words or []) if word.word.strip()]


# ─────────────── look of the burned-in text (captions and the hook title) ───────────────
# Colours are "#RRGGBB"; "box" draws an opaque plate behind the text instead of an outline.
STYLES = {
    "Классика": dict(font="Arial", size=66, bold=True, upper=False, text="#FFFFFF", active="#FFE674",
                     outline="#101820", outline_w=3, shadow=1, box=False, pop=False, glow=False, words=4, chars=29),
    "Крупный TikTok": dict(font="Arial Black", size=86, bold=True, upper=True, text="#FFFFFF", active="#3DFF5A",
                           outline="#000000", outline_w=6, shadow=0, box=False, pop=True, glow=False, words=3, chars=18),
    "Неон": dict(font="Arial", size=72, bold=True, upper=False, text="#FFFFFF", active="#00E5FF",
                 outline="#00A8C8", outline_w=3, shadow=0, box=False, pop=False, glow=True, words=4, chars=26),
    "Плашка": dict(font="Segoe UI", size=64, bold=True, upper=False, text="#FFFFFF", active="#FFD400",
                   outline="#000000", outline_w=14, shadow=0, box=True, pop=False, glow=False, words=4, chars=28),
    "Минимал": dict(font="Arial", size=56, bold=False, upper=False, text="#FFFFFF", active="#FFFFFF",
                    outline="#000000", outline_w=2, shadow=1, box=False, pop=False, glow=False, words=5, chars=34),
}
POSITIONS = {"Снизу": (2, 300), "По центру": (5, 0), "Сверху": (8, 330)}
HOOK_LOOKS = {"Белый на чёрном": ("#FFFFFF", "#000000"), "Чёрный на жёлтом": ("#111111", "#FFD400"),
              "Белый на красном": ("#FFFFFF", "#E53935"), "Белый на синем": ("#FFFFFF", "#2D6CDF")}
DEFAULT_STYLE = "Классика"


def resolve(name=DEFAULT_STYLE, position="Снизу", scale=100):
    """Style dict for a preset name, position and size in percent."""
    style = dict(STYLES.get(name, STYLES[DEFAULT_STYLE]))
    style["align"], style["margin"] = POSITIONS.get(position, POSITIONS["Снизу"])
    style["size"] = round(style["size"] * max(50, min(200, int(scale))) / 100)
    return style


def _colour(rgb, alpha=0):
    rgb = rgb.lstrip("#")
    return f"&H{alpha:02X}{rgb[4:6]}{rgb[2:4]}{rgb[0:2]}".upper()


def _header(style, hook_look=None, sign=False):
    s = style
    # With a plate (BorderStyle 3) libass fills the box with the outline colour.
    outline = _colour(s["outline"], 0x40 if s["box"] else 0)
    lines = [
        "[Script Info]", "ScriptType: v4.00+", "PlayResX: 1080", "PlayResY: 1920", "WrapStyle: 0",
        "ScaledBorderAndShadow: yes", "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
        "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
        "MarginL, MarginR, MarginV, Encoding",
        f"Style: Speech,{s['font']},{s['size']},{_colour(s['text'])},{_colour(s['text'])},{outline},&H80000000,"
        f"{-1 if s['bold'] else 0},0,0,0,100,100,0,0,{3 if s['box'] else 1},{s['outline_w']},{s['shadow']},"
        f"{s['align']},80,80,{s['margin']},1",
    ]
    if hook_look:
        text, plate = HOOK_LOOKS.get(hook_look, HOOK_LOOKS["Белый на чёрном"])
        lines.append(f"Style: Hook,Arial Black,76,{_colour(text)},{_colour(text)},{_colour(plate, 0x10)},"
                     f"&H00000000,-1,0,0,0,100,100,0,0,3,22,0,8,90,90,230,1")
    if sign:  # the channel's name in the corner, half transparent
        lines.append(f"Style: Sign,Arial,42,{_colour('#FFFFFF', 0x50)},{_colour('#FFFFFF', 0x50)},"
                     f"{_colour('#000000', 0x80)},&H00000000,-1,0,0,0,100,100,0,0,1,2,0,9,50,50,120,1")
    lines += ["[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text", ""]
    return "\n".join(lines)


def _stamp(ticks):
    return f'{ticks//360000}:{ticks//6000%60:02}:{ticks//100%60:02}.{ticks%100:02}'


def _clean(text, style):
    text = mask(text).replace('\\', '＼').replace('{', '｛').replace('}', '｝')
    text = ' '.join(text.split())
    return text.upper() if style["upper"] else text


def _sign_event(f, sign, duration):
    if sign and sign.strip():
        text = ' '.join(sign.replace('\\', '＼').replace('{', '｛').replace('}', '｝').split())
        f.write(f'Dialogue: 2,{_stamp(0)},{_stamp(round(duration * 100))},Sign,,0,0,0,,{text}\n')


def _centred(a, b, ranges):
    """Override that puts a line in the middle of the frame during split-screen
    stretches: there the middle is the seam between the two people."""
    middle = (a + b) / 200
    return r'{\an5}' if any(x <= middle < y for x, y in ranges or ()) else ''


def _hook_events(f, hook, duration):
    """hook: {'text', 'seconds' (0 = whole clip), 'look'}"""
    if not hook or not hook.get("text", "").strip():
        return
    end = duration if not hook.get("seconds") else min(duration, float(hook["seconds"]))
    text = ' '.join(mask(hook["text"]).replace('\\', '＼').replace('{', '｛').replace('}', '｝').split())
    f.write(f'Dialogue: 1,{_stamp(0)},{_stamp(round(end * 100))},Hook,,0,0,0,,{{\\fad(150,250)}}{text}\n')


def write_ass(path, words, duration, style=None, hook=None, sign=None, centre=()):
    """Captions by words: a short phrase stays on screen and the word being
    spoken is highlighted. Optionally a hook title at the top."""
    style = style or resolve()
    limit = round(duration * 100)
    timed = []
    for start, end, token in words:
        text = _clean(token, style)
        if not text or end <= 0 or start >= duration:
            continue
        a = max(0, round(start*100))
        b = min(limit, max(a+1, round(end*100)))
        if timed and a <= timed[-1][0]:
            old_a, old_b, old_text = timed.pop()
            timed.append((old_a, max(b, old_b), old_text + ' ' + text))
        elif a < b:
            timed.append((a, b, text))

    groups, group = [], []
    for word in timed:
        if group and (len(group) >= style["words"] or word[0]-group[-1][1] > 38
                      or sum(len(w[2])+1 for w in group)+len(word[2]) > style["chars"]
                      or re.search(r'[.!?…][»”"]?$', group[-1][2])):
            groups.append(group)
            group = []
        group.append(word)
    if group:
        groups.append(group)

    lead = r'{\blur5}' if style["glow"] else ''
    on = r'{\c' + _colour(style["active"]) + '&' + (r'\fscx112\fscy112' if style["pop"] else '') + '}'
    with Path(path).open('w', encoding='utf-8-sig') as f:
        f.write(_header(style, hook and hook.get("look"), bool(sign and sign.strip())))
        _hook_events(f, hook, duration)
        _sign_event(f, sign, duration)
        for gi, line in enumerate(groups):
            place = _centred(line[0][0], line[-1][1], centre)  # one place for the whole phrase
            def emit(a, b, active):
                if a >= b:
                    return
                content = ' '.join(on + text + r'{\rSpeech}' + lead if i == active else text
                                   for i, (_, _, text) in enumerate(line))
                f.write(f'Dialogue: 0,{_stamp(a)},{_stamp(b)},Speech,,0,0,0,,{place}{lead}{content}\n')
            for i, (a,b,_) in enumerate(line):
                next_a = (line[i+1][0] if i+1 < len(line) else
                          groups[gi+1][0][0] if gi+1 < len(groups) else limit)
                emit(a, min(b, next_a), i)
                if i+1 < len(line):
                    emit(b, next_a, None)


def write_ass_cues(path, cues, duration, style=None, hook=None, sign=None, centre=()):
    """Captions from ready subtitle cues [(start, end, text)] (clip-relative,
    no per-word timing) in the same look; also used for a hook title alone."""
    style = style or resolve()
    lead = r'{\blur5}' if style["glow"] else ''
    with Path(path).open('w', encoding='utf-8-sig') as f:
        f.write(_header(style, hook and hook.get("look"), bool(sign and sign.strip())))
        _hook_events(f, hook, duration)
        _sign_event(f, sign, duration)
        for start, end, text in cues:
            a, b = max(0, round(start * 100)), min(round(duration * 100), round(end * 100))
            if a < b and text.strip():
                f.write(f'Dialogue: 0,{_stamp(a)},{_stamp(b)},Speech,,0,0,0,,'
                        f'{_centred(a, b, centre)}{lead}{_clean(text, style)}\n')
