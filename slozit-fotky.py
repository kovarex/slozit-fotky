#!/usr/bin/python3
"""Složit fotky: a simple window around focus-stack.

Pick a folder (or drop photos), press one button, get one sharp picture.
Originals are only ever read; the result is a new file next to them.
"""
import os
import re
import signal
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GdkPixbuf, Gio, GLib, Gtk  # noqa: E402

APP_ID = "com.kovarex.SlozitFotky"
ENGINE = Path(__file__).resolve().parent / "engine" / "focus-stack"
DEFAULT_FOLDER = Path.home() / "Pictures" / "Capture"
STATE_FILE = Path(GLib.get_user_state_dir()) / "slozit-fotky" / "folder"
EXTENSIONS = {".jpg", ".jpeg", ".png", ".tif", ".tiff"}
RAW_EXTENSIONS = {".cr2", ".cr3", ".nef", ".arw", ".dng"}
RESULT_PREFIX = "Složeno "
TEMP_PREFIX = ".slozit-fotky-"
SERIES_GAP = 120  # seconds without a photo that separate two series
THUMB = 120
# focus-stack announces about this many steps per photo. Its own total only
# grows to the final number as the photos load, so the bar would jump back.
STEPS_PER_PHOTO = 5.28


def natural_key(path):
    return [(0, int(p), "") if p.isdigit() else (1, 0, p.lower())
            for p in re.split(r"(\d+)", path.name) if p]


def is_photo(path):
    return (path.suffix.lower() in EXTENSIONS
            and not path.name.startswith((".", RESULT_PREFIX))
            and path.is_file())


def taken_at(path):
    """(seconds, trustworthy date). Reads the EXIF date, else the file time."""
    mtime = path.stat().st_mtime
    try:
        with open(path, "rb") as f:
            stamps = re.findall(rb"(\d{4}:\d\d:\d\d \d\d:\d\d:\d\d)\0", f.read(65536))
        if stamps:
            t = time.mktime(time.strptime(stamps[-1].decode(), "%Y:%m:%d %H:%M:%S"))
            return t, mtime
    except (OSError, ValueError, OverflowError):
        pass
    return mtime, mtime


def split_series(photos):
    """Photos in name order, cut wherever nothing was shot for a while."""
    series, last = [], None
    for path in photos:
        try:
            t, mtime = taken_at(path)
        except OSError:
            continue
        if last is None or abs(t - last) > SERIES_GAP:
            series.append(([], t, mtime))
        series[-1][0].append(path)
        last = t
    return series


def series_label(t, mtime, count):
    # The camera forgets its clock and falls back to the year 2000; the time
    # the file was saved is more useful then.
    when = time.localtime(t if time.localtime(t).tm_year > 2010 else mtime)
    return f"{when.tm_mday}. {when.tm_mon}. {time.strftime('%H:%M', when)} – {photos_text(count)}"


def photos_text(n):
    return f"{n} {'fotka' if n == 1 else 'fotky' if 2 <= n <= 4 else 'fotek'}"


def result_path(folder):
    base = RESULT_PREFIX + time.strftime("%Y-%m-%d %H-%M-%S")
    path, n = folder / f"{base}.jpg", 2
    while path.exists():
        path, n = folder / f"{base} ({n}).jpg", n + 1
    return path


