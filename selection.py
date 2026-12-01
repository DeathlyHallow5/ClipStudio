import math
import re

def finish(rows,start,peak,low,high,total):
    limit=min(total,start+high)
    options=[]
    for i,(a,b,text) in enumerate(rows):
        if not max(start+low,peak+.1)<=b<=limit+.001: continue
        pause=rows[i+1][0]-b if i+1<len(rows) else total-b
        stop=bool(re.search(r'[.!?…][»”"]?$',text.strip()))
        options.append((3*stop+min(2,max(0,pause))-.3*abs(b-start-(low+high)/2)/high,b))
    return max(options)[1] if options else limit


def speech_score(rows,i):
    a,b,t=rows[i]
    window=' '.join(s for x,y,s in rows[i:i+8] if x<a+35).lower()
    words=re.findall(r'\w+',window)
    gap=a-rows[i-1][1] if i else 1
    return (min(1,max(0,gap))+len(set(words))/max(1,len(words))
            +int('?' in t and len(words)>12)
            +int(any(x in window for x in ('потому','поэтому','например','because','for example','dlatego','ponieważ','тому що')))
            +int(bool(re.search(r'\d',window)))-int(t.lower().startswith(('но ','а он','and then','и это'))))


_CONTINUES = re.compile(r'^(?:и|а|но|да|ну|вот|потому|поэтому|так что|тогда|ещё|еще|тоже|или|зато|причём|причем|'
                        r'and|but|so|because|then|or|also)\b', re.I)
_REFERS = re.compile(r'^(?:это|этот|эта|эти|этого|он|она|они|оно|его|её|ее|их|там|тут|туда|такой|такая|такое|'
                     r'that|this|it|he|she|they|there|those)\b', re.I)
_COMMON = set('''этот этого который которая которые потому поэтому когда тогда только очень можно нужно просто
вообще сейчас тоже будет было были есть себя свой своя тебя меня тебе тобой мною чтобы если даже вот
сегодня вчера завтра теперь здесь ладно короче слушай давай хорошо конечно значит кстати типа короче
блин прикинь смотри знаешь говорю сказал думаю время всегда никогда много немного
about there their these those which would could should really just like with this that from have what when
where then than they them were been being your'''.split())
SHORTS_LIMIT = 180  # YouTube Shorts and comfortable TikTok length, seconds


def _keywords(text):
    """Rough word stems, so «лодке» and «лодки» match."""
    return {w[:max(4, min(6, len(w) - 2))] for w in re.findall(r'[^\W\d_]{4,}', text.lower()) if w not in _COMMON}


def _clean_start(rows, i):
    """How well rows[i] works as the first line of a clip: after a pause and a
    finished sentence is good; «И…», «А он…», «Это…» need what came before."""
    text = rows[i][2].strip()
    gap = rows[i][0] - rows[i - 1][1] if i else 5.0
    finished = i == 0 or bool(_SENTENCE_END.search(rows[i - 1][2].strip()))
    return 1.5 * (gap >= .6) + 1.5 * finished - 2 * bool(_CONTINUES.match(text)) - 1.2 * bool(_REFERS.match(text))


def find_context(rows, peak, start, earliest, max_context):
    """Choose where the clip begins so the viewer understands the moment.

    `start` is the plain start (peak minus lead). Earlier lines are added
    when they set the moment up: a question it answers, the same subject
    (shared words), or when the plain start would begin with «А он…» / in the
    middle of a phrase. A silence longer than 3 s is treated as a change of
    topic and never crossed.

    Returns (clean_start, context_start, context_lines): clean_start is the
    start without context, moved to a phrase boundary so the clip does not
    open mid-phrase; context_start is earlier when lead-up lines were added
    (otherwise equal to clean_start).
    """
    first = next((i for i, r in enumerate(rows) if r[1] > start), None)
    if first is None or rows[first][0] > peak + 1:
        return start, start, []
    mid_phrase = rows[first][0] < start - .3
    # 1) Clean start without context: as planned, at the start of the phrase
    #    that is playing, or at a later clean sentence start before the peak.
    clean = (_clean_start(rows, first) - 1.5 * mid_phrase, start, first)
    candidates = ([first] if mid_phrase else []) + [
        k for k in range(first + 1, len(rows)) if rows[k][0] <= peak - 1]
    for k in candidates:
        begin = max(0.0, rows[k][0] - .2)
        score = _clean_start(rows, k) - .05 * max(0.0, start - begin)
        if begin >= earliest and score > clean[0]:
            clean = (score, begin, k)
    if max_context <= 0:
        return clean[1], clean[1], []
    # 2) Context: earlier lines that set the moment up.
    head = clean[2]
    core = _keywords(' '.join(r[2] for r in rows if rows[head][0] <= r[0] < peak + 8))
    limit = max(earliest, clean[1] - max_context)
    best, words, question = clean, set(), False
    for i in range(head - 1, -1, -1):
        begin = max(0.0, rows[i][0] - .2)
        if begin < limit or rows[i + 1][0] - rows[i][1] > 3:
            break
        words |= _keywords(rows[i][2])
        question = question or '?' in rows[i][2]
        score = (_clean_start(rows, i) + .8 * min(3, len(words & core)) + 1.5 * question
                 - .05 * (clean[1] - begin))
        if score > best[0] + .4:
            best = (score, begin, i)
    return clean[1], best[1], [r for r in rows[best[2]:head]]


