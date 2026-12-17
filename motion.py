"""Motion for the window.

Following the rules of a good animated page: one opening move per page (the
title unfolds from narrow to wide letters, once), one signature element (the
timeline on the editing page: a long video as a strip of sound with the found
moments lit up), and reactions to what the user does (the sidebar marker
slides to the chosen page, the timeline answers the pointer and shows work in
progress). Nothing loops for decoration while the window is minimised or the
element is hidden, and with Windows animations switched off everything is
shown in its finished state.

The titles use Bahnschrift, which ships with Windows 10 and 11 and has a width
axis.
"""
import ctypes
import math
import random

from PySide6.QtCore import (QEasingCurve, QElapsedTimer, QPointF, QPropertyAnimation, QRect, QRectF, QSize, Qt,
                            QTimer)
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPainterPath
from PySide6.QtWidgets import QGraphicsOpacityEffect, QSizePolicy, QWidget

DISPLAY = "Bahnschrift"
MONO = "Consolas"
NARROW, WIDE = 75, 100  # Bahnschrift's width axis


def reduced():
    """True when "Show animations in Windows" is off: show finished states only."""
    try:
        value = ctypes.c_int(1)
        ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(value), 0)  # SPI_GETCLIENTAREAANIMATION
        return not value.value
    except (AttributeError, OSError):
        return False


def ease(t):
    """Quick start, long soft landing: one curve for every move."""
    t = min(1.0, max(0.0, t))
    return 1 - (1 - t) ** 4


_fonts, _advances = {}, {}


def display_font(px, width=WIDE, weight=QFont.Bold):
    key = (px, int(round(width)), weight)
    font = _fonts.get(key)
    if font is None:
        font = QFont(DISPLAY)
        font.setPixelSize(px)
        font.setWeight(weight)
        font.setVariableAxis(QFont.Tag("wdth"), float(key[1]))
        font.setHintingPreference(QFont.PreferNoHinting)
        _fonts[key] = font
    return font


def _advance(px, width, char):
    key = (px, int(round(width)), char)
    if key not in _advances:
        _advances[key] = QFontMetricsF(display_font(px, width)).horizontalAdvance(char)
    return _advances[key]


class Headline(QWidget):
    """A big title whose letters widen and appear one after another, once per play()."""

    STEP, LETTER = 28, 900  # ms between letters, ms one letter takes

    def __init__(self, text, px=46, parent=None):
        super().__init__(parent)
        self._text, self.px = text, px
        self.colour = QColor("#f3f1ea")
        self._clock = QElapsedTimer()
        self._timer = QTimer(self, interval=16, timeout=self._tick)
        self._done = True
        self.setAccessibleName(text)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)

    def text(self):
        return self._text

    def setColour(self, colour):
        self.colour = QColor(colour)
        self.update()

    def sizeHint(self):
        font = display_font(self.px)
        width = sum(_advance(self.px, WIDE, c) for c in self._text)
        return QSize(math.ceil(width) + 4, math.ceil(QFontMetricsF(font).height()) + 2)

    minimumSizeHint = sizeHint

    def play(self):
        if reduced() or not self._text:
            self._done = True
        else:
            self._done = False
            self._clock.start()
            self._timer.start()
        self.update()

    def _tick(self):
        if self._clock.elapsed() > 100 + len(self._text) * self.STEP + self.LETTER:
            self._done = True
            self._timer.stop()
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        baseline = QFontMetricsF(display_font(self.px)).ascent() + 1
        ms = 1e9 if self._done else self._clock.elapsed()
        x = 0.0
        for i, char in enumerate(self._text):
            local = ms - 100 - i * self.STEP
            width = NARROW + (WIDE - NARROW) * ease(local / self.LETTER)
            font = display_font(self.px, width)
            colour = QColor(self.colour)
            colour.setAlphaF(min(1.0, max(0.0, local / 300)))
            p.setFont(font)
            p.setPen(colour)
            p.drawText(QPointF(x, baseline), char)
            x += _advance(self.px, width, char)


