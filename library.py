import hashlib
import json
import os
import subprocess
from pathlib import Path

THUMB_DIR = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "ClipStudio" / "thumbs"
TITLES = "titles.json"  # written by the render next to the clips: {file name: {title, tags}}


def list_clips(folder):
    root = Path(folder)
    clips = set()
    for pattern in ('*.mp4', 'clips-*/*.mp4', 'Project-*/clip_*.mp4'):
        clips.update(p for p in root.glob(pattern) if p.is_file() and not p.name.endswith('.tmp.mp4'))
    return sorted(map(str, clips), key=lambda name: Path(name).stat().st_mtime, reverse=True)


def save_titles(folder, titles):
    path = Path(folder) / TITLES
    path.write_text(json.dumps(titles, ensure_ascii=False, indent=1), encoding="utf-8")


def meta_for(clip):
    """{'title', 'tags'} saved by the render for this clip (title = its file
    name and no tags for clips made before titles were saved)."""
    clip = Path(clip)
    meta = {"title": clip.stem, "tags": []}
    try:
        saved = json.loads((clip.parent / TITLES).read_text(encoding="utf-8")).get(clip.name)
    except (OSError, ValueError):
        saved = None
    if isinstance(saved, str):
        meta["title"] = saved or clip.stem
    elif isinstance(saved, dict):
        meta.update({k: v for k, v in saved.items() if v})
    return meta


def title_for(clip):
    """Title the clip was made with (first words of its speech), else its file name."""
    return meta_for(clip)["title"]


def thumbnail(clip):
    """Path of a small preview frame (cached), or None if it cannot be made."""
    clip = Path(clip)
    try:
        stamp = f"{clip.resolve()}|{clip.stat().st_mtime_ns}"
    except OSError:
        return None
    out = THUMB_DIR / (hashlib.sha1(stamp.encode()).hexdigest()[:16] + ".jpg")
    if out.is_file():
        return str(out)
    THUMB_DIR.mkdir(parents=True, exist_ok=True)
    for at in ("1", "0"):
        try:
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", at, "-i", str(clip), "-frames:v", "1",
                            "-vf", "scale=270:-2", str(out)], capture_output=True, timeout=30,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.SubprocessError):
            return None
        if out.is_file():
            return str(out)
    return None
