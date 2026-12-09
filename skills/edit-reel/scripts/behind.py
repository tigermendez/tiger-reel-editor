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
RAIN, RAIN_GREEN = "code-rain", "3DFF7A"
RAIN_CHARS = "0123456789ABCDEFHJKLNPRTXYZ+*=<>:"
CELL_W, CELL_H = 30, 36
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


# ---------- words that circle the head ----------
def orbit_stamps(items, font_file, size, color, accent):
    """The line laid along a ring, letter by letter: (word number, place along the line, plain, highlighted)."""
    font = ImageFont.truetype(font_file, size)
    letters, centres, times, pos = [], [], [], 0.0
    for n, (text, when) in enumerate(items):
        text, start = text.strip("*"), pos
        for ch in text:
            wide = font.getlength(ch)
            letters.append((n, pos + wide / 2, stamp(ch, font_file, size, color), stamp(ch, font_file, size, accent)))
            pos += wide
        centres.append((start + pos) / 2)
        times.append(when)
        pos += font.getlength(" ") * 1.3
    return {"letters": letters, "centres": centres, "times": times}


def orbit(canvas, ring, t, until, cx, top, head, behind):
    """The word being said faces the camera; the ones before slide round and pass behind the head. `behind` draws the
    far half (call it before the person is pasted), otherwise the near half."""
    times = np.maximum.accumulate(np.array(ring["times"] + [until]) + np.arange(len(ring["times"]) + 1) * 1e-4)
    front = float(np.interp(t, times, ring["centres"] + [ring["centres"][-1] + 140]))
    rx = min(max(head * .95, 300), 440)
    ry = head * .21
    cx = min(max(cx, SAFE_LEFT + rx * .9), W - SAFE_LEFT - rx * .9)
    cy = top + head * .02
    fade = min(max((until - t) / .08, 0.0), 1.0)
    current = sum(t >= when - 1e-3 for when in ring["times"]) - 1
    places = []
    for n, pos, plain_stamp, lit in ring["letters"]:
        when = ring["times"][n]
        angle = np.pi / 2 - (pos - front) / rx
        depth = float(np.sin(angle))
        if t < when - 1e-3 or (depth < 0) != behind:
            continue
        appear = 1.0 if when == 0 else min(.35 + (t - when) / .08, 1.0)
        places.append((depth, float(angle), appear, lit if n == current else plain_stamp))
    for depth, angle, appear, s in sorted(places, key=lambda p: p[0]):
        scale = .45 + .6 * (depth + 1) / 2
        wide, high = scale * max(.18, abs(depth)), scale  # letters at the sides are seen edge-on
        size = (max(int(s["a"].shape[1] * wide), 2), max(int(s["a"].shape[0] * high), 2))
        small = {"rgb": cv2.resize(s["rgb"], size, interpolation=cv2.INTER_AREA),
                 "a": cv2.resize(s["a"], size, interpolation=cv2.INTER_AREA), "cx": s["cx"] * wide, "cy": s["cy"] * high}
        opacity = fade * appear * min(max((depth + .45) / .9, .08), 1.0)  # the far side is only a hint
        paste(canvas, small, cx + rx * float(np.cos(angle)), cy + ry * depth, opacity=opacity)


# ---------- code rain ----------
SCREEN_W, SCREEN_H = 270, 480


def screen_pictures(files):
    """The person's own pictures as small upright cards: rounded corners and a thin light edge."""
    edge = Image.new("L", (SCREEN_W, SCREEN_H), 0)
    ImageDraw.Draw(edge).rounded_rectangle([0, 0, SCREEN_W - 1, SCREEN_H - 1], 26, fill=255)
    alpha = np.array(edge, np.float32) / 255
    out = []
    for file in files[:8]:
        img = read(file)
        if img is None:
            sys.exit(f"error: cannot read the picture {file}")
        scale = max(SCREEN_W / img.shape[1], SCREEN_H / img.shape[0])
        img = cv2.resize(img, (round(img.shape[1] * scale), round(img.shape[0] * scale)), interpolation=cv2.INTER_AREA)
        x, y = (img.shape[1] - SCREEN_W) // 2, (img.shape[0] - SCREEN_H) // 2
        card = Image.fromarray(img[y:y + SCREEN_H, x:x + SCREEN_W])
        ImageDraw.Draw(card).rounded_rectangle([1, 1, SCREEN_W - 2, SCREEN_H - 2], 25, outline=(255, 255, 255), width=4)
        out.append((np.array(card, np.float32) / 255 * alpha[..., None], alpha, np.array([.82, .92, 1.0], np.float32)))
    return out


