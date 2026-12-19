"""반복 예약 시험. 파일과 작업 폴더는 임시 사본만 사용합니다."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import test_api

sys.path.insert(0, str(test_api.ROOT / "scripts"))
import ai_runner
import routines


def item(rid="demo", **fields):
    return dict({"id": rid, "title": "예시", "time": "10:00", "rule": "daily", "team": "jin"}, **fields)


class RoutineTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        self.config = self.data / "routines.local.json"
        self.state = self.data / "routine-state.local.json"
        self.now = datetime(2026, 12, 4, 10, tzinfo=routines.KST)
        self.settings = {"allowLiveCli": True}
        self.calls, self.wakes, self.errors = [], [], []
        self.rooms = {}
        runs = patch.object(ai_runner, "RUNS_DIR", self.data / "ai-runs")
        runs.start()
        self.addCleanup(runs.stop)
        contact = patch.object(ai_runner, "allowed_contact", return_value="")
        contact.start()
        self.addCleanup(contact.stop)

    def scheduler(self, **options):
        def create(*args, **kwargs):
            # 작업방을 만들기 전에 날짜가 디스크에 선점되어 있어야 합니다.
            state = json.loads(self.state.read_text(encoding="utf-8"))
            self.assertTrue(any(r.get("claimedAt") and r["status"] == "sent"
                                for group in ("runs", "manual") for day in state[group].values()
                                for r in day.values()))
            self.calls.append((args, kwargs))
            rid = "r%d" % len(self.calls)
            self.rooms[rid] = "running"
            return {"id": rid}

        deps = dict(settings=lambda: self.settings, create_room=create, room_status=self.rooms.__getitem__,
                    wake_rooms=lambda: self.wakes.append(True), save_run=ai_runner.save_run,
                    mask=lambda text, cwd: ai_runner.mask_text(ai_runner.mask_repo_paths(text, cwd)),
                    error=lambda *e: self.errors.append(e),
                    log=lambda _: None, now=lambda: self.now, which=lambda _: "claude")
        scheduler = routines.Routines(self.config, self.state, **dict(deps, **options))

        def stop():
            scheduler.stop.set()
            if scheduler.worker:
                scheduler.worker.join(6)
                self.assertFalse(scheduler.worker.is_alive())

        self.addCleanup(stop)
        return scheduler

    def write(self, *items):
        routines.atomic_json(self.config, list(items))

    def record(self, rid="demo", day=None, group="runs"):
        doc = json.loads(self.state.read_text(encoding="utf-8"))
        return doc[group][day or self.now.date().isoformat()][rid]

    def claude(self, rid="demo", **fields):
        return item(rid, **dict(dict(team="claude", cwd=str(self.data), text="텍스트 예시"), **fields))

    def test_display_only_has_no_execution(self):
        self.write(item(time="21:00"))
        self.now = self.now.replace(hour=21)
        scheduler = self.scheduler()
        scheduler.tick()
        view = scheduler.view()
        self.assertEqual(view["today"]["items"][0]["statusLabel"], "표시만")
        snapshot = routines.read_snapshot(self.data, self.now.date(), self.now)
        self.assertEqual(snapshot["days"][self.now.weekday()]["items"][0]["status"], "display")
        with self.assertRaises(routines.DisplayOnly):
            scheduler.run_now("demo")
        self.assertEqual(scheduler.view()["recent"], [])

    def test_last_result_survives_recent_limit_and_pruning(self):
        self.now = self.now.replace(year=2027, month=1, day=1)
        self.write(item("month", team="pickle1", rule={"monthlyNth": {"weekday": "fri", "nth": 1}}),
                   item("daily", team="pickle1"))
        scheduler = self.scheduler()
        scheduler.tick()
        self.rooms["r1"] = "done"
        scheduler.tick()
        self.rooms["r2"] = "done"
        for n in range(31):
            self.now += routines.DAY
            scheduler.tick()
        self.assertNotIn("2027-01-01", scheduler.state["runs"])
        for view in (self.scheduler().view(), routines.read_snapshot(self.data, self.now.date(), self.now)):
            self.assertEqual(len(view["recent"]), 20)
            self.assertFalse(any(r["id"] == "month" for r in view["recent"]))
            self.assertEqual(view["lastById"]["month"]["status"], "done")

    def test_rollback_after_pruning(self):
        self.write(item(team="pickle1"))
        self.scheduler().tick()
        self.rooms["r1"] = "done"
        self.now += 31 * routines.DAY
        self.scheduler().tick()
        self.rooms["r2"] = "done"
        self.now -= 31 * routines.DAY
        self.scheduler().tick()
        self.assertEqual(len(self.calls), 2)

    def test_sleep_restart_and_clock_rollback(self):
        self.write(item(team="pickle1", time="23:40", text="예시"))
        self.scheduler().tick()
        self.now += timedelta(hours=17)
        scheduler = self.scheduler()
        scheduler.tick()
        self.assertEqual(self.record(day="2026-12-04")["status"], "missed")
        self.now = self.now.replace(hour=23, minute=40)
        scheduler.tick()
        self.now -= timedelta(minutes=5)
        scheduler.tick()
        self.now += timedelta(minutes=5)
        self.scheduler().tick()
        self.assertEqual(len(self.calls), 1)

    def test_read_only_and_manual_history(self):
        self.write(item(team="pickle1"))
        owner = self.scheduler()
        owner.run_now("demo")
        self.rooms["r1"] = "done"
        owner.run_now("demo")
        data = self.state.read_bytes()
        self.assertEqual(len(self.scheduler().view(read_only=True)["recent"]), 2)
        self.assertEqual(self.state.read_bytes(), data)
        snapshot = routines.read_snapshot(self.data, self.now.date(), self.now)
        self.assertEqual(len(snapshot["recent"]), 2)

    def test_board_retry_uses_latest_failure_once(self):
        self.write(item(team="pickle1"))
        scheduler = self.scheduler(create_room=unittest.mock.Mock(side_effect=OSError()))
        scheduler.tick()
        failed = scheduler.view()["lastById"]["demo"]
        retry = dict(at=failed["at"], status="failed")
        with self.assertRaises(routines.StaleRetry):
            scheduler.run_now("demo", retry=dict(retry, at="old"))
        scheduler.create_room = unittest.mock.Mock(return_value={"id": "r1"})
        scheduler.run_now("demo", retry=retry)
        with self.assertRaises((routines.StaleRetry, routines.AlreadyRunning)):
            scheduler.run_now("demo", retry=retry)
        self.assertEqual(scheduler.create_room.call_count, 1)

    def test_room_private_delivery_and_failure(self):
        import rooms
        store = rooms.RoomStore(self.data)
        self.write(item(team="pickle1", text="SECRET-BODY"))
        scheduler = self.scheduler(create_room=store.create_room)
        scheduler.tick()
        rid = self.record()["roomId"]
        self.assertIn("SECRET-BODY", store.request_text(rid, 1))
        self.assertNotIn("SECRET-BODY", json.dumps(store.detail(rid)))
        self.write(item("bad", team="pickle1", text="예시"))
        scheduler.create_room = unittest.mock.Mock(side_effect=OSError("SECRET-BODY"))
        scheduler.tick()
        self.assertEqual(self.record("bad")["status"], "failed")
        self.assertNotIn("SECRET-BODY", str(self.errors))

    def queued(self):
        runner = unittest.mock.Mock(return_value=("done", 0, b""))
        scheduler = self.scheduler(runner=runner)
        scheduler.stop.set()
        scheduler.tick()
        scheduler.wait_for_worker()
        scheduler.stop.clear()
        return scheduler, scheduler.jobs.get_nowait()

    port = 0

    def test_runtime_pause_during_spawn(self):
        import server
        from http.client import HTTPConnection

        self.write(self.claude())
        owner = self.scheduler(which=lambda _: sys.executable)
        entered, saved = threading.Event(), threading.Event()
        observed = []
        real_popen = subprocess.Popen

        class Handler(server.Handler):
            def _body(handler):
                body = super()._body()
                entered.set()
                return body

        def pause():
            conn = HTTPConnection(*httpd.server_address, timeout=5)
            try:
                conn.request("POST", "/api/runtime", '{"settings":{"pausedTeams":["lead"]}}',
                             {"Content-Type": "application/json"})
                response = conn.getresponse()
                observed.append((response.status, json.load(response)["runtime"]["settings"]["pausedTeams"]))
                saved.set()
            finally:
                conn.close()

        def spawn(*args, **kwargs):
            request.start()
            observed.append((entered.wait(3), saved.wait(0.3)))
            return real_popen(*args, **kwargs)

        with server.ThreadingHTTPServer(("127.0.0.1", self.port), Handler) as httpd, \
                patch.multiple(server, ROUTINES=owner, RUNTIME_FILE=self.data / "runtime-state.json",
                               RUNTIME_SIG={"sig": None}, add_log=lambda *a: None, QUIET=True), \
                patch.object(routines, "claude_command", return_value=[sys.executable, "-c", "print(1)"]), \
                patch.object(subprocess, "Popen", spawn):
            routines.atomic_json(server.RUNTIME_FILE, dict(server.runtime_default(), settings=self.settings))
            owner.settings = lambda: server.load_runtime()["settings"]
            request = threading.Thread(target=pause)
            httpd.timeout = 5
            listener = threading.Thread(target=httpd.handle_request)
            listener.start()
            owner.tick()
            owner.jobs.join()
            listener.join(6)
            request.join(6)
            self.assertEqual(server.load_runtime()["settings"]["pausedTeams"], ["lead"])
        self.assertEqual(observed, [(True, False), (200, ["lead"])])
        self.assertEqual(self.record()["status"], "done")

    def test_restore_pending(self):
        import state_backup
        self.write(self.claude())
        owner, job = self.queued()
        state_backup.run_backup(self.data, now=self.now)
        owner._run_job(*job)
        done = self.record()
        self.assertEqual(done["status"], "done")
        for case in ("done", "running", "different", "absent"):
            with self.subTest(case=case):
                if case == "running":
                    running = dict(done, status="running", statusLabel="실행 중")
                    owner._put(running, self.now)
                elif case == "different":
                    owner._put(dict(done, runId="another"), self.now)
                elif case == "absent":
                    self.state.unlink()
                self.assertTrue(state_backup.restore_backup("latest", self.data)["ok"])
                restarted = self.scheduler(runner=owner.runner)
                restarted.tick()
                restarted.jobs.join()
                self.assertEqual(owner.runner.call_count, 1)
                if case == "done":
                    self.assertEqual(self.record(), done)
                elif case == "running":
                    self.assertEqual(self.record()["reason"], "서버 재시작")
                else:
                    self.assertEqual(self.record()["reason"], "복원 후 보류")

    def test_legacy_preview(self):
        import state_backup
        rooms = [{"origin": "반복 예약", "createdAt": "2026-12-04T01:00:00+09:00"}]
        routines.atomic_json(self.data / "rooms.json", dict(rooms=rooms))
        state_backup.run_backup(self.data, now=self.now)
        for action in ("create", "update"):
            if action == "update":
                routines.atomic_json(self.state, dict(schema=routines.STATE_SCHEMA, runs={}, manual={},
                                                       restoredRoomDays=["2026-12-01"]))
            before = {p: p.read_bytes() for p in self.data.rglob("*") if p.is_file()}
            preview = state_backup.restore_backup("latest", self.data, dry_run=True)
            self.assertEqual(before, {p: p.read_bytes() for p in self.data.rglob("*") if p.is_file()})
            self.assertIn(self.state.name, preview["files"])
            self.assertEqual(preview["routineStateAction"], action)
            self.assertEqual(preview["restoredRoomDays"][-2:], ["2026-12-03", "2026-12-04"])
            actual = state_backup.restore_backup("latest", self.data)
            self.assertEqual(preview, dict(actual, dryRun=True))
            self.assertEqual(json.loads(self.state.read_bytes())["restoredRoomDays"], preview["restoredRoomDays"])

    def test_heavy_wait(self):
        import heavy_queue
        import time
        for action, expected in (("release", "done"), ("late", "missed"),
                                 ("off", "skipped"), ("pause", "skipped")):
            with self.subTest(action=action):
                self.state.unlink(missing_ok=True)
                self.settings.update(pausedTeams=[], cliStallMin=7)
                self.write(self.claude())
                owner, job = self.queued()
                heavy = heavy_queue.HeavyQueue(lambda: dict(heavy_queue.DEFAULTS, heavyMax=1),
                                               memory=lambda: (80, 20), poll=0.01)
                owner.heavy = heavy
                with heavy.slot():
                    thread = threading.Thread(target=owner._run_job, args=job)
                    thread.start()
                    until = time.monotonic() + 3
                    while thread.is_alive() and not heavy.snapshot()["waiting"] and time.monotonic() < until:
                        time.sleep(0.01)
                    self.assertEqual(heavy.snapshot()["waiting"], 1)
                    owner.runner.assert_not_called()
                    if action == "late":
                        self.now += timedelta(hours=3)
                    elif action == "off":
                        owner.toggle("demo", False)
                    elif action == "pause":
                        self.settings["pausedTeams"] = ["lead"]
                    if action != "release":
                        thread.join(3)
                        self.assertFalse(thread.is_alive())
                thread.join(3)
                self.assertEqual(self.record()["status"], expected)
                if action == "release":
                    self.assertEqual(owner.runner.call_args.kwargs["stall_sec"], 420)
                else:
                    owner.runner.assert_not_called()
                self.now = self.now.replace(hour=10)

    def test_launch_after_preparation(self):
        for change, expected in (("disable", "실제 AI 실행 꺼짐"), ("pause", "일시정지"),
                                 ("toggle", "예약 변경"), ("late", "missed")):
            with self.subTest(change=change):
                self.settings = {"allowLiveCli": True}
                self.write(self.claude(change))
                scheduler, job = self.queued()

                def prepare(_):
                    if change == "disable":
                        self.settings["allowLiveCli"] = False
                    elif change == "pause":
                        self.settings["pausedTeams"] = ["lead"]
                    elif change == "toggle":
                        scheduler.toggle(change, False)
                    else:
                        self.now += timedelta(hours=3)
                    return "claude"

                scheduler.which = prepare
                scheduler._run_job(*job)
                scheduler.runner.assert_not_called()
                record = self.record(change)
                self.assertEqual(record["reason"] or record["status"], expected)

    def test_spawn_serializes_toggle_but_wait_does_not(self):
        self.write(self.claude())
        owner = self.scheduler(which=lambda _: sys.executable)
        entered = threading.Event()
        toggle_done = threading.Event()
        during_spawn = []

        def toggle():
            entered.wait(5)
            owner.toggle("demo", False)
            toggle_done.set()

        real_popen = subprocess.Popen

        def spawn(*args, **kwargs):
            entered.set()
            during_spawn.append(toggle_done.wait(0.2))
            proc = real_popen(*args, **kwargs)
            wait = proc.wait

            def wait_after_toggle(*args, **kwargs):
                if not toggle_done.wait(5):
                    raise RuntimeError("설정 잠금 미해제")
                return wait(*args, **kwargs)

            proc.wait = wait_after_toggle
            return proc

        thread = threading.Thread(target=toggle)
        thread.start()
        with patch.object(routines, "claude_command", return_value=[sys.executable, "-c", "print(123)"]), \
                patch.object(subprocess, "Popen", spawn):
            owner.tick()
            owner.jobs.join()
        thread.join(6)
        self.assertEqual(during_spawn, [False])
        self.assertTrue(toggle_done.is_set())
        self.assertEqual(self.record()["status"], "done")

    def test_valid_empty_config_cancels_pending(self):
        self.write(self.claude())
        self.queued()
        self.write()
        self.scheduler().tick()
        self.assertEqual(self.record()["reason"], "예약 변경")

    def test_prompt_changed_before_launch(self):
        path = self.data / "routine-prompts" / "a.md"
        path.parent.mkdir()
        for name in ("edited", "removed"):
            with self.subTest(name=name):
                path.write_bytes(b"OLD")
                self.write(self.claude(name, promptFile="a.md"))
                scheduler, job = self.queued()
                if name == "edited":
                    path.write_bytes(b"NEW")
                else:
                    path.unlink()
                scheduler._run_job(*job)
                scheduler.runner.assert_not_called()
                self.assertEqual(self.record(name)["reason"], "예약 변경")

    def test_config_failure_keeps_recovery(self):
        self.write(self.claude())
        self.queued()
        before = self.state.read_bytes()
        runner = unittest.mock.Mock(return_value=("done", 0, b""))
        owner = self.scheduler(runner=runner)
        with patch.object(Path, "read_bytes", side_effect=PermissionError):
            owner.tick()
        self.assertEqual(self.state.read_bytes(), before)
        self.config.write_bytes(b"{")
        owner.tick()
        self.assertEqual(self.state.read_bytes(), before)
        self.write(self.claude())
        owner.tick()
        owner.jobs.join()
        runner.assert_called_once()

    def test_backup_restored_delivery(self):
        import rooms
        import state_backup
        self.write(item(team="pickle1", text="sample"))
        with patch.object(rooms, "now_iso", return_value=self.now.isoformat()):
            self.scheduler(create_room=rooms.RoomStore(self.data).create_room).tick()
        backup = state_backup.run_backup(self.data, now=self.now)
        for legacy in (True, False):
            with self.subTest(legacy=legacy):
                dest = self.data / str(legacy)
                shutil.copytree(self.data / "backups", dest / "backups")
                shutil.copy2(self.config, dest)
                saved = dest / "backups" / backup["name"] / self.state.name
                if legacy:
                    saved.unlink(missing_ok=True)
                else:
                    self.assertTrue(saved.exists())
                with patch.object(state_backup, "_now_kst", return_value=self.now):
                    self.assertTrue(state_backup.restore_backup("latest", dest)["ok"])
                store = rooms.RoomStore(dest)
                owner = self.scheduler(create_room=store.create_room)
                owner.config_path, owner.state_path = dest / self.config.name, dest / self.state.name
                owner.tick()
                self.assertEqual(len(store.overview()["rooms"]), 1)

    def test_phone_hides_quoted_answer(self):
        import rooms
        import http_rooms
        store = rooms.RoomStore(self.data)
        self.write(item(team="pickle1", text="SECRET-BODY"))
        self.scheduler(create_room=store.create_room).tick()
        rid = self.record()["roomId"]
        store.submit_answer(rid, "quote SECRET-BODY", 1, "manual")
        ctx = unittest.mock.Mock(rooms=store, drive=None, with_pr_ci=lambda room: room)
        handler = unittest.mock.Mock(_this_pc=False, _json=lambda doc: doc)
        doc = http_rooms.api_rooms(handler, "GET", "/api/rooms/" + rid, ctx)
        self.assertNotIn("SECRET-BODY", json.dumps(doc))
        self.assertIn("SECRET-BODY", store.detail(rid)["outputs"][0]["text"])

    def test_partial_quote_not_saved(self):
        self.write(self.claude(text="SECRET-PART\nsecond line"))
        owner = self.scheduler(runner=lambda *a, **kw: ("done", 0, b"SECRET-PART"))
        owner.tick()
        owner.jobs.join()
        run = ai_runner.load_run(self.record()["runId"])
        self.assertNotIn("SECRET-PART", json.dumps(run))
        self.assertNotIn("outputTail", run)

    def test_waiting_job_rechecks_age_and_toggle(self):
        self.write(self.claude(), self.claude("other"))
        runner = unittest.mock.Mock()
        scheduler = self.scheduler(runner=runner)
        scheduler.stop.set()
        scheduler.tick()
        scheduler.toggle("other", False)
        self.now += timedelta(hours=3)
        for _ in range(2):
            scheduler._run_job(*scheduler.jobs.get_nowait())
        self.assertEqual(self.record()["status"], "missed")
        self.assertEqual(self.record("other")["reason"], "예약 변경")
        runner.assert_not_called()

    def test_stall_setting_and_busy(self):
        self.write(self.claude())
        self.settings["cliStallMin"] = 3
        logs, busy = [], []
        def runner(args, **kwargs):
            self.assertEqual(kwargs["stall_sec"], 180)
            return "stalled", None, b""
        scheduler = self.scheduler(runner=runner, log=logs.append,
                                   wake_pc=lambda: busy.append(scheduler.busy.is_set()))
        scheduler.tick()
        scheduler.jobs.join()
        scheduler.stop.set()
        scheduler.wait_for_worker()
        self.assertEqual(busy, [True, False])
        self.assertEqual(logs, ["멈춤 — 3분 동안 출력 없음"])
        self.assertEqual(self.record()["status"], "failed")
        self.assertEqual(self.record()["reason"], logs[0])

    def test_stall(self):
        result = routines.run_claude([sys.executable, "-c", "import time; time.sleep(8)"],
            cwd=self.data, prompt="예시", timeout=6, stop=threading.Event(),
            stall_sec=0.3)
        self.assertEqual(result[0], "stalled")

    def test_failed_termination_releases_heavy_slot(self):
        import cli_process
        import doctor
        import heavy_queue

        self.write(self.claude())
        owner, job = self.queued()
        owner.runner = routines.run_claude
        owner.which = lambda _: sys.executable
        owner.heavy = heavy_queue.HeavyQueue(lambda: dict(heavy_queue.DEFAULTS, heavyMax=1),
                                             memory=lambda: (80, 20), poll=0.01)
        saved = []
        owner.save_run = saved.append
        real_popen = subprocess.Popen
        child = []
        taskkill_attempted = threading.Event()
        finished = threading.Event()

        def follow():
            with owner.heavy.slot():
                finished.set()

        thread = threading.Thread(target=follow)

        def spawn(args, **kwargs):
            if args[0] == "taskkill":
                taskkill_attempted.set()
                raise OSError("taskkill")
            proc = real_popen(args, **kwargs)
            child.append(proc)
            thread.start()
            return proc

        group = (cli_process, "terminate") if os.name == "nt" else (os, "killpg")
        command = [sys.executable, "-c", "import time; time.sleep(6)"]
        confirm = owner._confirm_start

        def short_stall(*args):
            started, _ = confirm(*args)
            return started, 0.001

        start = time.monotonic()
        with patch.object(owner, "_confirm_start", short_stall), \
                patch.object(routines, "claude_command", return_value=command), \
                patch.object(cli_process, "STOP_TIMEOUT", 0.2), \
                patch.object(*group, side_effect=PermissionError), \
                patch.object(subprocess, "Popen", spawn), \
                patch.object(real_popen, "kill", side_effect=PermissionError) as kill:
            owner._run_job(*job)
        try:
            self.assertTrue(finished.wait(1))
            self.assertLess(time.monotonic() - start, 3)
            self.assertEqual(owner.heavy.snapshot()["running"], 0)
            self.assertEqual(owner.heavy.snapshot()["waiting"], 0)
            kill.assert_called_once()
            if os.name == "nt":
                self.assertTrue(taskkill_attempted.is_set())
            reason = "종료 확인 실패 · PID %d" % child[0].pid
            self.assertEqual(saved[0]["reason"], reason)
            self.assertEqual(self.record()["reason"], reason)
            with patch.object(doctor, "DATA", self.data):
                warning = doctor.check_routine_stop()
            self.assertEqual(warning["status"], "warn")
            self.assertIn(reason, warning["detail"])
        finally:
            for proc in child:
                if proc.poll() is None:
                    proc.kill()
                proc.wait(timeout=3)
            if thread.ident:
                thread.join(2)

    def test_routine_kills_grandchild(self):
        marker = self.data / "ready"
        late = self.data / "survived"
        grandchild = ("from pathlib import Path; import time; Path('ready').touch(); "
                      "time.sleep(1); Path('survived').touch()")
        parent = ("import subprocess, sys, time; "
                  f"subprocess.Popen([sys.executable, '-c', {grandchild!r}]); time.sleep(6)")
        stop = unittest.mock.Mock()
        stop.is_set.side_effect = marker.exists
        routines.run_claude([sys.executable, "-c", parent], cwd=self.data, prompt="예시",
                            timeout=4, stop=stop)
        self.assertTrue(marker.exists())
        time.sleep(1.1)
        self.assertFalse(late.exists())

    def test_rules(self):
        for day in (date(2026, 12, 4), date(2027, 1, 1), date(2027, 2, 5)):
            self.assertTrue(routines.matches("daily", day))
            self.assertTrue(routines.matches({"weekdays": ["mon", "fri"]}, day))
            self.assertFalse(routines.matches({"weekdays": ["sun"]}, day))
            self.assertTrue(routines.matches({"monthlyNth": {"weekday": "fri", "nth": 1}}, day))
            self.assertFalse(routines.matches({"monthlyNth": {"weekday": "fri", "nth": 1}}, day + 7 * routines.DAY))
        feb = date(2027, 2, 1)
        self.assertFalse(any(routines.matches({"monthlyNth": {"weekday": "fri", "nth": 5}}, feb + i * routines.DAY)
                             for i in range(28)))

    def test_pickle_once_restart_completion_and_overlap(self):
        self.write(item(team="pickle1", text="예시 지시"))
        scheduler = self.scheduler()
        scheduler.tick()
        scheduler.tick()
        self.assertEqual(self.calls, [(("[반복] 예시", "예시 지시", [{"name": "작업", "agent": "pickle1"}]),
                                       {"approval": "each", "origin": "반복 예약"})])
        self.assertEqual(self.wakes, [True])
        self.assertEqual(self.record()["status"], "sent")
        scheduler = self.scheduler()
        scheduler.tick()
        before = self.state.read_bytes()
        with self.assertRaises(routines.AlreadyRunning):
            scheduler.run_now("demo")
        self.assertEqual(self.state.read_bytes(), before)
        self.now += routines.DAY
        scheduler.tick()
        self.assertEqual((self.record()["status"], self.record()["reason"]), ("skipped", "앞 실행 중"))
        self.rooms["r1"] = "done"
        scheduler.tick()
        self.assertEqual(self.record(day="2026-12-04")["status"], "done")
        scheduler.run_now("demo")
        self.rooms["r2"] = "stopped"
        scheduler.tick()
        latest = self.record(group="manual")
        self.assertEqual((latest["status"], latest["reason"]), ("failed", "방 중단"))
        self.assertEqual(len(self.calls), 2)

    def test_lateness_and_midnight(self):
        self.write(self.claude("within", time="08:10"), self.claude("edge", time="08:00"), self.claude("late", time="07:59"),
                   self.claude("yesterday", time="23:30"))
        scheduler = self.scheduler(runner=lambda *a, **kw: ("done", 0, b""))
        scheduler.tick()
        scheduler.jobs.join()
        self.assertEqual([self.record(key)["status"] for key in ("within", "edge", "late")],
                         ["done", "done", "missed"])
        self.now += timedelta(hours=14, minutes=40)
        scheduler.tick()
        scheduler.jobs.join()
        self.assertEqual(self.record("yesterday", day="2026-12-04")["status"], "done")
        self.assertFalse(self.calls)
        self.write()
        self.now += 31 * routines.DAY
        scheduler.tick()
        self.assertEqual(json.loads(self.state.read_text(encoding="utf-8"))["runs"], {})

    def test_claude_fifo_prompt_command_output_and_timeout(self):
        first = threading.Event()
        release = threading.Event()
        calls = []
        phone = "-".join(("010", "0000", "0000"))
        location = "/workspace/" + "FAKE-PATH"
        output = ("old-marker" + "한" * 1500 + " " + phone + " " + location + " 파일 예시").encode()

        def runner(args, **kwargs):
            calls.append((args, kwargs))
            claimed = self.record("first" if len(calls) == 1 else "second")
            self.assertEqual(claimed["status"], "running")
            self.assertIn("claimedAt", claimed)
            if len(calls) == 1:
                first.set()
                self.assertTrue(release.wait(6))
                return "done", 0, output
            raise subprocess.TimeoutExpired(args, kwargs["timeout"])

        (self.data / "routine-prompts").mkdir()
        (self.data / "routine-prompts" / "sample.md").write_text("파일 예시", encoding="utf-8")
        self.write(self.claude("first", promptFile="sample.md"), self.claude("second", timeoutMin=0.5))
        scheduler = self.scheduler(runner=runner)
        try:
            scheduler.tick()
            self.assertTrue(first.wait(6))
            self.assertEqual(len(calls), 1)
            self.assertEqual(self.record("second")["status"], "pending")
            self.now += routines.DAY
            scheduler.tick()
            self.assertEqual(self.record("second")["reason"], "앞 실행 중")
            self.now -= routines.DAY
        finally:
            release.set()
        scheduler.jobs.join()
        args, kw = calls[0]
        self.assertEqual(args, ["claude", "-p", "--model", "claude-opus-5-5",
                                "--permission-mode", "bypassPermissions"])
        self.assertEqual((kw["prompt"], kw["cwd"]), ("파일 예시", str(self.data)))
        self.assertEqual(calls[1][1]["timeout"], 30)
        self.assertEqual(self.record("second")["status"], "timeout")
        run = ai_runner.load_run(self.record("first")["runId"])
        self.assertEqual((run["kind"], run["status"], run["routineId"]), ("routine", "done", "first"))
        self.assertNotIn("cwd", run)
        self.assertNotIn("파일 예시", json.dumps(run, ensure_ascii=False))
        self.assertNotIn("outputTail", run)
        self.assertEqual(run["outputBytes"], len(output))
        self.assertEqual(routines.claude_command("claude.cmd", "example", True)[:3], ["cmd", "/c", "claude.cmd"])

    def test_claude_skip_conditions(self):
        self.write(self.claude())
        runner = unittest.mock.Mock()
        scheduler = self.scheduler(runner=runner)
        self.settings["allowLiveCli"] = False
        scheduler.tick()
        self.assertEqual(self.record()["reason"], "실제 AI 실행 꺼짐")
        self.settings.update(allowLiveCli=True, pausedTeams=["lead"])
        self.assertEqual(scheduler.run_now("demo")["reason"], "일시정지")
        runner.assert_not_called()

    def test_restart_pending_only_once(self):
        self.write(self.claude("a"), self.claude("b"), self.claude("changed"))
        first = self.scheduler()
        first.stop.set()
        first.tick()
        state = json.loads(self.state.read_bytes())
        state["runs"]["2026-12-04"]["a"]["status"] = "running"
        routines.atomic_json(self.state, state)
        self.write(self.claude("a"), self.claude("b"), self.claude("changed", text="수정"))
        runner = unittest.mock.Mock(return_value=("done", 0, b""))
        owner = self.scheduler(runner=runner)
        owner.view(read_only=True)
        owner.view()
        runner.assert_not_called()
        self.now += routines.LATE
        owner.tick()
        owner.tick()
        owner.jobs.join()
        runner.assert_called_once()
        self.assertEqual(self.record("a")["reason"], "서버 재시작")
        self.assertEqual(self.record("b")["status"], "done")
        self.assertEqual(self.record("b")["runId"], state["runs"]["2026-12-04"]["b"]["runId"])
        self.assertEqual(self.record("changed")["reason"], "예약 변경")

    def test_restart_expired_pending(self):
        self.write(self.claude())
        first = self.scheduler()
        first.stop.set()
        first.tick()
        self.now += routines.LATE + timedelta(seconds=1)
        runner = unittest.mock.Mock()
        self.scheduler(runner=runner).tick()
        self.assertEqual(self.record()["status"], "missed")
        runner.assert_not_called()

    def test_orphaned_claims_are_failed_without_retry(self):
        self.write(self.claude("x"), self.claude("y"))
        now = self.now.isoformat()
        day = self.now.date().isoformat()
        records = {rid: dict(id=rid, title="예시", time="10:00", team="claude", date=day, at=now,
                             manual=False, claimedAt=now, status=status)
                   for rid, status in (("x", "pending"), ("y", "running"))}
        routines.atomic_json(self.state, dict(schema=routines.STATE_SCHEMA, runs={day: records}, manual={}))
        runner = unittest.mock.Mock()
        scheduler = self.scheduler(runner=runner)
        before = self.state.read_bytes()
        self.assertTrue(self.scheduler().view(read_only=True)["readOnly"])
        self.assertEqual(self.state.read_bytes(), before)
        scheduler.tick()
        for rid in records:
            rec = self.record(rid)
            self.assertEqual((rec["status"], rec["reason"]), ("failed", "서버 재시작"))
        runner.assert_not_called()

    def test_symlink_escape_rejected(self):
        self.write(item(team="pickle1", promptFile="escape.md"))
        (self.data / "outside.md").write_text("FAKE-SECRET", encoding="utf-8")
        prompts = self.data / "routine-prompts"
        prompts.mkdir()
        try:
            (prompts / "escape.md").symlink_to(self.data / "outside.md")
        except OSError:
            self.skipTest("심볼릭 링크를 만들 수 없습니다")
        self.scheduler().tick()
        self.assertEqual(self.record()["reason"], "프롬프트 파일 없음")
        self.assertFalse(self.calls)

    def test_invalid_entries_and_tick_recovery(self):
        self.write(item(time="24:00"), item("rule", rule={"weekdays": []}), item("team", team="invalid"),
                   item("win", promptFile="C:escape.md"), item("dot", promptFile="a..b.md"),
                   item("slash", promptFile="a/b.md"), item("backslash", promptFile="a\\b.md"),
                   self.claude("no-prompt", text=""), item("ok", team="pickle1"), item("ok"), {"title": "예시"})
        scheduler = self.scheduler()
        scheduler.tick()
        self.assertEqual(self.record("ok")["status"], "sent")
        self.assertEqual(len(self.errors), 10)
        self.assertTrue(all(k.startswith("routines.item.") and isinstance(e, ValueError) for k, e in self.errors))

        class TwoTicks:
            count = 0

            def is_set(self):
                return self.count == 2

            def wait(self, _):
                self.count += 1

        with patch.object(scheduler, "stop", TwoTicks()), patch.object(
                scheduler, "tick", side_effect=[RuntimeError("FAKE-SECRET"), None]) as tick:
            scheduler.run_forever()
        self.assertEqual(tick.call_count, 2)
        self.assertEqual(self.errors[-1][0], "routines.tick")

    def test_process_stdin_and_timeout(self):
        fake = self.data / "fake.py"
        fake.write_text("import sys, time\nprint(sys.stdin.buffer.read().decode('utf-8'), flush=True)\n"
                        "time.sleep(float(sys.argv[1]))\n", encoding="utf-8")
        for wait, timeout, expected in (("0", 6, "done"), ("10", 0.5, "timeout")):
            with self.subTest(expected=expected):
                status, code, length = routines.run_claude([sys.executable, "-X", "utf8", str(fake), wait],
                    cwd=self.data, prompt="입력 예시", timeout=timeout, stop=threading.Event())
                self.assertEqual(status, expected)
                if status == "done":
                    self.assertEqual(code, 0)
                    self.assertEqual(length, len("입력 예시".encode()) + len(os.linesep))


class RoutineHttpTest(unittest.TestCase):
    def test_api_and_static_guards(self):
        with tempfile.TemporaryDirectory() as folder:
            base = test_api.make_copy(Path(folder))
            data = base / "data"
            config = data / "routines.local.json"
            state = data / "routine-state.local.json"
            shutil.copy2(test_api.ROOT / "data" / "routines.example.json", data)
            (data / "routine-prompts").mkdir()
            (data / "routine-prompts" / "x.md").write_text("SECRET-BODY", encoding="utf-8")
            now = datetime.now(routines.KST)
            today = now.date().isoformat()
            stamp = now.isoformat()
            scheduled = dict(id="demo", title="예시", time="10:00", team="pickle1", date=today,
                             manual=False, status="done", statusLabel="완료", reason="",
                             at=stamp, updatedAt=stamp)
            yesterday = (now.date() - routines.DAY).isoformat()
            past = dict(scheduled, date=yesterday, status="failed", statusLabel="실패", reason="예시 결과",
                        at=yesterday + "T10:00:00+09:00")
            routines.atomic_json(state, dict(schema=routines.STATE_SCHEMA,
                                             runs={today: {"demo": scheduled}, yesterday: {"demo": past}},
                                             manual={}, note="SECRET-STATE"))
            with patch.dict(os.environ, JIN_ROUTINES_OFF="1"):
                srv = test_api.ServerProcess(base, worker=True, extra=("--host", "0.0.0.0"))
            try:
                self.assertEqual(srv.json("/api/routines")[1]["items"], [])
                routines.atomic_json(data / "ai-runs" / "routine-demo.json",
                                     dict(id="routine-demo", kind="routine", outputTail="SECRET-PART"))
                code, run = srv.json("/api/runs/routine-demo")
                self.assertEqual(code, 200)
                self.assertNotIn("SECRET-", json.dumps(run))
                other = test_api.ServerProcess(base, worker=True)
                try:
                    self.assertTrue(other.json("/api/routines")[1]["readOnly"])
                    for action in ("run-now", "toggle"):
                        self.assertEqual(other.json("/api/routines/demo/" + action, "POST", {})[0], 409)
                finally:
                    other.stop()
                routines.atomic_json(config, [item(team="pickle1", text="SECRET-TEXT", cwd="C:/work/SECRET-CWD", promptFile="x.md"),
                                              item("bad", time="invalid")])
                status, doc = srv.json("/api/routines")
                self.assertEqual(status, 200)
                self.assertNotIn("SECRET-", json.dumps(doc))
                self.assertEqual(len(doc["items"]), 1)
                self.assertEqual(doc["items"][0]["promptFile"], "x.md")
                self.assertTrue(doc["items"][0]["hasText"] and doc["items"][0]["hasCwd"])
                self.assertEqual(doc["today"]["items"][0]["status"], "done")
                self.assertEqual(len(doc["upcoming"]), 7)
                monday = now.date() - now.weekday() * routines.DAY
                days = {day["date"]: day for day in doc["days"]}
                self.assertEqual(list(days), [(monday + n * routines.DAY).isoformat()
                                              for n in range(now.weekday() + 7)])
                current, = days[today]["items"]
                self.assertEqual((current["status"], current["statusLabel"], current["hasRecord"]),
                                 ("done", "완료", True))
                future, = days[(now.date() + routines.DAY).isoformat()]["items"]
                self.assertEqual((future["status"], future["statusLabel"], future["hasRecord"]),
                                 ("pending", "대기", False))
                if yesterday in days:
                    history, = days[yesterday]["items"]
                    self.assertEqual((history["status"], history["reason"]), ("failed", "예시 결과"))
                self.assertEqual(doc["recent"][0]["date"], today)
                self.assertIn("routines.item.bad", json.dumps(srv.json("/api/health")[1]["errors"]))
                for path in ("routines.local.json", "routine-state.local.json", "routine-prompts/x.md"):
                    for variant in (path, path.upper()):
                        code, raw = srv.get("/data/" + variant)
                        self.assertIn(code, (403, 404))
                        self.assertNotIn(b"SECRET-", raw)
                self.assertEqual(srv.get("/data/routines.example.json")[0], 200)
                url = "/api/routines/demo/"
                self.assertEqual(srv.json(url + "toggle", "POST", {})[1]["enabled"], False)
                self.assertFalse(json.loads(config.read_text(encoding="utf-8"))["items"][0]["enabled"])
                retry = {"retry": {"at": stamp, "status": "missed"}}
                self.assertEqual(srv.json(url + "run-now", "POST", retry)[0], 409)
                code, result = srv.json(url + "run-now", "POST")
                self.assertEqual(code, 200)
                self.assertTrue(result["manual"] and result["record"]["manual"])
                self.assertNotIn("SECRET-", json.dumps(result))
                saved = json.loads(state.read_text(encoding="utf-8"))
                self.assertEqual(saved["runs"][today]["demo"], scheduled)
                self.assertTrue(saved["manual"][today]["demo"]["manual"])
                self.assertEqual(srv.json(url + "toggle", "POST", {"enabled": True})[1]["enabled"], True)
                self.assertEqual(srv.json(url + "toggle", "POST", {"enabled": None})[0], 400)
                self.assertEqual(srv.json(url + "run-now", "POST", [])[0], 400)
                self.assertEqual(srv.json(url + "run-now", "POST", {}, {"Content-Type": "text/plain"})[0], 403)
                routines.atomic_json(config, [item("display")])
                before = state.read_bytes()
                code, doc = srv.json("/api/routines/display/run-now", "POST", {})
                self.assertEqual((code, doc["error"]), (409, "display_only"))
                self.assertEqual(state.read_bytes(), before)
                code, doc = srv.json("/api/routines/missing/toggle", "POST", {})
                self.assertEqual((code, doc["error"]), (404, "not_found"))
                for verb in ("toggle", "run-now"):
                    code, doc = srv.json(url + verb, "POST", {}, {"Host": "192.0.2.1:%d" % srv.port})
                    self.assertEqual((code, doc["error"]), (403, "local_only"))
            finally:
                srv.stop()
            srv = test_api.ServerProcess(base, worker=False)
            try:
                self.assertEqual(srv.json(url + "toggle", "POST", {}, {"Content-Type": "text/plain"})[0], 415)
                before = state.read_bytes()
                for action in ("toggle", "run-now"):
                    self.assertEqual(srv.json(url + action, "POST", {})[0], 409)
                self.assertEqual(state.read_bytes(), before)
            finally:
                srv.stop()
