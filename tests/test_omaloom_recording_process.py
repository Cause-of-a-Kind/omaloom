#!/usr/bin/env python3
"""Ownership tests use only compiled inert children and private scratch files."""
import errno
import fcntl
import json
import runpy
import os
from pathlib import Path
import signal
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "bin/omaloom-recording-process"
SCRATCH = Path(tempfile.gettempdir())
FIXTURE = r'''
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
static volatile sig_atomic_t done = 0;
static void stop(int sig) { (void)sig; done = 1; }
int main(int argc, char **argv) {
    char *output = NULL, *change = NULL, *replacement = NULL;
    int ignore = 0;
    for (int i=1; i<argc; i++) {
        if (!strcmp(argv[i], "-o") && i+1<argc) output = argv[++i];
        else if (!strcmp(argv[i], "--ignore")) ignore = 1;
        else if (!strcmp(argv[i], "--change") && i+2<argc) {
            change = argv[++i]; replacement = argv[++i];
        }
    }
    if (!output) return 4;
    close(STDIN_FILENO); close(STDOUT_FILENO); close(STDERR_FILENO);
    signal(SIGINT, ignore ? SIG_IGN : stop);
    FILE *f = fopen(output, "a");
    if (!f) return 5;
    fputs("synthetic-ready\n", f); fflush(f);
    while (!done) {
        if (change && !access(change, F_OK)) {
            if (strlen(output) == strlen(replacement)) strcpy(output, replacement);
            change = NULL;
        }
        usleep(10000);
    }
    fputs("synthetic-final\n", f); fclose(f);
    return 0;
}
'''

class RecordingProcessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        SCRATCH.mkdir(parents=True, exist_ok=True)
        cls.build = tempfile.TemporaryDirectory(prefix="orp-build-", dir=SCRATCH)
        base = Path(cls.build.name)
        source = base / "fixture.c"
        source.write_text(FIXTURE)
        cls.exe = base / "gpu-screen-recorder"
        subprocess.run(["cc", "-Wall", "-Wextra", "-O2", str(source), "-o", str(cls.exe)], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.build.cleanup()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="orp-", dir=SCRATCH)
        self.base = Path(self.tmp.name)
        self.runtime = self.base / "runtime"
        self.runtime.mkdir(mode=0o700)
        self.receipt = self.runtime / "omaloom-recording" / "receipt.json"
        self.children = []

    def tearDown(self):
        for child in self.children:
            if child.poll() is None:
                # Only exact Popen children of this test, never a PID search.
                child.terminate()
            child.wait(timeout=3)
        self.tmp.cleanup()

    def call(self, *args):
        return subprocess.run([sys.executable, "-B", str(HELPER), *map(str, args)],
                              text=True, capture_output=True, timeout=4)

    def ok(self, *args):
        result = self.call(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def spawn(self, name="own.mp4", *extra):
        output = self.base / name
        output.touch(mode=0o600)
        child = subprocess.Popen([str(self.exe), "-o", str(output), *map(str, extra)],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.children.append(child)
        deadline = time.monotonic() + 2
        while output.stat().st_size == 0 and time.monotonic() < deadline:
            self.assertIsNone(child.poll())
            time.sleep(0.01)
        self.assertGreater(output.stat().st_size, 0)
        return child, output

    def register(self, child, output):
        return self.ok("register", self.runtime, child.pid, output)

    def test_owned_lifecycle_never_adopts_unrelated_recorder(self):
        unrelated, foreign = self.spawn("foreign.mp4")
        self.assertEqual(self.ok("status", self.runtime), {"state": "idle"})
        own, output = self.spawn()
        self.assertEqual(self.register(own, output), {"state": "recording", "path": str(output), "pid": own.pid})
        self.assertEqual(self.ok("status", self.runtime), {"state": "recording", "path": str(output), "pid": own.pid})
        self.assertEqual(self.ok("stop", self.runtime, "--timeout", "1"), {"state": "saved", "path": str(output)})
        self.assertEqual(own.wait(timeout=2), 0)
        self.assertTrue(output.read_text().endswith("synthetic-final\n"))
        self.assertIsNone(unrelated.poll())
        self.assertEqual(foreign.read_text(), "synthetic-ready\n")
        self.assertFalse(self.receipt.exists())
        self.assertEqual(self.ok("status", self.runtime), {"state": "idle"})

    def refused(self, *args):
        result = self.call(*args)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertTrue(json.loads(result.stderr)["error"])
        return result

    def test_missing_receipt_stop_preserves_unrelated(self):
        unrelated, output = self.spawn()
        self.refused("stop", self.runtime)
        self.assertIsNone(unrelated.poll())
        self.assertEqual(output.read_text(), "synthetic-ready\n")

    def test_timeout_retains_receipt_output_and_live_child(self):
        own, output = self.spawn("own.mp4", "--ignore")
        self.register(own, output)
        before = self.receipt.read_bytes()
        result = self.refused("stop", self.runtime, "--timeout", "0.05")
        self.assertIn("timed out", result.stderr)
        self.assertEqual(self.receipt.read_bytes(), before)
        self.assertIsNone(own.poll())
        self.assertEqual(output.read_text(), "synthetic-ready\n")
        self.assertEqual(self.ok("status", self.runtime)["pid"], own.pid)

    def test_live_receipt_cannot_be_replaced(self):
        own, output = self.spawn()
        other, foreign = self.spawn("foreign.mp4")
        self.register(own, output)
        before = self.receipt.read_bytes()
        self.refused("register", self.runtime, other.pid, foreign)
        self.assertEqual(self.receipt.read_bytes(), before)
        self.assertIsNone(own.poll())
        self.assertIsNone(other.poll())

    def test_exited_receipt_can_be_replaced_without_touching_output(self):
        own, output = self.spawn()
        self.register(own, output)
        own.terminate()
        own.wait(timeout=2)
        self.assertEqual(self.ok("status", self.runtime), {"state": "idle", "stale": True})
        self.refused("stop", self.runtime)
        before = output.read_bytes()
        other, foreign = self.spawn("foreign.mp4")
        self.assertEqual(self.register(other, foreign)["pid"], other.pid)
        self.assertEqual(output.read_bytes(), before)

    def test_reused_pid_identity_refuses_stop_not_foreign_process(self):
        own, output = self.spawn()
        unrelated, foreign = self.spawn("foreign.mp4")
        self.register(own, output)
        r = json.loads(self.receipt.read_text())
        r["pid"] = unrelated.pid
        # Synthetic retained stale start identity against a genuine live PID;
        # forcing kernel PID reuse is unnecessary and unsafe on a workstation.
        r["start"] = 1
        self.receipt.write_text(json.dumps(r))
        before = self.receipt.read_bytes()
        self.assertEqual(self.ok("status", self.runtime), {"state": "idle", "stale": True})
        self.refused("stop", self.runtime)
        self.assertEqual(self.receipt.read_bytes(), before)
        self.assertIsNone(own.poll())
        self.assertIsNone(unrelated.poll())
        self.assertEqual(foreign.read_text(), "synthetic-ready\n")

    def test_changed_actual_output_argv_refuses_stop(self):
        trigger = self.base / "change"
        replacement = self.base / "new.mp4"
        replacement.touch(mode=0o600)
        own, output = self.spawn("own.mp4", "--change", trigger, replacement)
        self.register(own, output)
        before = self.receipt.read_bytes()
        trigger.touch()
        deadline = time.monotonic() + 2
        argv = []
        while time.monotonic() < deadline:
            argv = Path(f"/proc/{own.pid}/cmdline").read_bytes().split(b"\0")
            if argv[2] == os.fsencode(replacement):
                break
            time.sleep(0.01)
        self.assertEqual(argv[2], os.fsencode(replacement))
        self.refused("status", self.runtime)
        self.refused("stop", self.runtime)
        self.assertEqual(self.receipt.read_bytes(), before)
        self.assertIsNone(own.poll())
        self.assertEqual(output.read_text(), "synthetic-ready\n")
        self.assertEqual(replacement.read_bytes(), b"")

    def test_changed_output_inode_refuses_stop(self):
        own, output = self.spawn()
        self.register(own, output)
        retained = self.base / "retained.mp4"
        output.rename(retained)
        output.write_bytes(b"not-the-recording")
        self.refused("status", self.runtime)
        self.refused("stop", self.runtime)
        self.assertIsNone(own.poll())
        self.assertEqual(retained.read_text(), "synthetic-ready\n")
        self.assertEqual(output.read_bytes(), b"not-the-recording")

    def test_corrupt_receipt_never_counts_as_absence_or_replaceable(self):
        own, output = self.spawn()
        self.register(own, output)
        for data in (b"{broken", b"{}", b"null", b"x" * 16385):
            with self.subTest(data=data[:20]):
                self.receipt.write_bytes(data)
                for args in (("status", self.runtime), ("stop", self.runtime),
                             ("register", self.runtime, own.pid, output)):
                    self.refused(*args)
                self.assertEqual(self.receipt.read_bytes(), data)
        self.assertIsNone(own.poll())

    def test_unsafe_receipt_nodes_refuse_and_preserve_target(self):
        own, output = self.spawn()
        self.register(own, output)
        good = self.receipt.read_bytes()
        target = self.base / "target"
        target.write_bytes(good)
        target.chmod(0o600)
        for kind in ("symlink", "hardlink", "fifo", "directory", "unsafe-mode", "unreadable"):
            with self.subTest(kind=kind):
                self.receipt.unlink()
                if kind == "symlink":
                    self.receipt.symlink_to(target)
                elif kind == "hardlink":
                    os.link(target, self.receipt)
                elif kind == "fifo":
                    os.mkfifo(self.receipt, 0o600)
                elif kind == "directory":
                    self.receipt.mkdir()
                else:
                    self.receipt.write_bytes(good)
                    self.receipt.chmod(0o644 if kind == "unsafe-mode" else 0)
                for command in ("status", "stop"):
                    self.refused(command, self.runtime)
                self.refused("register", self.runtime, own.pid, output)
                self.assertEqual(target.read_bytes(), good)
                self.assertIsNone(own.poll())
                if kind == "directory":
                    self.receipt.rmdir()
                else:
                    self.receipt.unlink()
                self.receipt.write_bytes(good)
                self.receipt.chmod(0o600)

    def test_lock_contention_refuses_without_signaling(self):
        own, output = self.spawn()
        self.register(own, output)
        before = self.receipt.read_bytes()
        with (self.receipt.parent / "lock").open("r+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.refused("status", self.runtime)
            self.refused("stop", self.runtime)
            self.refused("register", self.runtime, own.pid, output)
        self.assertEqual(self.receipt.read_bytes(), before)
        self.assertIsNone(own.poll())

    def test_register_rejects_wrong_output_and_nonchild(self):
        own, output = self.spawn()
        other = self.base / "other.mp4"
        other.touch(mode=0o600)
        self.refused("register", self.runtime, own.pid, other)
        # A second helper process whose parent is a shell, not this child owner.
        result = subprocess.run(["bash", "-c", 'python3 -B "$1" register "$2" "$3" "$4"; rc=$?; exit "$rc"',
                                 "fixture-shell", str(HELPER), str(self.runtime), str(own.pid), str(output)],
                                text=True, capture_output=True, timeout=4)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("direct child", result.stderr)
        self.assertFalse(self.receipt.exists())
        self.assertIsNone(own.poll())

    def test_pidfd_unavailable_refuses_without_pid_fallback(self):
        from types import SimpleNamespace
        from unittest import mock
        own, output = self.spawn()
        self.register(own, output)
        before = self.receipt.read_bytes()
        helper = runpy.run_path(str(HELPER))
        with mock.patch.object(os, "pidfd_open", side_effect=OSError(errno.ENOSYS, "fixture no pidfd")), \
             mock.patch.object(os, "kill", side_effect=AssertionError("numeric kill forbidden")), \
             mock.patch.object(signal, "pidfd_send_signal", side_effect=AssertionError("no captured fd")):
            with self.assertRaises(OSError):
                helper["run"](SimpleNamespace(command="stop", runtime=str(self.runtime), timeout=0.05))
        saved = os.pidfd_open
        try:
            del os.pidfd_open
            with self.assertRaisesRegex(helper["Refusal"], "pidfd"):
                helper["run"](SimpleNamespace(command="stop", runtime=str(self.runtime), timeout=0.05))
        finally:
            os.pidfd_open = saved
        self.assertEqual(self.receipt.read_bytes(), before)
        self.assertIsNone(own.poll())
        self.assertEqual(output.read_text(), "synthetic-ready\n")

    def test_unowned_private_record_is_rejected(self):
        from types import SimpleNamespace
        helper = runpy.run_path(str(HELPER))
        with self.assertRaises(helper["Refusal"]):
            helper["private_regular"](SimpleNamespace(st_mode=0o100600, st_uid=os.getuid()+1, st_nlink=1))

    def test_invalid_receipt_bindings_are_not_replaceable_stale_state(self):
        own, output = self.spawn()
        self.register(own, output)
        original = json.loads(self.receipt.read_text())
        for key, bad in (("boot", "not-a-boot-id"), ("argv", ["gpu-screen-recorder"]),
                         ("path", str(self.base / ".." / "own.mp4")), ("parent", 0)):
            with self.subTest(key=key):
                record = dict(original)
                record[key] = bad
                self.receipt.write_text(json.dumps(record))
                before = self.receipt.read_bytes()
                self.refused("status", self.runtime)
                self.refused("register", self.runtime, own.pid, output)
                self.refused("stop", self.runtime)
                self.assertEqual(self.receipt.read_bytes(), before)
        self.assertIsNone(own.poll())

    def test_oversized_registration_never_publishes_unreadable_receipt(self):
        own, output = self.spawn("own.mp4", "--padding", "x" * 17000)
        result = self.refused("register", self.runtime, own.pid, output)
        self.assertIn("oversized", result.stderr)
        self.assertFalse(self.receipt.exists())
        self.assertIsNone(own.poll())

    def test_malformed_file_identity_does_not_become_replaceable_after_boot_change(self):
        own, output = self.spawn()
        self.register(own, output)
        original = self.receipt.read_text()
        for key, field, value in (("exe", "path", "/usr/bin/not-a-recorder"),
                                  ("output", "ino", 0)):
            with self.subTest(key=key):
                record = json.loads(original)
                record["boot"] = "12345678-1234-4234-8234-123456789abc"
                record[key][field] = value
                self.receipt.write_text(json.dumps(record))
                before = self.receipt.read_bytes()
                self.refused("status", self.runtime)
                self.refused("register", self.runtime, own.pid, output)
                self.assertEqual(self.receipt.read_bytes(), before)
        self.assertIsNone(own.poll())

    def test_duplicate_json_keys_are_corrupt_not_stale(self):
        own, output = self.spawn()
        self.register(own, output)
        original = self.receipt.read_text()
        # Both parsers would otherwise silently accept a contradictory identity.
        self.receipt.write_text('{"pid": 1,' + original[1:])
        for command in ("status", "stop"):
            result = self.call(command, self.runtime)
            self.assertEqual(result.returncode, 2, result.stdout)
            self.assertIn("duplicate", result.stderr)
        self.assertIsNone(own.poll())
        self.assertEqual(output.read_text(), "synthetic-ready\n")

    def test_control_serializes_sibling_recorder_without_relocking_receipt(self):
        control = self.base / "controller"
        control.mkdir()
        helper = control / "omaloom-recording-process"
        shutil.copy2(HELPER, helper)
        sibling = control / "omaloom-recorder"
        sibling.write_text('''#!/usr/bin/bash
start_recording() {
  [[ $OMALOOM_CONTROL_FD =~ ^[0-9]+$ && -f /proc/self/fd/$OMALOOM_CONTROL_FD ]] || return 91
  printf 'started:%s\\n' "$1"
}
stop_recording() { printf 'stopped\\n'; }
''')
        command = [sys.executable, "-B", str(helper), "control", str(self.runtime), "start", "literal with spaces"]
        result = subprocess.run(command, capture_output=True, text=True, timeout=3)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "started:literal with spaces\n")
        lock_path = self.runtime / "omaloom-recording/control.lock"
        with lock_path.open("r+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            result = subprocess.run(command, capture_output=True, text=True, timeout=3)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stdout, "")
            self.assertEqual(self.ok("status", self.runtime), {"state": "idle"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