def floating_screens(canvas, win, t, cx, cy, behind):
    """The cards turn round the person in 3D: the far ones pass behind, the near ones in front, and at the end
    they are pulled into the chest. Works from the time only, so frames can be drawn in any order."""
    if "screens" not in G:
        G["screens"] = screen_pictures(win["pictures"])
    pictures, count = G["screens"], len(G["screens"])
    since, left = t - win["start"], win["end"] - t
    arrive, pull = ease(since / .45), 1 - ease(left / .38)
    radius = 485 * (1 + 1.3 * (1 - arrive)) * (1 - pull)
    focal = 2000.0
    order = []
    for k in range(count):
        angle = 2 * np.pi * k / count + since * 2.3 + 1.6 * (1 - arrive) + 5 * pull ** 2
        z = np.cos(angle)
        if (z < 0) == behind:
            order.append((z, k, angle))
    for z, k, angle in sorted(order):
        colour_img, alpha_img, accent = pictures[k]
        size = .72 * (1 - .9 * pull)
        if size < .06 or arrive <= 0:
            continue
        u = np.array([-.5, .5, .5, -.5]) * SCREEN_W * size
        v = np.array([-.5, -.5, .5, .5]) * SCREEN_H * size
        x = radius * np.sin(angle) + u * (.5 + .5 * abs(np.cos(angle)))
        depth = radius * np.cos(angle) - u * np.sin(angle) * .75
        scale = focal / (focal - depth)
        px = cx + x * scale
        py = cy + v * scale + depth * .5
        quad = np.float32(np.stack([px, py], 1))
        x0, y0 = np.floor(quad.min(0)).astype(int) - 40
        x1, y1 = np.ceil(quad.max(0)).astype(int) + 40
        x0, y0, x1, y1 = max(x0, 0), max(y0, 0), min(x1, W), min(y1, H)
        if x1 - x0 < 8 or y1 - y0 < 8:
            continue
        m = cv2.getPerspectiveTransform(np.float32([[0, 0], [SCREEN_W, 0], [SCREEN_W, SCREEN_H], [0, SCREEN_H]]),
                                        quad - np.float32([x0, y0]))
        pic = cv2.warpPerspective(colour_img, m, (x1 - x0, y1 - y0), flags=cv2.INTER_AREA)
        al = cv2.warpPerspective(alpha_img, m, (x1 - x0, y1 - y0), flags=cv2.INTER_LINEAR)
        if behind:  # far ones a little soft and dim, which is what gives the depth
            pic, al = cv2.GaussianBlur(pic, (0, 0), 1.6) * .82, cv2.GaussianBlur(al, (0, 0), 1.6)
        opacity = min(since / .2, 1.0)
        roi = canvas[y0:y1, x0:x1]
        glow = np.clip(cv2.GaussianBlur(al, (0, 0), 14) - al, 0, 1)[..., None]
        roi += glow * accent * (.4 * opacity)
        roi *= 1 - al[..., None] * opacity
        roi += pic * opacity


WARP = "warp"
WARP_CX, WARP_CY = W // 2, 800


