#!/usr/bin/env python3
"""Exercise the real recorder CLI inside private user/mount/PID namespaces.

Only generated files and inert commands are visible at the global capture
boundaries. No host /tmp recording state, devices or recorder processes are used.
"""
from pathlib import Path
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(os.environ.get("OMALOOM_TEST_SOURCE", Path(__file__).resolve().parents[1])).resolve()
COMMANDS = (
    "gpu-screen-recorder", "omarchy-capture-region",
    "omarchy-hyprland-monitor-focused", "hyprctl", "pactl", "sleep",
    "mpv", "omarchy", "omarchy-shell", "omarchy-capture-webcam-list",
    "fuser", "v4l2-ctl",
)
SPY = '''#!/usr/bin/python3
from pathlib import Path
import json, os, sys
root = Path(os.environ["OMALOOM_FIXTURE_ROOT"])
name = Path(sys.argv[0]).name
with (root / "calls.jsonl").open("a") as handle:
    handle.write(json.dumps({"command": name, "args": sys.argv[1:]}) + "\\n")
control = json.loads((root / "control.json").read_text())
if name == "pactl":
    available = control.get("microphone_available", False) and not (root / "disconnected").exists()
    print(json.dumps([{"name": "fixture.microphone" if available else "other.microphone"}]))
elif name == "omarchy-capture-region":
    print("0,0 320x240")
elif name == "omarchy-hyprland-monitor-focused":
    print("FIXTURE")
elif name == "hyprctl":
    print(json.dumps([{"focused": True, "width": 800, "height": 600}]) if sys.argv[1:2] == ["monitors"] else "[]")
elif name == "sleep":
    if control.get("disconnect_during_countdown") and sys.argv[1:] == ["1"]:
        (root / "disconnected").touch()
elif name == "omarchy-shell":
    pass
else:
    # Tripwire: never perform actual capture, device access, or global stop.
    sys.exit(77)
'''


