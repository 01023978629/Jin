# Jin (woocheol)

**Windows 운영부에 얹는 Loop AI 운영 플랫폼.**
Claude Code와 Codex가 서로의 계획·코드를 검토하는 흐름(Claudex Loop)에
**파이프라인(DAG)·체크포인트·자동 재개·모델 자동 전환·사용량 70% 가드·지역 대시보드**를 더했습니다.
운영부(현장 앱)는 같은 SQLite 파일을 읽기만 하면 됩니다.

- 새 런타임 없음 — 파이썬 표준 라이브러리만 씁니다. `pip install` 할 것은 Playwright(선택)뿐입니다.
- 새 DB 없음 — `data/loop_runs.db` 한 파일에 실행·단계·현장·사례·알림·사용량이 쌓입니다.
- 새 서버 없음 — 대시보드는 `python scripts/run_dashboard.py` 로 `http://127.0.0.1:8787` 에서 뜹니다.

---

## 한눈에

| 기능 | 명령 | 결과 |
|---|---|---|
| 계획 교차 검토 | `python scripts/run_loop.py review --host claude --plan PLAN.md` | `runs` + 판정 + `findings` |
| 파이프라인 실행 | `python scripts/run_pipeline.py run pipelines/code-review-and-fix.json` | 단계별 `pipeline_steps` |
| 끊긴 실행 재개 | `python scripts/run_pipeline.py resume 12` | 완료 단계는 건너뜀 |
| 화면 일괄 검사 | `python scripts/qa_batch.py --urls-file data/qa_urls.txt` | 스크린샷 + `findings` |
| 현장·사례 동기화 | `python scripts/sync_cases.py import 현장데이터.json` | `sites` · `cases` |
| 폴더 감시 | `python scripts/run_watcher.py --once` | 새 파일 알림 · 자동 동기화 |
| 채널별 초안 | `python scripts/generate_case_draft.py --case c1` | 당근·스레드·카카오맵·블로그 글 + PII 가드 |
| GitHub 감시 | `python scripts/check_github.py` | PR·실패 CI 알림 |
| DB 백업 | `python scripts/backup_db.py` | `data/backups/` (14개 보관) |
| 안전한 업그레이드 | `python scripts/upgrade_jin.py` | 백업 → pull → 검사 → 되돌리기 안내 |
| 대시보드 | `python scripts/run_dashboard.py` | `http://127.0.0.1:8787` |
| Windows 자동화 | `powershell -File scripts/start_all.ps1 -Register -At 07:30` | 매일 실행 + 백그라운드 대시보드 |
| 사용량 확인 | `python scripts/run_pipeline.py usage --check` | 오늘 호출 / 70% 상한 |

> **Claude Code / Codex 에 맡길 PC 작업**은 [docs/클로드_코덱스_작업명령.md](docs/클로드_코덱스_작업명령.md)
> 에 붙여넣기용 프롬프트로 정리했습니다. (운영부 연결, 실제 CLI 스모크 테스트, Playwright 설치,
> 작업 스케줄러, 기능 정리 감사, GitHub Actions)

## 폴더 구조