def warp(t, since, length, files):
    """A tunnel at full speed: light and the person's own pictures rush into the space behind them, faster and faster.
    It depends only on the time, so frames can be drawn in any order."""
    key = ("warp", tuple(files or ()))
    if key not in G:
        rng = np.random.default_rng(11)
        yy, xx = np.mgrid[:H, :W].astype(np.float32)
        far = np.sqrt(((xx - WARP_CX) / 760) ** 2 + ((yy - WARP_CY) / 1100) ** 2)
        base = np.clip(1 - far, 0, 1)[..., None] * np.array([.30, .13, .07], np.float32) + np.array([.035, .016, .012], np.float32)
        G[key] = {"base": base, "far": far, "angle": rng.uniform(0, 2 * np.pi, 230), "offset": rng.uniform(0, 1, 230),
                     "hue": rng.integers(0, 4, 230), "cards": screen_pictures(files) if files else []}
    r = G[key]
    u = max(t - since, 0) / max(length, .1)
    travel = .75 * u + 1.35 * u * u  # accelerates
    canvas = r["base"].copy()
    light = np.zeros((H, W, 3), np.float32)
    colours = ((1.0, .86, .35), (.42, .83, 1.0), (1.0, .98, .94), (1.0, .5, .75))  # BGR
    stretch = .03 + .16 * u
    for angle, offset, hue in zip(r["angle"], r["offset"], r["hue"]):
        p = (offset + travel * 1.25) % 1
        r0, r1 = (1 - p) ** 1.7 * 1500 + 30, (1 - max(p - stretch, 0)) ** 1.7 * 1500 + 30
        ray = np.array([np.cos(angle), np.sin(angle) * 1.25])
        a = (np.array([WARP_CX, WARP_CY]) + ray * r0).astype(int)
        b = (np.array([WARP_CX, WARP_CY]) + ray * r1).astype(int)
        shade = min(p / .15, 1.0) * (1 - .6 * p)
        cv2.line(light, (int(a[0]), int(a[1])), (int(b[0]), int(b[1])), tuple(float(c * shade) for c in colours[hue]),
                 2 + int(3 * (1 - p)), cv2.LINE_AA)
    canvas += light + cv2.GaussianBlur(light, (0, 0), 11) * 1.6
    cards = r["cards"]
    if cards:
        count = 18
        spread = np.random.default_rng(23).permutation(count)  # directions that do not follow the order of arrival
        flying = sorted(((k / count + travel) % 1, k) for k in range(count))
        for p, k in flying:
            for ghost, faint in ((.035 * u, .28), (0, 1.0)):  # one trailing copy reads as speed
                q = max(p - ghost, 0)
                radius = (1 - q) ** 1.5 * 1050 + 40
                angle = 2 * np.pi * spread[k] / count + q * .9
                size = (1 - q) ** 1.25 * 1.0 + .12
                pic, alpha, _ = cards[k % len(cards)]
                m = cv2.getRotationMatrix2D((SCREEN_W / 2, SCREEN_H / 2), -np.degrees(np.cos(angle)) * .22, size)
                cx = WARP_CX + radius * np.cos(angle)
                cy = WARP_CY + radius * np.sin(angle) * 1.2
                half = int(max(SCREEN_W, SCREEN_H) * size * .75) + 4
                x0, y0, x1, y1 = max(int(cx) - half, 0), max(int(cy) - half, 0), min(int(cx) + half, W), min(int(cy) + half, H)
                if x1 - x0 < 4 or y1 - y0 < 4:
                    continue
                m[0, 2] += cx - SCREEN_W / 2 - x0
                m[1, 2] += cy - SCREEN_H / 2 - y0
                piece = cv2.warpAffine(pic, m, (x1 - x0, y1 - y0), flags=cv2.INTER_LINEAR)
                al = cv2.warpAffine(alpha, m, (x1 - x0, y1 - y0))[..., None]
                shown = faint * min(q / .08, 1.0) * min((1 - q) / .1, 1.0)
                roi = canvas[y0:y1, x0:x1]
                roi *= 1 - al * shown
                roi += piece * shown * (1 - .45 * q)
    core = np.exp(-(r["far"] / (.10 + .30 * u * u)) ** 2)[..., None]  # the light behind the head grows as it loads
    canvas += core * np.array([1.0, .85, .6], np.float32) * (.25 + .9 * u ** 3)
    return canvas


