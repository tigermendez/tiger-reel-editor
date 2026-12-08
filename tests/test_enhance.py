"""`reel.py fx enhance` on synthetic clips. Needs only FFmpeg.  python tests/test_enhance.py"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REEL = Path(__file__).resolve().parent.parent / "skills" / "edit-reel" / "scripts" / "reel.py"
sys.path.insert(0, str(REEL.parent))
import _env as E  # noqa: E402

os.environ.update(E.env())  # finds the FFmpeg that `reel.py setup` installed, which Windows does not have on PATH yet


def run(*cmd):
    return subprocess.run([str(c) for c in cmd], capture_output=True, text=True, encoding="utf-8", errors="replace")


def clip(out, look):
    """2 s, 360x640, with a tone. `look` is a filter that makes it dark or bright."""
    r = run("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=360x640:r=30:d=2", "-f", "lavfi", "-i",
            "sine=f=440:d=2", "-vf", look, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", out)
    assert r.returncode == 0, r.stderr


def luma(path):
    """Mean brightness (0-255) of the video."""
    r = run("ffmpeg", "-v", "error", "-i", path, "-vf",
            "format=yuv420p,signalstats,metadata=print:key=lavfi.signalstats.YAVG:file=-", "-f", "null", "-")
    values = [float(line.rsplit("=", 1)[1]) for line in r.stdout.splitlines() if "YAVG" in line]
    return sum(values) / len(values)


def probe(path, entries, stream):
    return run("ffprobe", "-v", "error", "-select_streams", stream, "-show_entries", entries, "-of", "csv=p=0",
               path).stdout.strip()


class Enhance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.d = Path(cls.tmp.name)
        clip(cls.d / "dark.mp4", "eq=brightness=-0.25:contrast=0.8")
        clip(cls.d / "bright.mp4", "eq=brightness=0.2")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def enhance(self, name, out, *extra):
        r = run(sys.executable, REEL, "fx", "enhance", self.d / name, "-o", self.d / out, *extra)
        self.assertEqual(r.returncode, 0, r.stderr or r.stdout)
        return self.d / out

    def test_keeps_size_length_and_sound(self):
        out = self.enhance("dark.mp4", "same.mp4")
        self.assertEqual(probe(out, "stream=width,height", "v:0"), "360,640")
        self.assertAlmostEqual(float(probe(out, "format=duration", "v:0")), 2.0, delta=0.1)
        self.assertEqual(probe(out, "stream=codec_type", "a:0"), "audio")

    def test_lifts_a_dark_clip(self):
        out = self.enhance("dark.mp4", "lifted.mp4")
        self.assertGreater(luma(out), luma(self.d / "dark.mp4") + 4)

    def test_does_not_wash_out_a_bright_clip(self):
        out = self.enhance("bright.mp4", "kept.mp4")
        self.assertLess(luma(out), luma(self.d / "bright.mp4") + 2)

    def test_compare_picture_shows_before_and_after_side_by_side(self):
        self.enhance("dark.mp4", "cmp.mp4", "--compare", self.d / "cmp.jpg")
        w, h = map(int, probe(self.d / "cmp.jpg", "stream=width,height", "v:0").split(","))
        self.assertEqual((w, h), (360 * 2 + 12, 640))


if __name__ == "__main__":
    unittest.main()
