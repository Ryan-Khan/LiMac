<!-- rk-archival-hero -->
<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/banner-dark.png" />
    <source media="(prefers-color-scheme: light)" srcset="assets/readme/banner-light.png" />
    <img alt="LiMac (R5) — Ubuntu GNOME 50 / Wayland Workspace Toolkit" src="assets/readme/banner-light.png" width="100%" />
  </picture>
</p>
<p align="center">
  <img src="https://img.shields.io/badge/Baseline-R5-9b4b22.svg?style=flat-square" alt="R5" /> <img src="https://img.shields.io/badge/Target-Ubuntu%20GNOME%2050-254032.svg?style=flat-square" alt="GNOME 50 / Wayland" /> <img src="https://img.shields.io/badge/Lang-Python%203-1b2d24.svg?style=flat-square" alt="Python 3" />
</p>
<p align="center">
  <a href="https://ryan-khan.github.io/"><strong>Portfolio &amp; Live Trials</strong></a> &middot; <a href="https://github.com/Ryan-Khan"><strong>@Ryan-Khan</strong></a>
</p>
---

# LiMac — R5

macOS-inspired workspace behaviour on Ubuntu GNOME 50 / Wayland. R5 is the working startup-workspace baseline: its author confirmed that signing out and back in no longer automatically sends the desktop to the rightmost workspace.

## What is included

- R1: recovery installer, ScreenToSpace v15 integration, narrow Overview guard, global Alt+Tab configuration.
- R2: permanent leftmost Home workspace, native workspace gestures retained.
- R5: startup-only background placement and one-time focus recovery; the normal placement path resumes after input or the startup deadline.
- Automated test reports for all three installers.

This is a release of the workspace components, **not** a complete Ubuntu image or a snapshot of the author's running machine. The separately customized Tahoe theme, dock, WACK PRO login screen, clock, blur, Plymouth Apple boot theme, audio, and login-transition files are not bundled. Those local changes were not fully captured as verified distributable artifacts. No proprietary assets, personal configuration dumps, passwords or local backups are included. No affiliation with Apple or Canonical is implied.

## Requirements

Ubuntu with GNOME Shell 50, a Wayland desktop session, Python 3 and the standard GNOME extension and settings utilities. R1 downloads ScreenToSpace v15 from GNOME Extensions; a compatible local ZIP may also be supplied with `--archive`. R5 requires the working R1 and R2 components and global Alt+Tab settings. Node.js is required for the automated JavaScript tests.

## Install on a compatible test machine

Run each command as the signed-in desktop user, **without sudo**. Save open work before logging out. R1 is a recovery installer that changes selected extension and desktop settings; read it before use, especially on an already customized machine.

1. Run `python3 limac-recovery.py` and log out and back in.
2. Run `python3 limac-home-r2.py` and log out and back in.
3. Run `python3 limac-startup-r5.py` and log out and back in.

If R5 is already installed and working, do not rerun these installers just to publish this repository.

## Verification and rollback

```sh
python3 limac-startup-r5.py --status
python3 limac-startup-r5.py --self-test
```

Test signing out and back in, the leftmost Home workspace, maximizing/restoring applications, horizontal three-finger swipes and cross-workspace Alt+Tab. The automated tests use simulated GNOME objects; they are not end-to-end tests on every machine or hardware configuration.

To undo R5, run `python3 limac-startup-r5.py --undo` and log out and back in. To undo the earlier components, use their own `--undo` commands in reverse installation order. Each installer handles its own backups. Read any errors rather than forcing an overwrite of newer local modifications.

## Upstream components

ScreenToSpace: https://github.com/DilZhaan/ScreenToSpace (upstream GPL-2.0-or-later). Overview-guard approach: https://github.com/lostinfuture/overview-gesture-guard. Upstream downloads and assets remain subject to their own licenses. The source files are preserved as supplied, including existing licensing notices.
