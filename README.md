# Složit fotky

A simple window that merges a focus stack into one sharp photo: pick a folder
(or drop photos), press **Složit**, the result appears next to the originals as
`Složeno <date>.jpg`. A wrapper around [focus-stack](https://github.com/PetteriAimonen/focus-stack).

- `install.sh` installs for the current user (builds the engine first if needed).
- `build-engine.sh` builds focus-stack with static OpenCV, so system updates can't break it.
- `tests/run.sh FOLDER` drives the real window in an invisible session, on a copy of the folder.

A folder is split into series wherever nothing was shot for 2 minutes; the newest is preselected.
Alignment is always on: without it the result doubles. The GPU (OpenCL) is off: on a Ryzen with
32 threads it saved no time (120 photos of 12 Mpx take about 30 s either way).