class Thumb(Gtk.FlowBoxChild):
    """A photo that a click adds to or leaves out of the stack."""

    def __init__(self, path, on_toggle, on_click, on_shift_click):
        super().__init__(focusable=False)
        self.path = path
        self.picture = Gtk.Picture(content_fit=Gtk.ContentFit.COVER,
                                   width_request=THUMB, height_request=130)
        self.check = Gtk.Image(icon_name="object-select-symbolic", halign=Gtk.Align.END,
                               valign=Gtk.Align.START, margin_top=6, margin_end=6,
                               css_classes=["thumb-check"])
        overlay = Gtk.Overlay(child=self.picture)
        overlay.add_overlay(self.check)
        self.button = Gtk.ToggleButton(child=overlay, active=True, tooltip_text=path.name,
                                       css_classes=["thumb", "flat"], overflow=Gtk.Overflow.HIDDEN)
        self.button.connect("toggled", self._toggled, on_toggle)
        self.button.connect("clicked", lambda *_: on_click(self))
        # Outside the button, so that claiming the press keeps it from the button.
        press = Gtk.GestureClick(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        press.connect("pressed", self._pressed, on_shift_click)
        self.add_controller(press)
        self.set_child(self.button)

    def _pressed(self, press, _n, _x, _y, on_shift_click):
        if press.get_current_event_state() & Gdk.ModifierType.SHIFT_MASK and on_shift_click(self):
            press.set_state(Gtk.EventSequenceState.CLAIMED)

    def _toggled(self, button, on_toggle):
        self.check.set_visible(button.get_active())
        on_toggle()


class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Složit fotky",
                         default_width=1100, default_height=780)
        self.folder = None
        self.dropped = None  # photos dropped one by one, instead of a folder
        self.series = []
        self.thumbs = []
        self.last_clicked = None  # path of the photo a Shift+click continues from
        self.toggling_many = False
        self.monitor = None
        self.reload_id = 0
        self.generation = 0
        self.process = None
        self.cancelled = False
        self.result = None
        self.failure = None
        self.pool = ThreadPoolExecutor(max_workers=6)

        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.stack.add_named(self._photos_page(), "photos")
        self.stack.add_named(self._progress_page(), "progress")
        self.stack.add_named(self._result_page(), "result")

        self.folder_button = Gtk.Button(child=Adw.ButtonContent(
            icon_name="folder-open-symbolic", label="Vybrat složku…"))
        self.folder_button.connect("clicked", self.choose_folder)
        header = Adw.HeaderBar()
        header.pack_start(self.folder_button)
        view = Adw.ToolbarView(content=self.stack)
        view.add_top_bar(header)
        self.set_content(view)

        drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        drop.connect("drop", self.on_drop)
        self.add_controller(drop)
        self.connect("close-request", self.on_close)

        self.open_folder(self._remembered_folder())
        self.start_button.grab_focus()

    # Pages

    def _photos_page(self):
        self.where = Gtk.Label(xalign=0, hexpand=True, ellipsize=3, css_classes=["dim-label"])
        self.series_list = Gtk.StringList()
        self.series_menu = Gtk.DropDown(model=self.series_list)
        self.series_handler = self.series_menu.connect("notify::selected", self.show_series)
        self.series_box = Gtk.Box(spacing=8)
        self.series_box.append(Gtk.Label(label="Série:"))
        self.series_box.append(self.series_menu)
        top = Gtk.Box(spacing=12, margin_top=10, margin_bottom=6, margin_start=16, margin_end=16)
        top.append(self.where)
        top.append(self.series_box)

        self.flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True,
                                min_children_per_line=2, max_children_per_line=12, row_spacing=4, column_spacing=4,
                                valign=Gtk.Align.START, margin_start=12, margin_end=12)
        scroll = Gtk.ScrolledWindow(child=self.flow, vexpand=True)
        self.empty = Adw.StatusPage(icon_name="image-x-generic-symbolic", vexpand=True)
        self.photo_area = Gtk.Stack()
        self.photo_area.add_named(scroll, "grid")
        self.photo_area.add_named(self.empty, "empty")

        self.start_button = Gtk.Button(css_classes=["suggested-action", "pill", "big"],
                                       halign=Gtk.Align.CENTER)
        self.start_button.connect("clicked", self.start)
        self.hint = Gtk.Label(css_classes=["dim-label"], wrap=True, justify=Gtk.Justification.CENTER)
        bottom = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8,
                         margin_top=12, margin_bottom=16)
        bottom.append(self.start_button)
        bottom.append(self.hint)

        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.append(top)
        page.append(self.photo_area)
        page.append(bottom)
        return page

    def _progress_page(self):
        self.progress_title = Gtk.Label(css_classes=["title-1"])
        self.bar = Gtk.ProgressBar(show_text=True, width_request=500)
        self.progress_note = Gtk.Label(css_classes=["dim-label"])
        cancel = Gtk.Button(label="Zrušit", css_classes=["pill"], halign=Gtk.Align.CENTER)
        cancel.connect("clicked", self.cancel)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24,
                       halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        for w in (self.progress_title, self.bar, self.progress_note, cancel):
            page.append(w)
        return page

    def _result_page(self):
        self.result_picture = Gtk.Picture(content_fit=Gtk.ContentFit.CONTAIN, vexpand=True,
                                          margin_start=16, margin_end=16, margin_top=8)
        self.result_label = Gtk.Label(wrap=True, css_classes=["dim-label"])
        buttons = Gtk.Box(spacing=12, halign=Gtk.Align.CENTER)
        for label, action, style in (
                ("Otevřít fotku", lambda *_: self.launch(folder=False), ["pill", "suggested-action"]),
                ("Ukázat ve složce", lambda *_: self.launch(folder=True), ["pill"]),
                ("Složit další", self.back_to_photos, ["pill"])):
            b = Gtk.Button(label=label, css_classes=style)
            b.connect("clicked", action)
            buttons.append(b)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_bottom=16)
        for w in (self.result_picture, self.result_label, buttons):
            page.append(w)
        return page

    # Choosing photos

    def _remembered_folder(self):
        try:
            folder = Path(STATE_FILE.read_text().strip())
            if folder.is_dir():
                return folder
        except OSError:
            pass
        return DEFAULT_FOLDER if DEFAULT_FOLDER.is_dir() else None

    def choose_folder(self, *_):
        dialog = Gtk.FileDialog(title="Vyberte složku s fotkami")
        if self.folder:
            dialog.set_initial_folder(Gio.File.new_for_path(str(self.folder)))
        dialog.select_folder(self, None, self._folder_chosen)

    def _folder_chosen(self, dialog, res):
        try:
            chosen = dialog.select_folder_finish(res)
        except GLib.Error:
            return  # dismissed
        if chosen and chosen.get_path():
            self.open_folder(Path(chosen.get_path()))

    def on_drop(self, _target, files, _x, _y):
        if self.process:
            return False
        paths = [Path(f.get_path()) for f in files.get_files() if f.get_path()]
        folders = [p for p in paths if p.is_dir()]
        photos = [p for p in paths if is_photo(p)]
        if folders:
            self.open_folder(folders[0])
        elif photos:
            self.open_photos(photos)
        else:
            return False
        return True

    def open_folder(self, folder):
        self.folder, self.dropped = folder, None
        if self.monitor:
            self.monitor.cancel()
            self.monitor = None
        if folder:
            try:
                STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
                STATE_FILE.write_text(str(folder))
            except OSError:
                pass
            try:
                # Photos keep arriving from the camera while the window is open.
                self.monitor = Gio.File.new_for_path(str(folder)).monitor_directory(
                    Gio.FileMonitorFlags.WATCH_MOVES, None)
                self.monitor.connect("changed", self.on_folder_changed)
            except GLib.Error:
                pass
        self.stack.set_visible_child_name("photos")
        self.reload()

    def open_photos(self, photos):
        if self.monitor:
            self.monitor.cancel()
            self.monitor = None
        self.folder, self.dropped = photos[0].parent, sorted(photos, key=natural_key)
        self.stack.set_visible_child_name("photos")
        self.reload()

    def on_folder_changed(self, _monitor, file, *_):
        name = file.get_basename() or ""
        if not name.startswith((".", RESULT_PREFIX)):
            if self.reload_id:
                GLib.source_remove(self.reload_id)
            self.reload_id = GLib.timeout_add(1000, self._delayed_reload)

    def _delayed_reload(self):
        self.reload_id = 0
        if not self.process:
            self.reload()
        return GLib.SOURCE_REMOVE

    def reload(self):
        names = []
        if self.dropped:
            photos = [p for p in self.dropped if p.exists()]
        else:
            try:
                names = list(self.folder.iterdir()) if self.folder else []
            except OSError:
                names = []
            photos = sorted((p for p in names if is_photo(p)), key=natural_key)
        self.has_raw = any(p.suffix.lower() in RAW_EXTENSIONS for p in names)
        self.where.set_label(str(self.folder).replace(str(Path.home()), "~", 1) if self.folder else "")

        # Dropped photos were picked by hand, so they are one series.
        cut = [] if self.dropped else split_series(photos)
        self.series = [(series_label(t, m, len(p)), p) for p, t, m in reversed(cut)]
        if len(self.series) != 1:
            everything = (f"Všechno – {photos_text(len(photos))}", photos)
            self.series.append(everything)
        self.series_menu.handler_block(self.series_handler)
        self.series_list.splice(0, self.series_list.get_n_items(), [s[0] for s in self.series])
        self.series_menu.set_selected(0)
        self.series_menu.handler_unblock(self.series_handler)
        self.series_box.set_visible(len(self.series) > 1 and not self.dropped)
        self.show_series()

    def show_series(self, *_):
        self.generation += 1
        index = self.series_menu.get_selected()
        photos = self.series[index][1] if index < len(self.series) else []
        # A photo left out by hand stays out when new ones arrive.
        left_out = {t.path for t in self.thumbs if not t.button.get_active()}
        self.flow.remove_all()
        self.thumbs = [Thumb(p, self.update_button, self.on_click, self.on_shift_click) for p in photos]
        for thumb in self.thumbs:
            self.flow.append(thumb)
            self.pool.submit(self._load_thumb, thumb, self.generation)
        self.set_many([t for t in self.thumbs if t.path in left_out], False)
        if photos:
            self.photo_area.set_visible_child_name("grid")
        else:
            self.photo_area.set_visible_child_name("empty")
            if self.has_raw:
                self.empty.set_title("Jsou tu jen fotky RAW")
                self.empty.set_description("Program umí skládat fotky JPG. Nastavte ve fotoaparátu ukládání do JPG.")
            else:
                self.empty.set_title("Žádné fotky")
                self.empty.set_description("Vyberte složku s fotkami, nebo je sem přetáhněte myší.")
        self.update_button()

    def _load_thumb(self, thumb, generation):
        if generation != self.generation:
            return
        try:
            pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(thumb.path), 200, -1, True)
            pixbuf = pixbuf.apply_embedded_orientation() or pixbuf
        except GLib.Error:
            return
        GLib.idle_add(lambda: thumb.picture.set_paintable(Gdk.Texture.new_for_pixbuf(pixbuf)) and False)

    def on_click(self, thumb):
        self.last_clicked = thumb.path

    def on_shift_click(self, thumb):
        """Gives everything from the last clicked photo to this one the state of
        the former. False when there is nothing to continue from."""
        paths = [t.path for t in self.thumbs]
        if self.last_clicked not in paths:
            return False  # an ordinary click then
        first, last = paths.index(self.last_clicked), paths.index(thumb.path)
        self.set_many(self.thumbs[min(first, last):max(first, last) + 1],
                      self.thumbs[first].button.get_active())
        return True

    def set_many(self, thumbs, active):
        # Counting the chosen photos after each one would be slow with hundreds.
        self.toggling_many = True
        for thumb in thumbs:
            thumb.button.set_active(active)
        self.toggling_many = False
        self.update_button()

    def chosen(self):
        return [t.path for t in self.thumbs if t.button.get_active()]

    def update_button(self):
        if self.toggling_many:
            return
        n = len(self.chosen())
        self.start_button.set_label(f"Složit {photos_text(n)}" if n > 1 else "Složit")
        self.start_button.set_sensitive(n > 1)
        if n > 1:
            self.hint.set_label("Kliknutím na fotku ji vynecháte. Další kliknutí se Shiftem "
                                "udělá totéž se všemi fotkami mezi nimi.")
        else:
            self.hint.set_label("Ke složení jsou potřeba aspoň dvě fotky." if self.thumbs else "")

    # Stacking

    def start(self, *_):
        photos = self.chosen()
        sizes = set()
        for p in photos:
            info = GdkPixbuf.Pixbuf.get_file_info(str(p))
            if info[0] is None:
                return self.fail(f"Fotku {p.name} nejde přečíst.", "Vynechte ji kliknutím a zkuste to znovu.")
            sizes.add((info.width, info.height))
        if len(sizes) > 1:
            return self.fail("Fotky nemají stejnou velikost.",
                             "Skládat jde jen fotky z jedné série, stejně velké a stejně otočené.")
        self.cancelled = False
        self.temp = self.folder / f"{TEMP_PREFIX}{os.getpid()}.jpg"
        try:
            self.process = Gio.Subprocess.new(
                [str(ENGINE), f"--output={self.temp}", "--jpgquality=97", "--threads=16", "--no-opencl",
                 *map(str, photos)],
                Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_MERGE)
        except GLib.Error as e:
            return self.fail("Skládání nejde spustit.", e.message)
        self.folder_button.set_sensitive(False)
        self.progress_title.set_label(f"Skládám {photos_text(len(photos))}…")
        self.bar.set_fraction(0)
        self.bar.set_text("0 %")
        self.started = time.monotonic()
        self.progress_note.set_label("")
        self.stack.set_visible_child_name("progress")
        threading.Thread(target=self._follow, daemon=True,
                         args=(self.process, len(photos) * STEPS_PER_PHOTO)).start()

    def _follow(self, process, expected):
        """Reads progress like "[ 47/634] Load x.jpg" until the engine exits."""
        fd = process.get_stdout_pipe().get_fd()
        tail, shown = b"", 0
        while chunk := os.read(fd, 4096):
            tail = (tail + chunk)[-8000:]
            steps = re.findall(rb"\[\s*(\d+)/\s*(\d+)\]", tail)
            if steps:
                done, total = map(int, steps[-1])
                shown = max(shown, min(0.99, done / max(total, expected)))
                GLib.idle_add(self._show_progress, shown)
        process.wait(None)
        ok = process.get_if_exited() and process.get_exit_status() == 0
        GLib.idle_add(self._finished, ok, tail.decode(errors="replace"))

    def _show_progress(self, fraction):
        self.bar.set_fraction(fraction)
        self.bar.set_text(f"{fraction * 100:.0f} %")
        elapsed = time.monotonic() - self.started
        if fraction > 0.15 and elapsed > 3:
            left = elapsed / fraction - elapsed
            self.progress_note.set_label(
                "Už jen chvilku" if left < 8 else
                f"Zbývá asi {round(left / 5) * 5} sekund" if left < 90 else
                f"Zbývá asi {round(left / 60)} min")
        return GLib.SOURCE_REMOVE

    def _finished(self, ok, output):
        self.process = None
        self.folder_button.set_sensitive(True)
        if self.cancelled:
            self.temp.unlink(missing_ok=True)
            self.stack.set_visible_child_name("photos")
            return GLib.SOURCE_REMOVE
        texture = None
        try:
            if ok:
                texture = Gdk.Texture.new_from_filename(str(self.temp))
                final = result_path(self.folder)
                self.temp.rename(final)
        except (GLib.Error, OSError) as e:
            texture, output = None, f"{output}\n{e}"
        if not texture:
            self.temp.unlink(missing_ok=True)
            self.stack.set_visible_child_name("photos")
            pair = re.search(r"Task Align (\S.*?) to (\S.*?) on thread", output)
            if pair:
                self.fail("Některé fotky k sobě nepasují.",
                          f"Nejde srovnat {pair[1]} a {pair[2]}. Jedna z nich asi nepatří do série, "
                          "je moc rozmazaná nebo se foťák pohnul. Vynechte ji kliknutím a zkuste to znovu.")
                return GLib.SOURCE_REMOVE
            lines = [x.strip() for x in re.split(r"[\r\n]+", output)
                     if x.strip() and not x.lstrip().startswith("[")]
            self.fail("Skládání se nepovedlo.",
                      "\n".join(lines[-4:]) or "Program skončil s chybou. Je na disku dost místa?")
            return GLib.SOURCE_REMOVE
        self.result = final
        self.result_picture.set_paintable(texture)
        self.result_label.set_label(f"Hotovo. Uloženo jako „{final.name}“ ve složce "
                                    f"{str(self.folder).replace(str(Path.home()), '~', 1)}")
        self.stack.set_visible_child_name("result")
        if not self.is_active():
            note = Gio.Notification.new("Fotka je složená")
            note.set_body(final.name)
            self.get_application().send_notification("hotovo", note)
        return GLib.SOURCE_REMOVE

    def cancel(self, *_):
        if self.process:
            self.cancelled = True
            self.process.send_signal(signal.SIGKILL)

    def on_close(self, *_):
        if self.process:
            self.process.send_signal(signal.SIGKILL)
            self.temp.unlink(missing_ok=True)
        self.generation += 1  # stops thumbnails still waiting to load
        self.pool.shutdown(wait=False, cancel_futures=True)
        return False

    # Result

    def launch(self, folder):
        launcher = Gtk.FileLauncher.new(Gio.File.new_for_path(str(self.result)))
        (launcher.open_containing_folder if folder else launcher.launch)(self, None, None)

    def back_to_photos(self, *_):
        self.stack.set_visible_child_name("photos")
        self.reload()

    def fail(self, title, detail):
        self.failure = (title, detail)
        dialog = Adw.AlertDialog(heading=title, body=detail)
        dialog.add_response("ok", "OK")
        dialog.present(self)


CSS = """
.thumb { padding: 0; border-radius: 6px; }
.thumb:not(:checked) { opacity: 0.3; }
.thumb-check { background: @accent_bg_color; color: @accent_fg_color; border-radius: 99px; padding: 3px; }
button.big { font-size: 1.3em; padding: 12px 48px; }
progressbar text { font-size: 1.2em; }
"""


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_OPEN)

    def do_startup(self):
        Adw.Application.do_startup(self)
        css = Gtk.CssProvider()
        css.load_from_string(CSS)
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    def do_activate(self):
        win = self.get_active_window() or Window(self)
        win.present()

    def do_open(self, files, _n, _hint):
        self.do_activate()
        paths = [Path(f.get_path()) for f in files if f.get_path()]
        win = self.get_active_window()
        if win.process:
            return
        if paths and paths[0].is_dir():
            win.open_folder(paths[0])
        elif photos := [p for p in paths if is_photo(p)]:
            win.open_photos(photos)


if __name__ == "__main__":
    sys.exit(App().run(sys.argv))
