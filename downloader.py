import json
import subprocess
import time
from pathlib import Path

import yt_dlp

import ai
import twitch
import whisper_engine
from selection import select, split
from subtitles import parse_vtt, _fmt

# YouTube now needs a JavaScript runtime to give all formats: allow Deno and
# Node.js (whichever is installed; Node often is).
JS_RUNTIMES = {'deno': {}, 'node': {}}


def fetch_range(info,path,start,end):
    streams=info.get('requested_formats') or [info]
    vid=next(s for s in streams if s.get('vcodec')!='none')
    aud=next(s for s in streams if s.get('acodec')!='none')
    inputs=[vid] if aud is vid else [vid,aud]
    # YouTube links become valid only a few seconds after they are given out
    # ('available_at'); asking earlier is answered with 403 Forbidden.
    ready=max(s.get('available_at') or 0 for s in inputs)
    if ready>time.time():
        time.sleep(ready-time.time()+1)
    for attempt in range(3):
        result=_fetch(info,inputs,path,start,end)
        if not result.returncode or b'403' not in result.stderr:
            break
        time.sleep(5*(attempt+1))  # the link may still be warming up
    if result.returncode:
        raise RuntimeError("Источник не отдал выбранный фрагмент. Попробуй ещё раз или локальный файл.\n" +
                           result.stderr.decode(errors="replace")[-300:])


def _fetch(info,inputs,path,start,end):
    cmd=['ffmpeg','-loglevel','error','-y','-nostdin']
    for stream in inputs:
        headers=dict(info.get('http_headers') or {})
        headers.update(stream.get('http_headers') or {})
        if headers:
            cmd+=['-headers',''.join(f'{k}: {v}\r\n' for k,v in headers.items())]
        cmd+=['-ss',str(start),'-i',stream['url']]
    # This file is only an intermediate: the clip is encoded again in clipper.
    # Keep it near-lossless (CRF 10, FLAC audio) so quality is lost only once.
    return subprocess.run(cmd+['-t',str(end-start),'-map','0:v:0','-map',f'{len(inputs)-1}:a:0',
                               '-c:v','libx264','-preset','ultrafast','-crf','10',
                               '-c:a','flac',str(path)], capture_output=True)


def _matching(keys, lang):
    """Track keys for a language: 'en' matches 'en', 'en-US', 'en-GB'…"""
    return [k for k in keys if k == lang or k.split('-')[0] == lang]


def subtitle_candidates(info):
    """Subtitle tracks to try, best first, as (language key, is automatic).

    Human-made subtitles are always preferred. Automatic captions are taken
    only in the original language: YouTube also offers machine translations
    of them into every language (e.g. 'ru' for an English video), and those
    have poor text and timing.
    """
    orig = (info.get('language') or '').split('-')[0] or None
    manual = [k for k in (info.get('subtitles') or {}) if k != 'live_chat']
    auto = list(info.get('automatic_captions') or {})
    result = []
    for lang in (orig, 'ru', 'en'):
        if lang:
            result += [(k, False) for k in _matching(manual, lang)]
    originals = [k for k in auto if k.endswith('-orig')]
    if orig:
        originals = [k for k in originals if k.split('-')[0] == orig] + _matching(
            [k for k in auto if not k.endswith('-orig')], orig)
    result += [(k, True) for k in originals]
    seen = set()
    return [c for c in result if not (c in seen or seen.add(c))]


def _mark_total(clips, total):
    """The video's length goes with the clips: the editing timeline draws them in place."""
    for clip in clips:
        clip["total"] = total


