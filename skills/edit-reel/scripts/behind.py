"""The 'behind me' style: the person cut out, a new background, words that appear as they are said, the big word
behind the head. Runs in the 'face' env (numpy, OpenCV, Pillow, MediaPipe).

  behind.py <job.json>        the job is written by `reel.py behind render`

Everything is placed from where the head really is, frame by frame, inside Instagram's safe area: nothing under
240 px from the top, below 1536 px, or past 960 px on the right. The big word dips only a little behind the hair so
it stays readable. Look at the preview sheet before rendering: a person is the only judge of readability.
"""
import json
import subprocess
import sys
from multiprocessing import Pool
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))  # -I leaves the scripts folder off the path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

W, H, FPS = 1080, 1920, 30
SAFE_TOP, SAFE_BOTTOM, SAFE_LEFT, SAFE_RIGHT = 240, 1536, 60, 960
CENTRE = (SAFE_LEFT + SAFE_RIGHT) // 2
BIG_CAP = 290        # tallest big letters, px
BITE = 0.08          # how much of the big letters the hair may cover (more and an E reads as an F)
SMALL = 122          # small line size
GAP = 108            # small line to the top of the big word: room for tails (y, g) while it slides into place
LOWER = 140          # caption size
MAX_DROP = 430
MIN_ROOM = 150       # less than this above the head and a word behind it would simply disappear
G = {}


def read(path, flags=cv2.IMREAD_COLOR):
    """cv2.imread cannot open paths with accents on Windows (C:\\Users\\José): read the bytes ourselves."""
    return cv2.imdecode(np.fromfile(str(path), np.uint8), flags)


# ---------- text ----------
def stamp(text, font_file, size, rgb_hex, halo=True):
    """One word as premultiplied BGR + alpha, with an optional tight dark halo, and its optical metrics."""
    font = ImageFont.truetype(font_file, size)
    x0, y0, x1, y1 = font.getbbox(text)
    m = 40
    letters = Image.new("L", (max(x1 - x0, 1) + 2 * m, max(y1 - y0, 1) + 2 * m), 0)
    ImageDraw.Draw(letters).text((m - x0, m - y0), text, font=font, fill=255)
    a = np.asarray(letters, np.float32) / 255
    alpha = a
    if halo:
        glow = np.asarray(letters.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.GaussianBlur(9)), np.float32) / 255
        alpha = a + np.clip(glow * 1.05, 0, .8) * (1 - a)
    bgr = np.array([int(rgb_hex[i:i + 2], 16) for i in (4, 2, 0)], np.float32) / 255
    cap = font.getbbox("H")
    return {"rgb": bgr * a[..., None], "a": alpha, "cx": m - x0 + font.getlength(text) / 2,
            "cy": m - y0 + (cap[1] + cap[3]) / 2, "w": font.getlength(text), "cap": cap[3] - cap[1]}


def paste(canvas, s, x, y, opacity=1.0, scale=1.0, blur=0.0):
    rgb, a = s["rgb"], s["a"]
    if blur > .3:
        rgb, a = cv2.GaussianBlur(rgb, (0, 0), blur), cv2.GaussianBlur(a, (0, 0), blur)
    h, w = a.shape
    left, top = x - s["cx"] * scale, y - s["cy"] * scale
    x0, y0 = max(int(left) - 2, 0), max(int(top) - 2, 0)
    x1, y1 = min(int(left + w * scale) + 3, W), min(int(top + h * scale) + 3, H)
    if x1 <= x0 or y1 <= y0:
        return
    m = np.float32([[scale, 0, left - x0], [0, scale, top - y0]])
    rgb = cv2.warpAffine(rgb, m, (x1 - x0, y1 - y0))
    a = cv2.warpAffine(a, m, (x1 - x0, y1 - y0))
    roi = canvas[y0:y1, x0:x1]
    roi *= (1 - a * opacity)[..., None]
    roi += rgb * opacity


