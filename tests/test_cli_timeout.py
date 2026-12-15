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
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import ai_runner  # noqa: E402

CHILD = "import os,sys,time; open(sys.argv[1],'w').write(str(os.getpid())); time.sleep(40)"
PARENT = ("import subprocess,sys; "
          "subprocess.Popen([sys.executable,'-c',%r,sys.argv[1]]).wait()" % CHILD)


def alive(pid):
    if os.name == "nt":
        out = subprocess.run(["tasklist", "/FI", "PID eq %d" % pid, "/NH", "/FO", "CSV"],
                             capture_output=True, text=True, errors="replace").stdout
        return ('"%d"' % pid) in out
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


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
                time.sleep(0.5)
                self.assertFalse(alive(pid), "자식 프로세스가 남았습니다")
            else:                                        # 리눅스 · 맥은 겉만 끝냅니다 — 남은 자식을 치웁니다
                try:
                    os.kill(pid, 9)
                except OSError:
                    pass

    def test_normal_run_unchanged(self):
        rc, out, err, _ms = ai_runner.run_cmd([sys.executable, "-c", "import sys; print(sys.stdin.read().upper())"],
                                              ROOT, timeout=20, input_text="ok")
        self.assertEqual((rc, out, err), (0, "OK", ""))
        rc, _out, _err, _ms = ai_runner.run_cmd(["jin-no-such-exe-xyz"], ROOT, timeout=5)
        self.assertEqual(rc, 127)


if __name__ == "__main__":
    unittest.main()
