<p align="center">
  <img src="assets/omaloom-clapperboard.png" alt="Omaloom logo" width="132" height="132">
</p>

<h1 align="center">Omaloom</h1>

<p align="center">
  Local-first screen recording controls for Omarchy Quattro.
</p>

<p align="center">
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-7fd957?style=flat-square"></a>
  <img alt="Omarchy plugin" src="https://img.shields.io/badge/Omarchy-Quattro-7fd957?style=flat-square">
  <img alt="Local first" src="https://img.shields.io/badge/local--first-MP4-7fd957?style=flat-square">
</p>

Omaloom (`coak.omaloom-recorder`) is a Cause of a Kind Omarchy plugin for fast local MP4 screen recordings. It uses Omarchy's capture tools and a local countdown, while its own status/stop helpers are restricted to a verified Omaloom recording.

Version 0.2.0 qualifies the Omarchy palette as `Commons.Color` to avoid the Qt 6.12 `QtQuick.Color` name collision. The previous marketplace ID, `coak.omaloom`, was retired; the new ID does not change your settings location or recordings folder.

Version 0.2.1 refuses unavailable selected microphones and adds private recording ownership. Finish any recording started by an older version before upgrading: the replacement deliberately does not adopt an unverified existing process.

<p align="center">
  <img src="preview.png" alt="Omaloom recording dashboard with capture controls, webcam composition preview, and local MP4 library" width="960">
</p>

## Features

- Region or current-monitor/fullscreen capture.
- Visible 5–1 countdown before recording starts.
- Region captures show a click-through, outside-only guide from selection through recording.
- Optional system audio and microphone capture as separate toggles.
- Microphone and webcam device selectors with setup-only live mic meter, representative composition preview, and proactive occupied-camera warning.
- Portal-backed output folder picker isolated from Quickshell.
- Persistent settings in `~/.config/omaloom/settings.json`.
- Local recordings library scanned from the selected output folder, with Open, Reveal, and Copy path actions.
- `REC` bar indicator follows only a verified Omaloom recording. Omaloom's stop helper targets that recording alone; Omarchy's top-center control remains a separate system-wide action.

## Install

From the published repository:

```bash
omarchy plugin add https://github.com/Cause-of-a-Kind/omaloom.git --enable
```

### Upgrading from the retired `coak.omaloom` plugin

Finish any active recording with Omarchy's normal stop control first. Back up your existing plugin checkout and `~/.config/omaloom` before removing the old plugin, especially if the checkout contains local edits. Do not run the old and new plugins together: they intentionally share the same settings and recording backend.

```bash
omarchy plugin remove coak.omaloom
omarchy plugin add https://github.com/Cause-of-a-Kind/omaloom.git --enable
omarchy plugin validate ~/.config/omarchy/plugins/coak.omaloom-recorder
```

Removal affects the plugin, not `~/.config/omaloom/settings.json` or your selected recording directory. The new plugin reads that same settings file, so a valid saved output folder and capture preferences are retained. Do not delete or rename the settings directory as part of this migration. No automatic migration of an installed old plugin is performed by this repository.

After migration, update the Git-managed plugin through Omarchy:

```bash
omarchy plugin update coak.omaloom-recorder
```

For local development, run the tests below from this checkout. Do not use `rsync --delete` to overwrite an installed plugin or remove an installed checkout before preserving local changes. Finish any recording before restarting the shell or changing its installed plugin code.

## Uninstall

```bash
omarchy plugin remove coak.omaloom-recorder
```

Omaloom keeps user preferences in `~/.config/omaloom/settings.json` and recordings in the selected output folder. Plugin removal intentionally leaves both in place. Remove `~/.config/omaloom` manually if you also want to discard the saved preferences; recordings are never deleted by Omaloom.

## Usage workflow

```text
Click the clapperboard icon
→ choose output folder, capture mode, audio, microphone input, and webcam options
→ click Start recording
→ for region capture, select the source/area
→ region captures immediately show an outside-only guide while webcam prep and countdown run
→ see the large 5, 4, 3, 2, 1 countdown
→ 1 remains visible while capture launches, then changes directly to REC
→ stop with Omarchy's top-center recording control
→ use Library actions to Open, Reveal, or Copy path for saved MP4s
```

Current-monitor/fullscreen capture skips the interactive source selector. Region capture uses Omarchy's selector and never draws guide pixels inside the captured region; sides at physical monitor edges are omitted rather than drawn inward.

On first use, Omaloom requires an explicit existing output folder selected through the portal before Start is enabled. It does not create or assume `~/Videos/Omaloom`. Existing users keep their previously selected folder; if that folder is removed or becomes unsafe, recording remains disabled until another folder is chosen.

## Recording controls

- **Folder** — choose the local output directory through xdg-desktop-portal.
- **Current monitor / fullscreen** — record the focused monitor without region selection.
- **System audio** — include desktop/output audio.
- **Microphone** — include the selected input device.
- **Mic input** — choose from available PipeWire/Pulse input sources.
- **Webcam overlay** — include an Omarchy-style webcam overlay in the final recording.
- **Camera** — choose an available `/dev/video*` camera.
- **Position** — choose the overlay corner: top-left, top-right, bottom-left, or bottom-right.
- **Size** — choose small, medium, or large using Omarchy's overlay size ladder.