def line(items, font_file, size, color, accent, width=SAFE_RIGHT - SAFE_LEFT, halo=True):
    """[[text, time], ...] -> [(stamp, x offset from the centre, time)], shrunk to fit the safe width.
    A word written *like this* takes the accent colour."""
    while True:
        stamps = [stamp(t.strip("*"), font_file, size, accent if t.startswith("*") and t.endswith("*") else color,
                        halo) for t, _ in items]
        gap = size * .2
        total = sum(s["w"] for s in stamps) + gap * (len(stamps) - 1)
        if total <= width or size <= 60:
            break
        size = int(size * width / total) - 1
    x, out = -total / 2, []
    for s, (_, when) in zip(stamps, items):
        out.append((s, x + s["w"] / 2, when))
        x += s["w"] + gap
    return out, total


def big_stamp(item, font_file, color, room, halo=True):
    """The big word as tall as it fits: BIG_CAP, the safe width, and the room above the head."""
    cap = ImageFont.truetype(font_file, 400).getbbox("H")
    per_px = (cap[3] - cap[1]) / 400
    size = int(min(BIG_CAP, max(room, 110)) / per_px)
    size = min(size, int(size * (SAFE_RIGHT - SAFE_LEFT) / max(ImageFont.truetype(font_file, size).getlength(item[0]), 1)))
    word = stamp(item[0], font_file, size, color, halo)
    font = ImageFont.truetype(font_file, size)
    # Each letter on its own, at its place in the word, so the word can build up letter by letter.
    word["letters"] = [(stamp(ch, font_file, size, color, halo),
                        font.getlength(item[0][:k + 1]) - font.getlength(ch) / 2 - word["w"] / 2)
                       for k, ch in enumerate(item[0]) if ch.strip()]
    return word


def label(width, rgb_hex, height=SMALL + 50):
    """A flat rounded box behind a caption, for when the words cross both the person and a pale background."""
    box = Image.new("L", (int(width) + 76, height), 0)
    ImageDraw.Draw(box).rounded_rectangle((0, 0, box.width - 1, height - 1), radius=34, fill=255)
    a = np.asarray(box, np.float32) / 255
    bgr = np.array([int(rgb_hex[i:i + 2], 16) for i in (4, 2, 0)], np.float32) / 255
    return {"rgb": bgr * a[..., None], "a": a, "cx": box.width / 2, "cy": height / 2}


def ease(x):
    x = min(max(x, 0.0), 1.0)
    return 1 - (1 - x) ** 3


def show(canvas, s, x, y, t, when):
    if t < when - 1e-3:
        return
    p = ease((t - when) / .17 + (1 if when == 0 else .2))
    paste(canvas, s, x, y + (1 - p) * 34, opacity=p, scale=.92 + .08 * p, blur=(1 - p) * 6)


def rise(canvas, s, x, y, age):
    """One letter coming up into place, `age` seconds after its turn."""
    if age < -1e-3:
        return
    p = ease(age / .28 + .1)
    paste(canvas, s, x, y + (1 - p) * 90, opacity=p, blur=(1 - p) * 9)


# ---------- analysis ----------
def head_track(mattes, faces):
    """Per frame: x and top of the head, and the chin. Takes (cuts) are found so smoothing never crosses one."""
    raw, area, last = [], [], None
    for i, path in enumerate(mattes):
        m = read(str(path), 0)
        if m is None:
            sys.exit(f"error: cannot read the matte {path}")
        solid = m > 128
        area.append(solid.sum())
        face = faces[i]
        if face is not None:
            x0, y0, x1, y1 = face
            span = (x1 - x0) * .75
            lo, hi = max(int((x0 + x1) / 2 - span), 0), min(int((x0 + x1) / 2 + span), W)
        else:
            lo, hi = 0, W
        band = solid[:, lo:hi]
        rows = np.flatnonzero(band.sum(1) > 12)
        if len(rows) == 0:
            raw.append(last)
            continue
        top = int(rows[0])
        xs = np.nonzero(band[top:top + 170])[1]
        x = float((x0 + x1) / 2) if face is not None else float(np.median(xs) + lo)
        chin = float(face[3]) if face is not None else float(top + 480)
        last = (x, float(top), chin)
        raw.append(last)
    first = next((r for r in raw if r is not None), None)
    if first is None:
        sys.exit("error: no person found in the video. This style needs someone in front of the camera.")
    track = np.array([r if r is not None else first for r in raw], np.float64)
    cuts = [0] + [i for i in range(1, len(track))
                  if np.abs(track[i, :2] - track[i - 1, :2]).max() > 60 or
                  abs(int(area[i]) - int(area[i - 1])) > .06 * max(int(area[i - 1]), 1)] + [len(track)]
    smooth = track.copy()
    for a, b in zip(cuts, cuts[1:]):
        for i in range(a, b):
            smooth[i] = track[max(a, i - 6):min(b, i + 7)].mean(0)
    take = np.zeros(len(track), int)
    for n, (a, b) in enumerate(zip(cuts, cuts[1:])):
        take[a:b] = n
    return smooth, take