```text
woocheol/
├─ woocheol/
│  ├─ db.py              # SQLite 스키마·기록 (runs · findings · pipeline_steps · sites · cases · alerts · usage · watcher_state · backups)
│  ├─ pipeline.py        # DAG 실행 엔진 (체크포인트 · 재개 · 모델 전환 · 사용량 가드)
│  ├─ checks.py          # 사진 순서 · 개인정보 · 초안 검사
│  ├─ report.py          # 실행 보고서 (Markdown/JSON)
│  ├─ watcher.py         # 폴더 감시 (mtime·크기·SHA-256 → alerts · sync_cases · case_prep)
│  ├─ case_generator.py  # 채널별 게시 초안 + 개인정보·금지 문구 가드
│  ├─ github_sync.py     # gh CLI 로 PR·실패 워크플로 감시
│  ├─ backup.py          # SQLite 온라인 백업·복원·보관 개수 정리
│  ├─ upgrade.py         # 백업 → git pull --ff-only → 검사 → 되돌리기
│  └─ settings.py        # config/*.json 읽기·쓰기 (예산·가드·감시·저장소)
├─ config/
│  ├─ budget.json        # 하루 사용량 예산 · 상한(70%)
│  ├─ guard_rules.json   # 금지 문구 · 개인정보 차단 규칙
│  ├─ watch_dirs.json    # 감시 폴더와 할 일
│  └─ repos.json         # 감시할 GitHub 저장소
├─ pipelines/
│  ├─ code-review-and-fix.json   # 계획 → 구현 → 테스트 → 교차 검토 → 보고서
│  ├─ site-qa-check.json         # 320px · 1280px 화면 검사 → 판정
│  ├─ case-publish-prep.json     # 사진 · PII · 초안 검사 → 판정
│  ├─ github-pr-watch.json       # PR · 실패 CI 확인 → 알림 → 판정
│  └─ quota-fallback-smoke.json  # 모델 호출 없는 자동 전환 점검
├─ dashboard/
│  ├─ server.py          # 표준 라이브러리 HTTP + REST API
│  └─ index.html         # 한국어 단일 페이지 UI (다크/라이트)
├─ scripts/
│  ├─ run_loop.py        # 기존 Claudex Loop 래퍼 (review/build/inspect/doctor/status)
│  ├─ run_pipeline.py    # 파이프라인 CLI (list/show/run/resume/usage)
│  ├─ run_dashboard.py   # 대시보드 실행
│  ├─ qa_batch.py        # Playwright 일괄 화면 검사
│  ├─ sync_cases.py      # 현장·사례 JSON ↔ SQLite
│  ├─ run_watcher.py     # 폴더 감시 (--once / --interval)
│  ├─ generate_case_draft.py   # 채널별 게시 초안 (+ --require-safe)
│  ├─ check_github.py    # GitHub PR · CI 감시
│  ├─ backup_db.py       # DB 백업 · 목록 · 복원
│  ├─ upgrade_jin.py     # 백업 후 안전하게 업그레이드
│  ├─ verify_page.py     # 한 페이지 검증 (overflow · console 옵션)
│  ├─ test_alert.py      # 운영부 연결 확인용 테스트 알림
│  ├─ start_all.ps1 / stop_all.ps1   # Windows 백그라운드 · 작업 스케줄러
│  ├─ install_skills.ps1 / register_task.ps1 / run_loop.cmd
│  └─ verify_vendor.py
├─ tests/                # 모델 호출 없는 단위·통합 테스트
├─ docs/                 # 아키텍처 · 파이프라인 · 대시보드 · 운영부 연동 · 모듈 삭제 · 클로드/코덱스 명령
├─ vendor/claudex-loop/  # 업스트림 사본 (MIT, 수정 금지)
├─ data/                 # loop_runs.db · 로그 · 스크린샷 (git 제외)
└─ PLAN.example.md
```

## 준비물

- Windows 10/11
- Python **3.10+** (PATH 에 `python`)
- Git
- Claude Code CLI (`claude`) 와 Codex CLI (`codex`) — 둘 다 설치하고 로그인
- (선택) Playwright — 화면 검사를 쓸 때만 `pip install playwright && playwright install chromium`

## 5단계 빠른 시작

**1) 받기 · 스킬 설치**

```powershell
git clone https://github.com/01023978629/Jin.git C:\work\woocheol
cd C:\work\woocheol
powershell -ExecutionPolicy Bypass -File .\scripts\install_skills.ps1
```

**2) 환경 점검**

```powershell
python .\scripts\run_loop.py doctor
claude auth status
codex login status
python .\scripts\run_pipeline.py usage
```

`doctor` 는 python · git · claude · codex · node · playwright · 러너 · SQLite 를 한 번에 점검합니다.

**3) 계획 하나를 교차 검토**

```powershell
copy PLAN.example.md PLAN.md
python .\scripts\run_loop.py review --host claude --plan PLAN.md
```

