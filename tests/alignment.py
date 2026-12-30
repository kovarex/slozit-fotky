#!/usr/bin/python3
"""Checks that something that slides during the shooting doesn't smear the rest of the result.
Makes its own photos, so it needs only the engine and ImageMagick:  tests/alignment.py [ENGINE]"""
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

engine = sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "engine/focus-stack"
PHOTOS = 10
WIDTH, HEIGHT = 1600, 1200
STRIPE = WIDTH // PHOTOS  # Each is in focus on another photo
LABEL = (800, 800, 600, 300)  # Its place on the first photo and its size
SLIDE = 9  # How far the label moves between photos
PATCH, SEARCH = 64, 24
failures = 0
# Many run at once, and searching on more threads sometimes crashes ImageMagick 7.1.2
os.environ["OMP_NUM_THREADS"] = "1"


def magick(*args):
    subprocess.run(["magick", *map(str, args)], check=True)


def take_photo(t, i):
    """The subject lies askew, so that every photo has another stripe of it in focus. The label
    is sharp on the last ones. Refocusing also makes the picture a bit bigger every time."""
    stripes = []
    for s in range(PHOTOS):
        # Blurred with a margin, or the stripes would have edges
        stripes += ["(", t / "subject.png", "-crop", f"{STRIPE + 80}x{HEIGHT}+{s * STRIPE - 40}+0", "-blur",
                    f"0x{abs(s - i) + 0.01}", "-crop", f"{STRIPE}x{HEIGHT}+{s * STRIPE}+0", "+repage", ")"]
    x, y, _, _ = LABEL
    magick(*stripes, "+append",
           "(", t / "label.png", "-bordercolor", "none", "-border", 40, "-channel", "RGBA",
           "-blur", f"0x{PHOTOS - 1 - i + 0.01}", ")", "-geometry", f"+{x - 40 + i * SLIDE}+{y - 40}", "-composite",
           "-virtual-pixel", "mirror", "-distort", "SRT", f"{1 + 0.002 * (i - PHOTOS // 2)},0", "-quality", 97, t / f"photo{i}.jpg")


def difference(t, x, y, sharp):
    """How a small piece of a sharp picture differs from the most similar place in the result:
    0 is not at all, 1 as much as from plain gray."""
    piece = ["(", t / sharp, "-crop", f"{PATCH}x{PATCH}+{x}+{y}", "+repage", ")"]
    size = PATCH + 2 * SEARCH
    around = ["(", t / "result.png", "-crop", f"{size}x{size}+{x - SEARCH}+{y - SEARCH}", "+repage", ")"]
    out = subprocess.run(["magick", "compare", "-metric", "RMSE", "-dissimilarity-threshold", "1", "-subimage-search", *map(str, around + piece), "null:"],
                         capture_output=True, text=True).stderr
    contrast = subprocess.run(["magick", *map(str, piece), "-format", "%[fx:standard_deviation]", "info:"],
                              capture_output=True, text=True).stdout
    return float(re.search(r"\((.+?)\)", out)[1]) / float(contrast)


def check(what, pieces, t, sharp, pool):
    global failures
    found = list(pool.map(lambda at: difference(t, *at, sharp), pieces))
    average, worst = sum(found) / len(found), max(found)
    ok = average < 0.35 and worst < 0.6
    failures += not ok
    print("ok  " if ok else "FAIL", f"{what}: differs by {average:.2f}, in the worst place by {worst:.2f}", flush=True)


with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(8) as pool:
    t = Path(folder)
    magick("-size", f"{WIDTH}x{HEIGHT}", "-seed", 1, "xc:gray", "+noise", "random", "-colorspace", "gray", "-blur", "0x2",
           "-auto-level", "+level", "35%,65%", t / "subject.png")
    # Drawn letters, because ImageMagick doesn't have a font everywhere
    magick("-size", "{2}x{3}".format(*LABEL), "xc:white", "-fill", "none", "-stroke", "black", "-strokewidth", 24, "-draw",
           "polyline 130,100 70,100 70,200 130,200 line 70,150 120,150 line 160,100 250,100 line 205,100 205,200 "
           "line 285,100 285,200 line 355,100 355,200 line 285,150 355,150 polyline 440,200 440,100 390,170 460,170 "
           "circle 520,125 520,102 circle 520,175 520,152", t / "label.png")
    list(pool.map(lambda i: take_photo(t, i), range(PHOTOS)))
    subprocess.run([engine, f"--output={t / 'cropped.jpg'}", "--jpgquality=97", "--no-opencl",
                    *(t / f"photo{i}.jpg" for i in range(PHOTOS))], check=True, stdout=subprocess.DEVNULL)
    # The result is only cropped a bit, otherwise it looks like the middle photo
    magick(t / "cropped.jpg", "-gravity", "center", "-background", "gray", "-extent", f"{WIDTH}x{HEIGHT}", t / "result.png")

    x, y, w, h = LABEL
    beside = [(a, b) for a in range(80, WIDTH - 140, 120) for b in range(80, HEIGHT - 140, 120)
              if not (x - 140 < a < x + w + PHOTOS * SLIDE + 60 and b > y - 140)]
    check("the subject is not smeared", beside, t, "subject.png", pool)
    magick("-size", f"{WIDTH}x{HEIGHT}", "xc:gray", t / "label.png", "-geometry", f"+{x + PHOTOS // 2 * SLIDE}+{y}",
           "-composite", t / "label-only.png")
    letters = [(x + PHOTOS // 2 * SLIDE + a, y + 110) for a in range(40, w - 100, 80)]
    check("the label is there once and sharp", letters, t, "label-only.png", pool)
sys.exit(failures > 0)
