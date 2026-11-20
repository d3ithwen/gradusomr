# gradusomr on a laptop (no GPU), from Google Drive

`G:\Meine Ablage\coding\gradusomr` holds everything gradusomr needs except
the Python environments:

| In the Drive folder | What |
|---|---|
| `gradusomr\` | this repo (git history, all branches) with `scans\`: the prints, their reads, review marks, done pieces and every build |
| `gradus\server\` | the Gradus code the pipeline assembles and checks with (music-platform `dev` 1065de9, Gradus 0.66.1, as `coding\gradus` on the desktop) |
| `data\runs\lector-v3\`, `lector-v4\` | the two Lector models, weights only (98 MB each; the optimizer state is left out, so they cannot resume training) |
| `gui.json` | the GUI's SSH target and Gradus account |
| `SETUP.cmd`, `GUI.cmd` | double-click launchers for `laptop\setup.cmd` and `laptop\gui.cmd` |

## Once per laptop

1. Let Google Drive finish syncing the folder (about 600 MB).
2. Double-click `SETUP.cmd`. It needs Python 3.12; if that is missing it
   offers `winget install -e --id Python.Python.3.12`, then run it again.
   It makes two venvs in `%USERPROFILE%\gradusomr-cpu`, never in Drive:
   `gradusomr` (PyTorch's CPU build and the desktop's package versions) and
   `gradus` (Gradus's server packages, for the GUI's "Gradus dry run"). It
   takes a few minutes and about 2 GB.

## Every time

Double-click `GUI.cmd`. It opens the same GUI as on the desktop
(127.0.0.1:8770). Lector reads on the CPU by itself, because the CPU build
of PyTorch sees no GPU.

- **Reviewing, editing, building** need no reading: every print already
  read on the desktop opens with its reads, marks and done pieces.
- **Reading a new print** works, only slower than on the GPU (see below).
- **Importing into Gradus** runs over SSH as on the desktop: Bitwarden
  must run unlocked with its SSH agent on.
- **Training** does not work here: `train.py` needs CUDA.

Reading speed on the CPU, measured 2026-11-20 on the desktop's Ryzen 7 2700X
with this setup: Lauro no. 7 (pp. 5–11, 20 systems) took 147 s against 21 s
on the GPU, about 7 s a system, and the work file was byte for byte the same
as the GPU's. At that rate a 100-page print takes about 35 minutes, and a
laptop CPU is likely slower.

## The two copies

The Drive copy is a snapshot of the desktop's `coding\gradusomr` from
2026-11-20. What you review on the laptop is saved in the Drive copy only,
and what you review on the desktop stays on the desktop. Use one of the two
for a given print, or copy that print's `scans\out\<print>` folder across
when you switch.