The setup preview resources are temporary: the mic meter, composition preview, and proactive camera availability polling run only while the setup UI is open and enabled, and they are destroyed before selection/countdown/recording. The composition preview uses the popup's current monitor aspect ratio and is representative before region selection; after selection the actual mpv webcam overlay is resized and moved to the selected corner of the chosen region or monitor before the numeric countdown begins.

If an explicitly selected microphone is missing, Start fails with a request to choose a microphone rather than recording another input. The selection is rechecked at the capture handoff after countdown. Selecting the default input deliberately still works; disabling microphone capture ignores its saved selection.

## Library

The right-side Library column scans the selected folder for `.mp4` files, newest first. Each compact row shows filename, modified time, size, and actions:

- **Open** — launch the MP4 with the desktop default app.
- **Reveal** — show the file in the file manager when supported, falling back to opening the parent folder.
- **Copy** — copy the exact absolute path to the Wayland clipboard.

There is no separate history database. Restarting Quickshell or using Omarchy's stop control is fine because the folder is the source of truth.

## Local-first scope

Omaloom saves local MP4 files only. It does not implement cloud upload, Dropbox/OAuth, share links, deletion, thumbnails, duration probing, or custom media processing. If you want sync or sharing, choose a folder managed by Dropbox, Syncthing, Nextcloud, or another tool.

## Requirements

Omaloom is designed for Omarchy Quattro/Quickshell on Wayland. Stock Omarchy supplies system Python 3 and the capture stack; Omaloom uses only Python's standard library and does not require `pip` packages. Expected tools include:

- `/usr/bin/python3`
- Linux/Python pidfd support (`os.pidfd_open` and `signal.pidfd_send_signal`); ownership control fails closed when unavailable
- `gpu-screen-recorder`
- `omarchy-capture-region`, `omarchy-capture-webcam-list`, `omarchy-capture-webcam-resize`
- `hyprctl`, `jq`
- `mpv`, `v4l2-ctl`, and `fuser` (from `psmisc`) for webcam overlay support and backend occupied-device race checks
- `pactl` and `ffmpeg` for input discovery/metering
- `wl-copy` for Copy path
- xdg-desktop-portal `org.freedesktop.portal.FileChooser` for folder picking

## CLI helpers

```bash
bin/omaloom-recorder start --directory ~/Videos/Omaloom --fullscreen --desktop-audio --microphone --microphone-device default_input --webcam --webcam-device /dev/video0 --webcam-position bottom-right --webcam-size medium
bin/omaloom-recorder status
bin/omaloom-recorder stop

bin/omaloom-recordings list --directory ~/Videos/Omaloom --limit 0
bin/omaloom-recordings open ~/Videos/Omaloom/file.mp4
bin/omaloom-recordings reveal ~/Videos/Omaloom/file.mp4
bin/omaloom-recordings copy-path ~/Videos/Omaloom/file.mp4
```

All QML-to-helper calls pass argv arrays, not shell-concatenated commands.

## Security notes

Omaloom keeps a compatibility path for Omarchy's stock top-center stop control at `/tmp/omarchy-screenrecord-filename`. `bin/omaloom-state` rejects symlinks, FIFOs, wrong-owner or hard-linked entries, refuses to replace an existing reservation, atomically creates the state file with no-follow/exclusive flags where available, and writes mode `0600`. That shared filename is not proof of Omaloom process ownership. Successful Omaloom stop cleanup leaves compatibility metadata alone when it points at another recording.

`bin/omaloom-recording-process` launches and registers its own direct recorder child, binding UID, boot, PID/start time, executable inode/path, complete argv and the `-o` output inode in a mode-`0600` private receipt. Status never discovers a recording by name. Stop revalidates the bindings, signals a captured pidfd only, and waits up to five seconds for orderly exit. Missing, stale, changed, or unsafe ownership refuses control rather than falling back to the stock global stop. A normal Stop timeout retains receipt/output and never force-kills. Start/stop and compatibility cleanup are serialized separately from receipt reads; detached capture/overlay children do not retain that lifecycle lock. This prevents accidental adoption and PID-reuse targeting, not hostile arbitrary code by the same desktop user. A successful stop confirms process exit and retained output identity, not independent playable-media validation or stock thumbnail post-processing.

Unreleased startup correction: the launcher holds its child behind an admission pipe until a pidfd is acquired. A failed ownership handoff stops that exact child and reaps it before reporting failure, including uncertainty after receipt publication. Failed startup first tries SIGINT (two seconds), then TERM (one second) and KILL if needed; it never searches for another process to stop. Partial output is retained and the owned overlay is cleaned. Shared compatibility state is published exclusively only after receipt registration, as the last fallible handoff step while the launcher still owns the pidfd. Failed Start never reads/removes that shared path, so foreign replacement state needs no racy compare-and-unlink rollback. A late publication collision also stops/reaps capture and preserves the competing entry. The final wait establishes reaping, not a hard deadline against uninterruptible kernel I/O. This compensation policy does not change normal Stop; its existing best-effort compatibility cleanup is not atomic against uncooperative concurrent writers.

