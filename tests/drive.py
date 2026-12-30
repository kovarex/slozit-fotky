"""Drives the real window through a whole job. Run it inside a (headless)
Wayland session, see tests/run.sh:  drive.py PHOTO_FOLDER SCREENSHOT_DIR [series|clicks|job|batch]"""
import importlib.util
import os
import shutil
import socket
import struct
import subprocess
import sys
import time
from pathlib import Path

import gi

gi.require_version("Graphene", "1.0")
from gi.repository import GLib, Graphene  # noqa: E402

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


def plug_in_mouse():
    """A headless session has no mouse, so the compositor's cursor commands would
    reach no window. This adds a virtual one, which lasts as long as the socket."""
    s = socket.socket(socket.AF_UNIX)
    s.connect(os.path.join(os.environ["XDG_RUNTIME_DIR"], os.environ["WAYLAND_DISPLAY"]))
    s.settimeout(5)

    def send(obj, opcode, body):
        s.sendall(struct.pack("=IHH", obj, opcode, 8 + len(body)) + body)

    def read(n):
        data = b""
        while len(data) < n:
            part = s.recv(n - len(data))
            if not part:
                raise OSError("the compositor hung up")
            data += part
        return data

    send(1, 1, struct.pack("=I", 2))  # wl_display.get_registry
    send(1, 0, struct.pack("=I", 3))  # wl_display.sync
    want = b"zwlr_virtual_pointer_manager_v1"
    name, obj = None, 0
    while obj != 3:
        obj, opcode, size = struct.unpack("=IHH", read(8))
        body = read(size - 8)
        if obj == 2 and opcode == 0 and body[8:].startswith(want + b"\0"):
            name = struct.unpack("=I", body[:4])[0]
    text = want + b"\0"
    send(2, 0, struct.pack("=II", name, len(text)) + text.ljust((len(text) + 3) // 4 * 4, b"\0")
         + struct.pack("=II", 1, 4))  # wl_registry.bind
    send(4, 0, struct.pack("=II", 0, 5))  # create_virtual_pointer
    return s


def click(w, thumb, shift=False):
    """A real mouse click, through the compositor. The window fills the output."""
    ok, at = thumb.button.compute_point(w, Graphene.Point().init(50, 50))
    # Where the surface begins within the window (shadows)
    dx, dy = w.get_surface_transform()
    moves = [f"seat - cursor set {round(at.x + dx)} {round(at.y + dy)}",
             "seat - cursor press button1", "seat - cursor release button1"]
    held = subprocess.Popen(["wtype", "-M", "shift", "-s", "700", "-m", "shift"]) if shift else None
    yield 300
    for move in moves:
        subprocess.run(["swaymsg", move], stdout=subprocess.DEVNULL)
        yield 50
    yield 600
    if held:
        held.wait()


def clicks(a):
    """Choosing photos with the mouse and Shift."""
    mouse = plug_in_mouse()
    yield 4000
    w = a.get_active_window()

    def chosen():
        return [i for i, t in enumerate(w.thumbs) if t.button.get_active()]

    check("nothing is chosen at first", chosen() == [] and not w.start_button.get_sensitive())
    shot("1a-start")
    yield from click(w, w.thumbs[1], shift=True)
    check("Shift+click with nothing clicked before is a click", chosen() == [1])
    yield from click(w, w.thumbs[1])
    check("another click leaves the photo out", chosen() == [])
    yield from click(w, w.thumbs[2])
    yield from click(w, w.thumbs[12], shift=True)
    check("Shift+click adds everything between", chosen() == list(range(2, 13)))
    shot("1b-shift")
    yield from click(w, w.thumbs[10])
    yield from click(w, w.thumbs[4], shift=True)
    check("and leaves it out, also backwards", chosen() == [2, 3, 11, 12])
    yield from click(w, w.thumbs[6])
    check("a click after that changes one photo", chosen() == [2, 3, 6, 11, 12])
    w.set_many(w.thumbs, False)
    w.last_clicked = None
    mouse.close()


def series(a):
    """Splitting the folder into series by what is in the photos."""
    yield 4000
    w = a.get_active_window()
    sizes = lambda: [len(photos) for _, photos in w.series]
    total = len(w.thumbs)
    check("photos of one subject are one series", sizes() == [total])
    # Same time as the rest, different picture
    source = w.thumbs[-1].path
    other = [folder / f"zz{i}.jpg" for i in (1, 2, 3)]
    subprocess.run(["magick", source, "-rotate", "180", other[0]])
    for p in other[1:]:
        shutil.copy(other[0], p)
    for p in other:
        os.utime(p, (source.stat().st_mtime,) * 2)
    yield 4000
    check("a different picture starts a new series", sizes() == [3, total, total + 3])
    check("the newest series is shown", [t.path for t in w.thumbs] == other)
    shot("0-series")
    other[1].write_bytes(b"not a photo")
    yield 3000
    check("a broken photo doesn't split a series", sizes() == [3, total, total + 3])
    os.utime(source, (1, 1))
    yield 3000
    check("the time doesn't matter", sizes() == [3, total, total + 3])
    for p in other:
        p.unlink()
    yield 3000


def batch(a):
    """Stacking all series in the folder at once."""
    yield 4000
    w = a.get_active_window()
    page = w.stack.get_visible_child_name
    check("one series doesn't offer stacking all", not w.all_button.get_visible())
    everything = [t.path for t in w.thumbs]
    for p in everything[8:]:
        p.unlink()
    # A good series, one that looks alike but differs in size, and one lone photo
    second = [folder / f"zz{i}.jpg" for i in range(4)]
    for p, source in zip(second, everything):
        subprocess.run(["magick", source, "-rotate", "180", p])
    broken = [folder / f"zzz{i}.jpg" for i in (1, 2)]
    subprocess.run(["magick", everything[0], "-flop", broken[0]])
    subprocess.run(["magick", broken[0], "-resize", "50%", broken[1]])
    subprocess.run(["magick", everything[0], "-rotate", "90", folder / "zzzz.jpg"])
    originals = {p: p.read_bytes() for p in folder.iterdir()}
    yield 5000
    print([s[0] for s in w.series], flush=True)
    check("only series of two and more count", [len(p) for p in w.stackable] == [8, 4, 2])
    check("stacking all is offered", w.all_button.get_visible())
    shot("6-offer")

    w.start_all()
    yield from until(lambda: w.batch.current == 1, 60)
    check("progress covers all series", page() == "progress" and w.bar.get_fraction() >= 8 / 14)
    shot("7-batch")
    w.cancel()
    yield from until(lambda: page() != "progress", 10)
    check("cancelling keeps what is done", page() == "result" and len(results()) == 1 and clean())
    results()[0].unlink()

    w.back_to_photos()
    yield 1500
    w.all_button.emit("clicked")
    yield from until(lambda: page() != "progress", 120)
    print([p.name for p in results()], w.result_label.get_label(), flush=True)
    shot("8-all")
    check("one result per series", page() == "result" and clean() and w.batch is None
          and [p.stem.split(" – ")[1] for p in results()][:2]
          == [f"{everything[0].stem} až {everything[7].stem}", "zz0 až zz3"])
    check("a series that fails is skipped and named", len(results()) == 2
          and "2 z 3" in w.result_label.get_label() and "zzz1 až zzz2" in w.result_label.get_label())
    w.back_to_photos()
    yield 1500
    engine, app.ENGINE = app.ENGINE, Path("/usr/bin/false")
    w.start_all()
    yield from until(lambda: page() != "progress", 20)
    check("nothing done is said plainly", page() == "photos" and len(results()) == 2 and clean()
          and w.failure[0].startswith("Žádnou"))
    app.ENGINE = engine
    check("the originals are untouched", all(p.read_bytes() == b for p, b in originals.items()))


def job(a):
    """A whole job, from the photos to the result."""
    yield 4000
    w = a.get_active_window()
    page = w.stack.get_visible_child_name
    total = len(w.thumbs)
    one = w.thumbs[1].path
    w.set_many(w.thumbs, True)
    check("photos found", total > 2 and w.start_button.get_sensitive())
    shot("1-photos")

    out = w.thumbs[0].path
    w.thumbs[0].button.emit("clicked")
    yield 300
    check("a click leaves a photo out", len(w.chosen()) == total - 1)

    new = folder / "capture999999.jpg"
    shutil.copy(w.thumbs[1].path, new)
    yield 3000
    check("a new photo appears by itself", any(t.path == new for t in w.thumbs))
    check("and is not chosen, the others stay", new not in w.chosen() and len(w.chosen()) == total - 1)
    check("the left out photo stays out", out in [t.path for t in w.thumbs] and out not in w.chosen())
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
    size = lambda p: app.GdkPixbuf.Pixbuf.get_file_info(str(p))[1:]
    small, full = size(results()[0]), size(one)
    check("it is a TIFF in the resolution of the photos",
          results()[0].suffix == ".tif" and small[0] > 0.9 * full[0] and small[1] > 0.9 * full[1])
    shot("3-result")

    w.back_to_photos()
    yield 1500
    check("the result is not offered as a photo", len(w.thumbs) == total)

    bad = folder / "capture999998.jpg"
    bad.write_bytes(b"not a photo")
    yield 3000
    w.open_photos([one, bad])
    yield 500
    check("dropped photos are chosen", len(w.chosen()) == 2)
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
    check("nothing is chosen in a folder opened again", w.chosen() == [])
    w.set_many(w.thumbs, True)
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
    only = sys.argv[3:]
    steps = (wait for part in (series, clicks, job, batch) if not only or part.__name__ in only
             for wait in part(a))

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
