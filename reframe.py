"""Vertical framing that follows the person who is speaking.

The 9:16 window is cut out of a wide video. Instead of always taking the
centre we look at what the camera shows:

* Camera cuts are found frame-exactly (a sudden change of the picture).
  Interviews and podcasts are usually edited from several cameras, so the
  decision is made separately inside every camera shot and the window
  jumps exactly on the cut, never a moment later.
* Inside a shot we look for faces several times a second (a quick search
  first, a finer one for small or turned faces) and group them into people
  by where they sit.
  - one person (close-up): the window stays on them;
  - two or more in the same shot (wide shot, one camera on a couch): the
    window shows the one whose mouth moves, switching with a cut no more
    often than every 2 seconds;
  - wide shot (small faces) or nobody (landscape, b-roll): the whole
    picture across the width, with a blurred copy filling top and bottom —
    a 9:16 window would show an empty chair between two people.
  If no faces are found anywhere in the clip, the plain centre crop is used.

plan() returns a list of (time in the clip, face centre as a share of the
source width); clipper turns it into crop positions.
"""
import statistics
from pathlib import Path

# YuNet face finder (MIT, models/LICENSE-yunet.txt). It finds small and turned
# faces the older Haar cascades miss; those stay as a fallback.
YUNET = str(Path(__file__).resolve().parent / "models" / "face_detection_yunet_2023mar.onnx")

SAMPLE_FPS = 4
QUICK_WIDTH, FINE_WIDTH = 480, 960
MIN_SHOT = 2.0       # seconds the speaker framing is held at least inside a camera shot
SWITCH_AFTER = 0.8   # the other person must clearly talk this long before we switch
TRACK_DISTANCE = .1  # same person if the face moved less than this (share of width)
WIDE_FACE = .042     # faces narrower than this share of the width = wide shot (show it whole);
                     # measured with YuNet: wide interview shots 2–4%, close-ups 9–13%
CUT_JUMP = 20       # picture change (0–255) between neighbouring frames that means a camera cut


def face_finder(cv2, width, height):
    """YuNet for pictures of this size, or None when it cannot be used. The
    model is passed as bytes: OpenCV cannot open a path with Russian letters."""
    try:
        import numpy as np
        data = np.frombuffer(Path(YUNET).read_bytes(), np.uint8)
        return cv2.FaceDetectorYN.create("onnx", data, np.empty(0, np.uint8), (width, height), .7, .3, 50)
    except Exception:
        return None


def _boxes(cv2, finder, small, gray, width, min_share, neighbours):
    """Face rectangles (x, y, w, h) in the small picture."""
    h = small.shape[0]
    if not isinstance(finder, tuple):
        found = finder.detect(small)[1]
        boxes = []
        for f in found if found is not None else []:
            x, y = max(0, int(f[0])), max(0, int(f[1]))
            fw, fh = min(width - x, int(f[2])), min(h - y, int(f[3]))
            if fw >= width * min_share * .6 and fh > 4:  # its boxes are tighter than the cascades'
                boxes.append((x, y, fw, fh))
        return boxes
    frontal, alt, profile = finder
    m = max(12, int(width * min_share))
    found = list(frontal.detectMultiScale(gray, 1.1, neighbours, minSize=(m, m)))
    if not found:
        found = list(alt.detectMultiScale(gray, 1.1, neighbours, minSize=(m, m)))
    if not found:  # people often talk half-turned
        found = list(profile.detectMultiScale(gray, 1.1, neighbours, minSize=(m, m)))
        found += [(width - x - fw, y, fw, fh) for x, y, fw, fh in
                  profile.detectMultiScale(cv2.flip(gray, 1), 1.1, neighbours, minSize=(m, m))]
    return found


def _faces(cv2, finders, frame, width, min_share, neighbours, previous=None):
    """Faces in a frame. previous: {width: grey frame of the previous sample},
    used to measure how much each face area really changes ('motion')."""
    h, w = frame.shape[:2]
    small = cv2.resize(frame, (width, int(h * width / w)), interpolation=cv2.INTER_AREA)
    gray = cv2.equalizeHist(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY))
    before = (previous or {}).get(width)
    if previous is not None:
        previous[width] = gray
    result = []
    for x, y, fw, fh in _boxes(cv2, finders[width], small, gray, width, min_share, neighbours):
        mouth = gray[y + int(fh * .62):y + fh, x + int(fw * .2):x + int(fw * .8)]
        face = {"cx": (x + fw / 2) / width, "size": fw / width,
                "mouth": cv2.resize(mouth, (24, 12)).astype("float32") if mouth.size else None}
        if before is not None and before.shape == gray.shape:
            # Same place of the picture, previous sample: a living face blinks,
            # breathes and moves; a portrait on the wall only has noise.
            now = gray[y:y + fh, x:x + fw].astype("float32")
            face["motion"] = float(abs(now - before[y:y + fh, x:x + fw].astype("float32")).mean())
        result.append(face)
    return result


