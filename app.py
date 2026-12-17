import copy
import os
import sys
import json
import shutil
import tempfile
from datetime import datetime
from pathlib import Path
from PySide6.QtCore import Qt, QThread, Signal, QUrl, QTimer, QSize, QTime, QPointF, QRectF
from PySide6.QtGui import (QDesktopServices, QIcon, QPixmap, QPainter, QColor, QFont, QPolygonF,
                           QAction, QFontMetrics, QLinearGradient, QPainterPath, QPen)
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QStackedWidget,
    QLineEdit, QPushButton, QLabel, QSpinBox, QComboBox, QCheckBox, QFrame, QButtonGroup,
    QTableWidget, QTableWidgetItem, QFileDialog, QListWidget, QListWidgetItem, QMessageBox,
    QStatusBar, QAbstractItemView, QFormLayout, QProgressBar, QHeaderView, QDialog,
    QDialogButtonBox, QTimeEdit, QPlainTextEdit, QSystemTrayIcon, QMenu, QScrollArea, )
FFMPEG_DIR = Path(__file__).resolve().parent
os.environ["PATH"] = str(FFMPEG_DIR) + os.pathsep + os.environ.get("PATH", "")

import ai
import campaigns
import downloader
import clipper
import banners
import subtitles
import spoken_captions
import themes
import library
import whisper_engine
import publish_queue
import uploader
import hashtags
import motion
import reframe
import splitscreen
import channel_style
import notify
import stats
CONFIG = os.path.join(os.path.expanduser("~"), ".clipstudio2.json")
DEFAULTS = {"out_dir": str(Path.home() / "Videos" / "ClipStudio"), "theme": themes.DEFAULT,
            "banner": "", "fps": "30", "whisper_device": "auto",
            "mode": "best", "length_best": 45, "length_split": 60, "auto_render": False, "context": 25,
            "framing": "speaker", "caption_style": spoken_captions.DEFAULT_STYLE, "caption_position": "Снизу",
            "caption_size": 100, "hook_on": False, "hook_seconds": 3, "hook_look": "Белый на чёрном",
            "auto_tags": True, "accounts": [], "groups": [], "upload_group": "", "autoupload": False, "tray": True,
            "telegram": {"on": False, "token": "", "chat_id": "", "chat_name": "", "events": list(notify.EVENTS)},
            "stats_auto": True, "report_time": "20:00", "report_done": "", "ai": ai.DEFAULTS}
FRAMING = {"speaker": "Следить за говорящим", "speaker_crop": "За говорящим, всегда крупно",
           "podcast": "Подкаст: двое друг над другом", "center": "По центру"}
# Two sections of the editing page: find the best moments, or cut the whole video.
MODES = {
    "best": dict(tab="Лучшие моменты", analyze="Найти лучшие моменты", render="Сделать клипы",
                 length="Длина клипа, с", column="Фрагмент", prefix="clip",
                 hint="Программа ищет самые интересные места — по графику повторных просмотров YouTube, "
                      "по активности чата Twitch или по речи — и делает из них отдельные клипы."),
    "split": dict(tab="Нарезка на части", analyze="Разбить на части", render="Сделать части",
                  length="Макс. длина части, с", column="Часть", prefix="part",
                  hint="Всё видео целиком режется подряд на части примерно одинаковой длины. Разрезы ставятся "
                       "в конце фраз — подходит для разговорных видео, подкастов и интервью."),
}
# Segoe MDL2 Assets glyphs (built into Windows 10 and 11)
ICONS = {"stats": "", "campaigns": "", "edit": "", "library": "", "upload": "", "settings": ""}


# Pages in the order of the sidebar
PAGES = {"edit": "Монтаж", "library": "Библиотека", "upload": "Заливка", "stats": "Статистика",
         "campaigns": "Кампании", "settings": "Настройки"}


def load_cfg():
    """Saved settings; the copy of the previous save when the file is damaged."""
    for path in (CONFIG, CONFIG + ".bak"):
        try:
            with open(path, encoding="utf-8") as f:
                return {**copy.deepcopy(DEFAULTS), **json.load(f)}
        except (OSError, ValueError, TypeError):
            continue
    return copy.deepcopy(DEFAULTS)


def save_cfg(cfg):
    """Written to a new file first: a crash half-way must not lose the channels."""
    tmp = CONFIG + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    try:
        with open(CONFIG, encoding="utf-8") as f:
            json.load(f)
        shutil.copyfile(CONFIG, CONFIG + ".bak")  # only a readable file becomes the copy
    except (OSError, ValueError):
        pass
    os.replace(tmp, CONFIG)


# ───────────────────────────── background work ─────────────────────────────

class AnalyzeWorker(QThread):
    done = Signal(list, str, str, str)
    progress = Signal(str)
    fail = Signal(str)

    def __init__(self, source, n, length, lead, work, device, mode, context=0, ai_settings=None):
        super().__init__()
        self.ai_settings = ai_settings
        self.args = (source, n, length, lead, work)
        self.device, self.mode, self.context = device, mode, context

    def run(self):
        try:
            clips, track, mode = downloader.analyze(*self.args, self.progress.emit, self.device, self.mode,
                                                    self.context, self.ai_settings)
            self.done.emit(clips, self.args[0], track, mode)
        except Exception as exc:
            self.fail.emit(str(exc))


class Task(QThread):
    """One short job (a question to a web service) away from the window."""
    done = Signal(object)
    fail = Signal(str)

    def __init__(self, job):
        super().__init__()
        self.job = job

    def run(self):
        try:
            self.done.emit(self.job())
        except Exception as exc:
            self.fail.emit(str(exc) or type(exc).__name__)


class RenderWorker(QThread):
    progress = Signal(str, int)
    done = Signal(list, list)  # clips made, problems with the others
    fail = Signal(str)

    def __init__(self, jobs, fps, out_dir, banner_path, banner_on, device, keep_clean=False):
        super().__init__()
        self.jobs, self.fps, self.out_dir = jobs, fps, out_dir
        self.banner_path, self.banner_on = banner_path, banner_on
        self.device = device
        self.keep_clean = keep_clean  # some channel has its own look: keep a copy without captions

    def run(self):
        made, problems = [], []
        try:
            Path(self.out_dir).mkdir(parents=True, exist_ok=True)
            session = Path(tempfile.mkdtemp(prefix="clips-", dir=self.out_dir))
            source = self.jobs[0]["video"]
            info = downloader.resolve_stream(source) if source.startswith(("http://", "https://")) else None
            total = len(self.jobs)
            titles = {}

            def step(message, clip_no, part):
                # part: how far into the current clip, 0.0–1.0
                self.progress.emit(message, int((clip_no - 1 + part) / total * 100))

            def make(i, job, name):
                nonlocal info
                dst = str(session / name)
                with tempfile.TemporaryDirectory(dir=session) as tmp:
                    work = Path(tmp)
                    start = job["start"]
                    media = source
                    if info:
                        step(f"Скачиваю фрагмент {i} из {total}…", i, 0.0)
                        media = work / "source.mkv"
                        try:
                            downloader.fetch_range(info, media, start, start + job["duration"])
                        except RuntimeError:  # links live a few hours: ask for new ones once
                            info = downloader.resolve_stream(source)
                            downloader.fetch_range(info, media, start, start + job["duration"])
                        start = 0
                    # Framing first: captions move to the seam of a split screen.
                    crop = podcast = None
                    framing = job.get("framing")
                    if framing == "podcast":
                        step(f"Ищу собеседников в клипе {i} из {total}…", i, 0.1)
                        podcast = splitscreen.plan(media, start, job["duration"], self.fps)
                    if framing in ("speaker", "speaker_crop"):
                        step(f"Ищу, кто говорит, в клипе {i} из {total}…", i, 0.1)
                        size, plan = reframe.plan(media, start, job["duration"], framing == "speaker")
                        crop = reframe.crop_positions(size, plan) if size else None
                    centre = splitscreen.split_times(podcast) if podcast else []
                    # Captions and the hook title go into one styled .ass layer.
                    sub = None
                    style, hook = job.get("caption_style"), job.get("hook")
                    captions = {"duration": job["duration"], "hook": hook, "cues": [], "centre": centre}
                    if job.get("subs"):
                        sub = work / "captions.ass"
                        if job["caption_mode"] == "VTT":
                            cues = subtitles.cues(job["subs"], job["start"], job["duration"])
                            spoken_captions.write_ass_cues(sub, cues, job["duration"], style, hook, centre=centre)
                            captions["cues"] = [list(c) for c in cues]
                        else:
                            step(f"Готовлю Whisper medium для клипа {i} из {total}…", i, 0.25)
                            caption_model, where = whisper_engine.load("medium", self.device)
                            step(f"Распознаю слова для клипа {i} из {total} на {where}…", i, 0.3)
                            words = spoken_captions.recognize(caption_model, media, start, job["duration"],
                                                              work, job["caption_language"])
                            spoken_captions.write_ass(sub, words, job["duration"], style, hook, centre=centre)
                            captions["words"] = [list(w) for w in words]
                    elif hook:
                        sub = work / "captions.ass"
                        spoken_captions.write_ass_cues(sub, [], job["duration"], style, hook)
                    result = work / "clip.mp4"
                    step(f"Рендер {name} ({i} из {total})…", i, 0.5)
                    if self.keep_clean:
                        # Framed copy without captions: channels with their own look
                        # get their captions drawn on it later (channel_style).
                        clean = channel_style.clean_path(dst)
                        clean.parent.mkdir(exist_ok=True)
                        clipper.make_clip(media, clean, start, job["duration"], self.fps, job["template"],
                                          None, crop, crf=17, podcast=podcast)
                        step(f"Субтитры для {name}…", i, 0.75)
                        clipper.burn(clean, result, sub)
                    else:
                        clipper.make_clip(media, result, start, job["duration"], self.fps, job["template"], sub, crop,
                                          podcast=podcast)
                    if self.banner_on:
                        step(f"Вставляю баннер в {name}…", i, 0.85)
                        ad = work / "final.mp4"
                        banners.add_banner(result, self.banner_path, ad, fps=self.fps)
                        result = ad
                    os.replace(result, dst)
                made.append(dst)
                titles[name] = {"title": job.get("title") or Path(name).stem, "titles": job.get("titles") or [],
                                "tags": (job.get("tags") or hashtags.topic_tags(job.get("text", "")))
                                if job.get("auto_tags") else []}
                if self.keep_clean:
                    titles[name].update(captions=captions, fps=self.fps,
                                        banner=self.banner_path if self.banner_on else "")
                library.save_titles(session, titles)

            for i, job in enumerate(self.jobs, 1):
                name = f"{job.get('prefix', 'clip')}_{i:02d}.mp4"
                try:
                    make(i, job, name)
                except Exception as exc:  # the other clips are still worth making
                    problems.append(f"{name}: {exc}")
            if not made:
                shutil.rmtree(session, ignore_errors=True)
                raise RuntimeError(problems[0])
            self.progress.emit("Готово", 100)
            self.done.emit(made, problems)
        except Exception as e:
            self.fail.emit(str(e))


class ThumbWorker(QThread):
    ready = Signal(str, str)

    def __init__(self, clips):
        super().__init__()
        self.clips = clips

    def run(self):
        for clip in self.clips:
            thumb = library.thumbnail(clip)
            if thumb:
                self.ready.emit(clip, thumb)


class UploadWorker(QThread):
    log = Signal(str)
    done = Signal(str)
    fail = Signal(str, bool)

    def __init__(self, account, file, title, publish=True, tags=(), cfg=None):
        super().__init__()
        self.account, self.file, self.title, self.publish, self.tags = account, file, title, publish, tags
        self.cfg = cfg

    def run(self):
        try:
            file = self.file
            if self.cfg:  # the channel's own look
                file = channel_style.clip_for(file, self.account, self.cfg, self.log.emit)
            self.done.emit(uploader.upload(self.account, file, self.title, self.log.emit, self.publish,
                                           self.tags) or "")
        except uploader.NeedLogin as exc:
            self.fail.emit(str(exc), True)
        except Exception as exc:
            self.fail.emit(str(exc), False)


class StatsWorker(QThread):
    log = Signal(str)
    done = Signal(dict)

    def __init__(self, accounts, items):
        super().__init__()
        self.accounts, self.items = [dict(a) for a in accounts], [dict(i) for i in items]

    def run(self):
        try:
            self.done.emit(stats.collect(self.accounts, self.items, self.log.emit))
        except Exception as exc:
            self.log.emit(f"Статистика: ошибка — {exc}")
            self.done.emit(stats.load())


class LoginWorker(QThread):
    fail = Signal(str)

    def __init__(self, account):
        super().__init__()
        self.account = account

    def run(self):
        try:
            uploader.open_for_login(self.account)
        except Exception as exc:
            self.fail.emit(str(exc))


# ───────────────────────────── small UI helpers ─────────────────────────────

class SourceInput(QLineEdit):
    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dropEvent(self, event):
        urls = event.mimeData().urls()
        if urls:
            url = urls[0]
            self.setText(url.toLocalFile() if url.isLocalFile() else url.toString())
            event.acceptProposedAction()
        else:
            super().dropEvent(event)


def button(text, kind=None, slot=None):
    b = QPushButton(text)
    if kind:
        b.setProperty("kind", kind)
    if slot:
        b.clicked.connect(slot)
    b.setCursor(Qt.PointingHandCursor)
    return b


def label(text, name=None, wrap=False):
    lab = QLabel(text)
    if name:
        lab.setObjectName(name)
    lab.setWordWrap(wrap)
    return lab


