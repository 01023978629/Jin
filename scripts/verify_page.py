#!/usr/bin/env python3
"""Playwright 화면 검증 훅.

운영부가 이미 쓰는 Playwright로 페이지가 실제로 뜨는지 확인하고, 결과를 같은
SQLite(`data/loop_runs.db`, kind=`verify`)에 남깁니다. 스크린샷 경로도 함께 남겨서
운영부 화면에서 바로 열 수 있습니다.

    python scripts/verify_page.py --url https://example.com --expect "로그인"
    python scripts/verify_page.py --url https://example.com --selector "main h1" --shot-dir data/screenshots

종료 코드: 0 통과 / 1 검증 실패(타임아웃·응답 오류) / 2 사용법 오류 / 3 playwright 미설치
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Sequence
from urllib.parse import urlparse

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from woocheol import db  # noqa: E402


class MissingDependency(RuntimeError):
    """playwright 패키지나 브라우저가 없을 때."""


def _load_sync_playwright():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:  # pragma: no cover - 설치 환경에 따라
        raise MissingDependency(
            "playwright 가 없습니다: pip install playwright && playwright install chromium"
        ) from exc
    return sync_playwright


def check_page(
    url: str,
    *,
    expect: str | None = None,
    selector: str | None = None,
    timeout_ms: int = 15000,
    settle_ms: int = 0,
    screenshot: Path | None = None,
    width: int = 1280,
    height: int = 900,
) -> dict[str, Any]:
    """페이지를 열고 조건을 확인합니다. 실패해도 예외 대신 결과를 돌려줍니다."""
    sync_playwright = _load_sync_playwright()
    result: dict[str, Any] = {"url": url, "ok": False, "title": None, "http_status": None,
                              "screenshot": None, "error": None}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            page = browser.new_page(viewport={"width": width, "height": height})
            response = page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            result["http_status"] = response.status if response is not None else None
            if settle_ms:
                page.wait_for_timeout(settle_ms)
            if selector:
                page.wait_for_selector(selector, timeout=timeout_ms)
            if expect:
                page.get_by_text(expect, exact=False).first.wait_for(
                    state="visible", timeout=timeout_ms
                )
            result["title"] = page.title()
            if screenshot is not None:
                screenshot.parent.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(screenshot), full_page=True)
                result["screenshot"] = str(screenshot)
            result["ok"] = True
        except Exception as exc:  # playwright.TimeoutError, 브라우저 오류 등
            result["error"] = f"{type(exc).__name__}: {exc}".strip()
        finally:
            browser.close()
    return result


def default_shot_path(shot_dir: Path, url: str) -> Path:
    host = re.sub(r"[^A-Za-z0-9.-]+", "_", urlparse(url).netloc or "page")
    return shot_dir / f"{datetime.now():%Y%m%d-%H%M%S}-{host}.png"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="verify_page.py",
        description="Playwright로 페이지를 열어 조건을 확인하고 SQLite에 기록합니다.",
    )
    parser.add_argument("--url", required=True, help="확인할 주소 (http/https)")
    parser.add_argument("--expect", help="화면에 보여야 하는 문구 (부분 일치)")
    parser.add_argument("--selector", help="기다릴 CSS 선택자")
    parser.add_argument("--timeout-ms", type=int, default=15000, help="대기 시간 (기본 15000)")
    parser.add_argument("--settle-ms", type=int, default=0, help="페이지 로드 뒤 추가 대기")
    parser.add_argument("--shot-dir", default=None, help="스크린샷 폴더 (기본 data/screenshots)")
    parser.add_argument("--no-shot", action="store_true", help="스크린샷을 찍지 않습니다")
    parser.add_argument("--db", help="SQLite 파일 경로 (기본 data/loop_runs.db)")
    parser.add_argument("--json", action="store_true", help="결과를 JSON 한 줄로 출력")
    args = parser.parse_args(argv)

    if not (args.expect or args.selector):
        parser.error("--expect 또는 --selector 중 하나는 있어야 합니다")
    if args.timeout_ms < 1:
        parser.error("--timeout-ms 는 1 이상이어야 합니다")

    shot = None
    if not args.no_shot:
        shot_dir = Path(args.shot_dir).expanduser() if args.shot_dir else REPO_ROOT / "data" / "screenshots"
        shot = default_shot_path(shot_dir, args.url)

    conn = db.connect(args.db)
    run_id = db.start_run(
        conn,
        kind="verify",
        mode="verify",
        detail={
            "url": args.url,
            "expect": args.expect,
            "selector": args.selector,
            "timeout_ms": args.timeout_ms,
            "screenshot": str(shot) if shot else None,
        },
    )

    try:
        result = check_page(
            args.url,
            expect=args.expect,
            selector=args.selector,
            timeout_ms=args.timeout_ms,
            settle_ms=args.settle_ms,
            screenshot=shot,
        )
    except MissingDependency as exc:
        db.finish_run(conn, run_id, "failed", exit_code=3, error=str(exc))
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 3

    status = "completed" if result["ok"] else "failed"
    db.finish_run(conn, run_id, status, exit_code=0 if result["ok"] else 1,
                  error=result.get("error"), detail={**result, "run_id": run_id})

    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    elif result["ok"]:
        print(f"✔ {result['url']} · HTTP {result['http_status']} · {result['title']}")
        if result.get("screenshot"):
            print(f"  스크린샷: {result['screenshot']}")
    else:
        print(f"✘ {result['url']} · {result['error']}", file=sys.stderr)
        if result.get("screenshot"):
            print(f"  스크린샷: {result['screenshot']}", file=sys.stderr)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