def namespace_main(root):
    root = root.resolve(strict=True)
    expected = json.loads((root / "namespaces.json").read_text())
    for name in ("mnt", "pid", "user"):
        if os.readlink("/proc/self/ns/" + name) == expected[name]:
            raise RuntimeError("fixture must have a separate " + name + " namespace")
    if root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077:
        raise RuntimeError("fixture root must be privately owned")
    subprocess.run(["mount", "--make-rprivate", "/"], check=True)
    subprocess.run(["mount", "--bind", str(root / "tmp"), "/tmp"], check=True)
    subprocess.run(["mount", "--bind", str(root / "commands"), "/usr/local/bin"], check=True)
    runtime = Path("/tmp/runtime")
    output_directory = Path("/tmp/output")
    runtime.mkdir(mode=0o700)
    output_directory.mkdir(mode=0o700)
    control = json.loads((root / "control.json").read_text())
    if control.get("foreign_on_cleanup_read"):
        shutil.copy2(ROOT / "bin/omaloom-state", root / "state-real")
        subprocess.run(["mount", "--bind", str(root / "state-wrapper"),
                        str(ROOT / "bin/omaloom-state")], check=True)
    if control.get("registration_failure"):
        shutil.copy2(ROOT / "bin/omaloom-recording-process", root / "process-real")
        subprocess.run(["mount", "--bind", str(root / "process-wrapper"),
                        str(ROOT / "bin/omaloom-recording-process")], check=True)
    if control.get("observe_runtime"):
        shutil.copy2(ROOT / "bin/omaloom-runtime", root / "runtime-real")
        subprocess.run(["mount", "--bind", str(root / "runtime-wrapper"),
                        str(ROOT / "bin/omaloom-runtime")], check=True)
    env = {
        "PATH": "/usr/local/bin:/usr/bin:/bin:/usr/share/omarchy/bin",
        "HOME": str(root / "home"), "XDG_RUNTIME_DIR": str(runtime),
        "OMALOOM_FIXTURE_ROOT": str(root), "LC_ALL": "C.UTF-8",
    }
    if control.get("operation") == "unowned":
        external_path = output_directory / "external.mp4"
        external_path.write_bytes(b"synthetic external recording")
        state_path = root / "tmp/omarchy-screenrecord-filename"
        state_path.write_text(str(external_path) + "\n")
        state_path.chmod(0o600)
        original_state = state_path.read_bytes()
        original_output = external_path.read_bytes()
        code = ("from pathlib import Path; import signal,time,sys; "
                "r=Path(sys.argv[1]); "
                "signal.signal(signal.SIGINT, lambda *_: (r/'interrupted').touch()); "
                "(r/'ready').touch(); time.sleep(30)")
        external = subprocess.Popen(
            ["gpu-screen-recorder", "-c", code, str(root)], executable="/usr/bin/python3",
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env,
        )
        try:
            deadline = time.monotonic() + 3
            while not (root / "ready").exists():
                if external.poll() is not None or time.monotonic() >= deadline:
                    raise RuntimeError("generated external recorder did not become ready")
                time.sleep(0.01)
            status = subprocess.run([str(ROOT / "bin/omaloom-recorder"), "status"], env=env,
                                    capture_output=True, text=True, timeout=8)
            stopped = subprocess.run([str(ROOT / "bin/omaloom-recorder"), "stop"], env=env,
                                     capture_output=True, text=True, timeout=8)
            calls = root / "calls.jsonl"
            print(json.dumps({
                "status": status.stdout, "stop": stopped.stdout,
                "calls": [json.loads(line) for line in calls.read_text().splitlines()] if calls.exists() else [],
                "external_alive": external.poll() is None,
                "external_interrupted": (root / "interrupted").exists(),
                "state_unchanged": state_path.exists() and state_path.read_bytes() == original_state,
                "output_unchanged": external_path.read_bytes() == original_output,
            }))
        finally:
            if external.poll() is None:
                external.terminate()
            external.wait(timeout=3)
        return
    result = subprocess.run(
        [str(ROOT / "bin/omaloom-recorder"), "start", "--directory", str(output_directory),
         *control.get("microphone_args", ["--microphone", "--microphone-device", "fixture.microphone"]),
         *control.get("extra_args", [])],
        env=env, capture_output=True, text=True, timeout=12,
    )
    if control.get("registration_failure"):
        # Observe before namespace teardown, which would otherwise hide a leak.
        pid = int((root / "capture-pid").read_text())
        path = next(p for p in output_directory.iterdir() if p.name != "external.mp4")
        foreign_pid = root / "foreign-pid"
        observed = {
            "returncode": result.returncode, "stdout": result.stdout,
            "child_present": Path(f"/proc/{pid}").exists(),
            "output": path.read_text(),
            "state_exists": Path("/tmp/omarchy-screenrecord-filename").exists(),
            "foreign_alive": foreign_pid.exists() and Path(f"/proc/{foreign_pid.read_text()}").exists(),
            "foreign_output": (output_directory / "external.mp4").read_text() if foreign_pid.exists() else None,
            "foreign_state": Path("/tmp/omarchy-screenrecord-filename").read_text()
                             if Path("/tmp/omarchy-screenrecord-filename").exists() else None,
            "receipt_exists": (runtime / "omaloom-recording/receipt.json").exists(),
            "replacement_after_read": (root / "replacement-after-read").exists(),
        }
        if control.get("retry_after_failure"):
            # Remove only the fixture fault, not production state/receipts.
            subprocess.run(["umount", str(ROOT / "bin/omaloom-recording-process")], check=True)
            retry = subprocess.run([str(ROOT / "bin/omaloom-recorder"), "start", "--directory",
                                    str(output_directory)], env=env, capture_output=True, text=True, timeout=8)
            stopped = subprocess.run([str(ROOT / "bin/omaloom-recorder"), "stop"], env=env,
                                     capture_output=True, text=True, timeout=8)
            observed.update(retry_code=retry.returncode, retry_output=retry.stdout,
                            retry_stop_code=stopped.returncode, retry_stop=stopped.stdout,
                            retry_state_exists=Path("/tmp/omarchy-screenrecord-filename").exists())
        print(json.dumps(observed))
        return
    if control.get("operation") in ("owned", "owned-with-foreign"):
        events = [json.loads(line) for line in result.stdout.splitlines() if line.startswith("{")]
        started = next((event for event in events if event.get("event") == "recording_started"), {})
        own_path = Path(started["path"]) if started.get("path") else None
        foreign = None
        state_path = Path("/tmp/omarchy-screenrecord-filename")
        external_path = output_directory / "external.mp4"
        original_state = b""
        original_external = b""
        try:
            if control["operation"] == "owned-with-foreign":
                external_path.touch(mode=0o600)
                foreign = subprocess.Popen(["gpu-screen-recorder", "-o", str(external_path)], env=env,
                                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                deadline = time.monotonic() + 3
                while external_path.stat().st_size == 0:
                    if foreign.poll() is not None or time.monotonic() >= deadline:
                        raise RuntimeError("generated foreign recorder did not become ready")
                    time.sleep(0.01)
                state_path.write_text(str(external_path) + "\n")
                original_state = state_path.read_bytes()
                original_external = external_path.read_bytes()
            status = subprocess.run([str(ROOT / "bin/omaloom-recorder"), "status"], env=env,
                                    capture_output=True, text=True, timeout=8)
            stopped = subprocess.run([str(ROOT / "bin/omaloom-recorder"), "stop"], env=env,
                                     capture_output=True, text=True, timeout=8)
            after = subprocess.run([str(ROOT / "bin/omaloom-recorder"), "status"], env=env,
                                   capture_output=True, text=True, timeout=8)
            calls = root / "calls.jsonl"
            print(json.dumps({
                "start_code": result.returncode, "start_output": result.stdout, "start_error": result.stderr,
                "status": status.stdout, "stop_code": stopped.returncode, "stop": stopped.stdout,
                "stop_error": stopped.stderr, "after": after.stdout,
                "own_path": str(own_path) if own_path else None,
                "own_final": own_path is not None and own_path.read_bytes().endswith(b"synthetic-final\n"),
                "receipt_exists": (runtime / "omaloom-recording/receipt.json").exists(),
                "state_exists": state_path.exists(),
                "foreign_alive": foreign is not None and foreign.poll() is None,
                "foreign_state_preserved": foreign is not None and state_path.exists() and state_path.read_bytes() == original_state,
                "foreign_output_preserved": foreign is not None and external_path.read_bytes() == original_external,
                "calls": [json.loads(line) for line in calls.read_text().splitlines()] if calls.exists() else [],
            }))
        finally:
            if foreign is not None:
                if foreign.poll() is None:
                    foreign.terminate()
                foreign.wait(timeout=3)
        return
    calls = root / "calls.jsonl"
    print(json.dumps({
        "returncode": result.returncode, "stdout": result.stdout, "stderr": result.stderr,
        "calls": [json.loads(line) for line in calls.read_text().splitlines()] if calls.exists() else [],
        "state_exists": (root / "tmp/omarchy-screenrecord-filename").exists(),
        "output_files": sorted(p.name for p in output_directory.iterdir()),
        "runtime_calls": [json.loads(line) for line in (root / "runtime-calls.jsonl").read_text().splitlines()]
                         if (root / "runtime-calls.jsonl").exists() else [],
    }))


class RecorderSafetyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for name in ("unshare", "mount", "jq"):
            if not shutil.which(name):
                raise AssertionError("Real CLI qualification requires " + name + "; not skipped")

    def run_fixture(self, **control):
        with tempfile.TemporaryDirectory(prefix="omaloom-safe-", dir=tempfile.gettempdir()) as tmp:
            root = Path(tmp)
            for name in ("commands", "tmp", "home", "runtime", "output"):
                (root / name).mkdir(mode=0o700)
            (root / "control.json").write_text(json.dumps(control))
            if control.get("registration_failure"):
                wrapper = root / "process-wrapper"
                wrapper.write_text('''#!/usr/bin/python3
from pathlib import Path
import os,sys,types,subprocess,time,json
root=Path(os.environ["OMALOOM_FIXTURE_ROOT"])
m=types.ModuleType("recording_fixture")
m.__file__=sys.argv[0]
exec(compile((root/"process-real").read_bytes(),m.__file__,"exec"),m.__dict__)
original_write=m.Store.write
def fail_write(self, record):
    (root/"capture-pid").write_text(str(record["pid"]))
    if json.loads((root/"control.json").read_text()).get("foreign_during_failure"):
        output=Path("/tmp/output/external.mp4")
        output.touch(mode=0o600)
        foreign=subprocess.Popen(["gpu-screen-recorder","-o",str(output)],close_fds=True)
        (root/"foreign-pid").write_text(str(foreign.pid))
        deadline=time.monotonic()+2
        while not output.stat().st_size:
            if foreign.poll() is not None or time.monotonic()>deadline:
                raise RuntimeError("foreign fixture readiness failed")
            time.sleep(0.01)
        state=Path("/tmp/omarchy-screenrecord-filename")
        # Early publication: replace AFTER cleanup reads its own value.
        # Deferred publication: there is no cleanup read, so publish now.
        if not json.loads((root/"control.json").read_text()).get("foreign_on_cleanup_read") or not state.exists():
            state.write_text(str(output)+"\\n")
    if json.loads((root/"control.json").read_text()).get("compatibility_collision"):
        return original_write(self,record)
    if json.loads((root/"control.json").read_text()).get("failure_after_publish"):
        original_write(self,record)
    raise OSError("injected receipt publication failure")
def fail_capture(pid):
    (root/"capture-pid").write_text(str(pid))
    raise OSError("injected pidfd acquisition failure")
if json.loads((root/"control.json").read_text()).get("pidfd_failure"):
    m.capture=fail_capture
else:
    m.Store.write=fail_write
sys.exit(m.main())
''')
                wrapper.chmod(0o755)
            if control.get("foreign_on_cleanup_read"):
                wrapper = root / "state-wrapper"
                wrapper.write_text('''#!/usr/bin/python3
from pathlib import Path
import os,subprocess,sys
root=Path(os.environ["OMALOOM_FIXTURE_ROOT"])
result=subprocess.run([str(root/"state-real"),*sys.argv[1:]],capture_output=True)
if sys.argv[1:2] == ["read"] and result.returncode == 0:
    Path(sys.argv[2]).write_text("/tmp/output/external.mp4\\n")
    (root/"replacement-after-read").touch()
sys.stdout.buffer.write(result.stdout)
sys.stderr.buffer.write(result.stderr)
sys.exit(result.returncode)
''')
                wrapper.chmod(0o755)
            if control.get("observe_runtime"):
                wrapper = root / "runtime-wrapper"
                wrapper.write_text('''#!/usr/bin/python3
from pathlib import Path
import json,os,sys
root=Path(os.environ["OMALOOM_FIXTURE_ROOT"])
with (root/"runtime-calls.jsonl").open("a") as handle:
    handle.write(json.dumps(sys.argv[1:])+"\\n")
if sys.argv[1:2] == ["select"]:
    os.execv(str(root/"runtime-real"), [str(root/"runtime-real"), *sys.argv[1:]])
sys.exit(73)
''')
                wrapper.chmod(0o755)
            (root / "namespaces.json").write_text(json.dumps({
                name: os.readlink("/proc/self/ns/" + name) for name in ("mnt", "pid", "user")
            }))
            for name in COMMANDS:
                path = root / "commands" / name
                path.write_text(SPY)
                path.chmod(0o755)
            if control.get("operation") in ("owned", "owned-with-foreign") or control.get("registration_failure"):
                from test_omaloom_recording_process import FIXTURE
                source = root / "fixture.c"
                fixture = FIXTURE
                if control.get("ignore_termination"):
                    fixture = fixture.replace("signal(SIGINT, ignore ? SIG_IGN : stop);",
                                              "signal(SIGINT, ignore ? SIG_IGN : stop); signal(SIGINT, SIG_IGN); signal(SIGTERM, SIG_IGN);")
                source.write_text(fixture)
                subprocess.run(["cc", "-Wall", "-Wextra", "-O2", str(source), "-o",
                                str(root / "commands/gpu-screen-recorder")], check=True, timeout=10)
            result = subprocess.run(
                ["unshare", "--user", "--map-root-user", "--mount", "--pid", "--fork", "--kill-child", "--mount-proc",
                 "/usr/bin/python3", "-B", str(Path(__file__).resolve()), "--fixture", str(root)],
                capture_output=True, text=True, timeout=20,
                env={"PATH": "/usr/bin:/bin", "HOME": str(root / "home"), "LC_ALL": "C.UTF-8",
                     "OMALOOM_TEST_SOURCE": str(ROOT)},
            )
            self.assertEqual(result.returncode, 0, "Namespace fixture failed, not a product RED:\n" + result.stderr)
            return json.loads(result.stdout)

    def test_missing_explicit_microphone_refuses_before_capture(self):
        result = self.run_fixture(microphone_available=False)
        self.assertNotEqual(result["returncode"], 0)
        self.assertIn("selected microphone is unavailable", result["stdout"])
        self.assertNotIn("using default input", result["stdout"])
        self.assertEqual([c for c in result["calls"] if c["command"] == "gpu-screen-recorder"], [])
        self.assertFalse(result["state_exists"])
        self.assertEqual(result["output_files"], [])

    def test_failed_start_does_not_clean_an_overlay_it_did_not_create(self):
        result = self.run_fixture(microphone_available=False, observe_runtime=True)
        self.assertIn("selected microphone is unavailable", result["stdout"])
        self.assertEqual([call for call in result["runtime_calls"] if call[0] != "select"], [])

    def test_microphone_lost_during_countdown_refuses_before_capture(self):
        result = self.run_fixture(microphone_available=True, disconnect_during_countdown=True)
        self.assertNotEqual(result["returncode"], 0)
        self.assertIn("selected microphone is unavailable", result["stdout"])
        self.assertEqual([c for c in result["calls"] if c["command"] == "gpu-screen-recorder"], [])
        self.assertFalse(result["state_exists"])
        self.assertEqual(result["output_files"], [])


    def test_available_explicit_microphone_is_forwarded_without_substitution(self):
        result = self.run_fixture(microphone_available=True)
        capture = [c for c in result["calls"] if c["command"] == "gpu-screen-recorder"]
        self.assertEqual(len(capture), 1)
        args = capture[0]["args"]
        self.assertEqual(args[args.index("-a") + 1], "fixture.microphone")
        # The capture tripwire exits deliberately: handoff, not real media proof.
        self.assertNotEqual(result["returncode"], 0)

    def test_user_selected_default_input_is_still_explicitly_allowed(self):
        result = self.run_fixture(microphone_available=False, microphone_args=["--microphone"])
        capture = [c for c in result["calls"] if c["command"] == "gpu-screen-recorder"]
        self.assertEqual(len(capture), 1)
        args = capture[0]["args"]
        self.assertEqual(args[args.index("-a") + 1], "default_input")

    def test_disabled_microphone_does_not_replace_or_check_an_unavailable_selection(self):
        result = self.run_fixture(microphone_available=False,
                                  microphone_args=["--microphone-device", "fixture.microphone"],
                                  extra_args=["--desktop-audio"])
        self.assertEqual([c for c in result["calls"] if c["command"] == "pactl"], [])
        capture = [c for c in result["calls"] if c["command"] == "gpu-screen-recorder"]
        self.assertEqual(len(capture), 1)
        args = capture[0]["args"]
        self.assertEqual(args[args.index("-a") + 1], "default_output")

    def test_unowned_recording_is_not_adopted_or_stopped(self):
        result = self.run_fixture(operation="unowned")
        self.assertEqual(json.loads(result["status"])["state"], "idle")
        self.assertTrue(result["external_alive"])
        self.assertFalse(result["external_interrupted"])
        self.assertEqual([c for c in result["calls"] if c["command"] == "omarchy"], [])
        self.assertTrue(result["state_unchanged"])
        self.assertTrue(result["output_unchanged"])

    def test_receipt_publication_failure_stops_and_reaps_capture_before_start_returns(self):
        result = self.run_fixture(registration_failure=True, microphone_available=True)
        self.assertNotEqual(result["returncode"], 0)
        self.assertNotIn('"event":"recording_started"', result["stdout"])
        self.assertFalse(result["child_present"], result)
        self.assertTrue(result["output"].endswith("synthetic-final\n"), result)
        self.assertFalse(result["state_exists"], result)

    def test_failed_handoff_preserves_foreign_capture_and_compatibility_state(self):
        result = self.run_fixture(registration_failure=True, microphone_available=True,
                                  foreign_during_failure=True)
        self.assertFalse(result["child_present"], result)
        self.assertTrue(result["foreign_alive"], result)
        self.assertEqual(result["foreign_output"], "synthetic-ready\n")
        self.assertEqual(result["foreign_state"], "/tmp/output/external.mp4\n")

    def test_late_compatibility_collision_compensates_capture_without_removing_foreign_state(self):
        result = self.run_fixture(registration_failure=True, microphone_available=True,
                                  foreign_during_failure=True, compatibility_collision=True)
        self.assertNotEqual(result["returncode"], 0)
        self.assertNotIn('"event":"recording_started"', result["stdout"])
        self.assertFalse(result["child_present"], result)
        self.assertTrue(result["output"].endswith("synthetic-final\n"), result)
        self.assertTrue(result["foreign_alive"], result)
        self.assertEqual(result["foreign_output"], "synthetic-ready\n")
        self.assertEqual(result["foreign_state"], "/tmp/output/external.mp4\n")

    def test_failed_published_receipt_allows_retry_without_state_cleanup(self):
        result = self.run_fixture(registration_failure=True, microphone_available=True,
                                  failure_after_publish=True, retry_after_failure=True)
        self.assertNotEqual(result["returncode"], 0)
        self.assertFalse(result["child_present"], result)
        self.assertFalse(result["state_exists"], result)
        self.assertTrue(result["receipt_exists"], result)
        self.assertEqual(result["retry_code"], 0, result)
        self.assertIn('"event":"recording_started"', result["retry_output"])
        self.assertEqual(result["retry_stop_code"], 0, result)
        self.assertEqual(json.loads(result["retry_stop"])["event"], "saved")
        self.assertFalse(result["retry_state_exists"], result)

    def test_failed_handoff_escalates_only_its_child_when_graceful_stop_is_ignored(self):
        result = self.run_fixture(registration_failure=True, microphone_available=True,
                                  ignore_termination=True)
        self.assertNotEqual(result["returncode"], 0)
        self.assertFalse(result["child_present"], result)
        self.assertEqual(result["output"], "synthetic-ready\n")
        self.assertFalse(result["state_exists"], result)

    def test_failed_handoff_preserves_foreign_replacement_after_cleanup_read(self):
        result = self.run_fixture(registration_failure=True, microphone_available=True,
                                  foreign_during_failure=True, foreign_on_cleanup_read=True)
        self.assertNotEqual(result["returncode"], 0)
        self.assertFalse(result["child_present"], result)
        self.assertTrue(result["output"].endswith("synthetic-final\n"), result)
        self.assertTrue(result["foreign_alive"], result)
        self.assertEqual(result["foreign_output"], "synthetic-ready\n")
        self.assertEqual(result["foreign_state"], "/tmp/output/external.mp4\n")

    def test_pidfd_acquisition_failure_never_executes_recorder(self):
        result = self.run_fixture(registration_failure=True, microphone_available=True,
                                  pidfd_failure=True)
        self.assertNotEqual(result["returncode"], 0)
        self.assertFalse(result["child_present"], result)
        self.assertEqual(result["output"], "")
        self.assertFalse(result["state_exists"], result)

    def test_uncertain_published_receipt_does_not_leave_capture_running(self):
        result = self.run_fixture(registration_failure=True, microphone_available=True,
                                  failure_after_publish=True)
        self.assertNotEqual(result["returncode"], 0)
        self.assertFalse(result["child_present"], result)
        self.assertTrue(result["output"].endswith("synthetic-final\n"), result)
        self.assertTrue(result["receipt_exists"], result)
        self.assertFalse(result["state_exists"], result)

    def test_owned_cli_lifecycle_finalizes_and_releases_controller_lock(self):
        result = self.run_fixture(operation="owned", microphone_available=True)
        self.assertEqual(result["start_code"], 0, result)
        self.assertEqual(json.loads(result["status"])["state"], "recording")
        self.assertEqual(result["stop_code"], 0, result)
        self.assertEqual(json.loads(result["stop"])["event"], "saved")
        self.assertTrue(result["own_final"])
        self.assertEqual(json.loads(result["after"])["state"], "idle")
        self.assertFalse(result["receipt_exists"])
        self.assertFalse(result["state_exists"])
        self.assertEqual([c for c in result["calls"] if c["command"] == "omarchy"], [])

    def test_owned_cli_stop_preserves_concurrent_foreign_recording_and_metadata(self):
        result = self.run_fixture(operation="owned-with-foreign", microphone_available=True)
        self.assertEqual(result["start_code"], 0, result)
        self.assertEqual(json.loads(result["status"])["path"], result["own_path"])
        self.assertEqual(result["stop_code"], 0, result)
        self.assertTrue(result["own_final"])
        self.assertTrue(result["foreign_alive"])
        self.assertTrue(result["foreign_state_preserved"])
        self.assertTrue(result["foreign_output_preserved"])
        self.assertEqual(json.loads(result["after"])["state"], "idle")
        self.assertEqual([c for c in result["calls"] if c["command"] == "omarchy"], [])


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--fixture":
        namespace_main(Path(sys.argv[2]))
    else:
        unittest.main()