**4) 파이프라인 실행 (처음엔 순서만 확인)**

```powershell
python .\scripts\run_pipeline.py run .\pipelines\code-review-and-fix.json --dry-run
python .\scripts\run_pipeline.py run .\pipelines\code-review-and-fix.json
```

**5) 대시보드**

```powershell
python .\scripts\run_dashboard.py --open
```

## 파이프라인

`pipelines/*.json` 한 파일이 작업 흐름 하나입니다. `needs` 로 순서를 정하고, 단계마다
`pipeline_steps` 에 체크포인트를 남깁니다.

```json
{
  "name": "hello",
  "max_usage_pct": 70,
  "usage_budget_daily": 50,
  "steps": [
    { "id": "greet", "type": "command", "run": ["{python}", "-c", "print('안녕하세요')"] },
    { "id": "report", "type": "python", "needs": ["greet"],
      "callable": "woocheol.report:write_pipeline_report",
      "params": { "out": "data/reports/run-{run_id}.md" } }
  ]
}
```

- 단계 유형: `command` (임의 명령) · `agent` (claude/codex CLI) · `loop` (기존 run_loop.py) · `python` (검사 함수)
- 실패 시 `retries` 만큼 재시도, `allow_failure` 로 계속, 나머지는 중단하고 `alerts` 에 남김
- 한도·사용량 오류가 나면 `fallback` 모델로 자동 전환 (Claude ↔ Codex)
- 전원이 꺼져도 `run_pipeline.py resume <run_id>` 로 완료 단계는 건너뛰고 이어서 실행
- YAML 하위 집합도 읽습니다 (복잡한 YAML 은 JSON 권장)
- 자세한 형식: [docs/파이프라인_작성.md](docs/파이프라인_작성.md)

### 사용량 70% 가드

Claude/Codex 구독 잔여량은 스크립트에 공개되지 않습니다. 대신 **하루 호출 예산**
(`usage_budget_daily`, 기본 50회)을 정하고, 오늘 호출이 `max_usage_pct`(기본 **70%**)에 닿으면
새 모델 단계를 시작하지 않습니다. 호출은 `usage` 표에 쌓이고 `alerts`(kind=`quota`)에 남습니다.

```powershell
python .\scripts\run_pipeline.py usage --check   # 상한을 넘었으면 종료 코드 1
```

## 대시보드

```powershell
python .\scripts\run_dashboard.py                 # http://127.0.0.1:8787
python .\scripts\run_dashboard.py --port 8788 --open
```

탭 다섯 개입니다.

| 탭 | 보이는 것 |
|---|---|
| 운영 홈 | 요약 카드(실행·성공률·알림·오늘 사용량 70%·현장·사례), 실행 목록 → 단계·지적 사항, 파이프라인 **실행**, 알림 **확인** |
| 현장·사례 | `sites`·`cases` 목록, **현장/사례 추가** 폼, **채널별 초안 만들기** + 가드 결과(막힘/주의)와 복사 버튼 |
| 파이프라인 로그 | 실행을 고르면 단계별 출력과 `data/pipeline_logs/...` 산출물 로그를 브라우저에서 보기 |
| GitHub·워처 | 감시 폴더 설정 확인, **워처 1회 실행/미리보기**, **GitHub 검사**, 결과 목록 |
| 설정·백업 | 하루 예산·상한 저장, **지금 백업**, 백업 목록·크기 |

- 5초 자동 새로고침, 다크/라이트 테마, 보고서 내보내기
- 자세한 API: [docs/대시보드.md](docs/대시보드.md)

## 기록(SQLite) — 운영부에서 읽기

`data\loop_runs.db` 한 파일입니다. 자세한 표와 SQL 은
[docs/운영부_연동.md](docs/운영부_연동.md) 에 있습니다.