def analyze(source, count, length, lead, work, report, device='auto', mode='best', context=0,
            ai_settings=None):
    """mode: 'best' finds the best moments, 'split' cuts the whole video into parts.
    context: up to how many seconds of lead-up may be added before a moment.
    ai_settings: ai.settings() to let the AI choose; when it cannot be used the
    rules in selection.py do the work and the returned method says why."""
    name = Path(source).stem
    remote = source.startswith(('https://', 'http://'))
    heat = []
    track = None
    options = {'quiet': True, 'noplaylist': True, 'format': 'bv*[height<=1080]+ba/b', 'js_runtimes': JS_RUNTIMES}
    if remote:
        report('Читаю сведения о видео…')
        with yt_dlp.YoutubeDL(options) as dl:
            info = dl.extract_info(source, download=False)
        if info.get('is_live'):
            raise ValueError('Это идущий сейчас эфир. Дождись конца стрима и вставь ссылку на его запись '
                             '(twitch.tv/videos/…).')
        total = float(info.get('duration') or 0)
        name = info.get('title') or ''
        heat = info.get('heatmap') or []
        if mode == 'best' and not heat and twitch.vod_id(info):
            report('Читаю чат Twitch, чтобы найти самые бурные моменты…')
            heat = twitch.chat_heatmap(info, report)
        for n, (lang, automatic) in enumerate(subtitle_candidates(info)):
            sub_dir = work / f'subs{n}'
            try:
                opts = dict(options, skip_download=True, writesubtitles=not automatic,
                            writeautomaticsub=automatic, subtitleslangs=[lang], subtitlesformat='vtt',
                            outtmpl=str(sub_dir/'source.%(ext)s'))
                with yt_dlp.YoutubeDL(opts) as dl:
                    dl.download([source])
                track = next(sub_dir.glob('*.vtt'))
                break
            except (yt_dlp.utils.DownloadError, StopIteration):
                continue
    else:
        path = Path(source)
        if not path.is_file():
            raise ValueError('Выбери существующий файл или вставь ссылку на видео.')
        total = float(subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries',
                      'format=duration', '-of', 'csv=p=0', str(path)]))
        track = next((p for p in (path.with_suffix('.vtt'), path.with_suffix('.ru.vtt'),
                                  path.with_suffix('.en.vtt')) if p.is_file()), None)
    if total <= 0:
        raise ValueError('Не удалось определить длительность видео.')
    rows = parse_vtt(track) if track else []
    if not rows:
        audio = source
        if remote:
            report('Загружаю звук для распознавания…')
            with yt_dlp.YoutubeDL(dict(options, format='bestaudio/best', concurrent_fragment_downloads=8,
                                    outtmpl=str(work/'audio.%(ext)s'))) as dl:
                audio = dl.prepare_filename(dl.extract_info(source, download=True))
        report('Готовлю Whisper base. При первом запуске загружается модель…')
        model, where = whisper_engine.load('base', device)
        segments, _ = model.transcribe(str(audio), beam_size=1, vad_filter=True)
        for seg in segments:
            rows.append((seg.start, seg.end, seg.text.strip()))
            report(f'Распознавание речи на {where} · {min(100, round(seg.end/total*100))}%')
        track = work/'transcript.vtt'
        with track.open('w', encoding='utf-8') as f:
            f.write('WEBVTT\n\n')
            for a,b,t in rows:
                f.write(f'{_fmt(a)} --> {_fmt(b)}\n{t}\n\n')
    if mode == 'split':
        clips = split(rows, total, length)
        method = 'нарезка на части по границам фраз' if rows else 'нарезка на равные части (речи нет)'
        if ai_settings and rows:
            try:
                ai.name_parts(ai_settings, clips, name, report)
                method += ', заголовки от ИИ'
            except ai.AIError as exc:
                method += f'. Заголовки без ИИ ({exc})'
        _mark_total(clips, total)
        return clips, str(track), method
    why = ''
    if ai_settings and rows:
        try:
            low = min(max(10, length * .35), length * .65)
            clips = ai.pick(ai_settings, rows, heat, total, count, low, length, name, report)
            if clips:
                _mark_total(clips, total)
                return clips, str(track), 'ИИ · ' + ai.model(ai_settings)
            why = 'ИИ не нашёл сильных моментов'
        except ai.AIError as exc:
            why = f'ИИ не сработал: {exc}'
    mode, clips = select(rows, heat, total, count, lead, min(length*.65, total), length, context)
    if remote and twitch.is_twitch(source) and mode == 'Повторные просмотры':
        mode = 'Активность чата Twitch'
    if not clips:
        raise ValueError('В записи не нашлось речи или пиков просмотров для подбора клипов.')
    _mark_total(clips, total)
    return clips, str(track), mode + (f' ({why})' if why else '')


def resolve_stream(source):
    with yt_dlp.YoutubeDL({'quiet': True, 'noplaylist': True, 'format': 'bv*[height<=1080]+ba/b',
                           'js_runtimes': JS_RUNTIMES}) as dl:
        return dl.extract_info(source, download=False)