def shard_setup():
    """Triangles that cover the frame: a jittered grid, always the same."""
    rng = np.random.default_rng(5)
    cols, rows = 6, 10
    pts = np.array([[[W * c / cols, H * r / rows] for c in range(cols + 1)] for r in range(rows + 1)], np.float32)
    pts[1:-1, 1:-1] += rng.uniform(-58, 58, (rows - 1, cols - 1, 2)).astype(np.float32)
    tris = []
    for r in range(rows):
        for c in range(cols):
            a, b, d, e = pts[r, c], pts[r, c + 1], pts[r + 1, c], pts[r + 1, c + 1]
            for tri in ((a, b, e), (a, e, d)) if (r + c) % 2 else ((a, b, d), (b, e, d)):
                tris.append((np.float32(tri), rng.uniform(.7, 1.5), rng.uniform(-3.2, 3.2), rng.uniform(.75, 1.35)))
    return tris


def shatter(canvas, old, q):
    """The old backdrop breaks like glass and the pieces fly out, showing the new one behind."""
    if "shards" not in G:
        G["shards"] = shard_setup()
    centre = np.float32([WARP_CX, WARP_CY])
    go = q ** 1.35
    for tri, speed, spin, grow in G["shards"]:
        middle = tri.mean(0)
        away = middle - centre
        dist = float(np.linalg.norm(away)) + 1
        start = min(dist / 3200, .22)  # the crack travels outwards from behind the head
        local = max(q - start, 0) / (1 - start)
        move = away / dist * (900 + dist * .5) * speed * local ** 1.4 + np.float32([0, 380 * local * local])
        angle = spin * local
        size = 1 + (grow - 1) * local
        rot = np.float32([[np.cos(angle), -np.sin(angle)], [np.sin(angle), np.cos(angle)]]) * size
        new = np.float32((tri - middle) @ rot.T + middle + move)
        x0, y0 = np.maximum(np.floor(new.min(0)).astype(int) - 4, 0)
        x1, y1 = np.minimum(np.ceil(new.max(0)).astype(int) + 4, [W, H])
        if x1 - x0 < 3 or y1 - y0 < 3:
            continue
        m = cv2.getAffineTransform(tri, np.float32(new - [x0, y0]))
        piece = cv2.warpAffine(old, m, (int(x1 - x0), int(y1 - y0)), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
        mask = np.zeros((int(y1 - y0), int(x1 - x0)), np.float32)
        shape = np.int32(np.round(new - [x0, y0]))
        cv2.fillConvexPoly(mask, shape, 1.0, cv2.LINE_AA)
        shown = 1 - max(go - .55, 0) / .45
        al = (mask * shown)[..., None]
        roi = canvas[y0:y1, x0:x1]
        roi *= 1 - al
        roi += piece * al
        edge = np.zeros_like(mask)
        cv2.polylines(edge, [shape], True, 1.0, 2, cv2.LINE_AA)
        roi += (edge * shown * (.85 - .45 * local))[..., None]
    return canvas


def rain_setup():
    """Glyphs drawn with OpenCV's own font (the same on every computer, half of them mirrored) and each column's fall."""
    atlas = []
    for k, ch in enumerate(RAIN_CHARS * 2):
        cell = np.zeros((CELL_H, CELL_W), np.uint8)
        cv2.putText(cell, ch, (5, CELL_H - 9), cv2.FONT_HERSHEY_SIMPLEX, .8, 255, 2, cv2.LINE_AA)
        atlas.append(cell[:, ::-1] if k >= len(RAIN_CHARS) else cell)
    rows, cols = H // CELL_H + 1, W // CELL_W
    rng = np.random.default_rng(7)
    return {"atlas": np.stack(atlas).astype(np.float32) / 255,
            "speed": rng.uniform(14, 34, cols), "offset": rng.uniform(0, rows + 20, cols),
            "length": rng.integers(8, 22, cols), "glyph": rng.integers(0, len(atlas), (rows, cols)),
            "phase": rng.integers(0, 60, (rows, cols))}


def code_rain(i, rgb_hex):
    """Frame i of falling code on black. It depends only on i, so frames can be drawn in any order."""
    if "rain" not in G:
        G["rain"] = rain_setup()
    r = G["rain"]
    rows, cols = r["glyph"].shape
    head = (r["offset"] + r["speed"] * (i / FPS)) % (rows + r["length"])
    behind = head[None, :] - np.arange(rows)[:, None]
    bright = np.where((behind >= 0) & (behind < r["length"]), 1 - behind / r["length"], 0).astype(np.float32)
    colour = np.array([int(rgb_hex[k:k + 2], 16) for k in (4, 2, 0)], np.float32) / 255
    tint = bright[..., None] * colour
    tint[(behind >= 0) & (behind < 1)] = colour * .2 + .8  # the leading character is almost white
    glyph = (r["glyph"] + (i + r["phase"]) // 12 * 7) % len(r["atlas"])
    cells = r["atlas"][glyph][..., None] * tint[:, :, None, None, :]
    picture = cells.transpose(0, 2, 1, 3, 4).reshape(rows * CELL_H, cols * CELL_W, 3)
    out = np.zeros((H, W, 3), np.float32)
    out[:min(H, rows * CELL_H), :cols * CELL_W] = picture[:H]
    return out * .62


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
    rain = None
    for scene in job["layout"].get("scenes", []):
        if t >= scene["start"] - 1e-3:
            if scene.get("background") in (RAIN, WARP):
                rain = scene
                continue
            rain = None
            look = {**{k: v for k, v in look.items() if k not in ("background", "caption_box", "enter")}, **scene,
                    "since": scene["start"]}
    if rain:  # its own colours, without handing them on to the scenes after it
        green = rain.get("rain_color", RAIN_GREEN) if rain["background"] == RAIN else "FFD36B"
        tone = "E6FFEC" if rain["background"] == RAIN else "FFFFFF"
        rim = green if rain["background"] == RAIN else "5FC8FF"
        look = {**{k: v for k, v in look.items() if k not in ("caption_box", "enter")}, "color": tone, "accent": green,
                "caption_color": tone, "light": "none", "rim": rim, **rain, "since": rain["start"]}
    return look


def init(job):
    cv2.setNumThreads(2)
    G.update(job["state"])
    G["job"] = job
    G["still"] = {}


def camera_on(look, job):
    """"camera": true with a photo behind: treat the scene as one shot taken by one lens."""
    own = look.get("background")
    path = own or (job["background_frames"][0] if job["background"] == "file" else "")
    return bool(look.get("camera")) and bool(path) and path not in (RAIN, WARP) and not path.startswith("#")


def lens_backdrop(path, zoom, focus=(.60, .50)):
    """The room as a lens would see it behind someone close: nearer (less floor) and out of focus in discs, in
    linear light, so lamps open into soft circles instead of grey smudges."""
    pic = read(path).astype(np.float32) / 255
    k = max(W / pic.shape[1], H / pic.shape[0]) * zoom
    big = cv2.resize(pic, (max(round(pic.shape[1] * k), W), max(round(pic.shape[0] * k), H)), interpolation=cv2.INTER_LANCZOS4)
    x = int(np.clip(big.shape[1] * focus[0] - W * focus[0], 0, big.shape[1] - W))
    y = int(np.clip(big.shape[0] * focus[1] - H * focus[1], 0, big.shape[0] - H))
    lin = np.clip(big[y:y + H, x:x + W], 0, 1) ** 2.2
    lin = lin * (1 + 2.0 * np.clip(lin.mean(2, keepdims=True) - .40, 0, 1))

    def disc(r):
        d = np.zeros((2 * r + 1, 2 * r + 1), np.float32)
        cv2.circle(d, (r, r), r, 1.0, -1, cv2.LINE_AA)
        return d / d.sum()

    near, far = cv2.filter2D(lin, -1, disc(11)), cv2.filter2D(lin, -1, disc(19))
    t = np.clip((np.linspace(0, 1, H, dtype=np.float32) - .55) / .35, 0, 1)[:, None, None]  # nearer below
    out = np.clip(far * (1 - t) + near * t, 0, 1) ** (1 / 2.2)
    return np.clip(((out - .5) * .94 + .5) * .90, 0, 1).astype(np.float32)


def room_light(person, side):
    """The room's light on the person: warm on the lamp's side, a little cooler and lower on the other."""
    x = np.linspace(-1, 1, W, dtype=np.float32)[None, :, None] * (-1 if side == "left" else 1)
    warm, cool = np.clip(x * 1.6, 0, 1), np.clip(-x * 1.6, 0, 1)
    lit = person * (1 - .13 * cool)
    lit = lit * (1 + warm * np.array([-.03, .05, .12], np.float32))
    lit = lit * (1 + cool * np.array([.04, 0, -.03], np.float32))
    return np.clip((lit - .5) * 1.04 + .49, 0, 1).astype(np.float32)


def one_camera(canvas, i):
    """The same vignette and grain over the person and the room."""
    if "vignette" not in G:
        yy, xx = np.mgrid[:H, :W].astype(np.float32)
        d = ((xx - W / 2) / (W * .78)) ** 2 + ((yy - H * .52) / (H * .68)) ** 2
        G["vignette"] = (1 - .30 * np.clip(d - .25, 0, 1))[..., None]
    noise = np.random.default_rng(1000 + i).standard_normal((H, W)).astype(np.float32)
    return canvas * G["vignette"] + cv2.GaussianBlur(noise, (0, 0), .7)[..., None] * .022


def background(i, img, alpha, at=None):
    t = i / FPS if at is None else at
    look = scene_at(G["job"], t)
    own = look.get("background")  # this scene's own backdrop: "#1F4A45", "code-rain" or a picture
    if own == RAIN:
        return code_rain(i, look.get("rain_color", RAIN_GREEN))
    if own == WARP:
        later = [s["start"] for s in G["job"]["layout"].get("scenes", []) if s["start"] > look["since"] + 1e-3]
        end = min(later) if later else len(G["job"]["frames"]) / FPS
        return warp(t, look["since"], end - look["since"], look.get("pictures"))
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
    if camera_on(look, G["job"]):
        near = float(look.get("camera_zoom", 1.45))
        key = (path, "camera", near, dim)
        if key not in G["still"]:
            if len(G["still"]) > 40:
                G["still"].clear()
            G["still"][key] = lens_backdrop(path, near) * dim
        return G["still"][key].copy()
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
    lens = replaced and camera_on(look, job)
    if replaced and not lens and look.get("light", job["light"]) == "match":
        person = match_light(person, a, bg)
    person, a = shifted(person, drop), shifted(a, drop)
    if lens:  # eat 2 px of edge (the pale line of the wall it was filmed on) and light the person like the room
        a = cv2.GaussianBlur(cv2.erode(a, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))), (0, 0), 1.1)
        person = room_light(person, look.get("key_side", "right"))
        inner = np.clip((a - cv2.GaussianBlur(a, (0, 0), 6)) * 1.6, 0, 1)[..., None]
        person = 1 - (1 - person) * (1 - cv2.GaussianBlur(bg, (0, 0), 14) * inner * .35)

    canvas = bg
    zoom = float(look.get("background_zoom", 0))
    if replaced and zoom > 0:  # the room moves a little on its own, which reads as depth behind the person
        later = [s["start"] for s in layout.get("scenes", []) if s["start"] > t + 1e-3]
        end = min(later) if later else len(job["frames"]) / FPS
        z = 1 + zoom * min((t - look["since"]) / max(end - look["since"], .1), 1)
        m = np.float32([[z, 0, W / 2 * (1 - z)], [0, z, H * .4 * (1 - z)]])
        canvas = cv2.warpAffine(canvas, m, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
    broke = t - look["since"]
    if replaced and look.get("enter") == "shatter" and look["since"] > 0 and 0 <= broke < .75:
        old = background(i, img, matte, at=look["since"] - 1 / FPS)  # the last moment before the break
        canvas = shatter(canvas, old, broke / .75)
        if broke < .12:
            canvas = canvas + (1 - broke / .12) * .8
    beat = next((b for b in G["beats"] if b["start"] - 1e-3 <= t < b["end"] - 1e-3), None)
    rain = look.get("background") == RAIN
    if replaced and look.get("rim"):  # a glow round the person, on the backdrop only
        solid = (a > .5).astype(np.float32)
        glow = np.clip(cv2.GaussianBlur(solid, (0, 0), 14) - solid, 0, 1)[..., None]
        canvas = canvas + glow * np.array([int(look["rim"][k:k + 2], 16) for k in (4, 2, 0)], np.float32) / 255
    if rain and look["since"] > 0 and t - look["since"] < .1:  # one flash as the code arrives
        green = look.get("rain_color", RAIN_GREEN)
        flash = np.array([int(green[k:k + 2], 16) for k in (4, 2, 0)], np.float32) / 255
        canvas = canvas + flash * .5 * (1 - (t - look["since"]) / .1)
    screens = layout.get("screens")
    screens = screens if screens and screens["start"] <= t < screens["end"] else None
    if screens:
        floating_screens(canvas, screens, t, hx, chin + 110, behind=True)
    circling = beat is not None and beat["orbit"] is not None and t < beat["until"] - 1e-3
    if circling:
        orbit(canvas, beat["orbit"], t, beat["until"], hx, top, G["head"], behind=True)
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
    if circling:
        orbit(canvas, beat["orbit"], t, beat["until"], hx, top, G["head"], behind=False)
    if screens:
        floating_screens(canvas, screens, t, hx, chin + 110, behind=False)
    done = layout.get("screens")
    if done and 0 <= t - done["end"] < .22:  # one flash of light when they are all in
        yy, xx = np.ogrid[:H, :W]
        burst = np.exp(-(((xx - hx) / 420) ** 2 + ((yy - chin - 110) / 330) ** 2)) * (1 - (t - done["end"]) / .22)
        canvas = canvas + burst[..., None].astype(np.float32) * .75

    push = job["push"]
    if push > 0:
        start = int(np.argmax(G["take"] == G["take"][i]))
        z = 1 + min(push * (i - start) / (FPS * 5), push)
        m = np.float32([[z, 0, CENTRE * (1 - z)], [0, z, (top + 250) * (1 - z)]])
        canvas = cv2.warpAffine(canvas, m, (W, H), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT)
        chin = m[1, 1] * chin + m[1, 2]

    if lens:
        canvas = one_camera(canvas, i)  # before the words, so they stay clean

    punch = float(layout.get("scene_punch", 0))
    if look["since"] > 0 and punch > 0 and t - look["since"] < .25:  # a small kick on each change of backdrop
        z = 1 + punch * (1 - ease((t - look["since"]) / .25))
        m = np.float32([[z, 0, CENTRE * (1 - z)], [0, z, (top + 250) * (1 - z)]])
        canvas = cv2.warpAffine(canvas, m, (W, H), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT)

    if beat:
        if beat["top"] and not circling:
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
    head = float(np.median(track[:, 2] - track[:, 1]))  # top of the head to the chin
    for b in layout["beats"]:
        beat = {"start": b["start"], "end": b["end"], "top": [], "big": None, "bottom": [],
                "box": None, "head_room": head_room if b["top"] else 0, "orbit": None, "until": 0.0}
        bottom = b["bottom"]
        if b.get("orbit") and b["top"]:  # the small line circles the head until the big word is said
            first = scene_at(job, b["start"])
            beat["orbit"] = orbit_stamps(b["top"], fonts["italic"], int(min(max(head * .38, 110), 175)),
                                         first.get("color", "FFFFFF"), first.get("accent", "F4C44E"))
            beat["until"] = b["big"][1] if b["big"] else b["end"]
        look = scene_at(job, b["big"][1] if b["big"] else b["start"])  # the colours of when the big word lands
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

    job["state"] = {"track": track, "take": take, "drop": drop, "beats": beats, "head": head,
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
