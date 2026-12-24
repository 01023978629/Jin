"""작업방과 자동 감시의 HTTP 응답. 상태와 콜백은 호출자가 넘깁니다."""

import os
from datetime import datetime, timezone

import doc_convert


def _current_step(room):
    """현재 단계를 단계 번호(no)로 찾습니다 — 데이터가 어긋나 있어도 예외를 내지 않습니다."""
    steps = room.get("steps")
    current = room.get("current")
    if not isinstance(steps, list) or type(current) is not int:
        return None
    for step in steps:
        if isinstance(step, dict) and step.get("no") == current:
            return step
    return None


def _drive_sent_at(value):
    """드라이브로 보낸 시각 — 형식이 깨졌거나 시간대가 없으면 알 수 없음(None)으로 둡니다."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        when = datetime.fromisoformat(text)
    except ValueError:
        return None
    return when if when.tzinfo is not None else None


def _drive_wait(room, drive):
    if not isinstance(room, dict) or not room.get("waiting"):
        return room
    step = _current_step(room)
    if step is None or step.get("agent") != "pickle1":
        return room
    sent = _drive_sent_at(step.get("driveSentAt"))
    minutes = None
    if sent is not None:
        elapsed = datetime.now(timezone.utc) - sent
        minutes = max(0, int(elapsed.total_seconds() // 60))
    room["driveWait"] = {"minutes": minutes, "lastAt": drive.last_at if drive else ""}
    return room


def api_rooms(handler, method, path, ctx):
    """작업방(Agents Room) · 칸반 — 저장과 규칙은 scripts/rooms.py 에 있습니다."""
    store = ctx.rooms
    if store is None:
        return handler._err(503, "rooms_off", "작업방 모듈을 불러오지 못했습니다")
    this_pc = getattr(handler, "_this_pc", False)    # 확인 전이면 다른 기기로 봅니다
    parts = [p for p in path.split("/") if p][1:]
    try:
        if method in ("GET", "HEAD"):
            if parts == ["rooms"]:
                doc, auto = store.overview(), ctx.rooms_auto_view()
                doc["rooms"] = [_drive_wait(ctx.with_pr_ci(r), ctx.drive) for r in doc.get("rooms") or []]   # PR · 검사 배지
                if not this_pc:
                    doc, auto = ctx.rooms_for_others(doc), ctx.rooms_auto_for_others(auto)
                return handler._json({"ok": True, **doc, "auto": auto})
            if len(parts) == 2 and parts[0] == "rooms":
                if not this_pc and store.pc_only(parts[1]):
                    # 이 PC 에서만 다루는 방(손님 글이 든 답장 초안)은 다른 기기에는 없는 방처럼 둡니다.
                    return handler._err(404, "not_found", "없는 작업방입니다: %s" % parts[1])
                room = _drive_wait(ctx.with_pr_ci(store.detail(parts[1])), ctx.drive)
                if not this_pc and room.get("origin") == "반복 예약":
                    for field in ("messages", "outputs"):
                        entries = room.get(field)
                        entries = entries if isinstance(entries, list) else []
                        room[field] = [dict(entry, text="") for entry in entries if isinstance(entry, dict)]
                return handler._json({"ok": True, "room": room})
            return handler._err(405, "method_not_allowed", "POST 로 불러 주세요")
        if method != "POST":
            return handler._err(405, "method_not_allowed", "GET 또는 POST 로 불러 주세요")
        if not this_pc:
            return handler._err(403, "local_only", "작업방은 이 PC 의 로컬 화면에서만 바꿀 수 있습니다")
        try:
            body = handler._body()
        except ValueError:
            return handler._err(400, "bad_body", "JSON 객체로 보내 주세요")
        docs = []
        if "attachments" in body and (parts == ["rooms"] or
                                      (len(parts) == 3 and parts[0] == "cards" and parts[2] == "room")):
            try:
                docs = doc_convert.attachments(body["attachments"])
            except ValueError as exc:
                return handler._err(400, "bad_attachment", str(exc))
        if parts == ["rooms"]:
            # mode(카톡봇 · 다른 도구가 보내는 승인 방식) — approval 이 없으면 mode 로 읽습니다.
            # origin 은 만든 곳(예: 카톡 나와의 채팅 · 텔레그램 휴대폰) — 방에 남겨 카톡 알림이 봅니다.
            room = store.create_room(body.get("title"), body.get("request"), body.get("steps"),
                                     body.get("approval") or body.get("mode") or "each", new_card=bool(body.get("newCard")),
                                     auto_run=body.get("autoRun") is True, origin=body.get("origin") or "",
                                     attachments=docs)
            ctx.add_log("rooms", "작업방 만들기 · " + room["title"])
            ctx.rooms_wake()
            return handler._json({"ok": True, "room": room})
        if parts == ["rooms", "open-inbox"]:
            store.inbox.mkdir(parents=True, exist_ok=True)
            opened = False
            if os.name == "nt" and not os.environ.get("JIN_NO_OPEN"):
                os.startfile(str(store.inbox))          # noqa: S606 — 이 PC 의 수신함 폴더만 엽니다
                opened = True
            return handler._json({"ok": True, "opened": opened, "inbox": "data/rooms-inbox"})
        if len(parts) == 3 and parts[0] == "rooms":
            rid, act = parts[1], parts[2]
            if act in ("link_pr", "unlink_pr"):
                repo, number = ctx.parse_room_pr(body)
                if act == "link_pr":
                    store.link_pr(rid, repo, number, github=ctx.read_json(ctx.sources / "github.json", {}))
                else:
                    store.unlink_pr(rid, repo, number)
                return handler._json({"ok": True, "room": ctx.with_pr_ci(store.detail(rid))})
            if act == "answer":
                step = body.get("step")
                if step is not None and type(step) is not int:
                    return handler._err(400, "bad_step", "단계 번호는 정수로 보내 주세요")
                room = store.submit_answer(rid, body.get("text"), step, "manual")
            elif act == "approve":
                room = store.approve(rid)
            elif act == "revise":
                room = store.revise(rid, body.get("text"))
            elif act in ("pause", "resume", "stop", "reopen"):
                room = store.set_state(rid, act)
            elif act == "auto":                         # 이 작업방의 자동 실행 켜기/끄기
                room = store.set_auto(rid, body.get("on"))
            elif act == "run":                          # 못 한 자동 실행 다시 하기
                room = store.auto_retry(rid)
            else:
                return handler._err(404, "not_found", "없는 작업방 동작입니다: " + act)
            ctx.add_log("rooms", "작업방 %s · %s" % (act, room["title"]))
            ctx.rooms_wake()
            return handler._json({"ok": True, "room": room})
        if parts == ["cards"]:
            card = store.create_card(body)
            return handler._json({"ok": True, "card": card})
        if len(parts) == 2 and parts[0] == "cards":
            card = store.update_card(parts[1], body)
            return handler._json({"ok": True, "card": card})
        if len(parts) == 3 and parts[0] == "cards" and parts[2] == "room":
            room = store.room_from_card(parts[1], body.get("steps"), body.get("approval") or "each",
                                        auto_run=body.get("autoRun") is True, attachments=docs)
            ctx.add_log("rooms", "카드로 작업방 만들기 · " + room["title"])
            ctx.rooms_wake()
            return handler._json({"ok": True, "room": room})
        return handler._err(404, "not_found", "없는 API 입니다: " + path)
    except ctx.room_error as e:
        return handler._err(e.status, e.code, e.message)


def api_watchdog(handler, method, ctx):
    """멈춘 작업방 · 연결 오류 자동 감시 — 보기는 어디서나, 바꾸기 · 지금 점검은 이 PC 화면에서만."""
    watchdog = ctx.watchdog
    if watchdog is None:
        return handler._err(503, "watchdog_off", "자동 감시를 쓸 수 없습니다 — 작업방 모듈을 불러오지 못했습니다")
    this_pc = getattr(handler, "_this_pc", True)
    if method in ("GET", "HEAD"):
        return handler._json({"ok": True, "watchdog": watchdog.status()})
    if method != "POST":
        return handler._err(405, "method_not_allowed", "GET 또는 POST 로 불러 주세요")
    if not this_pc:
        return handler._err(403, "local_only", "자동 감시 설정은 이 PC 의 Jin 화면에서만 바꿀 수 있습니다")
    try:
        body = handler._body()
    except ValueError:
        return handler._err(400, "bad_json", "본문을 JSON 으로 보내 주세요")
    if body.get("tick") is True:
        res = watchdog.tick()              # 지금 한 번 살펴봅니다(쿨다운 · 보낸 기록은 그대로)
        ctx.add_log("watchdog", "자동 감시 한 번 점검",
                "%s%s" % (watchdog.detail_text(), " · 알림 %d건" % res["notified"] if res.get("notified") else ""))
        return handler._json({"ok": True, "watchdog": watchdog.status(), "tick": res})
    try:
        status = watchdog.update_settings(body.get("enabled"), body.get("staleMin"), body.get("cooldownMin"),
                                          body.get("pollSec"), body.get("watchKakaobotOff"),
                                          body.get("maxPerHour"), body.get("quietStart"),
                                          body.get("quietEnd"),
                                          pickle_stale_min=body.get("pickleStaleMin"),
                                          alert_streak=body.get("alertStreak"))
    except ctx.watchdog_error as e:
        ctx.add_log("watchdog", "자동 감시 설정을 바꾸지 못함", e.message, ok=False)
        return handler._err(e.status, e.code, e.message, {"watchdog": watchdog.status()})
    quiet = "%s~%s" % (status["quietStart"], status["quietEnd"]) if status.get("quietOn") else "밤 쉬는 시간 없음"
    ctx.add_log("watchdog", "자동 감시 설정 바꿈",
            "%s · 멈춤 %d분 · 피클 답 대기 %d분 · 연속 %d회 · 쿨다운 %d분 · 한 시간 %s · %s" % (
                "켜짐" if status["enabled"] else "꺼짐", status["staleMin"], status["pickleStaleMin"],
                status["alertStreak"], status["cooldownMin"],
                ("%d건" % status["maxPerHour"]) if status["maxPerHour"] else "제한 없음", quiet))
    return handler._json({"ok": True, "watchdog": watchdog.status()})