def find_faces(job, n):
    """The main face per frame, sampled 5 times a second on the 1080x1920 copy (None where no face is seen)."""
    import face as F
    found = F.detect(job["face_model"], job["video"], 0.2, 0.8)["samples"]
    boxes = [(m["t"], max(m["faces"], key=lambda c: c["score"])["box"]) for m in found if m["faces"]]
    if not boxes:
        return [None] * n
    out = []
    for i in range(n):
        t, box = min(boxes, key=lambda tb: abs(tb[0] - i / FPS))
        out.append(box if abs(t - i / FPS) < .5 else None)
    return out


def prop_masks(job, layout, mattes):
    """Things that belong to the person but are not them (a chair, a guitar): rough polygons, refined with GrabCut on
    one frame. The camera and the object must hold still during the range."""
    out = []
    for prop in layout.get("props", []):
        a = max(int(prop.get("start", 0) * FPS), 0)
        b = min(int(prop.get("end", 9999) * FPS), len(mattes))
        mid = (a + b) // 2
        img = read(str(job["frames"][mid]))
        person = read(str(mattes[mid]), 0) > 40
        core = np.zeros((H, W), np.uint8)
        for poly in prop["polygons"]:
            cv2.fillPoly(core, [np.array(poly, np.int32)], 255)
        gc = np.full(core.shape, cv2.GC_BGD, np.uint8)
        gc[cv2.dilate(core, np.ones((25, 25))) > 0] = cv2.GC_PR_BGD
        gc[core > 0] = cv2.GC_PR_FGD
        gc[cv2.erode(core, np.ones((17, 17))) > 0] = cv2.GC_FGD
        gc[person] = cv2.GC_PR_FGD
        cv2.grabCut(img, gc, None, np.zeros((1, 65)), np.zeros((1, 65)), 4, cv2.GC_INIT_WITH_MASK)
        m = ((((gc == cv2.GC_FGD) | (gc == cv2.GC_PR_FGD)) & (~person | (core > 0))) * 255).astype(np.uint8)
        m = cv2.erode(cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((3, 3))), np.ones((5, 5)))
        out.append((a, b, cv2.GaussianBlur(m.astype(np.float32) / 255, (0, 0), 1.0)))
    return out


# ---------- picture ----------
def cover(img):
    h, w = img.shape[:2]
    k = max(W / w, H / h)
    img = cv2.resize(img, (int(w * k + .5), int(h * k + .5)), interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC)
    y, x = (img.shape[0] - H) // 2, (img.shape[1] - W) // 2
    return img[y:y + H, x:x + W]


def blurred_room(img, alpha):
    """The person's own room, out of focus and darker, with the person filled in from what surrounds them."""
    small = cv2.resize(img, (270, 480), interpolation=cv2.INTER_AREA)
    free = 1 - cv2.dilate((cv2.resize(alpha, (270, 480)) > .1).astype(np.float32), np.ones((7, 7)))
    filled, weight = np.zeros_like(small), np.zeros((480, 270), np.float32)
    for sigma in (5, 14, 40, 120):
        num = cv2.GaussianBlur(small * free[..., None], (0, 0), sigma)
        den = cv2.GaussianBlur(free, (0, 0), sigma)
        use = np.clip(den * 4, 0, 1) * (1 - weight)
        filled += num / np.maximum(den, 1e-4)[..., None] * use[..., None]
        weight += use
    filled /= np.maximum(weight, 1e-4)[..., None]
    mixed = small * free[..., None] + filled * (1 - free[..., None])
    return cv2.resize(cv2.GaussianBlur(mixed, (0, 0), 4.5), (W, H), interpolation=cv2.INTER_CUBIC) * .62