def card(title=None, hint=None):
    frame = QFrame()
    frame.setObjectName("card")
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(18, 16, 18, 16)
    lay.setSpacing(10)
    if title:
        lay.addWidget(label(title, "cardTitle"))
    if hint:
        lay.addWidget(label(hint, "muted", wrap=True))
    return frame, lay


def page(title, subtitle):
    """Scrollable page with a header; returns (widget, layout for content).
    The big title unfolds each time the page is opened (Main._go)."""
    inner = QWidget()
    lay = QVBoxLayout(inner)
    lay.setContentsMargins(36, 26, 36, 28)
    lay.setSpacing(14)
    number = list(PAGES.values()).index(title) + 1 if title in PAGES.values() else 0
    lay.addWidget(label(f"{number:02d} / {len(PAGES):02d}" if number else "", "kicker"))
    headline = motion.Headline(title, 52)
    headline.setObjectName("pageTitle")
    lay.addWidget(headline)
    lay.addWidget(label(subtitle, "pageSubtitle", wrap=True))
    lay.addSpacing(6)
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.NoFrame)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    scroll.setWidget(inner)
    return scroll, lay


def glyph_icon(char, normal, active, size=20):
    icon = QIcon()
    for colour, state in ((normal, QIcon.Off), (active, QIcon.On)):
        pix = QPixmap(size, size)
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing)
        p.setFont(QFont("Segoe MDL2 Assets", int(size * .62)))
        p.setPen(QColor(colour))
        p.drawText(pix.rect(), Qt.AlignCenter, char)
        p.end()
        icon.addPixmap(pix, QIcon.Normal, state)
    return icon


def app_icon(accent, ink="#ffffff"):
    pix = QPixmap(64, 64)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor(accent))
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(QRectF(4, 4, 56, 56), 14, 14)
    p.setBrush(QColor(ink))
    p.drawPolygon(QPolygonF([QPointF(26, 19), QPointF(26, 45), QPointF(46, 32)]))
    p.end()
    return QIcon(pix)


def table(headers, stretch=0):
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.verticalHeader().setVisible(False)
    t.verticalHeader().setDefaultSectionSize(40)
    t.setAlternatingRowColors(True)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setShowGrid(False)
    header = t.horizontalHeader()
    header.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    for col in range(len(headers)):
        header.setSectionResizeMode(col, QHeaderView.Stretch if col == stretch else QHeaderView.ResizeToContents)
    return t


def fmt_time(seconds):
    seconds = int(round(seconds))
    h, rest = divmod(seconds, 3600)
    return f"{h}:{rest // 60:02}:{rest % 60:02}" if h else f"{rest // 60}:{rest % 60:02}"


def dialog_buttons(dialog, ok_text):
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    buttons.button(QDialogButtonBox.Ok).setText(ok_text)
    buttons.button(QDialogButtonBox.Ok).setProperty("kind", "primary")
    buttons.button(QDialogButtonBox.Cancel).setText("Отмена")
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    return buttons


class AccountDialog(QDialog):
    """Edit one channel: name, schedule, visibility, hashtags."""

    def __init__(self, parent, account):
        super().__init__(parent)
        self.account = dict(account)
        self.setWindowTitle(f"Канал · {publish_queue.PLATFORMS[account['platform']]}")
        self.setMinimumWidth(600)
        form = QFormLayout(self)
        form.setSpacing(10)
        form.setContentsMargins(20, 20, 20, 20)
        self.name = QLineEdit(account["name"])
        self.mode = QComboBox()
        self.mode.addItem("Одно видео каждые…", "interval")
        self.mode.addItem("Несколько видео в день", "per_day")
        self.mode.setCurrentIndex(max(0, self.mode.findData(account.get("mode", "per_day"))))
        self.interval = QTimeEdit(QTime(0, 0).addSecs(int(account.get("interval_min") or 120) * 60))
        self.interval.setDisplayFormat("H ч mm мин")
        self.interval.setMinimumTime(QTime(0, 5))
        self.per_day = QSpinBox()
        self.per_day.setRange(1, 48)
        self.per_day.setValue(int(account.get("per_day") or 3))
        self.start = QTimeEdit(QTime.fromString(account["start"], "HH:mm"))
        self.end = QTimeEdit(QTime.fromString(account["end"], "HH:mm"))
        for edit in (self.start, self.end):
            edit.setDisplayFormat("HH:mm")
        window = QHBoxLayout()
        window.addWidget(self.start)
        window.addWidget(label("—"))
        window.addWidget(self.end)
        window.addStretch(1)
        self.offset = QSpinBox()
        self.offset.setRange(0, 600)
        self.offset.setSuffix(" мин")
        self.offset.setValue(int(account.get("offset_min") or 0))
        self.preview = label("", "muted", wrap=True)
        self.hashtags = QLineEdit(account.get("hashtags", ""))
        self.hashtags.setPlaceholderText("#shorts #юмор")
        self.visibility = QComboBox()
        for key, text in (("public", "Открытый доступ"), ("unlisted", "Доступ по ссылке"), ("private", "Приватное")):
            self.visibility.addItem(text, key)
        self.visibility.setCurrentIndex(max(0, self.visibility.findData(account.get("visibility", "public"))))
        self.enabled = QCheckBox("Заливка на этот канал включена")
        self.enabled.setChecked(bool(account.get("enabled", True)))
        self.profile = QLineEdit(account.get("profile_url", ""))
        self.profile.setPlaceholderText("@ник или ссылка на канал — для статистики")
        # The channel's own look (channel_style)
        look = account.get("look") or {}
        cfg = parent.cfg if hasattr(parent, "cfg") else DEFAULTS
        self.own_look = QCheckBox("Своё оформление клипов для этого канала")
        self.own_look.setChecked(bool(look.get("own")))
        self.look_style = QComboBox()
        self.look_style.addItems(list(spoken_captions.STYLES))
        self.look_style.setCurrentText(look.get("caption_style") or cfg["caption_style"])
        self.look_position = QComboBox()
        self.look_position.addItems(list(spoken_captions.POSITIONS))
        self.look_position.setCurrentText(look.get("caption_position") or cfg["caption_position"])
        self.look_size = QSpinBox()
        self.look_size.setRange(60, 160)
        self.look_size.setSingleStep(10)
        self.look_size.setSuffix(" %")
        self.look_size.setValue(int(look.get("caption_size") or cfg["caption_size"]))
        self.look_hook = QComboBox()
        self.look_hook.addItems(list(spoken_captions.HOOK_LOOKS))
        self.look_hook.setCurrentText(look.get("hook_look") or cfg["hook_look"])
        self.look_colour = QComboBox()
        for key, text in channel_style.COLOURS.items():
            self.look_colour.addItem(text, key)
        self.look_colour.setCurrentIndex(max(0, self.look_colour.findData(look.get("colour", ""))))
        self.sign = QLineEdit(look.get("sign", ""))
        self.sign.setPlaceholderText("@ник — подпись в углу клипа (можно пусто)")
        style_row = QHBoxLayout()
        for widget in (self.look_style, self.look_position, self.look_size):
            style_row.addWidget(widget)
        style_row.addStretch(1)
        look_row = QHBoxLayout()
        look_row.addWidget(label("Заголовок:"))
        look_row.addWidget(self.look_hook)
        look_row.addWidget(label("Цвет:"))
        look_row.addWidget(self.look_colour)
        look_row.addStretch(1)
        self.look_widgets = [self.look_style, self.look_position, self.look_size, self.look_hook, self.look_colour]
        self.own_look.toggled.connect(lambda on: [w.setEnabled(on) for w in self.look_widgets])
        self.own_look.toggled.emit(self.own_look.isChecked())
        form.addRow("Название:", self.name)
        form.addRow("Расписание:", self.mode)
        self.interval_row = (label("Интервал:"), self.interval)
        self.per_day_row = (label("Видео в день:"), self.per_day)
        form.addRow(*self.interval_row)
        form.addRow(*self.per_day_row)
        form.addRow("Активные часы:", window)
        form.addRow("Сдвиг:", self.offset)
        form.addRow(self.preview)
        form.addRow("Свои хештеги:", self.hashtags)
        if account["platform"] == "youtube":
            form.addRow("Доступ:", self.visibility)
        form.addRow("Канал:", self.profile)
        form.addRow(self.own_look)
        form.addRow("Субтитры:", style_row)
        form.addRow(look_row)
        form.addRow("Подпись:", self.sign)
        form.addRow(label("Клипы для канала со своим оформлением делаются из чистой копии прямо перед "
                          "заливкой. Работает для клипов, сделанных после включения.", "muted", wrap=True))
        form.addRow(self.enabled)
        form.addRow(dialog_buttons(self, "Сохранить"))
        for signal in (self.mode.currentIndexChanged, self.interval.timeChanged, self.per_day.valueChanged,
                       self.start.timeChanged, self.end.timeChanged, self.offset.valueChanged):
            signal.connect(self._update)
        self._update()

    def _update(self):
        interval = self.mode.currentData() == "interval"
        for widget in self.interval_row:
            widget.setVisible(interval)
        for widget in self.per_day_row:
            widget.setVisible(not interval)
        slots = publish_queue.day_slots(self.result_account(), datetime.now().date())
        times = ", ".join(s.strftime("%H:%M") for s in slots[:12]) + (" …" if len(slots) > 12 else "")
        self.preview.setText(f"В день: {len(slots)} видео — {times}. Одинаковые начало и конец часов = "
                             f"круглосуточно. Сдвиг нужен, чтобы каналы одного проекта не выходили в одну минуту.")

    def result_account(self):
        a = dict(self.account)
        t = self.interval.time()
        a.update(name=self.name.text().strip() or publish_queue.PLATFORMS[a["platform"]],
                 mode=self.mode.currentData(), interval_min=max(5, t.hour() * 60 + t.minute()),
                 per_day=self.per_day.value(), start=self.start.time().toString("HH:mm"),
                 end=self.end.time().toString("HH:mm"), offset_min=self.offset.value(),
                 hashtags=self.hashtags.text().strip(), visibility=self.visibility.currentData(),
                 enabled=self.enabled.isChecked(), profile_url=self.profile.text().strip())
        look = dict(own=self.own_look.isChecked(), caption_style=self.look_style.currentText(),
                    caption_position=self.look_position.currentText(), caption_size=self.look_size.value(),
                    hook_look=self.look_hook.currentText(), colour=self.look_colour.currentData(),
                    sign=self.sign.text().strip())
        if look != (self.account.get("look") or {}):
            a["look"], a["look_changed"] = look, datetime.now().timestamp()  # old variants are made again
        a.pop("auto_add", None)  # replaced by projects
        return a


class GroupDialog(QDialog):
    """A project (e.g. one podcast): which channels get its clips."""

    def __init__(self, parent, group, accounts):
        super().__init__(parent)
        self.group, self.accounts = dict(group), accounts
        self.setWindowTitle("Проект")
        self.setMinimumWidth(480)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.setSpacing(10)
        form = QFormLayout()
        self.name = QLineEdit(group["name"])
        self.name.setPlaceholderText("Например: Подкаст «Разговоры»")
        self.hashtags = QLineEdit(group.get("hashtags", ""))
        self.hashtags.setPlaceholderText("#подкаст #названиеподкаста")
        form.addRow("Название:", self.name)
        form.addRow("Хештеги проекта:", self.hashtags)
        lay.addLayout(form)
        lay.addWidget(label("Каналы проекта — каждый получит все клипы проекта по своему расписанию:", "muted",
                            wrap=True))
        self.boxes = []
        for a in accounts:
            box = QCheckBox(f"{a['name']} · {publish_queue.PLATFORMS[a['platform']]} · {publish_queue.describe(a)}")
            box.setChecked(a["id"] in group.get("accounts", []))
            self.boxes.append((box, a))
            lay.addWidget(box)
        if not accounts:
            lay.addWidget(label("Сначала добавь каналы кнопками «+ YouTube» / «+ TikTok».", "muted"))
        stagger = QHBoxLayout()
        self.stagger_on = QCheckBox("Разнести каналы по времени: сдвиг")
        self.stagger = QSpinBox()
        self.stagger.setRange(1, 240)
        self.stagger.setValue(20)
        self.stagger.setSuffix(" мин между каналами")
        stagger.addWidget(self.stagger_on)
        stagger.addWidget(self.stagger)
        stagger.addStretch(1)
        lay.addLayout(stagger)
        self.spread_looks = QCheckBox("Дать каналам проекта разное оформление (стиль субтитров, заголовка, цвет)")
        self.spread_looks.setToolTip("Каждый канал получит свой набор из 5 готовых — чтобы каналы не выглядели "
                                     "копиями друг друга. Потом любой можно поправить в настройках канала.")
        lay.addWidget(self.spread_looks)
        lay.addWidget(dialog_buttons(self, "Сохранить"))

    def result(self):
        """(group, offsets for its channels or None)"""
        g = self.group
        chosen = [a for box, a in self.boxes if box.isChecked()]
        g.update(name=self.name.text().strip() or "Проект", hashtags=self.hashtags.text().strip(),
                 accounts=[a["id"] for a in chosen])
        offsets = ({a["id"]: k * self.stagger.value() for k, a in enumerate(chosen)}
                   if self.stagger_on.isChecked() else None)
        return g, offsets