Recording output paths are reserved by `bin/omaloom-output` with unpredictable names and `O_CREAT|O_EXCL|O_NOFOLLOW` in the selected folder. For safety, the final output folder must already exist, be owned by the current user, and not be group/world writable; ordinary private folders and Dropbox-style `0755` folders are supported. Runtime debug logs, webcam PID state, and the Omarchy-compatible region basename live under a validated private per-user runtime directory, not shared `/tmp`. Omaloom validates the webcam PID file and target process before signaling, uses controlled command lookup for helper subprocesses, and installs startup cleanup traps before selection/countdown.

## Architecture

- `manifest.json` — Omarchy plugin metadata for service, panel, and bar-widget entrypoints.
- `qml/BarWidget.qml` — dashboard, setup controls, countdown, library, and bar indicator.
- `qml/OmaloomSettings.qml` — shared persisted settings bridge.
- `qml/OmaloomRegionGuide.qml` — click-through outside-only region guide.
- `bin/omaloom-recorder` — recorder wrapper over Omarchy/gpu-screen-recorder behavior.
- `bin/omaloom-recording-process` — private process/output ownership, lifecycle lock and targeted pidfd stop.
- `bin/omaloom-settings` — atomic JSON settings persistence.
- `bin/omaloom-state` — secure fixed-path recording state for Omarchy stop compatibility.
- `bin/omaloom-folder-picker` — portal-backed folder picker process.
- `bin/omaloom-devices` — microphone/camera discovery and mic meter helper.
- `bin/omaloom-geometry` — region/monitor mapping and guide event JSON.
- `bin/omaloom-webcam-placement` — testable webcam overlay size/corner placement helper.
- `bin/omaloom-recordings` — saved MP4 listing and desktop actions.

More detail: [`docs/architecture.md`](docs/architecture.md), [`docs/PLAN.md`](docs/PLAN.md), [`docs/MILESTONE-3.md`](docs/MILESTONE-3.md), and [`docs/MILESTONE-4.md`](docs/MILESTONE-4.md).

## Development and validation

```bash
bash -n bin/omaloom-recorder
# Explicit Wayland connection for hidden-window QML instantiation only:
case "$WAYLAND_DISPLAY" in
  /*) export OMALOOM_TEST_WAYLAND_DISPLAY="$WAYLAND_DISPLAY" ;;
  *) export OMALOOM_TEST_WAYLAND_DISPLAY="$XDG_RUNTIME_DIR/$WAYLAND_DISPLAY" ;;
esac
for t in tests/test_*.py; do python3 -B "$t" || exit; done
omarchy plugin validate .
git diff --check
```

The full local qualification requires installed Omarchy/Quickshell, an explicitly selected Wayland socket owned by the current user, a C compiler for inert process fixtures, and usable rootless user/mount/PID namespaces (`unshare`, `mount`, `jq`). CLI fixtures bind private scratch directories over their namespace's `/tmp` and command directory; the real host's capture state and commands are not modified. The UI test uses its backend with every window kept hidden; it does not open a popup or change the desktop. Service/settings tests run offscreen. Use an owned `TMPDIR`; fixtures must not use personal settings, recordings, desktop capture, microphone capture, or camera capture. Missing prerequisites fail explicitly rather than skip safety checks.

Hosted CI runs portable compatibility/identity/plain-text guards, shell syntax, and real inert-process ownership tests. Namespace CLI and real Quickshell qualification are separate local checks, not a mock-widget substitute on an Ubuntu runner. Marketplace validation and maintainer approval remain separate from both.

The existing public preview is retained from the 0.1.x release; it is not a new screenshot or evidence of a newly captured recording. Historical milestone/plan documents describe the original implementation; installation and migration instructions in this README take precedence.

## Troubleshooting

### Webcam says it is already in use

Omaloom's recording overlay opens the selected camera directly through V4L2/mpv. Most physical `/dev/video*` cameras cannot be shared by Chromium, video calls, OBS, and Omaloom at the same time. While setup is open, Omaloom lightly checks the selected physical camera and disables Start with `Camera is in use by another application. Close it or choose a different camera.` when another same-user process appears to hold it. If a race occurs after Start, the backend still stops before countdown and reports `camera is already in use by another application`; it does not kill or interrupt the other app.

Close the other camera app before recording, or route your camera through OBS/another virtual camera and select that virtual device in Omaloom when you need simultaneous use.

## Current limitations

- Physical V4L2 cameras are generally exclusive-use; use a virtual camera for simultaneous apps.
- Omaloom cannot adopt or stop recordings started externally or by pre-0.2.1 versions. Use the system controls deliberately for those; Omaloom never invokes a global-stop fallback.
- Library actions are local file actions only; there is no delete/rename/share UI.
- Recordings are listed from the currently selected output folder only.
- No thumbnails or duration probing are generated by Omaloom.

## License

MIT — see [`LICENSE`](LICENSE).
