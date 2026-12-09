"""`reel.py behind`: the standard-library half. Prepares the frames, cuts the person out and hands over to behind.py."""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import _env as E
import behind_plan
import fonts

FPS = 30
PICTURES = (".png", ".jpg", ".jpeg", ".webp")
MAX_SECONDS = 120
FONT_HOME = E.HOME / "fonts"


def ffmpeg(*args):
    r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", *[str(a) for a in args]], env=E.env(),
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        sys.exit(f"error: ffmpeg failed: {r.stderr[-800:]}")


def duration(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                       env=E.env(), capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except ValueError:
        sys.exit(f"error: cannot read {path}")


def vision_tool():
    """Compile the Apple Vision helper once. None when this is not a Mac or it has no Swift compiler."""
    if not E.IS_MAC or not E.which("swiftc"):
        return None
    source = E.SCRIPTS / "vision_matte.swift"
    tool = E.HOME / "bin" / f"vision-matte-{hashlib.sha1(source.read_bytes()).hexdigest()[:10]}"
    if not tool.exists():
        tool.parent.mkdir(parents=True, exist_ok=True)
        r = E.run([E.which("swiftc"), "-O", source, "-o", tool], check=False, capture_output=True, text=True)
        if r.returncode:
            print(f"note: could not build the Apple cutout ({r.stderr.strip()[-300:]}); using the other one")
            return None
    return tool


def make_mattes(engine, clip, frames, folder, tmp):
    tool = vision_tool() if engine in ("auto", "vision") else None
    if tool:
        listing = tmp / "frames.txt"
        listing.write_text("\n".join(map(str, frames)), encoding="utf-8")
        r = E.run([tool, listing, folder], check=False)
        if r.returncode:
            sys.exit("error: the Apple cutout failed. Try --engine hyperframes (module graphics).")
        return "Apple Vision"
    if engine == "vision":
        sys.exit("error: --engine vision needs a Mac with the Swift compiler (xcode-select --install).")
    if not (E.GRAPHICS / "node_modules" / "hyperframes").exists():
        sys.exit("error: the cutout needs the 'graphics' module here. Run: reel.py setup --module graphics")
    layer = tmp / "person.webm"
    r = subprocess.run([*E.hyperframes_cmd(), "remove-background", str(clip), "-o", str(layer), "--quality", "best"],
                       cwd=E.GRAPHICS, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        sys.exit(f"error: cutout failed: {(r.stderr or r.stdout)[-800:]}")
    ffmpeg("-c:v", "libvpx-vp9", "-i", layer, "-vf", "alphaextract,format=gray", "-start_number", 0,
           folder / "%05d.png")
    return "HyperFrames"


def font_files(layout):
    """Regular, italic and big font files: the project's fonts/ first, else downloaded once from Google Fonts."""
    def locate(name, italic=False):
        if Path(name).is_file():
            return Path(name)
        folder = name.replace(" ", "")
        for root in (Path("fonts"), FONT_HOME):
            found = sorted(p for p in (root / folder).glob("*") if p.suffix.lower() in fonts.FONT_SUFFIXES)
            if not found:
                one = fonts.find(name, (root,))[0]
                found = [one] if one else []
            if found:
                break
        else:
            found = fonts.download(name, FONT_HOME)
        slanted = [p for p in found if "italic" in p.stem.lower()]
        upright = [p for p in found if "italic" not in p.stem.lower()]
        return (slanted if italic and slanted else upright or found)[0]

    text = layout.get("font", "Instrument Serif")
    return {"regular": str(locate(text).resolve()), "italic": str(locate(text, True).resolve()),
            "big": str(locate(layout.get("big_font", "Bebas Neue")).resolve())}


def render(a):
    video, layout_file = Path(a.video).resolve(), Path(a.layout)
    for p in (video, layout_file):
        if not p.is_file():
            sys.exit(f"error: {p} not found")
    layout = json.loads(layout_file.read_text(encoding="utf-8"))
    if not layout.get("beats"):
        sys.exit("error: the layout has no beats. Make it with: reel.py behind plan <words.json> --big ... -o layout.json")
    for scene in layout.get("scenes", []):
        if "start" not in scene:
            sys.exit("error: every scene needs a 'start' second")
        own = scene.get("background")
        if scene.get("enter") not in (None, "shatter"):
            sys.exit(f"error: scene enter {scene['enter']}: the only entrance is shatter")
        for key in ("rain_color", "rim"):
            value = scene.get(key)
            if value and (len(str(value)) != 6 or any(c not in "0123456789abcdefABCDEF" for c in str(value))):
                sys.exit(f"error: scene {key} {value} should look like 3DFF7A")
        if own == "code-rain":
            continue
        if own == "warp":
            names = []
            for name in scene.get("pictures", []):
                file = next((p for p in (layout_file.parent / name, Path(name)) if p.is_file()), None)
                if not file or file.suffix.lower() not in PICTURES:
                    sys.exit(f"error: warp picture {name} is not an image that exists")
                names.append(str(file.resolve()))
            scene["pictures"] = names
            continue
        if own and own.startswith("#"):
            if len(own) != 7 or any(c not in "0123456789abcdefABCDEF" for c in own[1:]):
                sys.exit(f"error: scene colour {own} should look like #1F4A45")
        elif own:
            found = next((p for p in (layout_file.parent / own, Path(own)) if p.is_file()), None)
            if not found or found.suffix.lower() not in PICTURES:
                sys.exit(f"error: scene background {own}: use #RRGGBB, code-rain or a picture that exists")
            scene["background"] = str(found.resolve())
    layout.get("scenes", []).sort(key=lambda s: s["start"])
    screens = layout.get("screens")
    if screens:
        timed = all(isinstance(screens.get(k), (int, float)) for k in ("start", "end"))
        if not timed or screens["end"] <= screens["start"] or not isinstance(screens.get("pictures"), list) \
                or not screens["pictures"]:
            sys.exit("error: screens needs 'start', 'end' and 'pictures' (a list of your own image files)")
        found = []
        for name in screens["pictures"]:
            file = next((p for p in (layout_file.parent / name, Path(name)) if p.is_file()), None)
            if not file or file.suffix.lower() not in PICTURES:
                sys.exit(f"error: screens picture {name} is not an image that exists")
            found.append(str(file.resolve()))
        screens["pictures"] = found
    seconds = duration(video)
    if seconds > MAX_SECONDS:
        sys.exit(f"error: {seconds:.0f} s is too long for this style (up to {MAX_SECONDS} s). Use it on the part that "
                 "needs it and join the rest with ffmpeg.")
    background = a.background
    if background not in ("blur", "keep") and not Path(background).is_file():
        sys.exit("error: --background is 'blur', 'keep', a picture or a video file")
    out = Path(a.output).resolve()
    if a.preview and out.suffix.lower() not in (".jpg", ".jpeg"):
        sys.exit("error: with --preview the output is a .jpg sheet")
    if out == video:
        sys.exit("error: write to a new file; the footage is never overwritten")
    out.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="behind-") as tmp:
        tmp = Path(tmp)
        clip = tmp / "clip.mp4"
        ffmpeg("-i", video, "-vf", f"scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,fps={FPS}",
               "-c:v", "libx264", "-crf", "12", "-preset", "fast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", clip)
        (tmp / "frames").mkdir()
        ffmpeg("-i", clip, "-q:v", "2", "-start_number", 0, tmp / "frames" / "%05d.jpg")
        frames = sorted((tmp / "frames").glob("*.jpg"))

        # Cutting out is the slow part, so the mattes are kept next to the project and reused while the video is the same.
        stat = video.stat()
        stamp = f"{video.name} {stat.st_size} {int(stat.st_mtime)} {a.engine}"
        folder = Path(a.mattes) if a.mattes else out.parent / f"{video.stem}.mattes"
        mark = folder / "source.txt"
        mattes = sorted(folder.glob("*.png"))
        if a.mattes:
            if len(mattes) < len(frames):
                sys.exit(f"error: {folder} has {len(mattes)} mattes for {len(frames)} frames")
        elif len(mattes) < len(frames) or not mark.is_file() or mark.read_text(encoding="utf-8") != stamp:
            folder.mkdir(parents=True, exist_ok=True)
            for old in mattes:
                old.unlink()
            print(f"cutting you out of {len(frames)} frames…", flush=True)
            used = make_mattes(a.engine, clip, frames, folder.resolve(), tmp)
            mark.write_text(stamp, encoding="utf-8")
            print(f"cutout done ({used}), kept in {folder}")
            if used == "HyperFrames":
                print("note: this cutout keeps a chair back behind you (only the Mac one removes it). Check the "
                      "shoulders in the preview; best filmed with nothing right behind you.")
            mattes = sorted(folder.glob("*.png"))
        n = min(len(frames), len(mattes))

        background_frames = []
        if background not in ("blur", "keep"):
            if Path(background).suffix.lower() in PICTURES:
                background_frames = [str(Path(background).resolve())]
            else:
                (tmp / "bg").mkdir()
                ffmpeg("-i", background, "-t", f"{n / FPS:.3f}", "-vf",
                       f"scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps={FPS}", "-q:v", "2",
                       tmp / "bg" / "%05d.jpg")
                background_frames = [str(p) for p in sorted((tmp / "bg").glob("*.jpg"))]

        # A replaced room stays still unless movement is asked for; only the untouched video gets the push-in.
        untouched = background == "keep" and not any(s.get("background") for s in layout.get("scenes", []))
        push = a.push if a.push is not None else (0.04 if untouched else 0.0)

        job = {"video": str(clip), "frames": [str(p) for p in frames[:n]], "mattes": [str(p.resolve()) for p in mattes[:n]],
               "layout": layout, "fonts": font_files(layout), "background": background if not background_frames else "file",
               "background_frames": background_frames, "light": a.light, "push": push, "output": str(out),
               "face_model": str(E.FACE_MODEL) if E.FACE_MODEL.exists() else None,
               "preview": [float(x) for x in a.preview.split(",")] if a.preview else None,
               "workers": max(1, min(4, (os.cpu_count() or 2) - 2))}
        job_file = tmp / "job.json"
        job_file.write_text(json.dumps(job), encoding="utf-8")
        return E.in_venv("face", "behind.py", [job_file], quiet=r"^(I|W|E)\d{4} |^INFO:|^WARNING: All log")


def main(argv):
    p = argparse.ArgumentParser(prog="reel.py behind", description=(
        "The 'behind me' style: you cut out, a new background, words as you say them and the key word BEHIND your "
        "head. First `plan` (you choose the big words), edit the layout if you like, then `render`."))
    sub = p.add_subparsers(dest="step", required=True)
    q = sub.add_parser("plan", help="words + the big words -> layout.json")
    q.add_argument("words", help=".words.json of the final cut")
    q.add_argument("--big", required=True, help="the words to put behind the head, in the order said: 'seis,arregla'")
    q.add_argument("-o", "--output", required=True)
    q.add_argument("--no-hook", action="store_true", help="do not show the first words from frame 0")
    q.add_argument("--orbit", action="store_true", help="the words before the first big word circle the head as said")
    q = sub.add_parser("render", help="video + layout.json -> video (or a preview sheet)")
    q.add_argument("video", help="the final cut, vertical, with its sound")
    q.add_argument("layout")
    q.add_argument("-o", "--output", required=True)
    q.add_argument("--background", default="blur", help="blur (your room, out of focus) · keep (untouched) · picture or video")
    q.add_argument("--light", choices=["match", "none"], default="match", help="tint you towards the new background")
    q.add_argument("--push", type=float, help="slow push-in per take; it moves the room too (default 0.04 with "
                                              "--background keep, 0 when the background is replaced)")
    q.add_argument("--engine", choices=["auto", "vision", "hyperframes"], default="auto")
    q.add_argument("--mattes", help="use these grey mattes (00000.png…) instead of cutting out")
    q.add_argument("--preview", help="only these seconds, as a sheet: '0,2.5,5'")
    a = p.parse_args(argv)
    if a.step == "plan":
        if not Path(a.words).is_file():
            sys.exit(f"error: {a.words} not found")
        try:
            layout = behind_plan.write(a.words, [w.strip() for w in a.big.split(",") if w.strip()], a.output, not a.no_hook, a.orbit)
        except ValueError as e:
            sys.exit(f"error: {e}")
        for b in layout["beats"]:
            say = lambda items: " ".join(i[0] for i in items)
            print(f"  {b['start']:6.2f} s  top: {say(b['top']) or '—':28} BIG: {b['big'][0] if b['big'] else '—':12} "
                  f"under: {say(b['bottom']) or '—'}")
        print(f"layout → {a.output}  (show it to the person; then: reel.py behind render … --preview 0,2,4)")
        return 0
    return render(a)
