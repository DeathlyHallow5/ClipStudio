import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import splitscreen
FFMPEG = shutil.which("ffmpeg") or "ffmpeg"
# Colour looks; "Прогресс-бар" adds a red line at the bottom instead.
TEMPLATES = {
    "Чистый": "",
    "Контраст": "eq=contrast=1.12:saturation=1.15",
    "Тёплый": "colorbalance=rs=.08:gs=.03:bs=-.05",
    "Ч/Б": "hue=s=0",
    "Прогресс-бар": "",
}


def _whole_ranges(points, duration):
    """Time ranges where the plan says "show the whole picture" (x is None)."""
    ranges = []
    for i, (t, x) in enumerate(points):
        if x is None:
            end = points[i + 1][0] if i + 1 < len(points) else duration + 1
            ranges.append((t, end))
    return ranges


def _filter(duration, fps, template, subs_path, crop=None, podcast=None):
    """crop: (scaled width, [(t, x)]) — follow the speaker; x None = the whole
    picture on a blurred background; crop None — plain centre.
    podcast: a splitscreen.plan, used instead of crop."""
    if podcast:
        parts = [splitscreen.graph(podcast)]
    elif crop:
        scaled, points = crop
        first = next((x for _, x in points if x is not None), (scaled - 1080) // 2)
        # Scale to full height, then move the 1080 px window with timed commands.
        moving = f"scale={scaled}:1920,sendcmd=f=reframe.cmd,crop=1080:1920:{first}:0"
        whole = _whole_ranges(points, duration)
        if whole:
            # Wide shots: the whole frame across the width over a blurred copy,
            # laid over the moving window only during those shots.
            when = "+".join(f"between(t,{a:.3f},{b - .001:.3f})" for a, b in whole)
            parts = [f"split[c][w];[c]{moving}[cv];[w]split[w1][w2];"
                     f"[w1]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,boxblur=12:2,"
                     f"scale=1080:1920,eq=brightness=-.08[bg];[w2]scale=1080:-2[fg];"
                     f"[bg][fg]overlay=(W-w)/2:(H-h)/2[whole];[cv][whole]overlay=0:0:enable='{when}'"]
        else:
            parts = [moving]
    else:
        parts = ["scale=1080:1920:force_original_aspect_ratio=increase", "crop=1080:1920"]
    parts += ["setsar=1", f"fps={fps}"]
    if TEMPLATES.get(template):
        parts.append(TEMPLATES[template])
    if subs_path and os.path.exists(subs_path):
        if Path(subs_path).suffix == ".ass":
            parts.append("ass=captions.ass")
        else:
            parts.append("subtitles=captions.vtt:force_style='Fontsize=13,Outline=1,Shadow=0,MarginV=35'")
    graph = ",".join(parts)
    if template == "Прогресс-бар":
        graph += (f"[base];color=c=red:s=1080x12:r={fps}[bar];"
                  f"[base][bar]overlay=x='-w+w*min(t/{duration:.3f},1)':y=H-h:shortest=1")
    return graph


def make_clip(src, dst, start, duration, fps=30, template="Чистый", subs=None, crop=None, crf=20,
              podcast=None):
    vf = _filter(duration, fps, template, subs, crop, podcast)
    src, dst = str(Path(src).resolve()), str(Path(dst).resolve())
    cmd = [
        FFMPEG, "-y", "-ss", f"{start:.3f}", "-i", src, "-t", f"{duration:.3f}",
        "-vf", vf, "-r", str(fps),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf),
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
        "-movflags", "+faststart", dst,
    ]
    with tempfile.TemporaryDirectory() as work:
        if subs and os.path.isfile(subs):
            shutil.copyfile(subs, Path(work) / ('captions' + Path(subs).suffix))
        if crop and not podcast:
            with open(Path(work) / "reframe.cmd", "w", encoding="utf-8") as f:
                for t, x in crop[1]:
                    if x is not None:  # during "whole picture" shots the window just stays
                        f.write(f"{t:.3f} crop x {x};\n")
        result = subprocess.run(cmd, cwd=work, capture_output=True, text=True, errors="replace",
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if result.returncode:
            raise RuntimeError(result.stderr[-1800:])
    if os.path.getsize(dst) < 20000:  # e.g. a start past the end of the video: ffmpeg still "succeeds"
        os.remove(dst)
        raise RuntimeError("в этом месте видео нет кадров")
    return dst


def burn(src, dst, subs=None, colour=""):
    """Put captions (.ass) and an optional colour look on a finished clip
    (the clean copy kept for channels with their own style). Sound is copied."""
    parts = [TEMPLATES[colour]] if TEMPLATES.get(colour) else []
    if subs and os.path.isfile(subs):
        parts.append("ass=captions.ass")
    src, dst = str(Path(src).resolve()), str(Path(dst).resolve())
    if not parts:
        shutil.copyfile(src, dst)
        return dst
    cmd = [FFMPEG, "-y", "-i", src, "-vf", ",".join(parts), "-c:v", "libx264", "-preset", "veryfast",
           "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", dst]
    with tempfile.TemporaryDirectory() as work:
        if subs and os.path.isfile(subs):
            shutil.copyfile(subs, Path(work) / "captions.ass")
        result = subprocess.run(cmd, cwd=work, capture_output=True, text=True, errors="replace",
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if result.returncode:
            raise RuntimeError(result.stderr[-1800:])
    return dst
