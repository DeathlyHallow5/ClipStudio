"""Hashtags for a clip: what the clip is about plus the fixed tags of its
project and channel.

Topic tags come from the clip's speech: the most frequent nouns and names,
counted in dictionary form, so «рыбалка», «рыбалку» and «рыбалке» count
together and the tag is #рыбалка.
"""
import re
from collections import Counter

from selection import _COMMON

_MORE_COMMON = set('''всего вообще почему потом сначала после перед через между около очень
такой такая такие какой какая какие кто-то что-то где-то сколько вместе против между
человек люди людей ребята парни говорит говорят сказать говорить делать сделать знать
хочу хочешь хотел будем буду можешь могу может надо нужен нужна понимаешь понял поняла
реально наверное может быть короче слушай смотри вообще именно просто опять снова
because something anything everything people thing things going know think right yeah
okay gonna wanna actually maybe still'''.split())
_STOP = _COMMON | _MORE_COMMON


_morph = None


def _analyzer():
    """Russian morphology (pymorphy3), or None if the package is missing."""
    global _morph
    if _morph is None:
        try:
            import pymorphy3
            _morph = pymorphy3.MorphAnalyzer()
        except Exception:
            _morph = False
    return _morph or None


def _lemma(word):
    """(tag form, is a topic word). Russian words go to the dictionary form
    («рыбалку» → «рыбалка») and only nouns count as topics. Words the
    dictionary does not know (brands, names, slang) are kept as spoken."""
    morph = _analyzer()
    if not morph or not re.fullmatch(r"[а-яё-]+", word) or not morph.word_is_known(word):
        return word, True
    parse = morph.parse(word)[0]
    return parse.normal_form, parse.tag.POS == "NOUN"


def topic_tags(text, limit=4):
    """Up to `limit` hashtags for the subject of the text: nouns and unknown
    words (names, brands) said at least twice, the most frequent first."""
    counts, spelling = Counter(), {}
    for word in re.findall(r"[^\W\d_]{4,}", text.lower()):
        if word in _STOP:
            continue
        lemma, topic = _lemma(word)
        if topic and lemma not in _STOP and len(lemma) >= 4:
            counts[lemma] += 1
            spelling.setdefault(lemma, Counter())[word] += 1
    # Frequent and longer words first (a long word said twice beats «вещь» said three times).
    ranked = sorted(counts, key=lambda w: counts[w] * (1 + min(len(w), 10) / 10), reverse=True)
    return ["#" + w for w in ranked if counts[w] >= 2][:limit]


def split_tags(text):
    return [t if t.startswith("#") else "#" + t for t in re.findall(r"#?[^\s#,]+", text or "")]


def combine(*groups, limit=8):
    """Merge tag lists, keeping order and dropping duplicates (case-insensitive)."""
    seen, out = set(), []
    for group in groups:
        for tag in group:
            key = tag.lower()
            if key not in seen and len(tag) > 1:
                seen.add(key)
                out.append(tag)
    return out[:limit]
