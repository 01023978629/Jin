#!/usr/bin/env python3
"""원클릭 E2E 스모크 — 임시 폴더에서 6·10차 흐름을 한 번에 검증합니다.

샘플 자료(가상 현장 ``예시현장A``)만 씁니다. 실제 전화번호·고객 이름은 넣지 않습니다. 실제 PC 자료는
읽지 않고, 임시 폴더를 만들었다가 지웁니다.

검증 순서::

    원싸이클 → 내역서-수금 대사 → AS·보증 → 사례 패키지 → 승인 → 게시 패키지
      → 견적·마진 → 체크리스트·안내문 → 검색·월간 리포트
      → 알림 허브 → 일일 리포트 → 대시보드 API

    python scripts/smoke_e2e.py
    python scripts/smoke_e2e.py --json
    python scripts/smoke_e2e.py --keep   # 임시 폴더를 남겨 확인

종료 코드: 0 통과 · 1 실패
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Sequence

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from woocheol import (  # noqa: E402
    approval_queue,
    auto_publisher,
    customer_templates,
    daily_digest,
    db,
    global_search,
    invoice_reconciler,
    monthly_report,
    notifier,
    one_cycle,
    package_builder,
    publish_queue,
    quote_engine,
    site_checklist,
    warranty_tracker,
)

TODAY = "2026-12-11"
WORK_DATE = "2025-09-20"
SITE = "예시현장A"
SITE2 = "예시현장B"
PARTNER = "누수나라"


class SmokeError(RuntimeError):
    """점검 한 단계가 실패했을 때."""


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def prepare_samples(base: Path) -> dict[str, Any]:
    """가상 자료를 임시 폴더에 만듭니다 (개인정보 없음)."""
    field_app = _write(
        base / "현장데이터.json",
        json.dumps(
            {
                "projects": [
                    {
                        "name": SITE,
                        "doneAt": WORK_DATE,
                        "phases": ["욕실 방수", "배관 교체"],
                        "stage": "완료",
                    },
                    {
                        "name": SITE2,
                        "doneAt": "2025-12-20",
                        "phases": ["배관 교체"],
                        "stage": "완료",
                    },
                ],
                "asLog": [{"project": SITE, "date": "2026-12-01", "memo": "배수 점검"}],
                "payLog": [
                    {"project": SITE, "d": "2025-10-28", "amt": 200000, "stmt": "작업내역서20250920_누수나라.json",
                     "memo": f"{PARTNER} 1차"}
                ],
                "notes": [{"project": SITE, "date": WORK_DATE, "text": f"[누수 접수] {SITE} · {PARTNER} · 욕실"}],
            },
            ensure_ascii=False,
            indent=2,
        ),
    )
    kakaobot = base / "kakaobot"
    _write(kakaobot / "작업이력.csv", f"날짜,현장,공정,사진,보고\n{WORK_DATE},{SITE},욕실 방수,2,완료\n")
    _write(
        kakaobot / "수금이력.csv",
        f"날짜,현장,금액,메모\n2025-10-28,{SITE},200000,{PARTNER} 1차\n",
    )
    _write(
        kakaobot / "일감출처.csv",
        f"날짜,현장,출처\n{WORK_DATE},{SITE},{PARTNER}\n",
    )
    statements = base / "작업내역서"
    _write(
        statements / f"작업내역서20250920_{PARTNER}.json",
        json.dumps(
            {
                "site_name": SITE,
                "date": WORK_DATE,
                "items": [
                    {"name": "욕실 방수", "qty": 12, "unit_price": 25000, "amount": 300000},
                    {"name": "배관 교체", "qty": 1, "unit_price": 200000, "amount": 200000},
                ],
                "total": 500000,
            },
            ensure_ascii=False,
        ),
    )
    case = base / "사례" / f"{WORK_DATE}_{SITE}_욕실방수"
    case.mkdir(parents=True, exist_ok=True)
    (case / "전1.jpg").write_bytes(b"\xff\xd8\xff\xd9")
    (case / "후1.jpg").write_bytes(b"\xff\xd8\xff\xd9")
    return {
        "sources": {
            "field_app": {"path": str(field_app), "enabled": True},
            "kakaobot": {"path": str(kakaobot), "enabled": True},
            "partners": [PARTNER, "더케이"],
        },
        "field_app": field_app,
        "kakaobot": kakaobot,
        "statements": statements,
        "case": case,
        "payments": kakaobot / "수금이력.csv",
    }


def _timed(steps: list[dict[str, Any]], name: str, function) -> Any:
    started = time.perf_counter()
    try:
        result = function()
    except Exception as exc:  # noqa: BLE001 - 어느 단계가 깨졌는지 보여 줍니다
        steps.append({"step": name, "ok": False, "ms": round((time.perf_counter() - started) * 1000, 1),
                      "error": f"{type(exc).__name__}: {exc}"})
        raise SmokeError(f"{name}: {type(exc).__name__}: {exc}") from exc
    steps.append({"step": name, "ok": True, "ms": round((time.perf_counter() - started) * 1000, 1)})
    return result


def _get(url: str) -> dict[str, Any]:
    with urllib.request.urlopen(url, timeout=20) as response:
        return json.loads(response.read().decode("utf-8"))


def _post(url: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    body = json.dumps(payload or {}).encode("utf-8")
    request = urllib.request.Request(
        url, data=body, headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.loads(response.read().decode("utf-8"))


def run_smoke(*, keep: bool = False, verbose: bool = True) -> dict[str, Any]:
    """한 번에 점검하고 결과 요약을 돌려줍니다."""
    base = Path(tempfile.mkdtemp(prefix="woocheol-smoke-"))
    steps: list[dict[str, Any]] = []
    server = None
    thread = None
    try:
        samples = prepare_samples(base)

        def say(message: str) -> None:
            if verbose:
                print(message, flush=True)

        conn = db.connect(base / "loop_runs.db")
        try:
            board = _timed(steps, "원싸이클 7단계", lambda: one_cycle.build_board(
                conn, sources=samples["sources"], root=base,
            ))
            if board["count"] < 1:
                raise SmokeError("원싸이클: 현장이 하나도 만들어지지 않았습니다")
            say(f"  · 현장 {board['count']}곳 · 막힌 고리 {sum(b['count'] for b in board['open_loops'])}")

            reconcile = _timed(steps, "내역서-수금 대사", lambda: invoice_reconciler.scan(
                conn,
                month="2025-09",
                folder=samples["statements"],
                csv_path=samples["payments"],
                field_app=samples["field_app"],
                notify=False,
                write=False,
                today=TODAY,
                root=base,
            ))
            _write(base / "data" / "reconcile.json", json.dumps(reconcile, ensure_ascii=False, default=str))
            say(f"  · 내역서 {reconcile['totals']['billed']}원 · 입금 {reconcile['totals']['paid']}원")

            warranty = _timed(steps, "AS·보증", lambda: warranty_tracker.build(
                conn=conn, sources=samples["sources"], root=base, today=TODAY,
            ))
            warranty_tracker.save(warranty, base / "data" / "warranty.json")
            if warranty["counts"]["sites"] < 1:
                raise SmokeError("AS·보증: 현장이 계산되지 않았습니다")
            say(f"  · 보증 현장 {warranty['counts']['sites']} · 만료 임박 {warranty['counts']['expiring']}")

            package = _timed(steps, "사례 패키지", lambda: package_builder.build_package(
                samples["case"], dry_run=True, make_shorts=False,
            ))
            if not package.get("drafts", {}).get("drafts"):
                raise SmokeError("사례 패키지: 초안이 만들어지지 않았습니다")

            def approvals() -> dict[str, Any]:
                approved = approval_queue.request(
                    conn, kind="publish", title=f"{SITE} 사례 게시", subject="smoke-approved",
                    payload={"channel": "danggeun"},
                )
                pending = approval_queue.request(
                    conn, kind="publish", title=f"{SITE} 사례 게시(대기)", subject="smoke-pending",
                    payload={"channel": "meta"},
                )
                queued = publish_queue.enqueue(
                    conn, channel="danggeun", title=f"{SITE} 욕실 방수 사례",
                    body="예시 본문 (공개 저장소에 실제 글 없음)", case_key=SITE,
                    day=TODAY, approval_id=approved["id"],
                )
                publish_queue.enqueue(
                    conn, channel="meta", title=f"{SITE} 사례(대기)",
                    body="승인 전에는 만들지 않습니다", case_key=SITE,
                    day=TODAY, approval_id=pending["id"],
                )
                approval_queue.approve(conn, approved["id"], note="스모크")
                prepared = auto_publisher.prepare(conn, root=base)
                return {"approved": approved, "pending": pending, "queued": queued, "prepared": prepared}

            flow = _timed(steps, "승인 → 게시 패키지", approvals)
            prepared = flow["prepared"]
            if prepared["prepared"] < 1:
                raise SmokeError("게시 패키지: 승인된 건이 준비되지 않았습니다")
            if not any(item["publish_id"] == flow["queued"]["item"]["id"] for item in prepared["items"]):
                raise SmokeError("게시 패키지: 승인된 게시 건이 빠졌습니다")
            say(f"  · 준비 {prepared['prepared']}건 · 승인 없음 {len(prepared['blocked'])}건")

            def quotes() -> dict[str, Any]:
                calc = quote_engine.calc(
                    [{"trade": "욕실 방수", "qty": 12}, {"trade": "배관", "qty": 8}],
                    config=quote_engine.load_config(base)[0],
                )
                margin = quote_engine.margin_report(conn, root=base, reconcile=reconcile,
                                                    config=quote_engine.load_config(base)[0])
                quote_engine.save({"calc": calc, "margin": margin}, base / "data" / "quotes.json")
                return {"calc": calc, "margin": margin}

            quote_data = _timed(steps, "견적·마진", quotes)
            if quote_data["calc"]["totals"]["recommended"] <= 0:
                raise SmokeError("견적: 권장 견적이 0원입니다")
            if not quote_data["margin"]["sites"]:
                raise SmokeError("마진: 현장별 분석이 비었습니다")

            def checklists_templates() -> dict[str, Any]:
                site_checklist.update(
                    SITE, "방수", kind="task", item_id="dry", done=True, root=base,
                )
                board = site_checklist.update(
                    SITE, "방수", kind="shot", item_id="before_all", done=True,
                    photos={"before": 2, "during": 1, "after": 0}, root=base,
                )
                template = customer_templates.render(
                    "after_work", {"site": SITE, "work": "욕실 방수", "trades": ["방수", "배관"]},
                    root=base,
                )
                if not template["body"] or not template["safe"]:
                    raise SmokeError("안내문: 본문이 비었거나 가드에 걸렸습니다")
                return {"board": board, "template": template}

            check_data = _timed(steps, "체크리스트·안내문", checklists_templates)
            if not any(issue["code"] == "photo_missing" for issue in check_data["board"]["warnings"]):
                raise SmokeError("체크리스트: 사진 누락 경고가 없습니다")

            def search_and_monthly() -> dict[str, Any]:
                found = global_search.search(conn, SITE, root=base)
                if found["total"] < 1:
                    raise SmokeError("검색: 현장이 검색되지 않았습니다")
                report = monthly_report.build(conn, month="2025-09", root=base)
                saved = monthly_report.save(report, root=base)
                if not Path(saved["md"]).is_file() or not Path(saved["html"]).is_file():
                    raise SmokeError("월간 리포트: 파일이 만들어지지 않았습니다")
                return {"search": found, "monthly": report, "saved": saved}

            month_data = _timed(steps, "검색·월간 리포트", search_and_monthly)
            say(f"  · 검색 {month_data['search']['total']}건 · 월간 {month_data['monthly']['month']}")

            _timed(steps, "알림 허브", lambda: notifier.collect_and_save(conn, root=base, notify=False))

            digest = _timed(steps, "일일 리포트", lambda: daily_digest.build(conn, work_root=base))
            markdown = daily_digest.render_markdown(digest)
            _write(base / "data" / f"daily_digest_{TODAY}.md", markdown)
            if "# 일일 리포트" not in markdown:
                raise SmokeError("일일 리포트: 본문이 비었습니다")

            from dashboard.server import create_server  # 늦게 불러와 대시보드 의존을 좁힙니다

            server = create_server(
                db_path=base / "loop_runs.db",
                host="127.0.0.1",
                port=0,
                work_root=base,
                config_root=base,
                launcher=lambda path, db_path: 999,
            )
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            url = f"http://127.0.0.1:{server.server_address[1]}"

            def api_checks() -> dict[str, Any]:
                results = {
                    "summary": _get(url + "/api/summary"),
                    "warranty": _get(url + "/api/warranty"),
                    "alerts": _get(url + "/api/alerts"),
                    "profile": _get(url + "/api/profile"),
                    "prepare": _post(url + "/api/publish-queue/prepare-approved"),
                    "quotes": _get(url + "/api/quotes"),
                    "quote_calc": _post(url + "/api/quotes/calc", {"items": [{"trade": "방수", "qty": 4}]}),
                    "checklists": _get(url + "/api/checklists?site=" + urllib.parse.quote(SITE) + "&trade=" + urllib.parse.quote("방수")),
                    "search": _get(url + "/api/search?q=" + urllib.parse.quote(SITE)),
                    "monthly": _get(url + "/api/monthly-report?month=2025-09"),
                    "template": _post(url + "/api/templates/render",
                                      {"kind": "booking_confirmed",
                                       "values": {"site": SITE, "date": "2026-12-20", "time": "09:00"}}),
                }
                if not results["summary"].get("stats"):
                    raise SmokeError("대시보드 /api/summary 응답이 비었습니다")
                if results["warranty"].get("counts", {}).get("sites", 0) < 1:
                    raise SmokeError("대시보드 /api/warranty 에 현장이 없습니다")
                if "hub" not in results["alerts"]:
                    raise SmokeError("대시보드 /api/alerts 에 알림 허브가 없습니다")
                if not results["profile"].get("features"):
                    raise SmokeError("대시보드 /api/profile 에 기능 목록이 없습니다")
                if results["quotes"].get("prices") is None:
                    raise SmokeError("대시보드 /api/quotes 에 단가표가 없습니다")
                if (results["quote_calc"].get("totals") or {}).get("recommended", 0) <= 0:
                    raise SmokeError("대시보드 /api/quotes/calc 결과가 비었습니다")
                if not results["checklists"].get("tasks"):
                    raise SmokeError("대시보드 /api/checklists 에 항목이 없습니다")
                if results["search"].get("total", 0) < 1:
                    raise SmokeError("대시보드 /api/search 결과가 비었습니다")
                if not results["monthly"].get("month"):
                    raise SmokeError("대시보드 /api/monthly-report 응답이 비었습니다")
                if not results["template"].get("body"):
                    raise SmokeError("대시보드 /api/templates/render 본문이 비었습니다")
                return results

            apis = _timed(steps, "대시보드 API", api_checks)
            say(
                "  · API summary·warranty·alerts·profile·prepare-approved 확인"
                f" · 알림 미확인 {apis['alerts']['hub']['counts']['unread']}건"
            )

            counts = {
                "sites": board["count"],
                "warranty": warranty["counts"]["sites"],
                "reconcile_rows": len(reconcile.get("rows") or []),
                "packages": prepared["prepared"],
                "unapproved_blocked": len(prepared["blocked"]),
                "alerts": apis["alerts"]["hub"]["counts"]["unread"],
                "digest_chars": len(markdown),
            }
        finally:
            conn.close()
        total_ms = round(sum(float(item["ms"]) for item in steps), 1)
        return {
            "ok": True,
            "at": db.now_iso(),
            "dir": str(base) if keep else None,
            "steps": steps,
            "counts": counts,
            "total_ms": total_ms,
        }
    except SmokeError as exc:
        return {
            "ok": False,
            "error": str(exc),
            "dir": str(base) if keep else None,
            "steps": steps,
            "total_ms": round(sum(float(item["ms"]) for item in steps), 1),
        }
    finally:
        if server is not None:
            server.shutdown()
            server.server_close()
        if thread is not None:
            thread.join(timeout=5)
        if not keep:
            shutil.rmtree(base, ignore_errors=True)


def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass
    parser = argparse.ArgumentParser(prog="smoke_e2e.py", description="Jin 원클릭 E2E 스모크 (임시 폴더)")
    parser.add_argument("--json", action="store_true", help="결과를 JSON 으로")
    parser.add_argument("--keep", action="store_true", help="임시 폴더를 남깁니다")
    parser.add_argument("--quiet", action="store_true", help="단계 출력 없이 결과만")
    args = parser.parse_args(argv)
    result = run_smoke(keep=args.keep, verbose=not args.quiet and not args.json)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print()
        for item in result["steps"]:
            mark = "✔" if item["ok"] else "✘"
            extra = f" — {item.get('error')}" if item.get("error") else ""
            print(f"{mark} {item['step']} ({item['ms']}ms){extra}")
        if result["ok"]:
            counts = result["counts"]
            print(
                f"\nE2E 통과 · {result['total_ms']}ms · 현장 {counts['sites']} · 보증 {counts['warranty']}"
                f" · 대사 {counts['reconcile_rows']} · 패키지 {counts['packages']}"
                f" · 알림 {counts['alerts']}"
            )
            if result.get("dir"):
                print(f"임시 폴더: {result['dir']}")
        else:
            print(f"\nE2E 실패 · {result.get('error')}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