def clean_edge(img, a):
    """Choke the matte a little and give the edge the colour from inside, so hair does not carry the old wall."""
    a = np.clip((cv2.GaussianBlur(a, (0, 0), 1.1) - .38) / .50, 0, 1)
    inside = cv2.erode((a > .9).astype(np.float32), np.ones((9, 9)))
    num = cv2.GaussianBlur(img * inside[..., None], (0, 0), 7)
    den = cv2.GaussianBlur(inside, (0, 0), 7)[..., None]
    core = np.where(den > 1e-3, num / np.maximum(den, 1e-3), img)
    ring = np.clip(cv2.GaussianBlur(1 - inside, (0, 0), 2.5) * (a > .01), 0, 1)[..., None]
    lum = lambda z: (z * np.array((.11, .59, .30), np.float32)).sum(-1, keepdims=True)
    brighter = np.clip((np.abs(lum(img) - lum(core)) - .03) / .12, 0, 1)
    return img + (core - img) * brighter * ring * .9, a


def firm(matte):
    """Drop the half-seen areas away from the body (a chair back, a plant): the cutout is sure about the person and
    unsure about those, and on a new background they show as smudges. A thin fringe stays, for hair."""
    sure = cv2.dilate((matte > .92).astype(np.float32), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15)))
    return drop_loose(matte * cv2.GaussianBlur(sure, (0, 0), 1.5))