| 표 | 한 줄이 뜻하는 것 |
|---|---|
| `runs` | 실행 한 번 (파이프라인·검토·화면 검사·동기화) |
| `pipeline_steps` | 단계별 체크포인트 (상태·시도·제공자·출력·오류) |
| `findings` | 실행에서 나온 지적 사항 |
| `sites` / `cases` | 현장 / 시공 사례 |
| `alerts` | 오류·한도·완료 알림 큐 (운영부가 표시) |
| `usage` | 모델 호출 원장 (하루 사용량) |
| `watcher_state` | 감시 폴더의 마지막 파일 상태 (크기·수정시각·SHA-256) |
| `backups` | DB·설정 백업 기록 (경로·크기·시각) |
| `meta` | 스키마 버전 |

```python
import sqlite3
conn = sqlite3.connect(r"file:C:/work/woocheol/data/loop_runs.db?mode=ro", uri=True)
conn.row_factory = sqlite3.Row
for row in conn.execute("SELECT id, kind, title FROM alerts WHERE status = 'open' ORDER BY id DESC"):
    print(row["id"], row["kind"], row["title"])
```

운영부는 **읽기만** 하세요. 쓰기는 `run_loop.py` · `run_pipeline.py` · `qa_batch.py` · `sync_cases.py` ·
`run_watcher.py` · `check_github.py` · `backup_db.py` 만 합니다.

## Playwright 화면 검사

```powershell
pip install playwright
playwright install chromium

# data\qa_urls.txt 에 한 줄에 하나씩 주소를 적고
python .\scripts\qa_batch.py --urls-file data\qa_urls.txt
python .\scripts\run_pipeline.py run .\pipelines\site-qa-check.json
```

