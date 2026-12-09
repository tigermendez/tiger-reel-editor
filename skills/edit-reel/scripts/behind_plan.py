"""Turn word timings into the layout of the 'behind me' style. Standard library only.

A beat is what is on screen at once: a small line above the head, one BIG word behind the head and a line of captions
under the chin. The person picks the big words; everything else follows from when each word is said. The result is a
plain JSON file, meant to be read and edited.
"""
import json
import re
from pathlib import Path

PAUSE = 0.8        # a gap this long ends a phrase
LINKS = {"y", "pero", "porque", "entonces", "aunque", "and", "but", "so", "because", "then"}  # start a new idea
WEAK = {"de", "del", "la", "el", "los", "las", "un", "una", "y", "o", "a", "en", "que", "con", "por", "para", "se",
        "su", "mi", "tu", "al", "the", "an", "of", "and", "or", "to", "in", "on", "for", "with", "my", "your", "is"}
TOP_CHARS = 24     # longest small line above the big word
BOTTOM_CHARS = 22  # longest caption under the chin before it starts a new one
HOLD = 0.35        # how long a beat stays after its last word when silence follows


def key(word):
    return re.sub(r"[^\w]", "", word.lower())


def phrases(words):
    out = [[]]
    for i, w in enumerate(words):
        if out[-1] and (w["start"] - out[-1][-1]["end"] > PAUSE or re.search(r"[.!?…]$", out[-1][-1]["w"])):
            out.append([])
        out[-1].append(w)
    return [p for p in out if p]


def chunks(words, limit):
    """Lines no longer than limit, never ending on a little word that belongs to what comes next."""
    out = []
    for w in words:
        if out and len(" ".join(x["w"] for x in out[-1] + [w])) <= limit:
            out[-1].append(w)
        else:
            carried = []
            while out and len(out[-1]) > 1 and key(out[-1][-1]["w"]) in WEAK:
                carried.insert(0, out[-1].pop())
            out.append(carried + [w])
    return out


def last_line(words, limit):
    """The longest ending of words that fits in a line."""
    line = []
    for w in words[::-1]:
        if line and len(" ".join(x["w"] for x in [w] + line)) > limit:
            break
        line.insert(0, w)
    return line


def join_phrases(words, wanted):
    """A big "word" can be two or three said in a row ("kung fu"): they become one, keeping their times."""
    words, start = list(words), 0
    for want in wanted:
        parts = [key(p) for p in want.split()]
        for i in range(start, len(words) - len(parts) + 1):
            if len(parts) > 1 and [key(w["w"]) for w in words[i:i + len(parts)]] == parts:
                said = words[i:i + len(parts)]
                words[i:i + len(parts)] = [{"w": " ".join(w["w"] for w in said), "start": said[0]["start"],
                                            "end": said[-1]["end"]}]
                start = i + 1
                break
    return words


def pick(words, wanted):
    """Indexes of the words the person wants big, matched in order of speech."""
    found, start = [], 0
    for want in wanted:
        i = next((i for i in range(start, len(words)) if key(words[i]["w"]) == key(want)), None)
        if i is None:
            raise ValueError(f"'{want}' is not said (after the previous big word). Give the big words in the order "
                             "they are said, spelled as in the words file.")
        found.append(i)
        start = i + 1
    return found


def _items(words):
    return [[re.sub(r"[.,;:]+$", "", w["w"]), round(w["start"], 2)] for w in words]


def plan(words, big, hook=True, orbit=False):
    words = join_phrases(words, big)
    big_at = {id(words[i]) for i in pick(words, big)}
    beats = []
    for phrase in phrases(words):
        marks = [i for i, w in enumerate(phrase) if id(w) in big_at]
        if not marks:
            beats += [{"top": [], "big": None, "bottom": c, "end_word": c[-1]} for c in chunks(phrase, BOTTOM_CHARS)]
            continue
        used = 0
        for n, i in enumerate(marks):
            before = phrase[used:i]
            top = last_line(before, TOP_CHARS)
            beats += [{"top": [], "big": None, "bottom": c, "end_word": c[-1]}
                      for c in chunks(before[:len(before) - len(top)], BOTTOM_CHARS)]
            # words after this big word go below it, up to where the next big word's small line starts
            if n + 1 < len(marks):
                after = phrase[i + 1:marks[n + 1]]
                links = [j for j, w in enumerate(after) if key(w["w"]) in LINKS]
                tail = after[:links[-1] if links else len(after) // 2]
            else:
                tail = phrase[i + 1:]
            first = chunks(tail, BOTTOM_CHARS)
            bottom = first[0] if first else []
            beats.append({"top": top, "big": phrase[i], "bottom": bottom,
                          "end_word": bottom[-1] if bottom else phrase[i]})
            rest = [w for c in first[1:] for w in c]
            beats += [{"top": [], "big": None, "bottom": c, "end_word": c[-1]} for c in chunks(rest, BOTTOM_CHARS)]
            used = i + 1 + len(tail)
    out = []
    for b in beats:
        said = b["top"] + ([b["big"]] if b["big"] else []) + b["bottom"]
        out.append({"start": round(said[0]["start"], 2), "end": round(b["end_word"]["end"] + HOLD, 2),
                    "top": _items(b["top"]), "big": _items([b["big"]])[0] if b["big"] else None,
                    "bottom": _items(b["bottom"])})
    for a, b in zip(out, out[1:]):
        a["end"] = min(a["end"], b["start"]) if b["start"] - a["end"] < 0.6 else a["end"]
    out[-1]["end"] = 9999.0  # the last beat stays until the video ends
    if orbit:                # those words circle the head one by one, so they keep the second each is said
        ring = next((b for b in out if b["big"] and b["top"]), None)
        if ring is None:
            raise ValueError("--orbit needs a few words said before a big word, in the same sentence")
        ring["orbit"] = True
        if ring is out[0] and hook:
            ring["start"] = ring["top"][0][1] = 0.0
            hook = False
    if hook and out:         # the first frame already says what the reel is about
        first = out[0]
        first["start"] = 0.0
        for item in first["top"] + ([first["big"]] if first["big"] else []):
            item[1] = 0.0
    return {"color": "F7ECD0", "accent": "F4C44E", "big_font": "Bebas Neue", "font": "Instrument Serif",
            "beats": out, "props": []}


def write(words_json, big, out, hook=True, orbit=False):
    words = json.loads(Path(words_json).read_text(encoding="utf-8"))
    layout = plan(words, big, hook, orbit)
    Path(out).write_text(json.dumps(layout, ensure_ascii=False, indent=1), encoding="utf-8")
    return layout