class PickAccountsDialog(QDialog):
    def __init__(self, parent, accounts, groups, count):
        super().__init__(parent)
        self.setWindowTitle("Поставить в очередь")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.addWidget(label(f"Клипов: {count}. На какие каналы залить?", "cardTitle"))
        self.boxes = []
        if groups:
            row = QHBoxLayout()
            row.addWidget(label("Проект:", "muted"))
            for g in groups:
                row.addWidget(button(g["name"], slot=lambda _=False, ids=set(g["accounts"]): self._pick(ids)))
            row.addStretch(1)
            lay.addLayout(row)
        for a in accounts:
            box = QCheckBox(f"{a['name']} · {publish_queue.PLATFORMS[a['platform']]}")
            box.setChecked(False)
            self.boxes.append((box, a))
            lay.addWidget(box)
        lay.addWidget(label("Каждый клип займёт ближайшее свободное время в расписании канала.", "muted", wrap=True))
        lay.addWidget(dialog_buttons(self, "В очередь"))

    def _pick(self, ids):
        for box, a in self.boxes:
            box.setChecked(a["id"] in ids)

    def chosen(self):
        return [a for box, a in self.boxes if box.isChecked()]


# ───────────────────────────── main window ─────────────────────────────

class Main(QMainWindow):
    tg_error = Signal(str)  # Telegram sends from a background thread

    def __init__(self):
        super().__init__()
        self.cfg = load_cfg()
        self.work = tempfile.TemporaryDirectory(prefix="ClipStudio-")
        self.queue = publish_queue.Queue()
        self.worker = None          # analysis / render
        self.browser_worker = None  # upload / login: one browser task at a time
        self.uploading_id = None
        self._quitting = False
        self._thumbs = {}
        self.stats_worker = None
        self.stats_data = stats.load()
        self.tg_error.connect(lambda m: self._log(f"Telegram: не отправилось — {m}"))
        self.setWindowTitle("ClipStudio")
        self.resize(1240, 820)
        self.setMinimumSize(980, 640)

        self._tasks = set()
        self._campaigns = None
        self.pages = QStackedWidget()
        for key in PAGES:
            self.pages.addWidget(getattr(self, f"_page_{key}")())
        body = QWidget()
        row = QHBoxLayout(body)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addWidget(self._sidebar())
        row.addWidget(self.pages, 1)
        self.setCentralWidget(body)

        self.setStatusBar(QStatusBar())
        self.progress_bar = QProgressBar()
        self.progress_bar.setFixedWidth(240)
        self.progress_bar.hide()
        self.statusBar().addPermanentWidget(self.progress_bar)
        self.upload_status = QLabel()
        self.statusBar().addPermanentWidget(self.upload_status)

        self.tray = QSystemTrayIcon(self)
        menu = QMenu()
        show = QAction("Открыть ClipStudio", self)
        show.triggered.connect(self._show_from_tray)
        quit_action = QAction("Выход", self)
        quit_action.triggered.connect(self._quit)
        menu.addAction(show)
        menu.addAction(quit_action)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda reason: reason == QSystemTrayIcon.Trigger and self._show_from_tray())

        self._apply_theme(self.cfg["theme"])
        self._draw_preview()
        self._go("edit")
        self._refresh_library()
        self._refresh_accounts()
        self.queue.reschedule(self.cfg["accounts"])
        self._refresh_queue()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(30_000)
        QTimer.singleShot(3000, self._tick)

    # ── layout ──
    def _sidebar(self):
        side = QFrame()
        side.setObjectName("sidebar")
        side.setFixedWidth(220)
        lay = QVBoxLayout(side)
        lay.setContentsMargins(0, 0, 0, 12)
        lay.setSpacing(2)
        self.brand = label("", "brand")
        lay.addWidget(self.brand)
        lay.addWidget(label("long video → shorts", "brandNote"))
        self.nav_marker = motion.NavMarker(side)
        self.nav = QButtonGroup(self)
        self.nav_buttons = []
        for i, (key, text) in enumerate(PAGES.items()):
            b = QPushButton("  " + text)
            b.setObjectName("nav")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setIconSize(QSize(20, 20))
            b.setProperty("glyph", ICONS[key])
            b.clicked.connect(lambda _=False, k=key: self._go(k))
            self.nav.addButton(b, i)
            self.nav_buttons.append(b)
            lay.addWidget(b)
        lay.addStretch(1)
        self.sidebar_note = label("", "sidebarNote", wrap=True)
        lay.addWidget(self.sidebar_note)
        return side

    def _go(self, key):
        index = list(PAGES).index(key)
        changed = self.pages.currentIndex() != index or not getattr(self, "_shown_page", False)
        self.pages.setCurrentIndex(index)
        self.nav_buttons[index].setChecked(True)
        self._place_marker(animate=True)
        if changed and self.isVisible():
            self._shown_page = True
            current = self.pages.currentWidget()
            motion.fade_in(current)
            title = current.findChild(motion.Headline)
            if title:
                title.play()
        if key == "library":
            self._refresh_library()
        elif key == "stats":
            self._refresh_stats()
        elif key == "campaigns" and self._campaigns is None:
            self._load_campaigns()

    def _place_marker(self, animate=False):
        button = self.nav.checkedButton()
        if button and button.isVisible():
            self.nav_marker.moveTo(button.geometry().adjusted(10, 1, -10, -1), animate)

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self._first_show)

    def _first_show(self):
        self._place_marker()
        if not getattr(self, "_shown_page", False):
            self._shown_page = False
            self._go(list(PAGES)[self.pages.currentIndex()])

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._place_marker()

    def _run_task(self, job, done, fail):
        """Run a job in the background; the results come back to the window."""
        task = Task(job)
        self._tasks.add(task)
        task.done.connect(done)
        task.fail.connect(fail)
        task.finished.connect(lambda: self._tasks.discard(task))
        task.start()

    def _page_edit(self):
        w, root = page("Монтаж", "Вертикальные клипы 1080×1920 из YouTube, Twitch или видео с компьютера.")
        hero = QFrame()
        hero.setObjectName("hero")
        hero_lay = QVBoxLayout(hero)
        hero_lay.setContentsMargins(22, 16, 22, 14)
        self.timeline = motion.Timeline()
        self.timeline.idle("Дорожка видео · вставь ссылку или файл")
        hero_lay.addWidget(self.timeline)
        root.addWidget(hero)
        seg_row = QHBoxLayout()
        seg_row.setSpacing(0)
        self.mode_group = QButtonGroup(self)
        self.mode_buttons = {}
        for i, (key, spec) in enumerate(MODES.items()):
            b = QPushButton(spec["tab"])
            b.setObjectName("segment")
            b.setProperty("segpos", "first" if i == 0 else "last")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, m=key: self._set_mode(m))
            self.mode_group.addButton(b)
            self.mode_buttons[key] = b
            seg_row.addWidget(b)
        seg_row.addStretch(1)
        root.addLayout(seg_row)
        self.mode_hint = label("", "muted", wrap=True)
        root.addWidget(self.mode_hint)

        src, lay = card("Источник", "YouTube, записи стримов Twitch (twitch.tv/videos/…), клипы Twitch или файл "
                                    "MP4 / MKV / MOV. Файл можно перетащить прямо в поле.")
        url_row = QHBoxLayout()
        self.url = SourceInput()
        self.url.setPlaceholderText("Вставь ссылку или перетащи файл…")
        self.url.setClearButtonEnabled(True)
        btn_paste = button("Вставить", slot=self._paste_url)
        btn_file = button("Выбрать файл…", slot=self._pick_file)
        url_row.addWidget(self.url, 1)
        url_row.addWidget(btn_paste)
        url_row.addWidget(btn_file)
        lay.addLayout(url_row)
        root.addWidget(src)

        opts, lay = card("Параметры")
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(6)
        self.n_clips = QSpinBox(); self.n_clips.setRange(1, 30); self.n_clips.setValue(4)
        self.length = QSpinBox(); self.length.setRange(10, 180); self.length.setValue(45)
        self.lead = QSpinBox(); self.lead.setRange(0, 9); self.lead.setValue(5)
        self.fps = QComboBox(); self.fps.addItems(["30", "60"])
        self.fps.setCurrentText(self.cfg.get("fps", "30"))
        self.fps.currentTextChanged.connect(self._fps_changed)
        self.context_spin = QSpinBox()
        self.context_spin.setRange(0, 60)
        self.context_spin.setSpecialValueText("выкл")
        self.context_spin.setValue(int(self.cfg["context"]))
        self.context_spin.setToolTip("Если перед моментом идёт то, без чего он непонятен (вопрос, начало истории, "
                                     "та же тема), программа добавит это в клип — но не больше этого числа секунд.")
        self.context_spin.valueChanged.connect(lambda v: self._set_cfg("context", v))
        self.framing = QComboBox()
        for key, text in FRAMING.items():
            self.framing.addItem(text, key)
        self.framing.setCurrentIndex(max(0, self.framing.findData(self.cfg["framing"])))
        self.framing.setToolTip("«Следить за говорящим»: вертикальный кадр держится на том, кто говорит, и "
                                "меняется точно на склейках камеры. Общие планы и кадры без людей показываются "
                                "целиком на размытом фоне.\n«Всегда крупно»: то же, но общие планы тоже "
                                "кадрируются.\n«Подкаст»: когда в кадре двое, они показываются друг над "
                                "другом, субтитры — между ними; один человек — на весь экран.")
        self.framing.currentIndexChanged.connect(lambda: self._set_cfg("framing", self.framing.currentData()))
        self.labels = {}
        for col, (key, text, widget) in enumerate((("count", "Клипов", self.n_clips),
                                                   ("length", "Длина, с", self.length),
                                                   ("lead", "Секунд до пика", self.lead),
                                                   ("context", "Контекст до, с", self.context_spin),
                                                   ("fps", "Кадров/с", self.fps),
                                                   ("framing", "Кадр", self.framing))):
            self.labels[key] = label(text, "muted")
            widget.setMinimumWidth(110)
            grid.addWidget(self.labels[key], 0, col)
            grid.addWidget(widget, 1, col)
        grid.setColumnStretch(6, 1)
        lay.addLayout(grid)
        extras = QHBoxLayout()
        extras.setSpacing(16)
        self.subs_on = QCheckBox("Субтитры по словам")
        self.hook_on = QCheckBox("Заголовок в начале")
        self.hook_on.setChecked(bool(self.cfg["hook_on"]))
        self.hook_on.setToolTip("Крупный текст сверху в первые секунды клипа. Текст — название фрагмента, "
                                "его можно поправить двойным щелчком в таблице. Вид — в «Настройках».")
        self.hook_on.toggled.connect(lambda on: self._set_cfg("hook_on", on))
        self.banner_on = QCheckBox("Рекламный баннер в середине")
        self.btn_banner = button("Выбрать баннер…", slot=self._pick_banner)
        banner = self.cfg.get("banner")
        self.lbl_banner = label(os.path.basename(banner) if banner else "не выбран", "muted")
        extras.addWidget(self.subs_on)
        extras.addWidget(self.hook_on)
        extras.addWidget(self.banner_on)
        extras.addWidget(self.btn_banner)
        extras.addWidget(self.lbl_banner)
        extras.addStretch(1)
        lay.addSpacing(4)
        lay.addLayout(extras)
        ai_row = QHBoxLayout()
        ai_row.setSpacing(16)
        self.ai_on = QCheckBox("ИИ выбирает моменты и пишет заголовки")
        self.ai_on.setToolTip("Модель читает расшифровку и находит законченные истории, споры и сильные фразы. "
                              "Если сервис не ответит, моменты найдутся обычным способом.\n"
                              "Сервис и ключ — в «Настройках».")
        self.ai_on.setChecked(bool(ai.settings(self.cfg)["on"]))
        self.ai_on.toggled.connect(self._ai_toggled)
        self.ai_wish = QLineEdit(ai.settings(self.cfg)["wish"])
        self.ai_wish.setPlaceholderText("Что искать (можно пусто): «истории про деньги», «смешные места»…")
        self.ai_wish.setMaxLength(300)
        self.ai_wish.setEnabled(self.ai_on.isChecked())
        self.ai_wish.editingFinished.connect(lambda: self._set_ai("wish", self.ai_wish.text().strip()))
        ai_row.addWidget(self.ai_on)
        ai_row.addWidget(self.ai_wish, 1)
        lay.addLayout(ai_row)
        root.addWidget(opts)

        actions = QHBoxLayout()
        self.btn_analyze = button("", "primary", self._analyze)
        self.auto_render = QCheckBox("Сразу делать клипы, без проверки списка")
        self.auto_render.setChecked(bool(self.cfg["auto_render"]))
        self.auto_render.toggled.connect(self._auto_render_changed)
        self.btn_render = button("", "primary", self._render)
        self.btn_render.setEnabled(False)
        actions.addWidget(self.btn_analyze)
        actions.addSpacing(8)
        actions.addWidget(self.auto_render)
        actions.addStretch(1)
        actions.addWidget(label("Потом залить:", "muted"))
        self.target_group = QComboBox()
        self.target_group.setMinimumWidth(200)
        self.target_group.setToolTip("Готовые клипы сразу встанут в очередь на все каналы выбранного проекта.")
        self.target_group.currentIndexChanged.connect(
            lambda: self.target_group.count() and self._set_cfg("upload_group", self.target_group.currentData() or ""))
        actions.addWidget(self.target_group)
        actions.addSpacing(8)
        actions.addWidget(self.btn_render)
        root.addLayout(actions)

        res, lay = card("Результат")
        self.result_hint = label("Здесь появятся найденные фрагменты. Для каждого можно выбрать стиль.", "muted")
        lay.addWidget(self.result_hint)
        self.table = table(["Фрагмент", "Начало", "Длина", "Контекст", "Стиль"])
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        self.table.setToolTip("Двойной щелчок по названию — исправить его (оно же заголовок и название при заливке).")
        self.table.setMinimumHeight(240)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.Fixed)
        self.table.setColumnWidth(4, 180)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Fixed)
        self.table.setColumnWidth(3, 120)
        lay.addWidget(self.table)
        root.addWidget(res, 1)

        self._video_path = None
        self._subs_path = None
        self._clips = []
        for signal in (self.url.textChanged, self.n_clips.valueChanged, self.length.valueChanged,
                       self.lead.valueChanged, self.context_spin.valueChanged):
            signal.connect(self._invalidate)
        self.source_controls = [self.ai_on, self.ai_wish, self.url, btn_file, btn_paste, self.n_clips, self.length, self.lead,
                                *self.mode_buttons.values()]
        self._mode = None
        self._set_mode(self.cfg["mode"] if self.cfg["mode"] in MODES else "best")
        self.length.valueChanged.connect(self._length_changed)
        return w

    def _page_library(self):
        w, root = page("Библиотека", "Готовые клипы. Двойной щелчок — открыть в плеере.")
        box, lay = card()
        self.lib_list = QListWidget()
        self.lib_list.setViewMode(QListWidget.IconMode)
        self.lib_list.setIconSize(QSize(135, 240))
        self.lib_list.setGridSize(QSize(170, 335))
        self.lib_list.setTextElideMode(Qt.ElideNone)
        self.lib_list.setResizeMode(QListWidget.Adjust)
        self.lib_list.setMovement(QListWidget.Static)
        self.lib_list.setWordWrap(True)
        self.lib_list.setSpacing(6)
        self.lib_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.lib_list.setMinimumHeight(420)
        self.lib_list.itemDoubleClicked.connect(self._open_clip)
        self.lib_empty = label("Пока пусто. Сделай клипы во вкладке «Монтаж».", "muted")
        lay.addWidget(self.lib_empty)
        lay.addWidget(self.lib_list, 1)
        row = QHBoxLayout()
        for text, fn, kind in (("Открыть", self._open_selected, None), ("Сохранить как…", self._save_selected, None),
                               ("Открыть папку", self._open_folder, None), ("Обновить", self._refresh_library, None)):
            row.addWidget(button(text, kind, fn))
        row.addStretch(1)
        row.addWidget(button("В очередь заливки…", "primary", self._queue_selected))
        lay.addLayout(row)
        root.addWidget(box, 1)
        return w

    def _page_upload(self):
        w, root = page("Заливка", "Публикация клипов в YouTube Shorts и TikTok по расписанию.")
        root.addWidget(label(
            "Заливка идёт через окно браузера от твоего имени. Правила YouTube и TikTok запрещают "
            "такую автоматизацию, поэтому есть риск ограничений для канала. Чтобы заливки шли, программа "
            "должна быть запущена — при закрытии она сворачивается в трей.", "notice", wrap=True))
        switches = QHBoxLayout()
        self.autoupload_on = QCheckBox("Автозаливка по расписанию включена")
        self.autoupload_on.setChecked(bool(self.cfg["autoupload"]))
        self.autoupload_on.toggled.connect(lambda on: self._set_cfg("autoupload", on, self._tick))
        self.tray_on = QCheckBox("При закрытии окна сворачивать в трей")
        self.tray_on.setChecked(bool(self.cfg["tray"]))
        self.tray_on.toggled.connect(lambda on: self._set_cfg("tray", on))
        switches.addWidget(self.autoupload_on)
        switches.addSpacing(20)
        switches.addWidget(self.tray_on)
        switches.addStretch(1)
        root.addLayout(switches)

        acc, lay = card("Каналы", "Для каждого канала — свой браузерный профиль. Нажми «Войти», войди в "
                                  "аккаунт в открывшемся окне и закрой его. Пароль программа не видит.")
        self.acc_table = table(["Канал", "Платформа", "Расписание", "Проекты", "Оформление", "Статус"])
        self.acc_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.acc_table.setMinimumHeight(150)
        self.acc_table.doubleClicked.connect(self._edit_account)
        lay.addWidget(self.acc_table)
        row = QHBoxLayout()
        row.addWidget(button("+ YouTube", slot=lambda: self._add_account("youtube")))
        row.addWidget(button("+ TikTok", slot=lambda: self._add_account("tiktok")))
        row.addWidget(button("Изменить…", slot=self._edit_account))
        row.addWidget(button("Войти", slot=self._login_account))
        row.addWidget(button("Тест без публикации…", slot=self._test_account))
        row.addStretch(1)
        row.addWidget(button("Удалить", "danger", self._remove_account))
        lay.addLayout(row)
        root.addWidget(acc)

        grp, lay = card("Проекты", "Проект — например, один подкаст. Его клипы уходят на все каналы проекта, "
                                   "каждый канал выкладывает их по своему расписанию. Проект для новых клипов "
                                   "выбирается на вкладке «Монтаж» («Потом залить»).")
        self.group_table = table(["Проект", "Каналы", "Хештеги"], stretch=1)
        self.group_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.group_table.setMinimumHeight(120)
        self.group_table.doubleClicked.connect(self._edit_group)
        lay.addWidget(self.group_table)
        row = QHBoxLayout()
        row.addWidget(button("+ Проект", slot=self._add_group))
        row.addWidget(button("Изменить…", slot=self._edit_group))
        row.addStretch(1)
        row.addWidget(button("Удалить", "danger", self._remove_group))
        lay.addLayout(row)
        root.addWidget(grp)

        q, lay = card("Очередь")
        self.next_label = label("", "muted")
        lay.addWidget(self.next_label)
        self.queue_table = table(["Когда", "Канал", "Название", "Хештеги", "Статус"], stretch=2)
        self.queue_table.setMinimumHeight(230)
        self.queue_table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        self.queue_table.itemChanged.connect(self._queue_title_edited)
        lay.addWidget(self.queue_table)
        row = QHBoxLayout()
        row.addWidget(button("Добавить клипы…", "primary", self._queue_files))
        row.addWidget(button("Залить сейчас", slot=self._upload_now))
        row.addWidget(button("Повторить", slot=self._retry_item))
        row.addStretch(1)
        row.addWidget(button("Убрать залитые", slot=self._clear_done))
        row.addWidget(button("Убрать", "danger", self._remove_item))
        lay.addLayout(row)
        root.addWidget(q)

        log, lay = card("Журнал")
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(500)
        self.log_view.setFixedHeight(130)
        lay.addWidget(self.log_view)
        root.addWidget(log)
        return w

    def _page_settings(self):
        w, root = page("Настройки", "Сохраняются автоматически.")
        box, lay = card("Общие")
        form = QFormLayout()
        form.setSpacing(10)
        self.out_edit = QLineEdit(self.cfg["out_dir"])
        self.out_edit.setReadOnly(True)
        row = QHBoxLayout()
        row.addWidget(self.out_edit, 1)
        row.addWidget(button("Изменить…", slot=self._pick_out))
        form.addRow("Папка для клипов:", row)
        self.theme_combo = QComboBox()
        self.theme_combo.addItems(list(themes.THEMES.keys()))
        self.theme_combo.setCurrentText(self.cfg["theme"])
        self.theme_combo.currentTextChanged.connect(self._apply_theme)
        form.addRow("Тема:", self.theme_combo)
        lay.addLayout(form)
        root.addWidget(box)

        box, lay = card("Распознавание речи")
        form = QFormLayout()
        form.setSpacing(10)
        self.caption_mode = QComboBox()
        self.caption_mode.addItem("По словам · Whisper medium", "audio")
        self.caption_mode.addItem("Из дорожки VTT · быстрый режим", "VTT")
        self.caption_language = QComboBox()
        self.caption_language.addItem("Русский", "ru")
        self.caption_language.addItem("Автоопределение", None)
        for text, combo, key in (("Субтитры:", self.caption_mode, "caption_mode"),
                                 ("Язык речи:", self.caption_language, "caption_language")):
            combo.setCurrentIndex(max(0, combo.findText(self.cfg.get(key, ""))))
            combo.currentTextChanged.connect(lambda value, k=key: self._set_cfg(k, value))
            form.addRow(text, combo)
        self.device_combo = QComboBox()
        for key, text in whisper_engine.DEVICES.items():
            self.device_combo.addItem(text, key)
        self.device_combo.setCurrentIndex(max(0, self.device_combo.findData(self.cfg["whisper_device"])))
        self.device_combo.currentIndexChanged.connect(
            lambda: self._set_cfg("whisper_device", self.device_combo.currentData()))
        self.device_combo.setToolTip("«Авто» использует видеокарту NVIDIA, если она работает, иначе процессор.")
        form.addRow("Устройство:", self.device_combo)
        lay.addLayout(form)
        root.addWidget(box)

        box, lay = card("Оформление клипа", "Как выглядят субтитры и заголовок-крючок. Справа — пример.")
        row = QHBoxLayout()
        row.setSpacing(24)
        form = QFormLayout()
        form.setSpacing(10)
        self.style_combo = QComboBox()
        self.style_combo.addItems(list(spoken_captions.STYLES))
        self.position_combo = QComboBox()
        self.position_combo.addItems(list(spoken_captions.POSITIONS))
        self.size_spin = QSpinBox()
        self.size_spin.setRange(60, 160)
        self.size_spin.setSingleStep(10)
        self.size_spin.setSuffix(" %")
        self.hook_look = QComboBox()
        self.hook_look.addItems(list(spoken_captions.HOOK_LOOKS))
        self.hook_seconds = QSpinBox()
        self.hook_seconds.setRange(0, 10)
        self.hook_seconds.setSpecialValueText("весь клип")
        self.hook_seconds.setSuffix(" с")
        self.auto_tags = QCheckBox("Подбирать хештеги по теме клипа")
        self.auto_tags.setToolTip("Из того, о чём говорят в клипе (существительные и имена, сказанные хотя бы "
                                  "дважды), плюс хештеги проекта и канала.")
        for key, widget, text in (("caption_style", self.style_combo, "Стиль субтитров:"),
                                  ("caption_position", self.position_combo, "Положение:"),
                                  ("caption_size", self.size_spin, "Размер:"),
                                  ("hook_look", self.hook_look, "Вид заголовка:"),
                                  ("hook_seconds", self.hook_seconds, "Заголовок держится:")):
            if isinstance(widget, QComboBox):
                widget.setCurrentText(str(self.cfg[key]))
                widget.currentTextChanged.connect(lambda v, k=key: self._set_cfg(k, v, self._draw_preview))
            else:
                widget.setValue(int(self.cfg[key]))
                widget.valueChanged.connect(lambda v, k=key: self._set_cfg(k, v, self._draw_preview))
            form.addRow(text, widget)
        self.auto_tags.setChecked(bool(self.cfg["auto_tags"]))
        self.auto_tags.toggled.connect(lambda on: self._set_cfg("auto_tags", on))
        form.addRow(self.auto_tags)
        row.addLayout(form, 1)
        self.preview = QLabel()
        self.preview.setFixedSize(216, 384)
        row.addWidget(self.preview)
        lay.addLayout(row)
        root.addWidget(box)

        root.addWidget(self._ai_card())

        tg = self.cfg["telegram"]
        box, lay = card("Уведомления в Telegram",
                        "1) В Telegram открой @BotFather, команда /newbot — получишь токен бота. "
                        "2) Вставь токен сюда. 3) Напиши своему боту любое сообщение и нажми «Найти чат».")
        form = QFormLayout()
        form.setSpacing(10)
        self.tg_on = QCheckBox("Присылать уведомления")
        self.tg_on.setChecked(bool(tg.get("on")))
        self.tg_on.toggled.connect(lambda on: self._set_tg("on", on))
        self.tg_token = QLineEdit(tg.get("token", ""))
        self.tg_token.setEchoMode(QLineEdit.PasswordEchoOnEdit)
        self.tg_token.setPlaceholderText("123456789:AA…")
        self.tg_token.editingFinished.connect(lambda: self._set_tg("token", self.tg_token.text().strip()))
        chat_row = QHBoxLayout()
        self.tg_chat = label(tg.get("chat_name") or "чат не найден", "muted")
        chat_row.addWidget(self.tg_chat, 1)
        chat_row.addWidget(button("Найти чат", slot=self._tg_find_chat))
        chat_row.addWidget(button("Проверить", slot=self._tg_test))
        form.addRow(self.tg_on)
        form.addRow("Токен бота:", self.tg_token)
        form.addRow("Чат:", chat_row)
        events = QGridLayout()
        for k, (key, text) in enumerate(notify.EVENTS.items()):
            check = QCheckBox(text)
            check.setChecked(key in tg.get("events", notify.EVENTS))
            check.toggled.connect(lambda on, k_=key: self._tg_event(k_, on))
            events.addWidget(check, k // 3, k % 3)
        form.addRow("Что присылать:", events)
        self.report_time = QTimeEdit(QTime.fromString(self.cfg["report_time"], "HH:mm"))
        self.report_time.setDisplayFormat("HH:mm")
        self.report_time.timeChanged.connect(lambda t: self._set_cfg("report_time", t.toString("HH:mm")))
        form.addRow("Отчёт по каналам в:", self.report_time)
        lay.addLayout(form)
        root.addWidget(box)
        root.addStretch(1)
        return w

    # ── AI ──
    def _ai_card(self):
        box, lay = card("Искусственный интеллект",
                        "Читает расшифровку, выбирает моменты, пишет заголовки (по 3 варианта — каналы проекта "
                        "получат разные) и хештеги. Облачному сервису уходит текст расшифровки и название видео; "
                        "Ollama работает на твоём компьютере, и ничего не отправляется.")
        s = ai.settings(self.cfg)
        form = QFormLayout()
        form.setSpacing(10)
        self.ai_provider = QComboBox()
        for key, (name, _, _) in ai.PROVIDERS.items():
            self.ai_provider.addItem(name, key)
        self.ai_provider.setCurrentIndex(max(0, self.ai_provider.findData(s["provider"])))
        self.ai_url = QLineEdit(s["base_url"])
        self.ai_url.setPlaceholderText("https://…/v1")
        self.ai_url.editingFinished.connect(lambda: self._set_ai("base_url", self.ai_url.text().strip()))
        self.ai_url_label = label("Адрес:")
        self.ai_key = QLineEdit()
        self.ai_key.setEchoMode(QLineEdit.Password)
        self.ai_key.editingFinished.connect(self._save_ai_fields)
        self.ai_get_key = button("Получить ключ", slot=lambda: QDesktopServices.openUrl(
            QUrl(ai.PROVIDERS[self.ai_provider.currentData()][2])))
        key_row = QHBoxLayout()
        key_row.addWidget(self.ai_key, 1)
        key_row.addWidget(self.ai_get_key)
        self.ai_model = QComboBox()
        self.ai_model.setEditable(True)
        self.ai_model.setInsertPolicy(QComboBox.NoInsert)
        self.ai_model.lineEdit().setPlaceholderText("нажми «Найти модели»")
        self.ai_model.lineEdit().editingFinished.connect(self._save_ai_fields)
        self.ai_model.activated.connect(lambda _: self._save_ai_fields())
        self.btn_ai_models = button("Найти модели", slot=self._ai_find_models)
        self.btn_ai_test = button("Проверить", slot=self._ai_test)
        model_row = QHBoxLayout()
        model_row.addWidget(self.ai_model, 1)
        model_row.addWidget(self.btn_ai_models)
        model_row.addWidget(self.btn_ai_test)
        self.ai_language = QComboBox()
        for key, name in ai.LANGUAGES.items():
            self.ai_language.addItem(name, key)
        self.ai_language.setCurrentIndex(max(0, self.ai_language.findData(s["language"])))
        self.ai_language.currentIndexChanged.connect(
            lambda: self._set_ai("language", self.ai_language.currentData()))
        self.ai_note = label("", "muted", wrap=True)
        form.addRow("Сервис:", self.ai_provider)
        form.addRow(self.ai_url_label, self.ai_url)
        form.addRow("Ключ:", key_row)
        form.addRow("Модель:", model_row)
        form.addRow("Язык заголовков:", self.ai_language)
        form.addRow(self.ai_note)
        lay.addLayout(form)
        self.ai_provider.currentIndexChanged.connect(self._ai_provider_changed)
        self._show_ai_fields()
        return box

    def _set_ai(self, key, value):
        self.cfg["ai"] = {**ai.settings(self.cfg), key: value}
        save_cfg(self.cfg)

    def _ai_toggled(self, on):
        self._set_ai("on", on)
        self.ai_wish.setEnabled(on)
        self._invalidate()

    def _show_ai_fields(self):
        """Fill the card with what is saved for the chosen service."""
        s = ai.settings(self.cfg)
        custom, needs_key = s["provider"] == "custom", bool(ai.PROVIDERS[s["provider"]][2])
        self.ai_url.setVisible(custom)
        self.ai_url_label.setVisible(custom)
        self.ai_get_key.setVisible(needs_key)
        self.ai_key.setText(ai.key(s))
        self.ai_key.setEnabled(needs_key or custom)
        self.ai_key.setPlaceholderText("ключ хранится только на этом компьютере" if needs_key
                                       else "если нужен" if custom else "не нужен")
        self.ai_model.clear()
        self.ai_model.setEditText(ai.model(s))
        self.ai_note.setText("Ollama ставится отдельно с ollama.com; модель скачивается командой «ollama pull …»."
                             if s["provider"] == "ollama" else "")

    def _save_ai_fields(self):
        s = ai.settings(self.cfg)
        name = s["provider"]
        self.cfg["ai"] = {**s, "keys": {**s["keys"], name: self.ai_key.text().strip()},
                          "models": {**s["models"], name: self.ai_model.currentText().strip()}}
        save_cfg(self.cfg)

    def _ai_provider_changed(self):
        # The fields still show the old service: they were saved when they lost the focus.
        self._set_ai("provider", self.ai_provider.currentData())
        self._show_ai_fields()

    def _ai_busy(self, text):
        for b in (self.btn_ai_models, self.btn_ai_test, self.ai_provider):
            b.setEnabled(not text)
        if text:
            self.ai_note.setText(text)

    def _ai_failed(self, message):
        self._ai_busy("")
        self.ai_note.setText("✗ " + message)

    def _ai_find_models(self):
        self._save_ai_fields()
        s = ai.settings(self.cfg)

        def show(found):
            self._ai_busy("")
            current = self.ai_model.currentText().strip()
            self.ai_model.clear()
            self.ai_model.addItems(found)
            if current:
                self.ai_model.setEditText(current)
            self._save_ai_fields()
            self.ai_note.setText(f"Найдено моделей: {len(found)}. Первые в списке подходят лучше." if found else
                                 "Подходящих моделей не нашлось.")
        self._ai_busy("Спрашиваю список моделей…")
        self._run_task(lambda: ai.list_models(s), show, self._ai_failed)

    def _ai_test(self):
        self._save_ai_fields()
        s = ai.settings(self.cfg)

        def ok(_):
            self._ai_busy("")
            self.ai_note.setText("✓ Работает. Включи «ИИ выбирает моменты» на вкладке «Монтаж».")
        self._ai_busy("Проверяю, модель думает…")
        self._run_task(lambda: ai.test(s), ok, self._ai_failed)

    # ── campaigns ──
    def _page_campaigns(self):
        w, root = page("Кампании", "Кому нужны нарезки за деньги: бренды и авторы платят за просмотры клипов.")
        root.addWidget(label(
            "Список с открытой страницы Content Rewards. Вступление, правила и выплаты — на их сайте. Перед "
            "началом прочитай условия: часто нужна аудитория из США или Великобритании, свои пометки о рекламе и "
            "только разрешённые исходники.", "notice", wrap=True))
        box, lay = card("Открытые кампании", "Двойной щелчок — открыть на сайте. Наведи на название — описание.")
        row = QHBoxLayout()
        self.campaign_note = label("", "muted")
        self.campaign_platform = QComboBox()
        self.campaign_platform.addItem("YouTube и TikTok", "")
        self.campaign_platform.addItem("Только YouTube", "YouTube")
        self.campaign_platform.addItem("Только TikTok", "TikTok")
        self.campaign_platform.currentIndexChanged.connect(self._show_campaigns)
        self.btn_campaigns = button("Обновить", "primary", lambda: self._load_campaigns())
        row.addWidget(self.campaign_note, 1)
        row.addWidget(self.campaign_platform)
        row.addWidget(self.btn_campaigns)
        lay.addLayout(row)
        self.campaign_table = table(["Кампания", "Кто", "Тема", "За 1000 просмотров", "Осталось", "Площадки",
                                     "Вступление"], stretch=0)
        self.campaign_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.campaign_table.setMinimumHeight(420)
        # the long names would push the title column to nothing
        self.campaign_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Interactive)
        self.campaign_table.setColumnWidth(0, 380)
        self.campaign_table.setWordWrap(False)
        self.campaign_table.setTextElideMode(Qt.ElideRight)
        self.campaign_table.itemDoubleClicked.connect(self._open_stats_link)
        lay.addWidget(self.campaign_table)
        root.addWidget(box, 1)
        return w

    def _load_campaigns(self):
        self.btn_campaigns.setEnabled(False)
        self.campaign_note.setText("Читаю список…")

        def show(rows):
            self._campaigns = rows
            self.btn_campaigns.setEnabled(True)
            self._show_campaigns()

        def failed(message):
            self.btn_campaigns.setEnabled(True)
            self.campaign_note.setText(f"Не получилось: {message}")
        self._run_task(campaigns.fetch, show, failed)

    def _show_campaigns(self):
        want = self.campaign_platform.currentData()
        rows = [c for c in self._campaigns or []
                if ({want} if want else {"YouTube", "TikTok"}) & set(c["platforms"])]
        self._fill(self.campaign_table, [
            ((c["title"], c["brand"], c["category"] or "—",
              f"${c['rate']:g}" if c["per_view"] else "общий приз", f"${c['left']:,.0f}".replace(",", " "),
              ", ".join(c["platforms"]), "по заявке" if c["apply"] else "сразу"), c["url"]) for c in rows])
        for r, c in enumerate(rows):
            self.campaign_table.item(r, 0).setToolTip(c["about"] or c["title"])
        self.campaign_note.setText(f"Кампаний: {len(rows)}")

    # ── telegram ──
    def _set_tg(self, key, value):
        self.cfg["telegram"] = dict(self.cfg["telegram"], **{key: value})
        save_cfg(self.cfg)

    def _tg_event(self, key, on):
        events = [e for e in self.cfg["telegram"].get("events", list(notify.EVENTS)) if e != key]
        self._set_tg("events", events + [key] if on else events)

    def _tg_find_chat(self):
        token = self.tg_token.text().strip()
        self._set_tg("token", token)
        if not token:
            QMessageBox.information(self, "Telegram", "Сначала вставь токен бота.")
            return
        try:
            found = notify.find_chat(token)
        except Exception as exc:
            QMessageBox.warning(self, "Telegram", f"Не получилось: {exc}")
            return
        if not found:
            QMessageBox.information(self, "Telegram", "Бот пока не получил сообщений. Напиши ему что-нибудь "
                                                      "в Telegram (например, /start) и нажми ещё раз.")
            return
        chat_id, name = found
        self.cfg["telegram"] = dict(self.cfg["telegram"], chat_id=chat_id, chat_name=name, on=True)
        save_cfg(self.cfg)
        self.tg_chat.setText(name)
        self.tg_on.setChecked(True)
        self._tg_test()

    def _tg_test(self):
        tg = self.cfg["telegram"]
        if not tg.get("token") or not tg.get("chat_id"):
            QMessageBox.information(self, "Telegram", "Вставь токен и нажми «Найти чат».")
            return
        try:
            notify.send_now(tg["token"], tg["chat_id"], "👋 ClipStudio подключён. Сюда будут приходить "
                                                         "заливки, ошибки и отчёт по каналам.")
            self.statusBar().showMessage("Telegram: тестовое сообщение отправлено", 5000)
        except Exception as exc:
            QMessageBox.warning(self, "Telegram", f"Не отправилось: {exc}")

    # ── statistics ──
    def _page_stats(self):
        w, root = page("Статистика", "Просмотры твоих каналов и какие темы заходят лучше. "
                                     "Читается с открытых страниц каналов, вход не нужен.")
        top = QHBoxLayout()
        self.stats_note = label("", "muted", wrap=True)
        top.addWidget(self.stats_note, 1)
        self.stats_auto = QCheckBox("Обновлять раз в день")
        self.stats_auto.setChecked(bool(self.cfg["stats_auto"]))
        self.stats_auto.toggled.connect(lambda on: self._set_cfg("stats_auto", on))
        top.addWidget(self.stats_auto)
        self.btn_stats = button("Обновить сейчас", "primary", lambda: self._update_stats())
        top.addWidget(self.btn_stats)
        top.addWidget(button("Отчёт в Telegram", slot=self._send_report))
        root.addLayout(top)

        box, lay = card("Каналы", "«Обычно» — медиана просмотров на видео: один вирусный ролик её не искажает.")
        self.stats_channels = table(["Канал", "Видео", "Просмотры", "За сутки", "Обычно на видео",
                                     "Подписчики", "Лучшее видео"], stretch=6)
        self.stats_channels.setMinimumHeight(170)
        lay.addWidget(self.stats_channels)
        root.addWidget(box)

        box, lay = card("Темы", "По хештегам клипов. «К обычному» — во сколько раз видео с этой темой "
                                "набирают больше (или меньше) обычного видео того же канала. ×2 — вдвое лучше.")
        self.stats_topics = table(["Тема", "Видео", "Обычно", "К обычному", "Каналы", "Лучшее видео"], stretch=5)
        self.stats_topics.setMinimumHeight(220)
        lay.addWidget(self.stats_topics)
        root.addWidget(box)

        box, lay = card("Проекты")
        self.stats_projects = table(["Проект", "Видео", "Просмотры", "Обычно", "К обычному"], stretch=0)
        self.stats_projects.setMinimumHeight(110)
        lay.addWidget(self.stats_projects)
        root.addWidget(box)
        for t in (self.stats_channels, self.stats_topics, self.stats_projects):
            t.setEditTriggers(QAbstractItemView.NoEditTriggers)
            t.itemDoubleClicked.connect(self._open_stats_link)
        root.addStretch(1)
        return w

    def _fill(self, table_, rows):
        table_.setRowCount(0)
        for values, link in rows:
            r = table_.rowCount()
            table_.insertRow(r)
            for c, v in enumerate(values):
                cell = QTableWidgetItem(str(v))
                cell.setData(Qt.UserRole, link)
                if link:
                    cell.setToolTip("Двойной щелчок — открыть лучшее видео")
                table_.setItem(r, c, cell)

    def _refresh_stats(self):
        data, accounts, groups = self.stats_data, self.cfg["accounts"], self.cfg["groups"]
        linked = [a for a in accounts if stats.channel_url(a)]
        if not accounts:
            note = "Сначала добавь каналы во вкладке «Заливка»."
        elif not linked:
            note = "Укажи у каналов поле «Канал» (@ник или ссылку) — вкладка «Заливка», «Изменить…»."
        elif not data.get("updated"):
            note = "Статистики пока нет — нажми «Обновить сейчас»."
        else:
            note = (f"Обновлено {datetime.fromisoformat(data['updated']):%d.%m в %H:%M}. "
                    f"Каналов со ссылкой: {len(linked)} из {len(accounts)}.")
        self.stats_note.setText(note)
        rows = []
        for r in stats.by_channel(data, accounts):
            best, g = r["best"], r["growth"]
            if r["error"]:
                last = f"ошибка: {r['error']}"
            else:
                last = f"{stats.short(best['views'])} — {best['title'][:70]}" if best else "—"
            rows.append(((r["account"]["name"] + f" · {publish_queue.PLATFORMS[r['account']['platform']]}",
                          r["videos"], stats.short(r["views"]), f"+{stats.short(g)}" if g else "0" if g == 0 else "—",
                          stats.short(r["typical"]), stats.short(r["followers"]), last),
                         best["url"] if best else ""))
        self._fill(self.stats_channels, rows)
        self._fill(self.stats_topics, [
            ((f"#{t['tag']}", t["videos"], stats.short(t["typical"]), f"×{t['lift']:.1f}",
              ", ".join(t["channels"]), f"{stats.short(t['best']['views'])} — {t['best']['title'][:60]}"),
             t["best"]["url"]) for t in stats.by_topic(data, accounts, groups)])
        self._fill(self.stats_projects, [
            ((p["group"]["name"], p["videos"], stats.short(p["views"]), stats.short(p["typical"]),
              f"×{p['lift']:.1f}"), "") for p in stats.by_project(data, accounts, groups)])
        if hasattr(self, "_colors"):  # lift: green above usual, red below
            for t, col in ((self.stats_topics, 3), (self.stats_projects, 4)):
                for r in range(t.rowCount()):
                    lift = float(t.item(r, col).text().lstrip("×"))
                    if lift >= 1.3 or lift <= .7:
                        t.item(r, col).setForeground(QColor(self._colors["success" if lift >= 1.3 else "danger"]))

    def _open_stats_link(self, cell):
        link = cell.data(Qt.UserRole)
        if link:
            QDesktopServices.openUrl(QUrl(link))

    def _update_stats(self, then=None):
        if self.stats_worker and self.stats_worker.isRunning():
            return
        if not any(stats.channel_url(a) for a in self.cfg["accounts"]):
            self._refresh_stats()
            if then is None:
                QMessageBox.information(self, "Статистика", "Укажи у каналов поле «Канал» (@ник или ссылку).")
            return
        self.btn_stats.setEnabled(False)
        self.btn_stats.setText("Обновляю…")
        self.stats_worker = StatsWorker(self.cfg["accounts"], self.queue.items)
        self.stats_worker.log.connect(self._log)
        self.stats_worker.done.connect(lambda data: self._stats_done(data, then))
        self.stats_worker.start()

    def _stats_done(self, data, then=None):
        self.stats_data = data
        self.btn_stats.setEnabled(True)
        self.btn_stats.setText("Обновить сейчас")
        self._refresh_stats()
        if then:
            then()

    def _send_report(self):
        tg = self.cfg["telegram"]
        if not (tg.get("token") and tg.get("chat_id")):
            QMessageBox.information(self, "Telegram", "Сначала подключи Telegram во вкладке «Настройки».")
            return
        if not self.stats_data.get("updated"):
            QMessageBox.information(self, "Статистика", "Сначала нажми «Обновить сейчас».")
            return
        try:
            notify.send_now(tg["token"], tg["chat_id"],
                            stats.report(self.stats_data, self.cfg["accounts"], self.cfg["groups"]))
            self.statusBar().showMessage("Отчёт отправлен в Telegram", 5000)
        except Exception as exc:
            QMessageBox.warning(self, "Telegram", f"Не отправилось: {exc}")

    def _daily(self):
        """Once a day at the report time: refresh statistics, then send the report."""
        today = datetime.now().date().isoformat()
        if self.cfg["report_done"] == today or datetime.now().strftime("%H:%M") < self.cfg["report_time"]:
            return
        if not self.cfg["stats_auto"] or not any(stats.channel_url(a) for a in self.cfg["accounts"]):
            return
        if self.stats_worker and self.stats_worker.isRunning():
            return  # try again on the next tick, or today's report would be lost
        self._set_cfg("report_done", today)

        def send():
            self._tg("report", stats.report(self.stats_data, self.cfg["accounts"], self.cfg["groups"]))
        self._update_stats(then=send)

    def _draw_preview(self):
        """Rough picture of the chosen caption and hook look on a 9:16 frame."""
        if not hasattr(self, "preview"):
            return
        k = self.preview.width() / 1080
        style = spoken_captions.resolve(self.cfg["caption_style"], self.cfg["caption_position"],
                                        self.cfg["caption_size"])
        pix = QPixmap(self.preview.size())
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing)
        gradient = QLinearGradient(0, 0, 0, pix.height())
        gradient.setColorAt(0, QColor("#3a4256"))
        gradient.setColorAt(1, QColor("#151821"))
        p.fillRect(pix.rect(), gradient)
        p.setBrush(QColor("#59647d"))
        p.setPen(Qt.NoPen)
        p.drawEllipse(QPointF(pix.width() / 2, pix.height() * .42), 46, 46)          # a "person"
        p.drawRoundedRect(QRectF(pix.width() / 2 - 70, pix.height() * .42 + 52, 140, 120), 40, 40)

        def text_block(words, active, font_name, size, bold, colour, active_colour, outline, outline_w,
                       plate, y, align):
            font = QFont(font_name)
            font.setPixelSize(max(8, int(size * k)))
            font.setBold(bold)
            metrics = QFontMetrics(font)
            space = metrics.horizontalAdvance(" ")
            width = sum(metrics.horizontalAdvance(w) for w in words) + space * (len(words) - 1)
            x = (pix.width() - width) / 2
            if align == "top":
                y = y + metrics.ascent()
            if plate:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(plate))
                p.drawRoundedRect(QRectF(x - 8, y - metrics.ascent() - 5, width + 16, metrics.height() + 10), 6, 6)
            for i, word in enumerate(words):
                path = QPainterPath()
                path.addText(x, y, font, word)
                if outline_w and not plate:
                    p.strokePath(path, QPen(QColor(outline), max(1.0, outline_w * k * 2), Qt.SolidLine,
                                            Qt.RoundCap, Qt.RoundJoin))
                p.fillPath(path, QColor(active_colour if i == active else colour))
                x += metrics.horizontalAdvance(word) + space

        sample = ["ЭТО", "ПРИМЕР", "СУБТИТРОВ"] if style["upper"] else ["Это", "пример", "субтитров"]
        y = {2: pix.height() - style["margin"] * k, 5: pix.height() * .55 + 30, 8: style["margin"] * k + 40}
        text_block(sample, 1, style["font"], style["size"], style["bold"], style["text"], style["active"],
                   style["outline"], style["outline_w"], "#B0000000" if style["box"] else None,
                   y[style["align"]], "bottom")
        text_colour, plate = spoken_captions.HOOK_LOOKS.get(self.cfg["hook_look"], ("#FFFFFF", "#000000"))
        text_block(["Заголовок"], -1, "Arial Black", 76, True, text_colour, text_colour, None, 0, plate,
                   230 * k, "top")
        p.end()
        self.preview.setPixmap(pix)

    # ── settings helpers ──
    def _set_cfg(self, key, value, then=None):
        self.cfg[key] = value
        save_cfg(self.cfg)
        if then:
            then()

    def _apply_theme(self, name):
        if name not in themes.THEMES:
            name = themes.DEFAULT
        p = themes.palette(name)
        self.setStyleSheet(themes.stylesheet(name))
        self.brand.setText(f'Clip<span style="color:{p["accent"]}">Studio</span>')
        for headline in self.findChildren(motion.Headline):
            headline.setColour(p["text"])
        self.nav_marker.setColours(p["surface2"], p["accent"])
        self.timeline.setColours(bar=p["bar"], lit=p["lit"], text=p["text"], muted=p["muted"], ground=p["surface"])
        for b in self.nav_buttons:
            b.setIcon(glyph_icon(b.property("glyph"), p["muted"], p["accent"]))
        icon = app_icon(p["accent"], p["accent_text"])
        self.setWindowIcon(icon)
        QApplication.instance().setWindowIcon(icon)
        self.tray.setIcon(icon)
        self._colors = p
        self.cfg["theme"] = name
        save_cfg(self.cfg)
        if hasattr(self, "queue_table"):
            self._refresh_queue()
            self._refresh_accounts()

    def _fps_changed(self, value):
        self._set_cfg("fps", value)

    def _pick_out(self):
        d = QFileDialog.getExistingDirectory(self, "Папка для клипов", self.cfg["out_dir"])
        if d:
            self.out_edit.setText(d)
            self._set_cfg("out_dir", d, self._refresh_library)

    # ── editing page ──
    def _set_mode(self, mode):
        if self._mode:  # remember the length chosen for the section we leave
            self.cfg[f"length_{self._mode}"] = self.length.value()
        self._mode = mode
        spec = MODES[mode]
        self.mode_buttons[mode].setChecked(True)
        self.mode_hint.setText(spec["hint"])
        self.btn_analyze.setText(spec["analyze"])
        self.btn_render.setText(spec["render"])
        self.labels["length"].setText(spec["length"])
        self.table.setHorizontalHeaderItem(0, QTableWidgetItem(spec["column"]))
        best = mode == "best"
        for key, widget in (("count", self.n_clips), ("lead", self.lead), ("context", self.context_spin)):
            self.labels[key].setVisible(best)
            widget.setVisible(best)
        self.length.setValue(int(self.cfg.get(f"length_{mode}", 45)))
        self.cfg["mode"] = mode
        save_cfg(self.cfg)
        self._invalidate()

    def _length_changed(self, value):
        if self._mode:
            self._set_cfg(f"length_{self._mode}", value)

    def _auto_render_changed(self, on):
        self._set_cfg("auto_render", on)

    def _invalidate(self):
        self._video_path = None
        self._clips = []
        self.table.setRowCount(0)
        self.result_hint.show()
        self.btn_render.setEnabled(False)

    def _lock_source(self, locked):
        for widget in self.source_controls:
            widget.setEnabled(not locked)
        self.nav_buttons[list(PAGES).index("settings")].setEnabled(not locked)

    def _pick_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Выбери видео", "",
                                              "Видео (*.mp4 *.mkv *.webm *.mov *.avi);;Все файлы (*)")
        if path:
            self.url.setText(path)

    def _paste_url(self):
        text = QApplication.clipboard().text().strip()
        if text:
            self.url.setText(text)

    def _pick_banner(self):
        p, _ = QFileDialog.getOpenFileName(self, "Баннер", "", "Изображения (*.png *.jpg *.jpeg)")
        if p:
            self._set_cfg("banner", p)
            self.lbl_banner.setText(os.path.basename(p))

    def _busy(self):
        return bool(self.worker and self.worker.isRunning())

    def _analyze(self):
        url = self.url.text().strip()
        if not url:
            QMessageBox.warning(self, "Нет источника", "Вставь ссылку или выбери файл.")
            return
        self._set_ai("wish", self.ai_wish.text().strip())
        ai_settings = ai.settings(self.cfg) if self.ai_on.isChecked() else None
        if ai_settings and ai.problem(ai_settings):
            QMessageBox.information(self, "ИИ не настроен", f"Настройки → «Искусственный интеллект»: "
                                    f"{ai.problem(ai_settings)}. Или сними галочку «ИИ выбирает моменты».")
            self._go("settings")
            return
        self.btn_render.setEnabled(False)
        self.btn_analyze.setEnabled(False)
        self.statusBar().showMessage("Анализ…")
        self.table.setRowCount(0)
        self._video_path = None
        work = Path(tempfile.mkdtemp(dir=self.work.name))
        self.worker = AnalyzeWorker(url, self.n_clips.value(), self.length.value(), self.lead.value(), work,
                                    self.cfg["whisper_device"], self._mode,
                                    self.context_spin.value() if self._mode == "best" else 0, ai_settings)
        self.worker.progress.connect(self.statusBar().showMessage)
        self.worker.done.connect(self._on_analyzed)
        self.worker.fail.connect(self._on_fail)
        self._lock_source(True)
        self._show_progress(busy=True)
        self.timeline.busy("Анализ видео")
        self.worker.start()

    def _show_progress(self, busy=False):
        # busy: unknown duration, the bar just runs back and forth
        self.progress_bar.setRange(0, 0 if busy else 100)
        self.progress_bar.setValue(0)
        self.progress_bar.show()

    def _on_render_progress(self, message, percent):
        self.statusBar().showMessage(message)
        self.progress_bar.setValue(percent)

    def _on_analyzed(self, peaks, video, track, mode):
        self._video_path = video
        self._subs_path = track
        self._clips = peaks
        self.table.setRowCount(0)
        by_ai = any("score" in clip for clip in peaks)
        self.table.setHorizontalHeaderItem(3, QTableWidgetItem("Оценка ИИ" if by_ai else "Контекст"))
        for i, clip in enumerate(peaks):
            self.table.insertRow(i)
            title = QTableWidgetItem(clip["title"])
            other = clip.get("titles", [])[1:]
            title.setToolTip("\n".join(clip.get("context", []) + [f"▶ {clip['title']}"]) +
                             ("\n\nДля других каналов проекта:\n" + "\n".join(other) if other else "") +
                             "\n\nДвойной щелчок — исправить название (тогда оно одно на все каналы).")
            self.table.setItem(i, 0, title)
            for col in (1, 2):
                cell = QTableWidgetItem()
                cell.setFlags(cell.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(i, col, cell)
            extra = clip["start"] - clip.get("context_start", clip["start"])
            if extra > .5:
                box = QCheckBox(f"+{round(extra)} с")
                box.setChecked(True)
                box.setToolTip("Что добавится перед моментом:\n\n" + "\n".join(f"«{t}»" for t in clip["context"]))
                box.toggled.connect(lambda on, row=i: self._set_row_span(row))
                holder = QWidget()
                holder.setStyleSheet("background: transparent;")
                inner = QHBoxLayout(holder)
                inner.setContentsMargins(8, 0, 8, 0)
                inner.addWidget(box)
                self.table.setCellWidget(i, 3, holder)
                holder.setProperty("box", box)
            elif "score" in clip:
                score = QTableWidgetItem(f"{clip['score']} из 100")
                score.setFlags(score.flags() & ~Qt.ItemIsEditable)
                score.setToolTip(clip.get("reason") or "")
                self.table.setItem(i, 3, score)
            else:
                none = QTableWidgetItem("не нужен")
                none.setFlags(none.flags() & ~Qt.ItemIsEditable)
                none.setForeground(QColor(self._colors["muted"]))
                none.setToolTip("Перед моментом нет реплик, без которых он непонятен.")
                self.table.setItem(i, 3, none)
            self._set_row_span(i)
            combo = QComboBox()
            combo.addItems(list(clipper.TEMPLATES.keys()))
            self.table.setCellWidget(i, 4, combo)
        self.result_hint.setVisible(not peaks)
        self._show_moments(peaks, f"Найдено: {len(peaks)} · {mode}")
        self._lock_source(False)
        self.progress_bar.hide()
        self.btn_analyze.setEnabled(True)
        self.btn_render.setEnabled(bool(peaks))
        what = "частей" if self._mode == "split" else "моментов"
        self.statusBar().showMessage(f"Найдено {what}: {len(peaks)}. Метод — {mode}.")
        if peaks and self.auto_render.isChecked():
            self._render()

    def _set_row_span(self, row):
        """Start and length of a row, with or without its lead-up context."""
        clip = self._clips[row]
        holder = self.table.cellWidget(row, 3)
        with_context = bool(holder and holder.property("box").isChecked())
        start = clip.get("context_start", clip["start"]) if with_context else clip["start"]
        for col, value in ((1, start), (2, clip["end"] - start)):
            item = self.table.item(row, col)
            item.setText(fmt_time(value))
            item.setData(Qt.UserRole, value)

    def _on_fail(self, msg):
        self.btn_render.setEnabled(bool(self._video_path))
        self._lock_source(False)
        self.progress_bar.hide()
        self.btn_analyze.setEnabled(True)
        self.statusBar().showMessage("Ошибка")
        self.timeline.idle("Ошибка · подробности в окне")
        QMessageBox.critical(self, "Ошибка", msg)

    def _render(self):
        jobs = []
        style = spoken_captions.resolve(self.cfg["caption_style"], self.cfg["caption_position"],
                                        self.cfg["caption_size"])
        for i in range(self.table.rowCount()):
            start = self.table.item(i, 1).data(Qt.UserRole)
            dur = self.table.item(i, 2).data(Qt.UserRole)
            combo = self.table.cellWidget(i, 4)
            clip = self._clips[i] if i < len(self._clips) else {}
            title = self.table.item(i, 0).text().strip() or clip.get("title", "")
            spoken = [r[2] for r in clip.get("lines", []) if r[0] < start + dur and r[1] > start]
            jobs.append({
                "video": self._video_path, "start": start, "duration": dur,
                "template": combo.currentText() if combo else "Чистый",
                "prefix": MODES[self._mode]["prefix"],
                "title": title,
                # other wordings for the other channels, unless the user typed their own title
                "titles": clip.get("titles") if title == clip.get("title") else None,
                "tags": clip.get("tags"),
                "text": " ".join(clip.get("context", []) * (start < clip.get("start", start)) + spoken),
                "auto_tags": self.cfg["auto_tags"],
                "caption_style": style,
                "hook": ({"text": title, "seconds": self.cfg["hook_seconds"], "look": self.cfg["hook_look"]}
                         if self.hook_on.isChecked() else None),
                "framing": self.framing.currentData(),
                "caption_mode": self.caption_mode.currentData(),
                "caption_language": self.caption_language.currentData(),
                "subs": self._subs_path if self.subs_on.isChecked() else None,
            })
        if not jobs:
            return
        if self.banner_on.isChecked() and not Path(self.cfg.get("banner") or ".").is_file():
            QMessageBox.warning(self, "Баннер", "Выбери изображение баннера.")
            return
        self.btn_analyze.setEnabled(False)
        self.btn_render.setEnabled(False)
        self.worker = RenderWorker(jobs, int(self.fps.currentText()), self.cfg["out_dir"],
                                   self.cfg.get("banner", ""), self.banner_on.isChecked(),
                                   self.cfg["whisper_device"], channel_style.needed(self.cfg["accounts"]))
        self.worker.progress.connect(self._on_render_progress)
        self.worker.done.connect(self._on_rendered)
        self.worker.fail.connect(self._on_fail)
        self._lock_source(True)
        self._show_progress()
        self.timeline.busy(f"Рендер · клипов: {len(jobs)}")
        self.worker.start()

    def _show_moments(self, clips, text):
        total = max((c.get("total") or 0 for c in clips), default=0)
        self.timeline.moments([(c["start"], c["end"]) for c in clips], total, text)

    def _on_rendered(self, made, problems=()):
        self._show_moments(self._clips, f"Готово: клипов {len(made)}" + (f", не вышло {len(problems)}" if problems else ""))
        self._lock_source(False)
        self.progress_bar.hide()
        self.btn_analyze.setEnabled(True)
        self.btn_render.setEnabled(True)
        self.statusBar().showMessage(f"Готово: {len(made)} клипов")
        group = self._group(self.cfg["upload_group"])
        queued = []
        if group:
            targets = [a for a in self._group_accounts(group) if a.get("enabled", True)]
            self._enqueue(targets, made, group)
            queued = [a["name"] for a in targets]
            self._log(f"Проект «{group['name']}»: {len(made)} клип(ов) в очереди на {', '.join(queued) or '—'}")
        self._tg("rendered", f"🎬 Готово клипов: {len(made)}" +
                 (f"{chr(10)}Проект «{group['name']}» → {', '.join(queued)}" if queued else ""))
        self._go("library")
        note = f"\nВ очереди заливки (проект «{group['name']}»): {', '.join(queued)}" if queued else ""
        if problems:
            for text in problems:
                self._log(f"Клип не сделан — {text}")
            note += f"\n\nНе получилось: {len(problems)}.\n" + "\n".join(p[:300] for p in problems[:3])
        QMessageBox.information(self, "Готово", f"Сделано клипов: {len(made)}.\nПапка: {self.cfg['out_dir']}{note}")

    # ── library ──
    def _refresh_library(self):
        clips = library.list_clips(self.cfg["out_dir"])
        self.lib_list.clear()
        placeholder = QPixmap(135, 240)
        placeholder.fill(QColor(self._colors["surface2"]))
        painter = QPainter(placeholder)
        painter.setFont(QFont("Segoe MDL2 Assets", 26))
        painter.setPen(QColor(self._colors["muted"]))
        painter.drawText(placeholder.rect(), Qt.AlignCenter, ICONS["edit"])
        painter.end()
        self._lib_items = {}
        for clip in clips:
            title = library.title_for(clip)
            short = title if len(title) <= 60 else title[:58] + "…"
            item = QListWidgetItem(QIcon(self._thumbs.get(clip) or placeholder), short)
            item.setData(Qt.UserRole, clip)
            item.setToolTip(f"{title}\n{clip}")
            item.setTextAlignment(Qt.AlignHCenter | Qt.AlignTop)
            self.lib_list.addItem(item)
            self._lib_items[clip] = item
        self.lib_empty.setVisible(not clips)
        missing = [c for c in clips if c not in self._thumbs]
        if missing and not (getattr(self, "thumb_worker", None) and self.thumb_worker.isRunning()):
            self.thumb_worker = ThumbWorker(missing)
            self.thumb_worker.ready.connect(self._thumb_ready)
            self.thumb_worker.start()

    def _thumb_ready(self, clip, thumb):
        self._thumbs[clip] = QPixmap(thumb)
        item = self._lib_items.get(clip)
        if item:
            item.setIcon(QIcon(self._thumbs[clip]))

    def _selected_clips(self):
        return [it.data(Qt.UserRole) for it in self.lib_list.selectedItems()]

    def _open_clip(self, item):
        if item:
            QDesktopServices.openUrl(QUrl.fromLocalFile(item.data(Qt.UserRole)))

    def _open_selected(self):
        for clip in self._selected_clips()[:5]:
            QDesktopServices.openUrl(QUrl.fromLocalFile(clip))

    def _save_selected(self):
        clips = self._selected_clips()
        if not clips:
            return
        dst, _ = QFileDialog.getSaveFileName(self, "Сохранить", os.path.basename(clips[0]), "MP4 (*.mp4)")
        if dst:
            try:
                shutil.copy2(clips[0], dst)
            except OSError as exc:
                QMessageBox.warning(self, "Сохранение", str(exc))

    def _open_folder(self):
        folder = Path(self.cfg["out_dir"])
        try:
            folder.mkdir(parents=True, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
        except OSError as exc:
            QMessageBox.warning(self, "Папка", str(exc))

    def _queue_selected(self):
        clips = self._selected_clips()
        if not clips:
            QMessageBox.information(self, "Очередь", "Выдели клипы в библиотеке (можно несколько, с Ctrl или Shift).")
            return
        self._queue_clips(list(reversed(clips)))  # oldest first

    # ── upload: accounts ──
    def _account(self, account_id):
        return next((a for a in self.cfg["accounts"] if a["id"] == account_id), None)

    def _refresh_accounts(self):
        t = self.acc_table
        t.setRowCount(0)
        for a in self.cfg["accounts"]:
            r = t.rowCount()
            t.insertRow(r)
            groups = [g["name"] for g in self.cfg["groups"] if a["id"] in g["accounts"]]
            values = (a["name"], publish_queue.PLATFORMS[a["platform"]], publish_queue.describe(a),
                      ", ".join(groups) or "—", channel_style.describe(a, self.cfg),
                      "включён" if a.get("enabled", True) else "выключен")
            for c, v in enumerate(values):
                item = QTableWidgetItem(v)
                item.setData(Qt.UserRole, a["id"])
                if c == 5 and hasattr(self, "_colors"):
                    item.setForeground(QColor(self._colors["success" if a.get("enabled", True) else "muted"]))
                t.setItem(r, c, item)
        if not self.cfg["accounts"]:
            self.sidebar_note.setText("Добавь каналы во вкладке «Заливка», чтобы клипы выкладывались сами.")
        self._refresh_groups()

    def _current_account(self):
        row = self.acc_table.currentRow()
        if row < 0:
            if len(self.cfg["accounts"]) == 1:
                return self.cfg["accounts"][0]
            QMessageBox.information(self, "Каналы", "Выбери канал в списке.")
            return None
        return self._account(self.acc_table.item(row, 0).data(Qt.UserRole))

    def _add_account(self, platform):
        dialog = AccountDialog(self, publish_queue.new_account(platform))
        if dialog.exec():
            self.cfg["accounts"].append(dialog.result_account())
            save_cfg(self.cfg)
            self._refresh_accounts()
            self.acc_table.selectRow(self.acc_table.rowCount() - 1)
            self._log(f"Добавлен канал «{self.cfg['accounts'][-1]['name']}». Теперь нажми «Войти».")

    def _edit_account(self, *_):
        account = self._current_account()
        if not account:
            return
        dialog = AccountDialog(self, account)
        if dialog.exec():
            account.clear()
            account.update(dialog.result_account())
            save_cfg(self.cfg)
            if self.queue.reschedule(self.cfg["accounts"]):
                self._log(f"Расписание «{account['name']}» изменено, очередь пересчитана.")
            self._refresh_accounts()
            self._refresh_queue()

    def _remove_account(self):
        account = self._current_account()
        if not account:
            return
        waiting = [i for i in self.queue.items if i["account"] == account["id"] and i["status"] != publish_queue.DONE]
        text = f"Удалить канал «{account['name']}»?"
        if waiting:
            text += f"\nИз очереди уберутся и его клипы: {len(waiting)} шт. Сами файлы останутся."
        if QMessageBox.question(self, "Удалить канал", text) != QMessageBox.Yes:
            return
        for item in waiting:
            self.queue.items.remove(item)
        self.queue.save()
        self.cfg["accounts"].remove(account)
        for g in self.cfg["groups"]:
            g["accounts"] = [i for i in g["accounts"] if i != account["id"]]
        save_cfg(self.cfg)
        self._refresh_accounts()
        self._refresh_queue()

    # ── upload: projects ──
    def _group(self, group_id):
        return next((g for g in self.cfg["groups"] if g["id"] == group_id), None)

    def _group_accounts(self, group):
        return [a for a in (self._account(i) for i in group["accounts"]) if a]

    def _refresh_groups(self):
        t = self.group_table
        t.setRowCount(0)
        for g in self.cfg["groups"]:
            r = t.rowCount()
            t.insertRow(r)
            names = ", ".join(a["name"] for a in self._group_accounts(g)) or "нет каналов"
            for c, v in enumerate((g["name"], names, g.get("hashtags") or "—")):
                item = QTableWidgetItem(v)
                item.setData(Qt.UserRole, g["id"])
                t.setItem(r, c, item)
        combo = self.target_group
        combo.blockSignals(True)
        combo.clear()
        combo.addItem("Не заливать", "")
        for g in self.cfg["groups"]:
            combo.addItem(f"Проект «{g['name']}»", g["id"])
        combo.setCurrentIndex(max(0, combo.findData(self.cfg["upload_group"])))
        combo.blockSignals(False)

    def _current_group(self):
        row = self.group_table.currentRow()
        if row < 0:
            if len(self.cfg["groups"]) == 1:
                return self.cfg["groups"][0]
            QMessageBox.information(self, "Проекты", "Выбери проект в списке.")
            return None
        return self._group(self.group_table.item(row, 0).data(Qt.UserRole))

    def _apply_group_dialog(self, dialog, group=None):
        result, offsets = dialog.result()
        if group is None:
            self.cfg["groups"].append(result)
        else:
            group.update(result)
        if dialog.spread_looks.isChecked():
            channel_style.spread(self._group_accounts(result), datetime.now().timestamp())
            self._log(f"Проект «{result['name']}»: каналам выданы разные стили оформления.")
        if offsets:
            for account_id, minutes in offsets.items():
                self._account(account_id)["offset_min"] = minutes
            if self.queue.reschedule(self.cfg["accounts"]):
                self._log("Сдвиг каналов изменён, очередь пересчитана.")
        save_cfg(self.cfg)
        self._refresh_accounts()
        self._refresh_queue()

    def _add_group(self):
        dialog = GroupDialog(self, publish_queue.new_group(), self.cfg["accounts"])
        if dialog.exec():
            self._apply_group_dialog(dialog)
            if not self.cfg["upload_group"]:
                self._set_cfg("upload_group", self.cfg["groups"][-1]["id"], self._refresh_groups)

    def _edit_group(self, *_):
        group = self._current_group()
        if group:
            dialog = GroupDialog(self, group, self.cfg["accounts"])
            if dialog.exec():
                self._apply_group_dialog(dialog, group)

    def _remove_group(self):
        group = self._current_group()
        if group and QMessageBox.question(self, "Удалить проект", f"Удалить проект «{group['name']}»?\n"
                                          "Каналы и очередь останутся.") == QMessageBox.Yes:
            self.cfg["groups"].remove(group)
            if self.cfg["upload_group"] == group["id"]:
                self.cfg["upload_group"] = ""
            save_cfg(self.cfg)
            self._refresh_accounts()

    def _browser_free(self):
        if self.browser_worker and self.browser_worker.isRunning():
            QMessageBox.information(self, "Браузер занят", "Сейчас идёт другая заливка или вход. Подожди немного.")
            return False
        return True

    def _login_account(self):
        account = self._current_account()
        if not account or not self._browser_free():
            return
        self._log(f"«{account['name']}»: открываю браузер. Войди в аккаунт и закрой окно.")
        self.browser_worker = LoginWorker(account)
        self.browser_worker.fail.connect(lambda msg: QMessageBox.warning(self, "Браузер", msg))
        self.browser_worker.finished.connect(lambda: self._log(f"«{account['name']}»: окно входа закрыто."))
        self.browser_worker.start()

    def _test_account(self):
        account = self._current_account()
        if not account or not self._browser_free():
            return
        clips = library.list_clips(self.cfg["out_dir"])
        path, _ = QFileDialog.getOpenFileName(self, "Клип для теста", clips[0] if clips else "", "MP4 (*.mp4)")
        if not path:
            return
        meta = library.meta_for(path)
        self._log(f"«{account['name']}»: тест — форма заполнится, но публикация нажата не будет.")
        self._run_upload(account, path, meta["title"], item=None, publish=False, tags=meta["tags"])

    # ── upload: queue ──
    def _enqueue(self, accounts, clips, group=None):
        """Put clips on the given channels; each clip keeps its topic tags,
        plus the project's tags when it comes from a project."""
        group_tags = hashtags.split_tags(group.get("hashtags")) if group else []
        for k, account in enumerate(accounts):
            for clip in clips:
                meta = library.meta_for(clip)
                titles = meta.get("titles") or [meta["title"]]
                self.queue.add(account, clip, titles[k % len(titles)], tags=hashtags.combine(meta["tags"], group_tags),
                               group=group["id"] if group else "")
        self._refresh_queue()

    def _queue_clips(self, clips):
        if not self.cfg["accounts"]:
            QMessageBox.information(self, "Нет каналов", "Сначала добавь канал во вкладке «Заливка».")
            self._go("upload")
            return
        dialog = PickAccountsDialog(self, self.cfg["accounts"], self.cfg["groups"], len(clips))
        if not dialog.exec() or not dialog.chosen():
            return
        chosen = dialog.chosen()
        ids = {a["id"] for a in chosen}
        group = next((g for g in self.cfg["groups"] if set(g["accounts"]) == ids), None)
        self._enqueue(chosen, clips, group)
        self._log(f"В очередь добавлено: {len(clips)} клип(ов) × {len(chosen)} канал(ов).")
        self._go("upload")

    def _queue_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Клипы для заливки", self.cfg["out_dir"], "MP4 (*.mp4)")
        if files:
            self._queue_clips(files)

    def _refresh_queue(self):
        t = self.queue_table
        t.blockSignals(True)
        t.setRowCount(0)
        colours = getattr(self, "_colors", None) or themes.palette(themes.DEFAULT)
        status_colour = {publish_queue.WAITING: colours["text"], publish_queue.UPLOADING: colours["accent"],
                         publish_queue.DONE: colours["success"], publish_queue.ERROR: colours["danger"]}
        for item in sorted(self.queue.items, key=lambda i: (i["status"] == publish_queue.DONE, i["due"])):
            r = t.rowCount()
            t.insertRow(r)
            account = self._account(item["account"])
            due = datetime.fromisoformat(item["due"])
            status = publish_queue.STATUS_TEXT[item["status"]]
            if item["status"] == publish_queue.WAITING and not Path(item["file"]).is_file():
                status = "Файл не найден"
            values = (due.strftime("%d.%m %H:%M"), account["name"] if account else "?", item["title"],
                      " ".join(item.get("tags") or []), status)
            for c, v in enumerate(values):
                cell = QTableWidgetItem(v)
                cell.setData(Qt.UserRole, item["id"])
                if c not in (2, 3):
                    cell.setFlags(cell.flags() & ~Qt.ItemIsEditable)
                if c == 3:
                    cell.setToolTip("Хештеги клипа (тема + проект). Хештеги канала добавятся при заливке. "
                                    "Двойной щелчок — изменить.")
                if c == 4:
                    cell.setForeground(QColor(status_colour[item["status"]]))
                    cell.setToolTip(item.get("error") or item.get("url") or "")
                if c == 0:
                    cell.setToolTip(item["file"])
                t.setItem(r, c, cell)
        t.blockSignals(False)
        self._update_next_label()

    def _update_next_label(self):
        waiting = [i for i in self.queue.items if i["status"] == publish_queue.WAITING]
        done = sum(i["status"] == publish_queue.DONE for i in self.queue.items)
        errors = sum(i["status"] == publish_queue.ERROR for i in self.queue.items)
        if waiting:
            nxt = min(waiting, key=lambda i: i["due"])
            account = self._account(nxt["account"])
            text = (f"Следующая заливка: {datetime.fromisoformat(nxt['due']):%d.%m в %H:%M} → "
                    f"{account['name'] if account else '?'}. В очереди: {len(waiting)}, залито: {done}")
        else:
            text = f"Очередь пуста. Залито: {done}"
        if errors:
            text += f", ошибок: {errors}"
        if not self.cfg["autoupload"]:
            text += " · автозаливка выключена"
        self.next_label.setText(text)
        self.upload_status.setText("Автозаливка: вкл" if self.cfg["autoupload"] else "")
        if self.cfg["accounts"]:
            self.sidebar_note.setText(text.split(". В очереди")[0] if waiting else "Очередь заливки пуста.")

    def _selected_item(self):
        row = self.queue_table.currentRow()
        if row < 0:
            QMessageBox.information(self, "Очередь", "Выбери клип в очереди.")
            return None
        item_id = self.queue_table.item(row, 0).data(Qt.UserRole)
        return next((i for i in self.queue.items if i["id"] == item_id), None)

    def _queue_title_edited(self, cell):
        item = next((i for i in self.queue.items if i["id"] == cell.data(Qt.UserRole)), None)
        if item and cell.column() == 2:
            item["title"] = cell.text().strip()
            self.queue.save()
        elif item and cell.column() == 3:
            item["tags"] = hashtags.split_tags(cell.text())
            self.queue.save()

    def _remove_item(self):
        item = self._selected_item()
        if item and item["id"] != self.uploading_id:
            self.queue.remove(item["id"])
            self._refresh_queue()

    def _clear_done(self):
        self.queue.items = [i for i in self.queue.items if i["status"] != publish_queue.DONE]
        self.queue.save()
        self._refresh_queue()

    def _retry_item(self):
        item = self._selected_item()
        account = item and self._account(item["account"])
        if item and account and item["status"] == publish_queue.ERROR:
            self.queue.retry(item, account)
            self._refresh_queue()

    def _upload_now(self):
        item = self._selected_item()
        if not item or item["status"] in (publish_queue.DONE, publish_queue.UPLOADING) or not self._browser_free():
            return
        self._start_upload(item)

    def _tick(self):
        self._update_next_label()
        self._daily()
        if not self.cfg["autoupload"] or (self.browser_worker and self.browser_worker.isRunning()):
            return
        if self.queue.reschedule(self.cfg["accounts"]):
            self._log("Пропущенные заливки перенесены на ближайшее свободное время.")
            self._refresh_queue()
        item = self.queue.due_item(self.cfg["accounts"])
        if item:
            self._start_upload(item)

    def _start_upload(self, item):
        account = self._account(item["account"])
        if not account:
            return
        if not Path(item["file"]).is_file():
            item["status"], item["error"] = publish_queue.ERROR, "Файл клипа не найден"
            self.queue.save()
            self._refresh_queue()
            return
        item["status"] = publish_queue.UPLOADING
        self.uploading_id = item["id"]
        self.queue.save()
        self._refresh_queue()
        self._run_upload(account, item["file"], item["title"], item, tags=item.get("tags") or [])

    def _run_upload(self, account, file, title, item, publish=True, tags=()):
        name = account["name"]
        self.browser_worker = UploadWorker(account, file, title, publish, tags, dict(self.cfg))
        self.browser_worker.log.connect(lambda m: self._log(f"«{name}»: {m}"))
        self.browser_worker.done.connect(lambda url: self._upload_done(item, account, url, publish))
        self.browser_worker.fail.connect(lambda msg, login: self._upload_failed(item, account, msg, login))
        self.browser_worker.start()

    def _upload_done(self, item, account, url, publish):
        if item:
            item.update(status=publish_queue.DONE, url=url, error="",
                        done_at=datetime.now().isoformat(timespec="minutes"))
            self.queue.save()
            self.uploading_id = None
            self._refresh_queue()
        message = f"«{account['name']}»: {'залито' if publish else 'тест завершён'} — {item['title'] if item else ''}"
        self._log(message + (f" {url}" if url else ""))
        if item:
            waiting = sum(i["status"] == publish_queue.WAITING and i["account"] == account["id"]
                          for i in self.queue.items)
            self._tg("uploaded", f"✅ {account['name']}: залит клип «{item['title']}»"
                                 f"{chr(10) + url if url else ''}{chr(10)}В очереди канала ещё: {waiting}")
        if item and self.isHidden():
            self.tray.showMessage("ClipStudio", message)

    def _upload_failed(self, item, account, message, need_login):
        if item:
            item.update(status=publish_queue.ERROR, error=message)
            self.queue.save()
            self.uploading_id = None
            self._refresh_queue()
        self._log(f"«{account['name']}»: ошибка — {message}")
        if item:
            self._tg("login" if need_login else "failed",
                     f"{'🔑' if need_login else '⚠️'} {account['name']}: заливка не удалась — {message[:500]}"
                     + (f"{chr(10)}Открой ClipStudio → Заливка → «Войти»." if need_login else ""))
        if self.isHidden():
            self.tray.showMessage("ClipStudio", f"Заливка на «{account['name']}» не удалась", QSystemTrayIcon.Warning)
        elif need_login or not item:
            QMessageBox.warning(self, account["name"], message)

    def _log(self, text):
        self.log_view.appendPlainText(f"{datetime.now():%H:%M}  {text}")

    def _tg(self, event, text):
        notify.send(self.cfg, event, text, self.tg_error.emit)

    # ── window / tray ──
    def _show_from_tray(self):
        self.showNormal()
        self.activateWindow()

    def _quit(self):
        self._quitting = True
        self.close()

    def closeEvent(self, event):
        if self._busy():
            self.statusBar().showMessage("Дождись окончания анализа или рендера перед закрытием.")
            event.ignore()
            return
        if not self._quitting and self.cfg["tray"] and QSystemTrayIcon.isSystemTrayAvailable():
            event.ignore()
            self.hide()
            self.tray.show()
            if not getattr(self, "_tray_hint_shown", False):
                self.tray.showMessage("ClipStudio работает в трее",
                                      "Заливки продолжатся по расписанию. Выход — правой кнопкой по значку.")
                self._tray_hint_shown = True
            return
        if self.browser_worker and self.browser_worker.isRunning():
            if QMessageBox.question(self, "Идёт заливка", "Сейчас идёт заливка или вход в аккаунт. Всё равно выйти?\n"
                                    "Прерванная заливка повторится при следующем запуске.") != QMessageBox.Yes:
                self._quitting = False
                event.ignore()
                return
        # A thread still running while its object is destroyed would crash the program.
        for thread in [self.stats_worker, getattr(self, "thumb_worker", None), *self._tasks]:
            if thread and thread.isRunning() and not thread.wait(5000):
                thread.terminate()
                thread.wait(1000)
        self.tray.hide()
        self.work.cleanup()
        event.accept()
        QApplication.instance().quit()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("ClipStudio")
    app.setQuitOnLastWindowClosed(False)  # the tray keeps the app alive
    win = Main()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