- 모바일 **320px** · 데스크톱 **1280px** 에서 `scrollWidth <= innerWidth + 1` 확인
- 콘솔 오류·페이지 예외, 4xx/5xx 링크 확인
- 스크린샷 `data\screenshots\`, 보고서 `data\qa_report.json`, DB `findings`
- 한 페이지만: `python .\scripts\verify_page.py --url <주소> --mobile --check-overflow --console-errors --expect "문구"`

## 현장·사례 동기화

```powershell
python .\scripts\sync_cases.py import 현장데이터.json --dry-run
python .\scripts\sync_cases.py import 현장데이터.json
python .\scripts\sync_cases.py export 현장데이터-백업.json
python .\scripts\sync_cases.py stats
```

- 키(`key`) 기준 **추가·갱신만** 합니다. 파일에서 빠졌다고 지우지 않습니다.
- 잘못된 항목이 하나라도 있으면 **아무것도 쓰지 않고** 오류를 나열합니다.
- 내보낸 파일에는 현장 주소·연락처가 들어 있습니다. 공개 저장소에 커밋하지 마세요.

## 폴더 감시 — 현장사진 · 작업내역서

```powershell
python .\scripts\run_watcher.py --once            # 한 번만
python .\scripts\run_watcher.py --once --dry-run  # 무엇이 바뀌었는지만
python .\scripts\run_watcher.py --interval 300    # 5분마다 (Ctrl+C 까지)
```

감시 대상은 `config/watch_dirs.json` 입니다. 파일의 **크기·수정시각·SHA-256**을 `watcher_state`
에 남겨 두고 다음 스캔과 비교하므로, PC 가 꺼졌다 켜져도 놓친 변경을 찾아냅니다.

| action | 하는 일 |
|---|---|
| `alert` | `alerts` 에 “새 파일 / 파일 변경 / 파일 사라짐” 한 줄 |
| `sync_cases` | `sync_cases.py import` 를 실행해 `sites`·`cases` 반영 |
| `case_prep` | `pipelines/case-publish-prep.json` 을 백그라운드 실행 |

- 내용은 같고 수정시각만 바뀐 경우(복사·백업 도구)는 “내용은 같고 수정시각만 바뀜”으로 표시합니다.
- 감시 폴더가 없으면 조용히 건너뜁니다. 파일을 지우지는 않습니다.

## 채널별 게시 초안 + 가드

```powershell
python .\scripts\generate_case_draft.py --case c1
python .\scripts\generate_case_draft.py --case c1 --channels danggeun,threads
python .\scripts\generate_case_draft.py --all --out data\case_drafts
python .\scripts\generate_case_draft.py --case c1 --require-safe   # 막힌 초안이 있으면 종료 코드 1
```

| 채널 | 제목 | 본문 |
|---|---|---|
| 당근비즈니스 | **30자** (넘으면 문장 단위로 자름) | 500자 |
| 스레드 | 없음 | 500자 |
| 카카오맵 | 없음 | 300자 |
| 네이버 블로그 | 60자 | 20,000자 |

가드는 초안을 내보내기 전에 **동·호수, 전화번호, 설정한 고객 이름, 금지 문구**(기본 `1인 직접 시공`)
를 찾아 `blocked` 로 표시하고 값을 `***` 로 가립니다. “○○ 고객님” 같은 호칭은 `warn` 입니다.

```json
{
  "forbidden_phrases": ["1인 직접 시공"],
  "allowed_phrases": [],
  "person_names": [],
  "block_phone": true,
  "block_unit_number": true
}
```

고객 이름처럼 **공개하면 안 되는 값**은 `config/guard_rules.local.json` 에 적으세요 (gitignore 대상).
초안 파일(`data/case_drafts/`)에는 가리기 전 원문 일부가 남을 수 있으니 커밋하지 마세요.

## GitHub PR · CI 감시

```powershell
python .\scripts\check_github.py
python .\scripts\check_github.py --repo owner/name --json
python .\scripts\run_pipeline.py run .\pipelines\github-pr-watch.json
```

- 저장소 목록은 `config/repos.json` (코드에 저장소 이름을 박지 않았습니다).
- 열린 PR → `info`/`warning`, 실패한 워크플로(failure·timed_out·startup_failure·cancelled) → `critical`.
- 같은 PR·실행은 **열린 알림이 있으면 다시 넣지 않습니다** (확인 처리하면 다시 알립니다).
- `auto_review: true` 면 새 PR·실패 CI 가 있을 때, 오늘 사용량이 `usage_pct_cap`(기본 70%) 미만인 경우에만
  `code-review-and-fix.json` 을 한 번 띄웁니다. 기본은 꺼짐입니다.
- `gh` 가 없거나 로그인하지 않았으면 오류를 알림/보고로 남기고 종료 코드 1 로 끝납니다.

## 백업과 안전한 업그레이드

```powershell
python .\scripts\backup_db.py                     # data\backups\loop_runs-YYYYmmdd-HHMMSS.db
python .\scripts\backup_db.py --keep 30 --label pre-upgrade
python .\scripts\backup_db.py --list
python .\scripts\backup_db.py --restore data\backups\loop_runs-....db --yes

python .\scripts\upgrade_jin.py --dry-run         # 순서만 확인
python .\scripts\upgrade_jin.py                   # 백업 → pull → 검사
python .\scripts\upgrade_jin.py --auto-rollback   # 실패하면 코드·DB 자동 되돌리기
```

- 백업은 `sqlite3.Connection.backup()` 을 써서 **쓰는 중에도** 안전합니다. 무결성(`integrity_check`)까지 확인합니다.
- 보관 개수(기본 14)를 넘으면 오래된 `loop_runs-*.db` 부터 지웁니다.
- `--restore` 는 되돌리기 전에 현재 DB 를 `before-restore` 이름으로 한 번 더 백업합니다.
- `upgrade_jin.py` 는 DB·`config/` 를 백업한 뒤 `git pull --ff-only` → `verify_vendor.py` → `unittest` 를 돌립니다.
  중간에 실패하면 아무것도 더 하지 않고 되돌리는 명령을 출력합니다.

```text
git -C "<저장소>" reset --hard <이전 커밋>
python scripts/backup_db.py --restore "<업그레이드 전 백업>" --yes
```

## 매일 자동으로 돌리기 (Windows)

```powershell
# 대시보드 + 매일 07:30 파이프라인
powershell -ExecutionPolicy Bypass -File .\scripts\start_all.ps1 -Register -At 07:30 -Pipeline pipelines\site-qa-check.json