class Timeline(QWidget):
    """The signature element: the source video as a strip of sound.

    idle — a calm, slowly breathing strip; busy(text) — a scanner sweeps it
    while the video is analysed or the clips are made; moments(spans, total) —
    the found moments light up one after another with their numbers. The bars
    near the pointer lift a little. The bars are a picture, the lit spans are
    the real places of the moments in the video."""

    GAP = 6

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(150)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        rnd = random.Random(7)
        self._noise = [rnd.random() for _ in range(1024)]
        self.colours = dict(bar="#2c2c33", lit="#d7ff3a", text="#f3f1ea", muted="#8d8b93", ground="#121215")
        self._state, self._label, self._spans, self._total = "idle", "", [], 0.0
        self._pointer, self._lift = None, {}
        self._clock = QElapsedTimer()
        self._clock.start()
        self._since = 0  # when the current state began, ms
        self._still = reduced()
        self._timer = QTimer(self, interval=33, timeout=self._tick)
        if not self._still:
            self._timer.start()

    def setColours(self, **colours):
        self.colours.update(colours)
        self.update()

    def idle(self, text=""):
        self._set("idle", text)

    def busy(self, text):
        self._set("busy", text)

    def moments(self, spans, total, text=""):
        self._spans = [(a, b) for a, b in spans if b > a]
        self._total = max(total, max((b for _, b in self._spans), default=0) * 1.08, 1.0)
        self._set("done", text)

    def _set(self, state, text):
        if state != "done":
            self._spans = []
        self._state, self._label = state, text
        self._since = self._clock.elapsed()
        self.update()

    def _tick(self):
        window = self.window()
        if self.isVisible() and not window.isMinimized():
            self.update()

    def mouseMoveEvent(self, event):
        self._pointer = event.position().x()

    def leaveEvent(self, _):
        self._pointer = None

    def _height(self, i, t):
        """Bar height 0..1: smooth waves of 'speech' with some grain, drifting slowly."""
        n = self._noise[i % len(self._noise)]
        wave = (.5 + .5 * math.sin(i * .19 + t * .55)) * (.55 + .45 * math.sin(i * .043 - t * .21 + 1.3))
        return .12 + .88 * wave * (.6 + .4 * n)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = {k: QColor(v) for k, v in self.colours.items()}
        ms = self._clock.elapsed()
        t = 0 if self._still else ms / 1000
        age = 1e9 if self._still else ms - self._since
        w, h = self.width(), self.height()
        top, bottom = 34, h - 22
        mid, span_h = (top + bottom) / 2, (bottom - top) / 2
        count = max(1, int(w // self.GAP))
        scan = None
        if self._state == "busy" and not self._still:
            scan = (age / 1800 % 1.0) * w
        lit_x = []
        if self._state == "done":
            for k, (a, b) in enumerate(self._spans):
                reveal = ease((age - 150 - k * 140) / 700)
                x0, x1 = a / self._total * w, b / self._total * w
                if x1 - x0 < 18:  # a short moment in a long video still gets a few bars
                    x0, x1 = (x0 + x1) / 2 - 9, (x0 + x1) / 2 + 9
                lit_x.append((x0, x0 + (x1 - x0) * reveal, k, reveal))
                band = QColor(c["lit"])
                band.setAlphaF(.10 * reveal)
                p.setPen(Qt.NoPen)
                p.setBrush(band)
                p.drawRoundedRect(QRectF(x0 - 5, top - 4, x1 - x0 + 10, bottom - top + 8), 8, 8)
        for i in range(count):
            x = i * self.GAP + self.GAP / 2
            target = 0.0
            if self._pointer is not None:
                d = abs(x - self._pointer)
                target = max(0.0, 1 - d / 70) * .35
            lift = self._lift.get(i, 0.0)
            lift += (target - lift) * .25
            self._lift[i] = lift if lift > .002 else 0.0
            amp = min(1.0, self._height(i, t) * (1 + lift))
            colour = c["bar"]
            for x0, x1, _, _ in lit_x:
                if x0 <= x <= x1:
                    colour = c["lit"]
            if scan is not None:
                d = scan - x
                if 0 <= d < 160:  # the trail behind the scanner glows and fades
                    colour = QColor(c["lit"])
                    colour.setAlphaF(.25 + .75 * (1 - d / 160))
            bar_h = max(2.0, amp * span_h)
            p.setPen(Qt.NoPen)
            p.setBrush(colour)
            p.drawRoundedRect(QRectF(x - 1.5, mid - bar_h, 3, bar_h * 2), 1.5, 1.5)
        if scan is not None:
            grad = QLinearGradient(scan - 60, 0, scan, 0)
            glow = QColor(c["lit"])
            glow.setAlphaF(0.0)
            grad.setColorAt(0, glow)
            glow.setAlphaF(.18)
            grad.setColorAt(1, glow)
            p.fillRect(QRectF(scan - 60, top - 6, 60, bottom - top + 12), grad)
            p.fillRect(QRectF(scan - 1, top - 10, 2, bottom - top + 20), c["lit"])
        mono = QFont(MONO)
        mono.setPixelSize(11)
        p.setFont(mono)
        for x0, x1, k, reveal in lit_x:
            colour = QColor(c["lit"])
            colour.setAlphaF(reveal)
            p.setPen(colour)
            p.drawText(QPointF(x0, top - 10), f"{k + 1:02d}")
        p.setPen(c["muted"])
        label = self._label.upper()
        if self._state == "busy" and not self._still:
            label += "." * (int(age / 400) % 4)
        p.drawText(QRectF(0, 0, w, 16), Qt.AlignLeft | Qt.AlignVCenter, label)
        if self._state == "done" and self._total > 1:
            for k in range(5):
                x = k / 4 * w
                stamp = _clock_text(self._total * k / 4)
                align = Qt.AlignLeft if k == 0 else Qt.AlignRight if k == 4 else Qt.AlignHCenter
                rect = QRectF(x - (0 if k == 0 else 80 if k == 4 else 40), h - 16, 80, 16)
                p.drawText(rect, align | Qt.AlignVCenter, stamp)


def _clock_text(seconds):
    seconds = int(seconds)
    h, rest = divmod(seconds, 3600)
    return f"{h}:{rest // 60:02}:{rest % 60:02}" if h else f"{rest // 60}:{rest % 60:02}"


class NavMarker(QWidget):
    """The highlight behind the chosen sidebar item; slides from item to item."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.fill, self.bar = QColor("#1a1a1f"), QColor("#d7ff3a")
        self._anim = QPropertyAnimation(self, b"geometry", self)
        self._anim.setDuration(420)
        self._anim.setEasingCurve(QEasingCurve.OutQuint)
        self.lower()

    def setColours(self, fill, bar):
        self.fill, self.bar = QColor(fill), QColor(bar)
        self.update()

    def moveTo(self, rect: QRect, animate=True):
        self.show()
        self.lower()
        if not animate or reduced() or self.geometry().isEmpty():
            self._anim.stop()
            self.setGeometry(rect)
            return
        self._anim.stop()
        self._anim.setStartValue(self.geometry())
        self._anim.setEndValue(rect)
        self._anim.start()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect())
        path = QPainterPath()
        path.addRoundedRect(r, r.height() / 2, r.height() / 2)
        p.fillPath(path, self.fill)
        p.setPen(Qt.NoPen)
        p.setBrush(self.bar)
        p.drawEllipse(QRectF(r.right() - 20, r.center().y() - 3, 6, 6))


def fade_in(widget, ms=260):
    """The page that just opened comes up from transparent, once."""
    if reduced():
        return
    effect = QGraphicsOpacityEffect(widget)
    widget.setGraphicsEffect(effect)
    anim = QPropertyAnimation(effect, b"opacity", widget)
    anim.setDuration(ms)
    anim.setStartValue(0.0)
    anim.setEndValue(1.0)
    anim.setEasingCurve(QEasingCurve.OutCubic)
    # The effect is removed afterwards: it would slow down scrolling of big tables.
    anim.finished.connect(lambda: widget.setGraphicsEffect(None))
    anim.start(QPropertyAnimation.DeleteWhenStopped)