def select(rows, heat, total, count, lead, low, high, context=0):
    """context: up to how many seconds of lead-up may be added before a moment
    (0 = off). Each clip gets 'context_start' and 'context' (the added lines)."""
    bins = []
    for item in heat or []:
        try:
            a, b, v = (float(item[k]) for k in ('start_time', 'end_time', 'value'))
            if 0 <= a < b and a < total and math.isfinite(v):
                bins.append(((a + min(b, total)) / 2, v))
        except (KeyError, TypeError, ValueError):
            continue
    bins.sort()
    peaks = []
    i = 0
    while i < len(bins):
        j = i
        while j + 1 < len(bins) and bins[j+1][1] == bins[i][1]:
            j += 1
        v = bins[i][1]
        if (i or j+1 < len(bins)) and v > 0 and (i == 0 or v > bins[i-1][1]) and (j+1 == len(bins) or v > bins[j+1][1]):
            peaks.append((v, (bins[i][0]+bins[j][0])/2))
        i = j+1
    mode = 'Повторные просмотры' if peaks else 'Оценка по речи'
    if not peaks:
        for i,(a,b,t) in enumerate(rows):
            score = speech_score(rows,i)
            peaks.append((score,a))
    clips = []
    for _,p in sorted(peaks, key=lambda x:-x[0]):
        if not 0 <= p < total:
            continue
        a = max(0,p-lead)
        limit = min(total,a+high)
        b = finish(rows,a,p,low,high,total)
        if b<=p or (b-a+0.001<min(low,total) and clips) or any(a<c['end'] and b>c['context_start'] for c in clips):
            continue
        # Context may not reach into an earlier clip or make the clip too long.
        earliest = max([0.0, b - min(SHORTS_LIMIT, high + context)] + [c['end'] for c in clips if c['end'] <= a])
        a, ctx_start, ctx_lines = find_context(rows, p, a, earliest, context)
        lines = [r for r in rows if r[0]<b and r[1]>a]
        title = next((r[2] for r in lines if r[1]>p), 'Фрагмент')
        clips.append(dict(start=a,end=b,peak=p,title=' '.join(title.split()[:8]),lines=lines,frame='Авто',
                          context_start=ctx_start,context=[r[2] for r in ctx_lines]))
        if len(clips)==count:
            break
    return mode, clips


_SENTENCE_END = re.compile(r'[.!?…][»”"]?$')


def split(rows, total, length):
    """Cut the whole video into consecutive parts of at most `length` seconds.

    Parts come out about equal: the number of parts left is recounted before
    every cut, so there is no short leftover at the end. Each cut goes at the
    end of a phrase, preferably after a sentence end and a pause, never in
    the middle of a word. Without a transcript the video is cut evenly.
    """
    parts, start = [], 0.0
    while total - start > 0.5:
        left = total - start
        if left <= length:
            end = total
        else:
            # Aim a bit below the limit so a cut can land on either side.
            ideal = left / math.ceil(left / (length * .9))
            best = None
            for i, (a, b, text) in enumerate(rows):
                if not start + ideal * .75 <= b <= start + length:
                    continue
                pause = max(0.0, (rows[i+1][0] if i + 1 < len(rows) else total) - b)
                score = (3 * bool(_SENTENCE_END.search(text.strip())) + min(2.0, pause)
                         - 6 * abs(b - start - ideal) / ideal)
                if best is None or score > best[0]:
                    best = (score, b, pause)
            if best:
                # Keep a little of the pause so the last word is not clipped.
                end = min(start + length, best[1] + min(best[2], .3))
            else:
                end = start + ideal
        lines = [r for r in rows if r[0] < end and r[1] > start]
        title = lines[0][2] if lines else 'Часть'
        parts.append(dict(start=start, end=end, peak=start, title=' '.join(title.split()[:8]),
                          lines=lines, frame='Авто'))
        start = end
    return parts
