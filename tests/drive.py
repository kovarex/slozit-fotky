"""Drives the real window through a whole job. Run it inside a (headless)
Wayland session, see tests/run.sh:  drive.py PHOTO_FOLDER SCREENSHOT_DIR"""
import importlib.util
import shutil
import subprocess
import sys
import time
from pathlib import Path

from gi.repository import GLib

root = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("app", root / "slozit-fotky.py")
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)
folder, shots = Path(sys.argv[1]), Path(sys.argv[2])
failures = []


def check(what, ok):
    print("ok  " if ok else "FAIL", what, flush=True)
    if not ok:
        failures.append(what)


def results():
    return sorted(folder.glob("Složeno*"))


def clean():
    return not list(folder.glob(".slozit*"))


def shot(name):
    subprocess.run(["grim", str(shots / f"{name}.png")])


def until(cond, limit):
    end = time.monotonic() + limit
    while not cond() and time.monotonic() < end:
        yield 100
    yield 400


def scenario(a):
    yield 4000
    w = a.get_active_window()
    page = w.stack.get_visible_child_name
    total = len(w.thumbs)
    one = w.thumbs[1].path
    check("photos found", total > 2 and w.start_button.get_sensitive())
    shot("1-photos")

    w.thumbs[0].button.emit("clicked")
    yield 300
    check("a click leaves a photo out", len(w.chosen()) == total - 1)

    new = folder / "capture999999.jpg"
    shutil.copy(w.thumbs[1].path, new)
    yield 3000
    check("a new photo appears by itself", any(t.path == new for t in w.thumbs))
    check("the left out photo stays out", w.thumbs[0].path not in w.chosen())
    new.unlink()
    yield 3000
    check("a deleted photo goes away", len(w.thumbs) == total)

    w.start_button.emit("clicked")
    yield 5000
    check("progress is shown", page() == "progress" and w.bar.get_fraction() > 0)
    shot("2-progress")
    w.cancel()
    yield from until(lambda: page() == "photos", 10)
    check("cancel leaves nothing behind", page() == "photos" and clean() and not results())

    t = time.monotonic()
    w.start_button.emit("clicked")
    yield from until(lambda: page() != "progress", 300)
    print(f"stacked {total - 1} photos in {time.monotonic() - t:.0f} s", flush=True)
    check("one result, next to the photos", page() == "result" and len(results()) == 1 and clean())
    shot("3-result")

    w.back_to_photos()
    yield 1500
    check("the result is not offered as a photo", len(w.thumbs) == total)

    bad = folder / "capture999998.jpg"
    bad.write_bytes(b"not a photo")
    yield 3000
    w.open_photos([one, bad])
    yield 500
    w.start_button.emit("clicked")
    yield 800
    check("a broken photo is refused", w.process is None and page() == "photos")
    shot("4-broken")
    bad.unlink()

    mixed = [one.with_name(f"mixed{i}.jpg") for i in (1, 2)]
    subprocess.run(["magick", one, "-rotate", "180", mixed[1]])
    shutil.copy(one, mixed[0])
    w.open_photos(mixed)
    w.start_button.emit("clicked")
    yield from until(lambda: page() != "progress", 30)
    check("photos that don't match are named", page() == "result" or "mixed1" in w.failure[1])
    print(w.failure, flush=True)
    shot("5-mismatch")
    for p in mixed:
        p.unlink()
    for r in results()[1:]:
        r.unlink()

    w.open_folder(folder)
    yield 1500
    w.start_button.emit("clicked")
    yield 2500
    w.close()
    yield 1000
    check("closing while stacking cleans up", clean() and len(results()) == 1)


def main():
    a = app.App()
    # Never reaches an already open window of the real app.
    a.set_flags(a.get_flags() | app.Gio.ApplicationFlags.NON_UNIQUE)
    a.hold()
    steps = scenario(a)

    def step():
        try:
            GLib.timeout_add(next(steps), step)
        except StopIteration:
            a.quit()
        except Exception as e:
            failures.append(repr(e))
            print("FAIL", repr(e), flush=True)
            a.quit()
        return False

    GLib.idle_add(step)
    a.run([])
    sys.exit(bool(failures))


main()
