# Složit fotky

A simple window that merges a focus stack (photos of the same subject focused at
different depths) into one sharp photo. Made as a free replacement for Helicon Focus
for someone who only wants the result, without settings or the command line.
The window is in Czech.

![Složit fotky](docs/screenshot.jpg)

1. It opens `~/Pictures/Capture` (where [Entangle](https://github.com/kovarex/entangle)
   saves tethered shots), or the folder used last. **Vybrat složku…** picks another
   one; photos or a folder can also be dropped on the window.
2. A folder is split into series by comparing the photos: a new series starts where
   the picture changes (another subject, or the subject or camera moved). The newest
   series is shown first. No photos are chosen at first; a click adds
   a photo, another click leaves it out. Shift+click does the same to everything between the last clicked
   photo and this one. New photos from the camera appear by themselves.
3. **Složit** merges them. The result is saved next to the photos as
   `Složeno <date> <time>.tif` (lossless, as many pixels as the photos minus a thin cropped
   edge) and shown; the originals are never changed.
   **Složit všechny série** goes through the whole folder and makes one photo from each
   series, named after its first and last photo. A series that fails is skipped and
   listed at the end.

It reads JPG, PNG and TIFF (not RAW). When a photo doesn't match the others (wrong
series, camera moved), it says which two photos couldn't be aligned.

The work is done by [focus-stack](https://github.com/PetteriAimonen/focus-stack) by
Petteri Aimonen. 120 photos of 12 Mpx take about 30 seconds on a 16-core Ryzen.
Images are always aligned (without it the result doubles when anything moves);
GPU acceleration is off, since it saved no time there.

## Install

### Arch Linux / Omarchy

```bash
git clone https://github.com/kovarex/slozit-fotky.git
cd slozit-fotky/arch
makepkg -si
```

Then start **Složit fotky** from the app launcher (Super + Space on Omarchy) or run
`slozit-fotky`. The first build takes a few minutes, as it compiles part of OpenCV.

### Other Linux distributions

Install Python 3 with PyGObject, GTK 4 and libadwaita, plus git, cmake, nasm and a
C++ compiler for the build. Then:

```bash
git clone https://github.com/kovarex/slozit-fotky.git
cd slozit-fotky
./install.sh
```

This installs into `~/.local` for the current user only, no root needed.

## How it's built

- `slozit-fotky.py` is the whole window (Python, GTK 4, libadwaita).
- `build-engine.sh` builds focus-stack with a minimal OpenCV linked in statically,
  so the engine needs nothing but libc and system updates of OpenCV can't break it.
  It applies `engine-exit-on-failure.patch`, which makes focus-stack exit with an
  error instead of crashing when one image can't be aligned, and
  `engine-local-alignment.patch`, which aligns the photos part by part. The original
  fits one transformation to the whole picture, so a label that slid during the shooting
  dragged it along and smeared everything else.
- `tests/alignment.py` checks that on photos it makes itself (needs ImageMagick).
- `tests/run.sh FOLDER` drives the real window in an invisible sway session, on a
  copy of the folder (needs sway, grim, wtype and a stack of at least ~50 photos, so that a
  job runs long enough to be cancelled).

## License

MIT, see `LICENSE`. focus-stack is MIT and OpenCV Apache-2.0; the package installs
their licenses too.