def _detect(media, start, duration):
    """([(t, [faces])], (width, height), [cut times]) for the clip."""
    import cv2
    cap = cv2.VideoCapture(str(media))
    if not cap.isOpened():
        return None, None, []
    width, height = cap.get(cv2.CAP_PROP_FRAME_WIDTH), cap.get(cv2.CAP_PROP_FRAME_HEIGHT)
    fps = cap.get(cv2.CAP_PROP_FPS) or 25
    if not width or not height:
        return None, None, []
    if start > 0:
        cap.set(cv2.CAP_PROP_POS_MSEC, start * 1000)
    finders = {}
    for size in (QUICK_WIDTH, FINE_WIDTH):
        finders[size] = face_finder(cv2, size, int(height * size / width)) or tuple(
            cv2.CascadeClassifier(cv2.data.haarcascades + name) for name in (
                "haarcascade_frontalface_default.xml", "haarcascade_frontalface_alt2.xml",
                "haarcascade_profileface.xml"))
    step = max(1, round(fps / SAMPLE_FPS))
    samples, cuts, previous, recent, grays = [], [], None, [], {}
    fine_misses = 0
    for n in range(int(duration * fps)):
        ok, frame = cap.read()
        if not ok:
            break
        t = n / fps
        # Camera cut: a tiny grey copy of the picture changes abruptly. Inside
        # a shot neighbouring frames differ by < 5 (of 255), on a cut by 25+.
        tiny = cv2.cvtColor(cv2.resize(frame, (32, 18), interpolation=cv2.INTER_AREA),
                            cv2.COLOR_BGR2GRAY).astype("float32")
        if previous is not None:
            diff = float(abs(tiny - previous).mean())
            usual = statistics.median(recent) if recent else 1.0
            if diff > max(CUT_JUMP, 8 * usual):
                if cuts and t - cuts[-1] < .4:  # a dissolve: several jumps make one cut
                    pass
                else:
                    cuts.append(t)
            recent = (recent + [diff])[-round(fps):]
        previous = tiny
        if cuts and cuts[-1] == t:
            fine_misses = 0  # new camera shot: worth looking closely again
        if n % step == 0 or (cuts and cuts[-1] == t):  # always look right after a cut
            faces = _faces(cv2, finders, frame, QUICK_WIDTH, .05, 5, grays)
            if not faces and fine_misses < 2:  # small (wide shot) or turned faces: look closer
                faces = _faces(cv2, finders, frame, FINE_WIDTH, .02, 4, grays)
                fine_misses = 0 if faces else fine_misses + 1
            samples.append((t, faces))
    cap.release()
    return samples, (width, height), cuts


def _tracks(samples, min_share=.2):
    """Group faces into people by position. Returns per person a list of
    (sample index, cx, mouth activity)."""
    tracks = []  # each: {"cx": last cx, "points": [...], "mouth": last mouth}
    for k, (_, faces) in enumerate(samples):
        free = list(range(len(tracks)))
        for face in sorted(faces, key=lambda f: -f["size"]):
            best = min(free, key=lambda i: abs(tracks[i]["cx"] - face["cx"]), default=None)
            if best is None or abs(tracks[best]["cx"] - face["cx"]) > TRACK_DISTANCE:
                tracks.append({"cx": face["cx"], "points": [], "mouth": None})
                best = len(tracks) - 1
            else:
                free.remove(best)
            track = tracks[best]
            if "act" in face:  # given directly (tests)
                activity = face["act"]
            elif face.get("mouth") is not None and track["mouth"] is not None:
                activity = float(abs(face["mouth"] - track["mouth"]).mean())
            else:
                activity = 0.0
            track["mouth"] = face.get("mouth")
            track["cx"] = face["cx"]
            track["points"].append((k, face["cx"], activity))
    # Faces seen only now and then are false detections (posters, hands…).
    need = max(2, min_share * len(samples)) if len(samples) > 3 else 1
    return [t["points"] for t in tracks if len(t["points"]) >= need]


STILL_MOTION = .5    # face area changing less than this between samples = portrait, not a person


def _still_picture(points, samples):
    """A face whose area of the picture does not change at all is a portrait
    or poster in the background. Measured on the interview: a portrait
    0.2–0.3, the stillest listening person 0.75+, a speaking one 7–30."""
    cx = statistics.median(c for _, c, _ in points)
    motion = [f["motion"] for _, faces in samples for f in faces
              if "motion" in f and abs(f["cx"] - cx) < .02]
    return len(motion) >= 4 and statistics.median(motion) < STILL_MOTION


