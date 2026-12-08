#!/usr/bin/env python3
"""End-to-end test of the 'behind me' style: plan the layout from words, render a clip with ready-made mattes (the
cutout models need a real person, which a test clip does not have), preview sheet, and the error messages.
Needs `reel.py setup` (core module). Standard library only.

  python tests/e2e_behind.py
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REEL = ROOT / "skills" / "edit-reel" / "scripts" / "reel.py"
sys.path.insert(0, str(REEL.parent))
import _env as E  # noqa: E402
import behind_plan  # noqa: E402

os.environ.update(E.env())
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass


def sh(*cmd, fails=False):
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if (r.returncode != 0) != fails:
        sys.exit(f"FAIL: {' '.join(map(str, cmd))}\n{r.stdout[-2000:]}\n{r.stderr[-2000:]}")
    return r.stdout + r.stderr


def check(cond, msg):
    if not cond:
        sys.exit(f"FAIL: {msg}")
    print(f"ok  {msg}")


def words(text, each=0.25):
    return [{"w": w, "start": round(i * each, 2), "end": round(i * each + 0.2, 2)} for i, w in enumerate(text.split())]


def moved(video, first, second):
    """How much a patch of backdrop (beside the drawn person) changes between two frames: mean grey difference."""
    def patch(n):
        return subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-vf", f"select=eq(n\\,{n}),crop=160:300:0:950",
                               "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True).stdout
    a, b = patch(first), patch(second)
    check(len(a) == len(b) == 160 * 300, "two frames of the render can be compared")
    return sum(abs(x - y) for x, y in zip(a, b)) / len(a)


def plan_checks():
    said = words("I checked 1,200 pages of small businesses and one in six is gone.")
    beats = behind_plan.plan(said, ["1,200", "six"])["beats"]
    big = [b for b in beats if b["big"]]
    check([b["big"][0] for b in big] == ["1,200", "six"], "the chosen words are the big ones, in order")
    check([i[0] for i in big[0]["top"]] == ["I", "checked"] and big[0]["top"][0][1] == 0.0 and big[0]["big"][1] == 0.0,
          "the first frame already shows the hook")
    shown = [i[0] for b in beats for i in b["top"] + ([b["big"]] if b["big"] else []) + b["bottom"]]
    check(shown == [w["w"].rstrip(".;:") for w in said], "every word appears once, in the order said")
    check(all(a["end"] <= b["start"] + 1e-6 for a, b in zip(beats, beats[1:])), "beats never overlap")
    ends = [b["bottom"][-1][0].lower() for b in beats[:-1] if len(b["bottom"]) > 1]
    check(not any(e in behind_plan.WEAK for e in ends), "no line ends on a little word")
    two = behind_plan.plan(words("when they load him kung fu he fights"), ["Kung Fu"])["beats"]
    check([b["big"][0] for b in two if b["big"]] == ["kung fu"], "two words said in a row can be one big word")
    try:
        behind_plan.plan(said, ["banana"])
        check(False, "a big word that is never said is refused")
    except ValueError:
        check(True, "a big word that is never said is refused")


def main():
    plan_checks()
    font = next((p for p in ("/System/Library/Fonts/Supplemental/Arial Bold.ttf", "C:/Windows/Fonts/arialbd.ttf")
                 if Path(p).is_file()), None)
    behind = [sys.executable, REEL, "behind"]
    with tempfile.TemporaryDirectory(prefix="behind test ñ ") as d:
        d = Path(d)
        sh("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=1080x1920:rate=30", "-f", "lavfi", "-i",
           "sine=frequency=220", "-t", "2", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", d / "clip.mp4")
        (d / "mattes").mkdir()
        # a head and shoulders, drawn: white where the "person" is
        sh("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=black:size=1080x1920:rate=30", "-t", "2", "-vf",
           "drawbox=x=390:y=520:w=300:h=420:color=white:t=fill,drawbox=x=190:y=940:w=700:h=980:color=white:t=fill,"
           "format=gray", "-start_number", "0", d / "mattes" / "%05d.png")
        (d / "words.json").write_text(json.dumps(words("look at this word behind me")), encoding="utf-8")
        sh(*behind, "plan", d / "words.json", "--big", "word", "-o", d / "layout.json")
        layout = json.loads((d / "layout.json").read_text(encoding="utf-8"))
        if font:
            layout.update(font=font, big_font=font)
        layout["props"] = [{"start": 0, "polygons": [[[100, 1500], [250, 1500], [250, 1900], [100, 1900]]]}]
        (d / "layout.json").write_text(json.dumps(layout), encoding="utf-8")
        render = [*behind, "render", d / "clip.mp4", d / "layout.json", "--mattes", d / "mattes"]
        for background in ("blur", "keep", d / "mattes" / "00000.png"):
            out = d / "sheet.jpg"
            out.unlink(missing_ok=True)
            sh(*render, "-o", out, "--background", background, "--preview", "0,1.5")
            check(out.is_file() and out.stat().st_size > 5000, f"preview sheet, background {Path(background).name}")
        sh(*render, "-o", d / "out.mp4")
        info = sh("ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height", "-of", "csv=p=0",
                  d / "out.mp4")
        check("video,1080,1920" in info and "audio" in info, "renders a 1080x1920 video that keeps the sound")
        check("never overwritten" in sh(*render, "-o", d / "clip.mp4", fails=True), "refuses to overwrite the footage")
        check("not found" in sh(*behind, "render", d / "nope.mp4", d / "layout.json", "-o", d / "x.mp4", fails=True),
              "a missing file is explained")
        check("--background" in sh(*render, "-o", d / "x.mp4", "--background", "nowhere.png", fails=True),
              "a missing background is explained")
        layout["scenes"] = [{"start": 0, "background": "#1F4A45"},
                            {"start": 1.0, "background": "mattes/00000.png", "background_blur": 3,
                             "caption_box": "1F5FD0", "color": "1B1F27"}]
        (d / "layout.json").write_text(json.dumps(layout), encoding="utf-8")
        out = d / "scenes.jpg"
        sh(*render, "-o", out, "--preview", "0.5,1.5")
        check(out.is_file() and out.stat().st_size > 5000, "the backdrop changes by scene (colour, then picture)")
        sh("ffmpeg", "-v", "error", "-y", "-i", d / "clip.mp4", "-frames:v", "1", d / "room.png")
        layout["scenes"] = [{"start": 0, "background": "#1F4A45"}, {"start": 1.0, "background": "room.png"}]
        (d / "layout.json").write_text(json.dumps(layout), encoding="utf-8")
        sh(*render, "-o", d / "still.mp4")
        check(moved(d / "still.mp4", 32, 55) < 3, "a picture backdrop stays still")
        layout["scenes"][1]["background_zoom"] = 0.2
        (d / "layout.json").write_text(json.dumps(layout), encoding="utf-8")
        sh(*render, "-o", d / "moving.mp4")
        check(moved(d / "moving.mp4", 32, 55) > 6, "and moves when background_zoom asks for it")
        layout["scenes"] = [{"start": 0, "background": "#zzz"}]
        (d / "layout.json").write_text(json.dumps(layout), encoding="utf-8")
        check("#1F4A45" in sh(*render, "-o", d / "x.mp4", fails=True), "a wrong scene colour is explained")
    print("behind me: all checks passed")


if __name__ == "__main__":
    main()