def drop_loose(matte):
    """Remove small pieces floating apart from the person (a corner of a chair seen between a hand and the head)."""
    solid = (matte > .3).astype(np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(solid, connectivity=8)
    if count <= 2:
        return matte
    areas = stats[1:, cv2.CC_STAT_AREA]
    loose = np.isin(labels, np.flatnonzero(areas < areas.max() * .03) + 1)
    return matte * (1 - cv2.dilate(loose.astype(np.float32), np.ones((5, 5))))


def steady_matte(i, img):
    """The middle value of this frame's matte and its neighbours', where the picture holds still: an edge that flickers
    for one frame stays put. Where something moves (a raised finger), this frame's matte is used, or it would vanish."""
    job, take = G["job"], G["take"]
    now = read(job["mattes"][i], 0)
    near = [j for j in (i - 1, i + 1) if 0 <= j < len(take) and take[j] == take[i]]
    if len(near) < 2:
        return now.astype(np.float32) / 255
    middle = np.median([now] + [read(job["mattes"][j], 0) for j in near], 0).astype(np.float32) / 255
    soft = lambda z: cv2.GaussianBlur(z, (0, 0), 2)
    here = soft(img)
    change = np.maximum(*[np.abs(here - soft(read(job["frames"][j]).astype(np.float32) / 255)).max(-1) for j in near])
    moving = cv2.dilate(np.clip((change - .05) / .07, 0, 1), np.ones((17, 17)))
    return middle + (now.astype(np.float32) / 255 - middle) * moving


def smooth_body(matte, img, chin):
    """Below the chin and next to dark clothes, round off the little bumps the cutout copies from whatever is behind
    (a black chair against a navy shirt). Hair, face, hands and arms are left as they are."""
    smooth = np.clip((cv2.GaussianBlur(matte, (0, 0), 11) - .54) * 7 + .5, 0, 1)
    soft = cv2.GaussianBlur(img, (0, 0), 3)
    dark = (soft.max(-1) < .42).astype(np.float32)
    weight = cv2.GaussianBlur(cv2.dilate(dark, np.ones((21, 21))), (0, 0), 6)
    skin = ((soft[..., 2] > soft[..., 0] * 1.25) & (soft[..., 2] > .28) & (matte > .5)).astype(np.float32)
    weight *= 1 - cv2.GaussianBlur(cv2.dilate(skin, np.ones((25, 25))), (0, 0), 4)  # thin fingers must survive
    weight[:max(int(chin), 0)] = 0
    return matte + (smooth - matte) * weight


def match_light(person, a, background):
    """Pull the person's colour and exposure part of the way towards the new background, gently."""
    bg = cv2.resize(background, (54, 96), interpolation=cv2.INTER_AREA).reshape(-1, 3).mean(0)
    tint = bg / max(float(bg.mean()), 1e-3)
    exposure = float(np.clip(.78 + float(bg.mean()) * .55, .8, 1.05))
    gain = (1 + (tint - 1) * .28) * exposure
    return np.clip((person - .5) * 1.05 + .5, 0, 1) * gain.astype(np.float32)


def shifted(a, dy):
    if dy <= 0:
        return a
    out = np.zeros_like(a)
    out[dy:] = a[:-dy]
    return out


def plain(rgb_hex):
    """A calm one-colour backdrop: a little lighter behind the head, with fine grain so it does not band."""
    y, x = np.mgrid[0:H, 0:W].astype(np.float32)
    bgr = np.array([int(rgb_hex[i:i + 2], 16) for i in (4, 2, 0)], np.float32) / 255
    depth = 1 - .8 * float(bgr.mean())  # pale colours need much less shading, or they turn grey at the bottom
    light = (1 + depth * (.12 - .34 * (y / H))) * \
            (1 + depth * (.04 - .08 * np.clip(np.hypot((x - W / 2) / 900, (y - 760) / 1300), 0, 1)))
    grain = np.random.default_rng(1).normal(0, .004, (H, W, 1)).astype(np.float32)
    return np.clip(bgr * light[..., None] + grain, 0, 1).astype(np.float32)


def scene_at(job, t):
    """The look at second t: the layout's settings, overridden by the last scene that has started."""
    look = {k: v for k, v in job["layout"].items() if k not in ("beats", "scenes", "props")}
    look["since"] = 0.0
    for scene in job["layout"].get("scenes", []):
        if t >= scene["start"] - 1e-3:
            look = {**{k: v for k, v in look.items() if k not in ("background", "caption_box")}, **scene,
                    "since": scene["start"]}
    return look


def init(job):
    cv2.setNumThreads(2)
    G.update(job["state"])
    G["job"] = job
    G["still"] = {}


def background(i, img, alpha):
    look = scene_at(G["job"], i / FPS)
    own = look.get("background")  # this scene's own backdrop: "#1F4A45" or a picture
    kind = "file" if own else G["job"]["background"]
    if kind == "keep":
        return img.copy()
    if kind == "blur":
        take = int(G["take"][i])
        if take not in G["still"]:
            first = int(np.argmax(G["take"] == take))
            G["still"][take] = blurred_room(read(G["job"]["frames"][first]).astype(np.float32) / 255,
                                            read(G["job"]["mattes"][first], 0).astype(np.float32) / 255)
        return G["still"][take].copy()
    pics = G["job"]["background_frames"]
    path = own or pics[i % len(pics)]
    soft = 0 if path.startswith("#") else float(look.get("background_blur", 0))
    dim = 1.0 if path.startswith("#") else float(look.get("background_dim", 1.0))
    key = (path, soft, dim)
    if key not in G["still"]:
        if len(G["still"]) > 40:
            G["still"].clear()
        pic = plain(path[1:]) if path.startswith("#") else cover(read(path)).astype(np.float32) / 255
        if soft:  # a photo reads as a real room when it is a little out of focus
            pic = cv2.GaussianBlur(pic, (0, 0), soft)
        G["still"][key] = pic * dim
    return G["still"][key].copy()


def compose(i):
    job, layout = G["job"], G["job"]["layout"]
    t = i / FPS
    look = scene_at(job, t)
    replaced = bool(look.get("background")) or job["background"] != "keep"
    img = read(job["frames"][i]).astype(np.float32) / 255
    matte = steady_matte(i, img)
    bg = background(i, img, matte)
    drop = G["drop"]
    hx, top, chin = G["track"][i]
    top += drop
    chin += drop

    if replaced:
        person, a = clean_edge(img, firm(smooth_body(matte, img, G["track"][i][2])))
    else:
        person, a = img, np.clip((cv2.GaussianBlur(matte, (0, 0), .8) - .25) / .6, 0, 1)
    for first, last, mask in G["props"]:
        if first <= i < last:
            a = np.clip(a + mask * (1 - np.clip(a * 3, 0, 1)), 0, 1)
    if replaced and look.get("light", job["light"]) == "match":
        person = match_light(person, a, bg)
    person, a = shifted(person, drop), shifted(a, drop)

    canvas = bg
    zoom = float(look.get("background_zoom", 0))
    if replaced and zoom > 0:  # the room moves a little on its own, which reads as depth behind the person
        later = [s["start"] for s in layout.get("scenes", []) if s["start"] > t + 1e-3]
        end = min(later) if later else len(job["frames"]) / FPS
        z = 1 + zoom * min((t - look["since"]) / max(end - look["since"], .1), 1)
        m = np.float32([[z, 0, W / 2 * (1 - z)], [0, z, H * .4 * (1 - z)]])
        canvas = cv2.warpAffine(canvas, m, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
    beat = next((b for b in G["beats"] if b["start"] - 1e-3 <= t < b["end"] - 1e-3), None)
    if beat and beat["big"]:
        s, when = beat["big"]
        half = s["w"] / 2
        x = min(max(hx, SAFE_LEFT + half), SAFE_RIGHT - half)
        bottom = max(top + s["cap"] * BITE, SAFE_TOP + beat["head_room"] + s["cap"])
        if when == 0 or layout.get("big_entrance", "letters") != "letters":
            show(canvas, s, x, bottom - s["cap"] / 2, t, when)  # the first frame (the cover) has the whole word
        else:
            for k, (letter, dx) in enumerate(s["letters"]):
                rise(canvas, letter, x + dx, bottom - s["cap"] / 2, t - when - k * .045)
    canvas = canvas * (1 - a[..., None]) + person * a[..., None]

    push = job["push"]
    if push > 0:
        start = int(np.argmax(G["take"] == G["take"][i]))
        z = 1 + min(push * (i - start) / (FPS * 5), push)
        m = np.float32([[z, 0, CENTRE * (1 - z)], [0, z, (top + 250) * (1 - z)]])
        canvas = cv2.warpAffine(canvas, m, (W, H), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT)
        chin = m[1, 1] * chin + m[1, 2]

    punch = float(layout.get("scene_punch", .05))
    if look["since"] > 0 and punch > 0 and t - look["since"] < .25:  # a small kick on each change of backdrop
        z = 1 + punch * (1 - ease((t - look["since"]) / .25))
        m = np.float32([[z, 0, CENTRE * (1 - z)], [0, z, (top + 250) * (1 - z)]])
        canvas = cv2.warpAffine(canvas, m, (W, H), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT)

    if beat:
        if beat["top"]:
            stamps = beat["top"]
            big_height = beat["big"][0]["cap"] if beat["big"] else 0
            y = SAFE_TOP + 40 if not big_height else \
                max(max(top + big_height * BITE, SAFE_TOP + beat["head_room"] + big_height) - big_height - GAP, SAFE_TOP + 40)
            for s, dx, when in stamps:
                show(canvas, s, CENTRE + dx, y, t, when)
        if beat["bottom"]:
            y = look.get("caption_y") or min(max(chin + 190, 1300), SAFE_BOTTOM - 90)
            said = [box for box in beat["box"] or [] if t >= box[2] - 1e-3]
            if said:
                show(canvas, said[-1][0], CENTRE + said[-1][1], y + 8, t, beat["bottom"][0][2])
            for s, dx, when in beat["bottom"]:
                show(canvas, s, CENTRE + dx, y, t, when)
    return (np.clip(canvas, 0, 1) * 255 + .5).astype(np.uint8)


def main(job_file):
    job = json.loads(Path(job_file).read_text(encoding="utf-8"))
    layout, n = job["layout"], len(job["frames"])
    mattes = [Path(p) for p in job["mattes"]]
    faces = find_faces(job, n) if job.get("face_model") else [None] * n
    track, take = head_track(mattes, faces)
    fonts = job["fonts"]

    # Room above the head decides how big the word is, and how far the person moves down (only on a new background).
    head_top = float(np.percentile(track[:, 1], 5))
    chin_low = float(np.percentile(track[:, 2], 95))
    has_top = any(b["big"] and b["top"] for b in layout["beats"])
    head_room = GAP + 40 if has_top else 0
    wanted = SAFE_TOP + head_room + BIG_CAP * (1 - BITE)
    drop = 0
    if job["background"] != "keep":
        drop = int(min(max(wanted - head_top, 0), MAX_DROP, max(SAFE_BOTTOM - 260 - chin_low, 0)))
    room = (head_top + drop - SAFE_TOP - head_room) / (1 - BITE)
    notes = []
    if room < MIN_ROOM:
        notes.append("no room above the head: the big words go UNDER THE CHIN instead of behind you. For the effect, "
                     "use a blurred or new background (the person is moved down), or film with more air above.")

    beats = []
    for b in layout["beats"]:
        beat = {"start": b["start"], "end": b["end"], "top": [], "big": None, "bottom": [],
                "box": None, "head_room": head_room if b["top"] else 0}
        bottom = b["bottom"]
        look = scene_at(job, b["start"])
        color, accent = look.get("color", "FFFFFF"), look.get("accent", "F4C44E")
        light_text = sum(int(color[i:i + 2], 16) for i in (0, 2, 4)) > 380
        halo = bool(look.get("halo", light_text))  # a dark edge helps pale letters; around dark ones it is a smudge
        if b["top"]:
            beat["top"] = line(b["top"], fonts["italic"], SMALL, color, accent, halo=halo)[0]
        if b["big"] and room >= MIN_ROOM:
            beat["big"] = (big_stamp(b["big"], fonts["big"], accent, room, halo), b["big"][1])
        elif b["big"]:
            bottom = [[f"*{b['big'][0].strip('*')}*", b["big"][1]]] + bottom
            beat["head_room"] = 0
        if bottom:
            boxed = look.get("caption_box")
            beat["bottom"], width = line(bottom, fonts["regular"], LOWER, look.get("caption_color", color), accent,
                                         SAFE_RIGHT - SAFE_LEFT - (76 if boxed else 0), halo and not boxed)
            if boxed:  # one box per number of words on screen, so it grows with the line and is never half empty
                first = beat["bottom"][0]
                left = first[1] - first[0]["w"] / 2
                beat["box"] = [(label(dx + s["w"] / 2 - left, boxed), (left + dx + s["w"] / 2) / 2, when)
                               for s, dx, when in beat["bottom"]]
        beats.append(beat)

    job["state"] = {"track": track, "take": take, "drop": drop, "beats": beats,
                    "props": prop_masks(job, layout, mattes)}
    print(f"takes found: {int(take[-1]) + 1} · person moved down {drop} px · big letters {f'up to {int(min(room, BIG_CAP))} px' if room >= MIN_ROOM else 'under the chin'}")
    for note in notes:
        print("NOTE: " + note)

    if job.get("preview"):
        init(job)
        shots = [min(max(int(t * FPS), 0), n - 1) for t in job["preview"]]
        sheet = np.hstack([cv2.resize(compose(i), (432, 768), interpolation=cv2.INTER_AREA) for i in shots])
        cv2.imencode(".jpg", sheet)[1].tofile(job["output"])
        print(f"preview → {job['output']}  (look: every big word readable? nothing on the face? clean hair?)")
        return 0

    video = subprocess.Popen(
        ["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r",
         str(FPS), "-i", "-", "-i", job["video"], "-map", "0:v", "-map", "1:a?", "-c:v", "libx264", "-crf", "16",
         "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-t", f"{n / FPS:.3f}", "-movflags", "+faststart",
         job["output"]], stdin=subprocess.PIPE)
    with Pool(job["workers"], initializer=init, initargs=(job,)) as pool:
        for frame in pool.imap(compose, range(n), chunksize=2):
            video.stdin.write(frame.tobytes())
    video.stdin.close()
    if video.wait():
        sys.exit("error: FFmpeg could not write the video")
    print(f"behind me → {job['output']}  (look at the frames, then: reel.py review)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
