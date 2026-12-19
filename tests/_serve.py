"""임시 사본에서만 쓰는 HTTP 시험 서버. 운영 서버의 포트와 접근 규칙은 그대로 둡니다."""

import errno
import os
import random
import socket
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server  # noqa: E402


class IsolatedServer(server.ThreadingHTTPServer):
    allow_reuse_address = False

    def server_bind(self):
        if os.name == "nt":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        if not PHONE_TEST:
            return super().server_bind()

        # 휴대폰 시험은 +1~+10을 모두 막기도 합니다. 서로 겹치지 않는 묶음의
        # 첫 번호를 서버 소켓으로 직접 잡고, 이미 쓰는 묶음은 건너뜁니다.
        width = server.PHONE_PORT_TRIES + 1
        for port in random.sample(range(20000, 49152 - width, width), 32):
            self.server_address = (self.server_address[0], port)
            try:
                return super().server_bind()
            except OSError as exc:
                if exc.errno not in (errno.EADDRINUSE, errno.EACCES):
                    raise
        raise OSError("휴대폰 시험용 포트 묶음을 열 수 없습니다")

    def serve_forever(self):
        # Windows 파일 교체 중 읽기 충돌을 피하려고 빈 폴더 이름으로만 알립니다.
        (CHANNEL / str(self.server_port)).mkdir()
        super().serve_forever()


class MainHandler(server.Handler):
    def end_headers(self):
        self.send_header("X-Jin-Test-Pid", str(os.getpid()))
        super().end_headers()


if __name__ == "__main__":
    CHANNEL = Path(sys.argv.pop(1))
    PHONE_TEST = sys.argv.pop(1) == "phone"
    server.ThreadingHTTPServer = IsolatedServer
    server.Handler = MainHandler
    # 사본 서버에서 유료 계정의 실제 상태를 조회하지 않습니다.
    server.ai_runner.muse_executable = lambda: ""
    if "--slow-muse" in sys.argv:
        sys.argv.remove("--slow-muse")
        import time

        def slow_usage(args, *a, **kw):
            assert args == ["fake-muse", "usage", "--json"]
            with Path("probes").open("a") as calls:
                calls.write("1")
            end = time.monotonic() + 7
            while not Path("release").exists() and time.monotonic() < end:
                time.sleep(0.02)
            return 0, '{"allowance":{}}', "", 1

        server.ai_runner.muse_executable = lambda: "fake-muse"
        server.ai_runner.run_cmd = slow_usage
    # 가짜 CLI와 모의 명령이 시험 PC의 메모리 부족으로 대기하지 않게 합니다.
    # 메모리 임계값에 따른 대기는 test_heavy_queue.py에서 따로 검사합니다.
    server.HEAVY.memory = lambda: (50, 50)
    # 워커 시험 중 브리핑이 외부 수집 프로세스를 띄워 임시 사본을 붙잡지 않게 합니다.
    server.briefing_sync = lambda timeout: {"ok": False, "reason": "offline"}
    if "--hold-command" in sys.argv:
        sys.argv.remove("--hold-command")
        server.run_command_action = lambda item: server.STOP.wait(60)
    if "--idle-worker" in sys.argv:
        sys.argv.remove("--idle-worker")
        server.WORKER.start = lambda: None
    sys.exit(server.main())
