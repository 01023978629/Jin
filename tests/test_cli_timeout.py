#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CLI 제한 시간 — 넘기면 자식 프로세스까지 끝내고 바로 돌아오는지.

12/15 진짜 윈도우 PC 에서 본 문제: claude.cmd 처럼 한 겹 거쳐 뜨는 CLI 는 겉(cmd)만 죽고
속(node)이 출력 통로를 잡고 있어, 제한 3초인데 속이 끝나는 40초 뒤에야 돌아왔습니다.
"""

import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import ai_runner  # noqa: E402

CHILD = "import os,sys,time; open(sys.argv[1],'w').write(str(os.getpid())); time.sleep(40)"
# pythonw.exe 에서도 겉 프로세스가 끝난 뒤 손자가 같은 출력 통로를 잡고 있게 합니다.
PARENT = ("import subprocess,sys; "
          "subprocess.Popen([sys.executable,'-c',%r,sys.argv[1]], "
          "stdout=sys.stdout, stderr=sys.stderr).wait()" % CHILD)


def alive(pid):
    if os.name == "nt":
        import _winapi

        # Job 종료 직후에는 파이프가 먼저 닫힐 수 있어 프로세스 종료 신호를 기다립니다.
        # 4초 후 자연 종료하는 자식과 구별하도록 대기는 1초로 제한합니다.
        try:
            handle = _winapi.OpenProcess(_winapi.SYNCHRONIZE, False, pid)
        except OSError as exc:
            if exc.winerror == 87:  # ERROR_INVALID_PARAMETER: 이미 사라진 PID
                return False
            raise
        try:
            return _winapi.WaitForSingleObject(handle, 1000) == _winapi.WAIT_TIMEOUT
        finally:
            _winapi.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def proc_state(pid):
    """리눅스 /proc/<pid>/stat 의 상태 문자(R·S·Z 등). 이미 회수됐거나 /proc 이 없으면 None.

    comm 필드는 괄호와 공백을 담을 수 있어 괄호 안을 건너뛰고 마지막 ')' 뒤부터 읽습니다.
    존재 확인(.exists())과 읽기가 따로면 그 사이에 회수되어 FileNotFoundError 가 나므로
    한 번에 읽고 없음으로 처리합니다.
    """
    try:
        stat = Path("/proc/%d/stat" % pid).read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return None
    return stat.rsplit(")", 1)[1].split()[0]


class CliTimeout(unittest.TestCase):
    def test_timeout_returns_soon_and_kills_children(self):
        with tempfile.TemporaryDirectory() as tmp:
            pid_file = Path(tmp) / "child.pid"
            t0 = time.time()
            rc, _out, err, _ms = ai_runner.run_cmd([sys.executable, "-c", PARENT, str(pid_file)], tmp,
                                                   timeout=3, input_text="hi")
            took = time.time() - t0
            self.assertEqual(rc, 124)
            self.assertIn("3초 제한", err)
            self.assertLess(took, 20, "제한 시간을 넘긴 뒤에도 자식이 끝날 때까지 기다렸습니다")
            pid = int(pid_file.read_text())
            if os.name == "nt":
                self.assertFalse(alive(pid), "자식 프로세스가 남았습니다")
            else:                                        # 리눅스 · 맥은 겉만 끝냅니다 — 남은 자식을 치웁니다
                try:
                    os.kill(pid, 9)
                except OSError:
                    pass

    def test_no_input_is_eof_even_with_open_parent_stdin(self):
        code = ("import sys,ai_runner; print(ai_runner.run_cmd([sys.executable,'-c',"
                "\"import sys; print(repr(sys.stdin.read()))\"],'.',timeout=3)[:2])")
        with subprocess.Popen([sys.executable, "-c", code], cwd=ROOT / "scripts",
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
            self.assertEqual(proc.wait(timeout=8), 0)
            self.assertEqual(proc.stdout.read().strip(), b"""(0, "''")""")

    @patch.object(ai_runner, "SECONDS_PER_MINUTE", 1)
    def test_stall_kills_child_even_with_blocked_input(self):
        with tempfile.TemporaryDirectory() as tmp, ai_runner.cli_stall_limit(2):
            pid_file = Path(tmp) / "child.pid"
            rc, _, err, ms = ai_runner.run_cmd([sys.executable, "-c", PARENT, str(pid_file)], tmp,
                                               timeout=15, input_text="a" * 500000)
            self.assertEqual((rc, err), (124, "멈춤 — 2분 동안 출력 없음"))
            self.assertLess(ms, 12000)
            pid = int(pid_file.read_text())
            if os.name == "nt":
                self.assertFalse(alive(pid))
            elif alive(pid):
                os.kill(pid, 9)

    @patch.object(ai_runner, "SECONDS_PER_MINUTE", 1)
    def test_partial_stdout_and_stderr_reset_idle_only(self):
        code = ("import sys,time; sys.stdin.read(); "
                "[(print('x',file=f,end='',flush=True),time.sleep(.25)) "
                "for f in [sys.stdout]*6+[sys.stderr]*6]")
        with ai_runner.cli_stall_limit(1):
            args = [sys.executable, "-c", code]
            self.assertEqual(ai_runner.run_cmd(args, ROOT, timeout=10, input_text="hi")[:3],
                             (0, "xxxxxx", "xxxxxx"))
            rc, _, err, _ = ai_runner.run_cmd(args, ROOT, timeout=2, input_text="hi")
            self.assertEqual((rc, err), (124, "2초 제한을 넘겨 중단했습니다"))

    def test_long_cli_line_is_masked_before_tail(self):
        out = "x" * 50000 + " test@example.org"
        with patch.object(ai_runner, "_git_snapshot", return_value={}), \
                patch.object(ai_runner, "_python_files", return_value=[]), \
                patch.object(ai_runner, "resolve_agent", return_value={"cli": "claude", "ready": True,
                                                                      "env": {}, "exe": "fake"}), \
                patch.object(ai_runner, "run_cmd", return_value=(0, out, "", 1)):
            make = ai_runner._make_pass(ROOT, "Jin", "test", allow_live=True, account="claude")
        self.assertNotIn("test@example.org", make["stdout"])
        self.assertTrue(make["stdout"].endswith("***@***"))
        self.assertEqual(len(make["stdout"].splitlines()[-1]), ai_runner.STDOUT_KEEP)

    def test_stall_is_recorded_without_review_or_retry(self):
        self.check_stop("멈춤 — 20분 동안 출력 없음", "cli_stall")

    def test_total_timeout_precedes_successful_review(self):
        self.check_stop("600초 제한을 넘겨 중단했습니다", "cli_timeout")

    def check_stop(self, reason, expected):
        with patch.object(ai_runner, "_git_snapshot", return_value={}), \
                patch.object(ai_runner, "_python_files", return_value=[]), \
                patch.object(ai_runner, "resolve_agent", return_value={"cli": "claude", "ready": True,
                                                                      "env": {}, "exe": "fake"}), \
                patch.object(ai_runner, "run_cmd", return_value=(124, "", reason, 1)) as run, \
                patch.object(ai_runner, "_review_pass") as review:
            for enabled, fn in [(True, ai_runner._coding_loop), (False, ai_runner._single_coding)]:
                cfg = {"enabled": enabled, "maxRounds": 3, "rules": {}}
                result = fn(ROOT, "Jin", "test", cfg, allow_live=True, account="claude")
                self.assertFalse(result["ok"])
                self.assertEqual(result["summary"], reason)
                self.assertEqual(result["loop"]["stoppedReason"], expected)
                self.assertEqual(result["exit_code"], 124)
                self.assertEqual(result["loop"]["rounds"][-1]["reason"], expected)
            self.assertEqual(run.call_count, 2)
            review.assert_not_called()

    def test_external_writer_holding_pipe_does_not_block_timeout(self):
        # 그룹 밖에서 출력을 물고 있는 자식을 별도 프로세스로 재현합니다.
        with subprocess.Popen([sys.executable, "-c", "import time;time.sleep(5)"],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as p:
            try:
                with patch.object(ai_runner, "record_swallowed_error") as log:
                    start = time.monotonic()
                    rc, _, _ = ai_runner._communicate_cli(p, "", 0.1, lambda: None, 0)
                    self.assertLess(time.monotonic() - start, 2)
                    self.assertEqual(rc, 124)
                    self.assertEqual([c.args[0] for c in log.call_args_list],
                                     ["ai_runner.stop_delay", "ai_runner.pipe_delay"])
            finally:
                p.kill()

    def test_parent_exits_before_inherited_pipes_close(self):
        with tempfile.TemporaryDirectory() as tmp:
            pid_file = Path(tmp) / "child.pid"
            code = PARENT.replace(".wait()", "").replace("sleep(40)", "sleep(4)")
            before = set(threading.enumerate())
            rc, _, err, _ = ai_runner.run_cmd([sys.executable, "-c", code, str(pid_file)],
                                               tmp, timeout=1, input_text="hi")
            self.assertEqual((rc, err), (124, "1초 제한을 넘겨 중단했습니다"))
            self.assertFalse([t for t in threading.enumerate() if t not in before
                              and t.name.endswith(("(read)", "(write)"))])
            pid = int(pid_file.read_text())
            if os.name == "nt":
                self.assertFalse(alive(pid))
            else:
                # SIGKILL 직후 Z 로 바뀌기 전 순간이 있고, 부모가 먼저 끝나 init 에 입양된
                # 자식은 곧 회수되어 /proc 항목이 사라집니다. 사라졌거나 Z 면 정상입니다.
                # 자식을 4초 재우므로 폴링은 1초로 짧게 끊어 자연 종료와 구별합니다.
                deadline = time.monotonic() + 1
                state = proc_state(pid)
                while state not in (None, "Z", "X", "x") and time.monotonic() < deadline:
                    time.sleep(0.05)
                    state = proc_state(pid)
                self.assertIn(state, (None, "Z", "X", "x"),
                              "자식 프로세스가 죽지 않고 남았습니다: %s" % state)

    def test_room_keeps_first_characters_and_drains_both_pipes(self):
        import rooms_runner
        code = ("import sys; sys.stderr.buffer.write(b'e'*3000000); "
                "sys.stdout.buffer.write(b'BEGIN'+bytes.fromhex('eab080')*200000+b'x'*1200000"
                "+sys.stdin.buffer.read())")
        args = [sys.executable, "-c", code]
        agent = dict(cli="claude", label="fake", ready=True, env={})
        with tempfile.TemporaryDirectory() as tmp, patch.object(ai_runner, "resolve_agent", return_value=agent), \
                patch.object(rooms_runner, "cli_args", return_value=args):
            result = rooms_runner.execute("claude", "z"*300000, 15, tmp)
            self.assertEqual(result["text"], "BEGIN" + "가"*199995)
            rc, out, _, _ = ai_runner.run_cmd(args, tmp, timeout=15, input_text="z"*300000)
            self.assertEqual(rc, 0)
            self.assertTrue(out.endswith("z"*300000))

    def test_normal_run_unchanged(self):
        rc, out, err, _ms = ai_runner.run_cmd([sys.executable, "-c", "import sys; print(sys.stdin.read().upper())"],
                                              ROOT, timeout=20, input_text="ok")
        self.assertEqual((rc, out, err), (0, "OK", ""))
        rc, _out, _err, _ms = ai_runner.run_cmd(["jin-no-such-exe-xyz"], ROOT, timeout=5)
        self.assertEqual(rc, 127)


if __name__ == "__main__":
    unittest.main()
