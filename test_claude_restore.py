# Copyright 2026 Rayyan Ansari
# SPDX-License-Identifier: Apache-2.0
"""Runs the real script against a throwaway HOME, with a fake terminal that logs its argv."""
import json
import os
import pty
import select
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("claude-restore")
ID_A = "aaaaaaaa-1111-4111-8111-111111111111"
ID_B = "bbbbbbbb-2222-4222-8222-222222222222"
DEAD_PID = 2**22 + 1  # above the kernel's maximum pid, so never running


class RestoreTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.sessions = self.home / ".claude/sessions"
        self.sessions.mkdir(parents=True)
        self.log = self.home / "terminal.log"
        self.bin = self.home / "bin"
        self.bin.mkdir()
        fake = self.bin / "kgx"
        fake.write_text(
            "#!/usr/bin/env python3\nimport json, sys\n"
            f"with open({str(self.log)!r}, 'a') as f: f.write(json.dumps(sys.argv[1:]) + '\\n')\n"
        )
        fake.chmod(0o755)

    def record(self, session_id=ID_A, folder="proj", pid=DEAD_PID, start=100,
               transcript=True, **extra):
        cwd = self.home / folder
        cwd.mkdir(exist_ok=True)
        if transcript:
            t = self.home / ".claude/projects/any-name" / f"{session_id}.jsonl"
            t.parent.mkdir(parents=True, exist_ok=True)
            t.write_text("{}\n")
        data = dict(pid=pid, sessionId=session_id, cwd=str(cwd), procStart=start,
                    startedAt=1, kind="interactive", entrypoint="cli", **{})
        data.update(extra)
        (self.sessions / f"{pid}.json").write_text(json.dumps(data))
        return cwd

    def run_script(self, *args, shell="/bin/sh"):
        env = {"HOME": str(self.home), "PATH": f"{self.bin}:/usr/bin:/bin", "SHELL": shell}
        r = subprocess.run([str(SCRIPT), *args], env=env, capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def opened(self):
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def opened_ids(self):
        return sorted(a[-1] for a in self.opened())

    # --- cycle 1
    def test_reopens_interrupted_session_in_its_folder(self):
        cwd = self.record()
        self.run_script()
        self.assertEqual(len(self.opened()), 1)
        self.assertIn(f"--working-directory={cwd}", self.opened()[0])
        self.assertEqual(self.opened_ids(), [ID_A])

    def test_two_sessions_in_same_folder_both_reopen(self):
        self.record(ID_A)
        self.record(ID_B, pid=DEAD_PID + 1)
        self.run_script()
        self.assertEqual(self.opened_ids(), [ID_A, ID_B])

    # --- cycle 2: things that must not reopen, or must not break the rest
    def test_running_session_is_left_alone(self):
        start = int(Path("/proc/self/stat").read_text().rpartition(")")[2].split()[19])
        self.record(pid=os.getpid(), start=start)
        self.run_script()
        self.assertEqual(self.opened(), [])

    def test_reused_pid_still_counts_as_interrupted(self):
        self.record(pid=os.getpid(), start=1)
        self.run_script()
        self.assertEqual(self.opened_ids(), [ID_A])

    def test_chat_already_resumed_elsewhere_is_not_opened_twice(self):
        start = int(Path("/proc/self/stat").read_text().rpartition(")")[2].split()[19])
        self.record(pid=DEAD_PID)
        self.record(pid=os.getpid(), start=start)
        self.run_script()
        self.assertEqual(self.opened(), [])

    def test_duplicate_records_for_one_chat_open_once(self):
        self.record(pid=DEAD_PID)
        self.record(pid=DEAD_PID + 1)
        self.run_script()
        self.assertEqual(self.opened_ids(), [ID_A])

    def test_second_run_does_not_reopen_the_same_crash(self):
        self.record()
        self.run_script()
        self.run_script()
        self.assertEqual(len(self.opened()), 1)

    def test_a_later_crash_of_the_same_chat_reopens_again(self):
        self.record(start=100)
        self.run_script()
        self.record(start=200, startedAt=2)
        self.run_script()
        self.assertEqual(len(self.opened()), 2)

    def test_chat_with_no_saved_transcript_is_skipped(self):
        self.record(transcript=False)
        self.run_script()
        self.assertEqual(self.opened(), [])

    def test_background_session_is_skipped(self):
        self.record(kind="bg")
        self.run_script()
        self.assertEqual(self.opened(), [])

    def test_deleted_folder_is_skipped(self):
        self.record().rmdir()
        self.run_script()
        self.assertEqual(self.opened(), [])

    def test_damaged_records_do_not_block_good_ones(self):
        for n, junk in enumerate(["", "{", "[]", "null", "{}", '{"pid": "x"}', "\x00\x00"]):
            (self.sessions / f"{n}.json").write_text(junk)
        self.record()
        self.run_script()
        self.assertEqual(self.opened_ids(), [ID_A])

    def test_malformed_session_id_is_never_passed_on(self):
        self.record("--dangerously-skip-permissions")
        self.run_script()
        self.assertEqual(self.opened(), [])

    def test_no_claude_folder_is_fine(self):
        self.sessions.rmdir()
        self.run_script()
        self.assertEqual(self.opened(), [])

    def test_folder_with_spaces_and_quotes(self):
        cwd = self.record(folder="my \"odd\" $HOME dir")
        self.run_script()
        self.assertIn(f"--working-directory={cwd}", self.opened()[0])

    def test_dry_run_lists_without_opening_or_remembering(self):
        cwd = self.record()
        self.assertIn(str(cwd), self.run_script("--dry-run").stdout)
        self.assertEqual(self.opened(), [])
        self.run_script()
        self.assertEqual(self.opened_ids(), [ID_A])

    def test_failed_terminal_launch_is_retried_next_time(self):
        self.record()
        kgx = self.bin / "kgx"
        good = kgx.read_text()
        kgx.write_text("#!/bin/sh\nexit 1\n")
        self.run_script()
        kgx.write_text(good)
        self.run_script()
        self.assertEqual(self.opened_ids(), [ID_A])

    def test_extra_claude_arguments_come_from_config_file(self):
        self.record()
        cfg = self.home / ".config/claude-restore/args"
        cfg.parent.mkdir(parents=True)
        cfg.write_text("--dangerously-skip-permissions\n")
        self.run_script()
        self.assertEqual(self.opened()[0][-2:], [ID_A, "--dangerously-skip-permissions"])

    def test_no_extra_arguments_by_default(self):
        self.record()
        self.run_script()
        self.assertNotIn("--dangerously-skip-permissions", " ".join(self.opened()[0]))

    def test_terminal_that_stays_running_does_not_block_the_next_chat(self):
        with (self.bin / "kgx").open("a") as f:
            f.write("sys.stdout.close(); sys.stderr.close()\nimport os, time\n"
                    "os.close(1); os.close(2); time.sleep(12)\n")
        self.record(ID_A)
        self.record(ID_B, pid=DEAD_PID + 1)
        began = time.monotonic()
        self.run_script()
        self.assertLess(time.monotonic() - began, 10)
        self.assertEqual(self.opened_ids(), [ID_A, ID_B])

    def test_install_then_uninstall(self):
        script = self.home / ".local/bin/claude-restore"
        entry = self.home / ".config/autostart/claude-restore.desktop"
        installer = str(SCRIPT.with_name("install.sh"))
        env = {"HOME": str(self.home), "PATH": "/usr/bin:/bin"}
        subprocess.run([installer], env=env, check=True, capture_output=True)
        self.assertTrue(os.access(script, os.X_OK))
        self.assertIn(f'Exec="{script}"', entry.read_text())
        subprocess.run([installer, "--uninstall"], env=env, check=True, capture_output=True)
        self.assertFalse(script.exists() or entry.exists())

    def test_ctrl_c_in_claude_leaves_a_usable_shell(self):
        for shell in filter(os.path.exists, ("/usr/bin/zsh", "/bin/bash")):
            with self.subTest(shell=shell):
                self.assert_shell_survives_ctrl_c(shell)

    def assert_shell_survives_ctrl_c(self, shell):
        """Run the exact command handed to the terminal in a real pty."""
        self.log.unlink(missing_ok=True)
        (self.home / ".zshrc").touch()
        claude = self.bin / "claude"
        claude.write_text('#!/bin/bash\nread -r x; echo "GOT:$x:$2"\nwhile :; do sleep 0.2; done\n')
        claude.chmod(0o755)
        self.record(start=int(time.monotonic_ns()))
        self.run_script(shell=shell)
        argv = self.opened()[0]
        argv = argv[argv.index("--") + 1:]
        pid, fd = pty.fork()
        if pid == 0:
            signal.signal(signal.SIGINT, signal.SIG_DFL)
            os.execve(argv[0], argv, {"HOME": str(self.home), "TERM": "xterm",
                                      "PATH": f"{self.bin}:/usr/bin:/bin"})
        try:
            self.wait_for(fd, b"hello\n", f"GOT:hello:{ID_A}".encode())
            self.wait_for(fd, b"\x03", b"^C")
            time.sleep(0.7)
            self.wait_for(fd, b"echo shell-$((40+2))\n", b"shell-42")
        finally:
            os.close(fd)
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)

    def wait_for(self, fd, send, expected):
        os.write(fd, send)
        seen, end = b"", time.monotonic() + 5
        while expected not in seen and time.monotonic() < end:
            if select.select([fd], [], [], 0.1)[0]:
                try:
                    seen += os.read(fd, 65536)
                except OSError:
                    break
        self.assertIn(expected, seen)


if __name__ == "__main__":
    unittest.main()
