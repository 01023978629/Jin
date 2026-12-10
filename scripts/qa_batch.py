#!/usr/bin/env python3
"""여러 주소를 모바일(320px)·데스크톱(1280px)에서 한 번에 검사합니다.

확인하는 것:

- 가로 넘침: ``document.scrollWidth <= window.innerWidth + 1``
- 콘솔 오류·페이지 예외
- HTTP 응답 오류(4xx·5xx)
- 링크: 페이지의 http(s) 링크를 최대 ``--max-links`` 개까지 열어 4xx·5xx 확인

결과는 스크린샷과 함께 SQLite(``kind=qa``)에 남고, ``--json-out`` 으로
``{"ok": …, "issues": […]}`` 보고서를 씁니다. 파이프라인
``pipelines/site-qa-check.json`` 이 이 보고서를 읽어 통과/실패를 정합니다.

    python scripts/qa_batch.py --url https://example.com
    python scripts/qa_batch.py --urls-file data/qa_urls.txt --db data/loop_runs.db
    python scripts/qa_batch.py --urls-file data/qa_urls.txt --dry-run

종료 코드: 0 문제 없음 / 1 문제 발견 / 2 사용법 오류 / 3 playwright·브라우저 없음
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Sequence
from urllib.parse import urljoin, urlparse

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from woocheol import db  # noqa: E402

VIEWPORTS = {"mobile": (320, 800), "desktop": (1280, 900)}
DEFAULT_TIMEOUT_MS = 15000
DEFAULT_MAX_LINKS = 25
IGNORED_CONSOLE = (
    "favicon.ico",
    "net::ERR_BLOCKED_BY_CLIENT",
    "Failed to load resource: the server responded with a status of 404 (Not Found)",
)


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


# ---------------------------------------------------------------- 순수 함수


def overflow_px(scroll_width: float, inner_width: float, tolerance: int = 1) -> int:
    """가로 스크롤이 생기는 픽셀 수. 0 이면 정상."""
    try:
        return max(0, int(round(float(scroll_width) - float(inner_width) - tolerance)))
    except (TypeError, ValueError):
        return 0


def normalize_link(base: str, href: str) -> str | None:
    """검사할 가치가 있는 http(s) 링크만 절대 주소로 돌려줍니다."""
    href = (href or "").strip()
    if not href or href.startswith(("#", "mailto:", "tel:", "javascript:", "data:", "about:")):
        return None
    absolute = urljoin(base, href)
    parsed = urlparse(absolute)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return None
    return absolute.split("#", 1)[0]


def is_console_noise(message: str) -> bool:
    text = str(message or "")
    return any(part in text for part in IGNORED_CONSOLE)


def shot_path(shot_dir: Path, url: str, viewport: str) -> Path:
    host = re.sub(r"[^A-Za-z0-9.-]+", "_", urlparse(url).netloc or "page")
    return Path(shot_dir) / f"qa-{datetime.now():%Y%m%d-%H%M%S}-{host}-{viewport}.png"


def summarize(results: Iterable[dict[str, Any]]) -> dict[str, Any]:
    results = list(results)
    issues: list[dict[str, Any]] = []
    for item in results:
        issues.extend(item.get("issues") or [])
    by_code: dict[str, int] = {}
    for issue in issues:
        by_code[issue.get("code", "?")] = by_code.get(issue.get("code", "?"), 0) + 1
    return {
        "urls": len(results),
        "pages": sum(len(item.get("viewports") or {}) for item in results),
        "issues": len(issues),
        "by_code": by_code,
        "ok": not issues,
    }


def load_urls(urls: Iterable[str], urls_file: str | None) -> list[str]:
    collected: list[str] = []
    for url in urls or []:
        url = (url or "").strip()
        if url:
            collected.append(url)
    if urls_file:
        path = Path(urls_file).expanduser()
        if not path.is_file():
            raise ValueError(f"주소 파일이 없습니다: {path}")
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                collected.append(line)
    clean: list[str] = []
    for url in collected:
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError(f"http/https 주소가 아닙니다: {url}")
        if url not in clean:
            clean.append(url)
    if not clean:
        raise ValueError("검사할 주소가 없습니다 (--url 또는 --urls-file)")
    return clean


# ---------------------------------------------------------------- 브라우저 검사


def qa_urls(
    urls: Sequence[str],
    *,
    viewports: dict[str, tuple[int, int]] | None = None,
    timeout_ms: int = DEFAULT_TIMEOUT_MS,
    settle_ms: int = 0,
    shot_dir: Path | None = None,
    check_links: bool = True,
    max_links: int = DEFAULT_MAX_LINKS,
) -> list[dict[str, Any]]:
    """주소 목록을 실제 브라우저로 열어 검사합니다."""
    sync_playwright = _load_sync_playwright()
    viewports = viewports or VIEWPORTS
    results: list[dict[str, Any]] = []
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except Exception as exc:  # 브라우저 미설치
            raise MissingDependency(
                f"chromium 을 실행할 수 없습니다 ({exc}). `playwright install chromium` 을 실행하세요."
            ) from exc
        request_context = None
        try:
            for url in urls:
                item: dict[str, Any] = {
                    "url": url,
                    "http_status": None,
                    "title": None,
                    "viewports": {},
                    "links": {"checked": 0, "broken": []},
                    "issues": [],
                }
                found_links: list[str] = []
                for name, (width, height) in viewports.items():
                    context = browser.new_context(viewport={"width": width, "height": height})
                    page = context.new_page()
                    console_errors: list[str] = []
                    page.on(
                        "console",
                        lambda msg, bucket=console_errors: bucket.append(f"console.{msg.type}: {msg.text}")
                        if msg.type == "error" and not is_console_noise(msg.text)
                        else None,
                    )
                    page.on(
                        "pageerror",
                        lambda exc, bucket=console_errors: bucket.append(f"pageerror: {exc}"),
                    )
                    entry: dict[str, Any] = {
                        "inner_width": width,
                        "scroll_width": None,
                        "overflow_px": 0,
                        "console_errors": console_errors,
                        "screenshot": None,
                        "error": None,
                    }
                    try:
                        response = page.goto(url, wait_until="load", timeout=timeout_ms)
                        item["http_status"] = response.status if response is not None else None
                        if settle_ms:
                            page.wait_for_timeout(settle_ms)
                        metrics = page.evaluate(
                            "() => ({scrollWidth: document.documentElement.scrollWidth,"
                            " innerWidth: window.innerWidth, title: document.title})"
                        )
                        item["title"] = metrics.get("title")
                        entry["scroll_width"] = metrics.get("scrollWidth")
                        entry["overflow_px"] = overflow_px(
                            metrics.get("scrollWidth") or 0, metrics.get("innerWidth") or width
                        )
                        if shot_dir is not None:
                            path = shot_path(Path(shot_dir), url, name)
                            path.parent.mkdir(parents=True, exist_ok=True)
                            page.screenshot(path=str(path), full_page=True)
                            entry["screenshot"] = str(path)
                        for href in page.eval_on_selector_all("a[href]", "els => els.map(e => e.href)"):
                            normalized = normalize_link(url, href)
                            if normalized and normalized not in found_links:
                                found_links.append(normalized)
                    except Exception as exc:
                        entry["error"] = f"{type(exc).__name__}: {exc}"
                    finally:
                        context.close()

                    if entry["error"]:
                        item["issues"].append(
                            {
                                "code": "page_error",
                                "severity": "high",
                                "viewport": name,
                                "message": f"{name} {width}px 에서 페이지를 열지 못했습니다: {entry['error']}",
                            }
                        )
                    if entry["overflow_px"] > 0:
                        item["issues"].append(
                            {
                                "code": "overflow",
                                "severity": "high",
                                "viewport": name,
                                "message": f"{name} {width}px 에서 가로로 {entry['overflow_px']}px 넘칩니다",
                            }
                        )
                    for message in entry["console_errors"]:
                        item["issues"].append(
                            {
                                "code": "console_error",
                                "severity": "medium",
                                "viewport": name,
                                "message": f"{name}: {message}",
                            }
                        )
                    item["viewports"][name] = entry

                status = item.get("http_status")
                if status is not None and int(status) >= 400:
                    item["issues"].append(
                        {
                            "code": "http_error",
                            "severity": "high",
                            "message": f"HTTP {status}",
                        }
                    )
                if check_links and found_links:
                    if request_context is None:
                        request_context = playwright.request.new_context()
                    for link in found_links[:max_links]:
                        if link.rstrip("/") in {u.rstrip("/") for u in urls}:
                            continue
                        item["links"]["checked"] += 1
                        try:
                            response = request_context.get(link, timeout=timeout_ms)
                            code = response.status
                        except Exception as exc:  # noqa: BLE001 - 링크 하나 실패는 전체를 멈추지 않음
                            item["links"]["broken"].append({"url": link, "status": None, "error": str(exc)[:200]})
                            item["issues"].append(
                                {
                                    "code": "broken_link",
                                    "severity": "medium",
                                    "message": f"링크를 열지 못했습니다: {link} ({type(exc).__name__})",
                                }
                            )
                            continue
                        if code >= 400:
                            item["links"]["broken"].append({"url": link, "status": code})
                            item["issues"].append(
                                {
                                    "code": "broken_link",
                                    "severity": "medium",
                                    "message": f"링크 HTTP {code}: {link}",
                                }
                            )
                item["ok"] = not item["issues"]
                results.append(item)
        finally:
            if request_context is not None:
                request_context.dispose()
            browser.close()
    return results


# ---------------------------------------------------------------- CLI


def main(argv: Sequence[str] | None = None) -> int:
    _init_console()
    parser = argparse.ArgumentParser(
        prog="qa_batch.py",
        description="여러 주소를 모바일·데스크톱에서 검사하고 SQLite 에 기록합니다.",
    )
    parser.add_argument("--url", action="append", default=[], help="검사할 주소 (여러 번 쓸 수 있음)")
    parser.add_argument("--urls-file", help="주소 목록 파일 (한 줄에 하나, # 주석 허용)")
    parser.add_argument("--viewport", choices=("mobile", "desktop", "both"), default="both")
    parser.add_argument("--timeout-ms", type=int, default=DEFAULT_TIMEOUT_MS)
    parser.add_argument("--settle-ms", type=int, default=0)
    parser.add_argument("--shot-dir", default="data/screenshots")
    parser.add_argument("--no-shot", action="store_true", help="스크린샷을 찍지 않습니다")
    parser.add_argument("--no-links", action="store_true", help="링크 검사를 건너뜁니다")
    parser.add_argument("--max-links", type=int, default=DEFAULT_MAX_LINKS)
    parser.add_argument("--db", help="SQLite 파일 경로 (기본 data/loop_runs.db)")
    parser.add_argument("--no-db", action="store_true", help="DB 에 기록하지 않습니다")
    parser.add_argument("--json-out", help="보고서 JSON 경로 (파이프라인 판정용)")
    parser.add_argument("--json", action="store_true", help="결과를 JSON 한 덩어리로 출력")
    parser.add_argument("--dry-run", action="store_true", help="주소만 확인하고 브라우저는 열지 않습니다")
    args = parser.parse_args(argv)

    try:
        urls = load_urls(args.url, args.urls_file)
    except ValueError as exc:
        parser.error(str(exc))
    if args.timeout_ms < 1 or args.max_links < 0:
        parser.error("--timeout-ms 는 1 이상, --max-links 는 0 이상이어야 합니다")

    viewports = dict(VIEWPORTS)
    if args.viewport == "mobile":
        viewports = {"mobile": VIEWPORTS["mobile"]}
    elif args.viewport == "desktop":
        viewports = {"desktop": VIEWPORTS["desktop"]}

    if args.dry_run:
        print(f"검사할 주소 {len(urls)}개 · 화면 {', '.join(viewports)}")
        for url in urls:
            print(f"  - {url}")
        return 0

    shot_dir = None if args.no_shot else Path(args.shot_dir).expanduser()

    conn = None
    run_id = None
    if not args.no_db:
        conn = db.connect(args.db)
        run_id = db.start_run(
            conn,
            kind="qa",
            mode="qa",
            detail={"urls": urls, "viewports": list(viewports), "timeout_ms": args.timeout_ms},
        )

    try:
        results = qa_urls(
            urls,
            viewports=viewports,
            timeout_ms=args.timeout_ms,
            settle_ms=args.settle_ms,
            shot_dir=shot_dir,
            check_links=not args.no_links,
            max_links=args.max_links,
        )
    except MissingDependency as exc:
        if conn is not None and run_id is not None:
            db.finish_run(conn, run_id, "failed", exit_code=3, error=str(exc))
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        if conn is not None:
            conn.close()
        return 3

    summary = summarize(results)
    summary["viewports"] = list(viewports)
    summary["checked_urls"] = urls
    issues = [{"url": item["url"], **issue} for item in results for issue in item.get("issues") or []]
    report = {"ok": summary["ok"], "summary": summary, "results": results, "issues": issues}

    if args.json_out:
        path = Path(args.json_out).expanduser()
        if not path.is_absolute():
            path = Path.cwd() / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    if conn is not None and run_id is not None:
        findings = [
            {
                "id": f"QA{index}",
                "severity": issue.get("severity", "medium"),
                "path": issue.get("url"),
                "evidence": issue.get("message"),
                "fix": "화면 폭·콘솔·링크를 확인하고 고친 뒤 다시 검사하세요.",
            }
            for index, issue in enumerate(issues, 1)
        ]
        db.add_findings(conn, run_id, findings)
        db.finish_run(
            conn,
            run_id,
            "completed" if summary["ok"] else "failed",
            exit_code=0 if summary["ok"] else 1,
            error=None if summary["ok"] else f"화면 검사 문제 {summary['issues']}건",
            detail={"summary": summary, "report": str(args.json_out) if args.json_out else None},
        )
        if not summary["ok"]:
            db.add_alert(
                conn,
                "error",
                f"화면 검사 문제 {summary['issues']}건",
                message=", ".join(f"{code} {count}" for code, count in summary["by_code"].items()),
                severity="warning",
                source="qa_batch",
                run_id=run_id,
            )
        conn.close()

    if args.json:
        print(json.dumps(report, ensure_ascii=False))
    else:
        mark = "✔" if summary["ok"] else "✘"
        print(f"{mark} {summary['urls']}개 주소 · 화면 {summary['pages']}개 · 문제 {summary['issues']}건")
        if summary["by_code"]:
            print("  " + ", ".join(f"{code} {count}" for code, count in sorted(summary["by_code"].items())))
        for issue in issues[:20]:
            print(f"  - [{issue.get('severity')}] {issue.get('url')} — {issue.get('message')}")
        if len(issues) > 20:
            print(f"  … 외 {len(issues) - 20}건")
        if run_id is not None:
            print(f"  DB run #{run_id}")
        if args.json_out:
            print(f"  보고서: {args.json_out}")
    return 0 if summary["ok"] else 1


def _init_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass


if __name__ == "__main__":
    raise SystemExit(main())