def _plan_shot(samples, previous_x, whole=True):
    """Framing inside one camera shot: [(t, x)]; x None = show the whole
    picture (wide shot or no people: a 9:16 window would cut the scene)."""
    times = [t for t, _ in samples]
    people = [p for p in _tracks(samples) if not _still_picture(p, samples)]
    centres = [statistics.median(cx for _, cx, _ in p) for p in people]
    sizes = [f["size"] for _, faces in samples for f in faces if any(abs(f["cx"] - c) < .03 for c in centres)]
    if not people:
        return [(times[0], None if whole else .5)]
    if whole and (not sizes or statistics.median(sizes) < WIDE_FACE):
        return [(times[0], None)]
    if len(people) == 1:
        return [(times[0], statistics.median(cx for _, cx, _ in people[0]))]
    n = len(samples)
    window = max(1, SAMPLE_FPS)  # one second
    activity = []
    for points in people:
        raw = [0.0] * n
        for k, _, act in points:
            raw[k] = act
        activity.append([sum(raw[max(0, k - window + 1):k + 1]) / window for k in range(n)])
    first = [sum(a[:window * 2]) for a in activity]
    current = max(range(len(people)), key=lambda p: first[p])
    if max(first) - sorted(first)[-2] < 1 and previous_x is not None:
        # Nobody clearly talks yet: stay with whoever is nearest to the last framing.
        current = min(range(len(people)), key=lambda p: abs(statistics.median(
            cx for _, cx, _ in people[p]) - previous_x))
    shots, shot_start, louder_since = [(0, current)], 0, None
    for k in range(n):
        other = max(range(len(people)), key=lambda p: activity[p][k])
        louder = other != current and activity[other][k] > activity[current][k] * 1.3 + .5
        louder_since = (louder_since if louder_since is not None else k) if louder else None
        if (louder and times[k] - times[louder_since] >= SWITCH_AFTER
                and times[k] - times[shot_start] >= MIN_SHOT):
            # Cut back to when they started talking (activity is averaged
            # over a second, so it rises about half a second late).
            cut = max(0, louder_since - window // 2)
            while cut < k and times[cut] - times[shot_start] < MIN_SHOT:
                cut += 1
            current, shot_start, louder_since = other, cut, None
            shots.append((cut, current))
    plan = []
    for i, (k, person) in enumerate(shots):
        end = shots[i + 1][0] if i + 1 < len(shots) else n
        xs = [cx for j, cx, _ in people[person] if k <= j < end] or [cx for _, cx, _ in people[person]]
        plan.append((times[k], statistics.median(xs)))
    return plan


def plan_from_samples(samples, cuts=(), whole=True):
    """[(t, x)] for the whole clip. `cuts` are camera cut times; the framing
    is decided separately for every camera shot and changes exactly on cuts."""
    if not samples:
        return []
    bounds = [0.0] + sorted(c for c in cuts if c > 0) + [float("inf")]
    plan, previous_x = [], None
    for a, b in zip(bounds, bounds[1:]):
        shot = [(t, f) for t, f in samples if a <= t < b]
        if not shot:
            continue
        for k, (t, x) in enumerate(_plan_shot(shot, previous_x, whole)):
            t = a if k == 0 else t  # the first framing of a shot starts exactly on the cut
            last = plan[-1][1] if plan else "start"
            if last == "start" or (x is None) != (last is None) or (x is not None and abs(last - x) > .01):
                plan.append((t, x))
            if x is not None:
                previous_x = x
    if plan:
        plan[0] = (0.0, plan[0][1])
    if all(x is None or abs(x - .5) < .01 for _, x in plan):
        return []  # no faces anywhere: plain centre crop, as before
    return plan


def plan(media, start, duration, whole=True):
    """((width, height), [(t, face centre share)]) or (None, []) when unknown.
    whole=False: never show the whole picture, always a 9:16 window."""
    try:
        samples, size, cuts = _detect(media, start, duration)
    except Exception:
        return None, []
    if not samples:
        return None, []
    return size, plan_from_samples(samples, cuts, whole)


def crop_positions(size, plan, out_w=1080, out_h=1920):
    """Scaled width and crop x (pixels) for each plan point (None = whole
    picture), or None when the source is not wider than 9:16."""
    width, height = size
    scaled = int(round(width * out_h / height / 2)) * 2
    if scaled <= out_w + 8 or not plan:
        return None
    return scaled, [(t, None if cx is None else max(0, min(scaled - out_w, round(cx * scaled - out_w / 2))))
                    for t, cx in plan]