# 확인
Get-ScheduledTask -TaskName woocheol-pipeline
Start-ScheduledTask -TaskName woocheol-pipeline
python .\scripts\run_loop.py status --limit 5

# 중지·해제
powershell -ExecutionPolicy Bypass -File .\scripts\stop_all.ps1 -Unregister
```

- `start_all.ps1` 은 대시보드를 창 없이 띄우고 PID 를 `data\dashboard.pid` 에 남깁니다 (중복 실행 방지).
- 작업 스케줄러는 `StartWhenAvailable`(놓친 실행 복구) · `IgnoreNew`(중복 방지) · 4시간 제한으로 등록됩니다.
- 기존 `register_task.ps1` 은 review/build/inspect 루프용으로 그대로 쓸 수 있습니다:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\register_task.ps1 -At 07:30 -Plan PLAN.md -Agent claude -Mode review
powershell -ExecutionPolicy Bypass -File .\scripts\register_task.ps1 -Unregister
```

## 개발 명령

```powershell
python -m unittest discover -s tests -v
python .\scripts\verify_vendor.py
python .\scripts\run_pipeline.py list
python .\scripts\run_loop.py status --limit 10 --json
python .\scripts\run_loop.py status --mark-stale   # 3시간 넘게 running 인 실행 정리
```

테스트는 가짜 러너·가짜 에이전트·임시 DB 만 씁니다. 모델을 호출하지 않으므로 구독 한도를 쓰지 않습니다.
Playwright 브라우저가 없으면 브라우저 테스트만 건너뜁니다.

## 기능을 줄이고 싶을 때

일단 필요한 만큼 만들고, 써 보면서 필요 없는 기능은 **한 덩어리씩** 뺄 수 있습니다.
모듈별 삭제 순서와 확인 명령은 [docs/모듈_삭제_가이드.md](docs/모듈_삭제_가이드.md) 에 있습니다.
Claude/Codex 에 맡길 감사 프롬프트는 [docs/클로드_코덱스_작업명령.md](docs/클로드_코덱스_작업명령.md) 5절에 있습니다.

## 공개 저장소 주의

이 저장소는 **공개**입니다. 전화번호·이메일·비밀번호·API 키·고객/현장 자료를 커밋하지 마세요.

- `data/`, `현장데이터*.json`, 로그, `.env` 는 `.gitignore` 로 막혀 있습니다.
- 실행 산출물에는 계획 원문과 코드 diff 가 들어갑니다. 커밋하지 않습니다.
- `python -m unittest discover -s tests` 의 `test_no_secrets_in_public_files` 가 커밋 전에
  전화번호·이메일·키 모양의 문자열을 잡아냅니다.

## 문서

- [docs/아키텍처.md](docs/아키텍처.md) — 구조도와 데이터 흐름
- [docs/파이프라인_작성.md](docs/파이프라인_작성.md) — 파이프라인 형식·단계 유형·재개·사용량 가드
- [docs/대시보드.md](docs/대시보드.md) — 화면·REST API·보안·문제 해결
- [docs/운영부_연동.md](docs/운영부_연동.md) — 표 구조·SQL·스케줄러 설정
- [docs/모듈_삭제_가이드.md](docs/모듈_삭제_가이드.md) — 기능별 삭제 절차
- [docs/클로드_코덱스_작업명령.md](docs/클로드_코덱스_작업명령.md) — Windows PC 작업 프롬프트

## 라이선스와 출처

- 이 저장소: MIT (`LICENSE`)
- `vendor/claudex-loop/`: [chaseai-yt/claudex-loop](https://github.com/chaseai-yt/claudex-loop),
  MIT © 2026 **Chase AI**, 커밋 `53cddc4` 사본. 원본 LICENSE 와 `NOTICE.md` 를 그대로 두었습니다.
  자세한 범위는 [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).
- 사본은 직접 고치지 마세요. 업스트림을 다시 복사하고 `python scripts\verify_vendor.py --write --commit <sha>`
  로 체크섬을 갱신합니다.
