#!/usr/bin/env python3
"""Native QML qualification (requires real Quickshell and Omarchy).

Run directly: python3 tests/test_omaloom_qml_runtime.py -v
Evidence is retained below TMPDIR. UI cases require an explicitly selected
owned Wayland socket in OMALOOM_TEST_WAYLAND_DISPLAY, used with hidden windows.
Service/settings cases remain offscreen. Only
external process boundaries are doubled; all QML comes from the checkout and
installed Omarchy. No popup is opened and no capture graph is activated.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess
import tempfile
import unittest

REPO = Path(os.environ.get("OMALOOM_TEST_SOURCE", Path(__file__).resolve().parents[1])).resolve()
SHELL = Path(os.environ.get("OMALOOM_TEST_SHELL", "/usr/share/omarchy/shell"))


class NativeQmlRuntime(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.quickshell = shutil.which("quickshell") or ""
        if not cls.quickshell or not (SHELL / "Commons/Color.qml").is_file():
            raise AssertionError("Qualification requires real quickshell and installed Omarchy shell; not skipped")
        scratch = Path(tempfile.gettempdir())
        scratch.mkdir(parents=True, exist_ok=True)
        cls.evidence = Path(tempfile.mkdtemp(prefix="omaloom-qml-", dir=scratch))
        print("QML runtime evidence:", cls.evidence, flush=True)
        cls.manifest = json.loads((REPO / "manifest.json").read_text())
        cls.identity = cls.manifest["id"]
        if not re.fullmatch(r"[a-zA-Z0-9_.-]+", cls.identity):
            raise AssertionError("Unsafe manifest identity")

    def run_component(self, component, retained=False):
        wayland = None
        if component in ("BarWidget", "Panel", "OmaloomRegionGuide"):
            wayland = Path(os.environ.get("OMALOOM_TEST_WAYLAND_DISPLAY", ""))
            self.assertTrue(wayland.is_absolute(),
                            "UI qualification requires an explicit absolute OMALOOM_TEST_WAYLAND_DISPLAY socket")
            info = wayland.lstat()
            self.assertTrue(stat.S_ISSOCK(info.st_mode) and info.st_uid == os.getuid(),
                            "The selected Wayland endpoint must be an owned socket, not a symlink")
        case = self.evidence / (component + ("-retained" if retained else "-missing"))
        case.mkdir()
        home = case / "home"
        config = case / "configuration with spaces"
        shutil.copytree(SHELL, config)
        shutil.copytree(REPO / "qml", config / "Candidate")
        (config / "Candidate/qmldir").write_text("\n".join(
            f"{qml.stem} 1.0 {qml.name}" for qml in sorted((config / "Candidate").glob("*.qml"))) + "\n")
        home.mkdir()
        fixture = home / "synthetic recordings"
        fixture.mkdir()
        settings = home / ".config/omaloom/settings.json"
        settings.parent.mkdir(parents=True)
        original = None
        if retained:
            original = json.dumps({"outputDirectory": str(fixture), "fullscreenCurrentMonitor": True,
                                   "systemAudio": False, "microphone": False, "webcam": False,
                                   "webcamPosition": "top-left", "webcamSize": "small"}) + "\n"
            settings.write_text(original)
        helpers = home / ".config/omarchy/plugins" / self.identity / "bin"
        helpers.mkdir(parents=True)
        shutil.copy2(REPO / "bin/omaloom-settings", helpers / "omaloom-settings")
        (helpers / "omaloom-settings").chmod(0o700)
        boundary = '''#!/usr/bin/python3
import json, os, pathlib, sys
name = pathlib.Path(sys.argv[0]).name
args = sys.argv[1:]
with open(os.environ["OMALOOM_BOUNDARY_LOG"], "a") as f:
    f.write(json.dumps([name, args]) + "\\n")
if name == "omaloom-recorder" and args == ["status"]:
    print('{"state":"idle"}')
elif name == "omaloom-devices" and args in (["list-microphones"], ["list-webcams"]):
    print("[]")
elif name == "omaloom-output" and args == ["validate-directory", os.environ["OMALOOM_FIXTURE"]]:
    print(json.dumps({"valid": True, "requested": args[1]}))
elif name == "hyprctl" and args[:3] == ["-j", "getoption", "decoration:rounding"]:
    print('{"int":0}')
elif name == "hyprctl" and args[:3] == ["-j", "getoption", "general:gaps_out"]:
    print('{"int":10}')
elif name == "hyprctl" and args[:3] == ["-j", "getoption", "animations:enabled"]:
    print('{"bool":false}')
else:
    print("FORBIDDEN_BOUNDARY " + name + " " + repr(args), file=sys.stderr)
    sys.exit(90)
'''
        for name in ("omaloom-recorder", "omaloom-devices", "omaloom-output", "omaloom-folder-picker", "omaloom-recordings"):
            p = helpers / name
            p.write_text(boundary)
            p.chmod(0o700)
        probes = case / "probes"
        probes.mkdir()
        p = probes / "hyprctl"
        p.write_text(boundary)
        p.chmod(0o700)
        runtime = Path(tempfile.mkdtemp(prefix="oq-", dir=scratch_runtime_parent()))
        runtime.chmod(0o700)
        env = {"PATH": str(probes) + ":/usr/bin:/bin", "HOME": str(home),
               "XDG_CONFIG_HOME": str(home / ".config"), "XDG_CONFIG_DIRS": str(case / "config-dirs"),
               "XDG_DATA_HOME": str(home / ".local/share"), "XDG_CACHE_HOME": str(home / ".cache"),
               "XDG_STATE_HOME": str(home / ".local/state"), "XDG_RUNTIME_DIR": str(runtime),
               "XDG_DATA_DIRS": "/usr/local/share:/usr/share", "TMPDIR": str(case),
               "QT_QPA_PLATFORM": "offscreen", "QT_QUICK_BACKEND": "software", "QSG_RHI_BACKEND": "software",
               "QT_QUICK_CONTROLS_STYLE": "Basic", "NO_COLOR": "1", "LANG": "C.UTF-8",
               "OMARCHY_PATH": str(probes), "OMALOOM_BOUNDARY_LOG": str(case / "boundary.jsonl"),
               "OMALOOM_FIXTURE": str(fixture)}
        if wayland is not None:
            env["QT_QPA_PLATFORM"] = "wayland"
            env["WAYLAND_DISPLAY"] = str(wayland)
        expected = str(fixture) if retained else ""
        extra = ""
        if component == "OmaloomSettings":
            extra = f'''check(subject.initialized, "settings initialized");
            check(subject.outputDirectory === {json.dumps(expected)}, "settings outputDirectory");
            check(subject.recordWebcam === false, "no webcam");
            check(subject.recordFullscreen === {str(retained).lower()}, "retained fullscreen");
            check(subject.installedSettingsHelper === {json.dumps(str(helpers / 'omaloom-settings'))}, "settings helper identity");'''
        elif component in ("Service", "Panel", "BarWidget"):
            recorder_prop = "recorder" if component == "BarWidget" else "installedRecorder"
            extra = f'''check(subject.moduleName === {json.dumps(self.identity)}, "module identity");
            check(subject.{recorder_prop} === {json.dumps(str(helpers / 'omaloom-recorder'))}, "recorder identity/path");
            check(subject.state === "idle", "idle without recording");'''
            if component == "BarWidget":
                extra += 'check(!subject.opened && !subject.previewActive && !subject.guideActive, "capture resources inactive");'
            if component != "Service":
                extra += 'check(!subject.opened, "popup stays closed");'
                extra += 'check(subject.contentForeground.toString() === Commons.Color.foreground.toString(), "actual foreground binding");'
        elif component == "OmaloomRegionGuide":
            extra = '''check(subject.accent.toString() === Commons.Color.accent.toString(), "actual guide accent binding");
            subject.guide = { type: "region", region: {x: 90, y: 20, width: 40, height: 30},
                monitors: [{name: "fixture", x: 100, y: 0, width: 200, height: 100}] };
            var rect = subject.localRectFor("fixture", 400, 200);
            check(rect.visible && rect.x === 0 && rect.y === 40 && rect.width === 60 && rect.height === 60, "real region clipping/scaling");
            check(!subject.active, "guide never mapped");'''
        # Dynamic loading reports actual component errors without replacing its types.
        harness = '''import QtQuick
import Quickshell
import QtQuick.Window
import qs.Commons as Commons
ShellRoot {
    id: root
    property var subject: null
    property bool failed: false
    Window { visible: false; Item { id: host } }
    function check(ok, message) {
        if (!ok) { failed = true; console.error("ASSERTION_FAILED " + message) }
    }
    Component.onCompleted: {
        var component = Qt.createComponent("Candidate/COMPONENT.qml");
        if (component.status !== Component.Ready) {
            root.failed = true; console.error("LOAD_FAILED " + component.errorString());
            return;
        }
        subject = component.createObject(host);
        if (!subject) { root.failed = true; console.error("CREATE_FAILED"); }
    }
    Timer {
        interval: 1600; running: true
        onTriggered: {
            if (root.subject) { EXTRA }
            console.log(root.failed ? "RUNTIME_FAILED" : "RUNTIME_OK COMPONENT");
            Qt.quit();
        }
    }
}
'''.replace("COMPONENT", component).replace("EXTRA", extra)
        (config / "shell.qml").write_text(harness)
        proc = None
        output = ""
        timed_out = False
        try:
            proc = subprocess.Popen([self.quickshell, "--no-color", "--path", str(config)], env=env,
                                    cwd=case, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True, start_new_session=True)
            try:
                output, _ = proc.communicate(timeout=12)
            except subprocess.TimeoutExpired:
                timed_out = True
                os.killpg(proc.pid, signal.SIGTERM)
                try:
                    output, _ = proc.communicate(timeout=3)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL)
                    output, _ = proc.communicate(timeout=3)
        finally:
            if proc:
                # Also reap any still-owned process-group children after engine exit.
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            shutil.rmtree(runtime)
        (case / "runtime.log").write_text(output)
        self.assertFalse(timed_out, "Quickshell deadline exceeded\n" + output)
        assert proc is not None
        self.assertEqual(proc.returncode, 0, output)
        self.assertNotIn("No PanelWindow backend loaded.", output,
                         "QUALIFICATION BLOCKED: installed Quickshell has no offscreen PanelWindow backend; "
                         "real UI cannot be instantiated without a compositor. No UI mocks used.\n" + output)
        self.assertIn("RUNTIME_OK " + component, output, output)
        # Keep the log intact. Only the exact warning caused by deliberately
        # withholding the real Hyprland IPC identity is expected in this fixture.
        isolation_warning = "WARN: $HYPRLAND_INSTANCE_SIGNATURE is unset. Cannot connect to hyprland."
        diagnostics = [line for line in output.splitlines()
                       if re.search(r"\b(WARN|ERROR|FATAL)\b|ASSERTION_FAILED|LOAD_FAILED|CREATE_FAILED|FORBIDDEN_BOUNDARY", line)
                       and line.strip() != isolation_warning]
        self.assertEqual(diagnostics, [], "Native QML diagnostics (full log retained):\n" + output)
        if original is not None:
            self.assertEqual(settings.read_text(), original, "Loading must preserve synthetic retained settings")
        else:
            self.assertFalse(settings.exists(), "Loading missing settings must not persist defaults")
        calls = case / "boundary.jsonl"
        if calls.exists():
            observed = [json.loads(line) for line in calls.read_text().splitlines()]
            self.assertTrue(all(name in ("hyprctl", "omaloom-recorder", "omaloom-devices", "omaloom-output")
                                for name, _ in observed), observed)

    def test_actual_ui_missing_settings(self):
        for component in ("BarWidget", "Panel", "OmaloomRegionGuide"):
            with self.subTest(component=component):
                self.run_component(component)

    def test_actual_ui_retained_settings(self):
        for component in ("BarWidget", "Panel"):
            with self.subTest(component=component):
                self.run_component(component, retained=True)

    def test_actual_service_missing_settings(self):
        self.run_component("Service")

    def test_actual_service_retained_settings(self):
        self.run_component("Service", retained=True)

    def test_actual_settings_missing_settings(self):
        self.run_component("OmaloomSettings")

    def test_actual_settings_retained_settings(self):
        self.run_component("OmaloomSettings", retained=True)


def scratch_runtime_parent():
    """Owned runtime fixture below TMPDIR, not the session runtime directory."""
    parent = Path(tempfile.gettempdir())
    if not parent.is_dir() or not os.access(parent, os.W_OK):
        raise AssertionError("Qualification requires a writable TMPDIR for an owned runtime fixture")
    return parent


if __name__ == "__main__":
    unittest.main()
