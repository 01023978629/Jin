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
| 사진 EXIF·GPS 정리 | `python scripts/sanitize_photos.py 현장사진` | 사본 + `runs`(sanitize) + GPS 알림 |
| 공사내역서 가져오기 | `python scripts/parse_estimate.py 작업내역서/견적서.xlsx` | `sites` · `cases` |
| 폴더 감시 | `python scripts/run_watcher.py --once` | 새 파일 알림 · 자동 동기화 |
| 채널별 초안 | `python scripts/generate_case_draft.py --case c1` | 당근·스레드·카카오맵·블로그 글 + PII 가드 |
| GitHub 감시 | `python scripts/check_github.py` | PR·실패 CI 알림 |
| DB 백업 | `python scripts/backup_db.py` | `data/backups/` (14개 보관) |
| 안전한 업그레이드 | `python scripts/upgrade_jin.py` | 백업 → pull → 검사 → 되돌리기 안내 |
| 대시보드 | `python scripts/run_dashboard.py` | `http://127.0.0.1:8787` |
| Windows 자동화 | `powershell -File scripts/start_all.ps1 -Register -At 07:30` | 매일 실행 + 백그라운드 대시보드 |
| 사용량 확인 | `python scripts/run_pipeline.py usage --check` | 오늘 호출 / 70% 상한 |
| 24시간 릴레이 | `python scripts/run_24h.py run --cycles 0` | 클로드→코덱스1→코덱스2 · 한도 시 쿨다운·자동 재개 |
| 릴레이 상태 | `python scripts/run_24h.py status` | 심장박동·작업자 쿨다운·대기 일감·승인 대기 |
| 원싸이클 7단계 | `python scripts/run_one_cycle.py --only-open` | 막힌 고리 (출처·내역서·수금·사례) |
| 사례 한 번에 묶기 | `python scripts/build_case_package.py "사례 작성/2026-11-23_○○아파트_보일러노출밸브"` | 블로그사진·전후 썸네일·9:16 쇼츠·채널별 초안 |
| 내역서·미수금 점검 | `python scripts/run_pipeline.py run pipelines/24h-autonomous-cycle.json` | 빠진 내역서·남은 돈 알림 |
| 환경 진단 | `python scripts/doctor.py` | 프로그램·설정·경로·DB·디스크 점검 + 복사할 해결 명령 |
| 내역서-수금 대사 | 대시보드 [정산·리포트] 또는 `24h-autonomous-cycle` | `data/reconcile.json` · 협력사 정산서 HTML 초안 |
| 일일 리포트 | 대시보드 [정산·리포트] → **파일로 저장** | `data/daily_digest_YYYY-MM-DD.md` (지난 24시간) |
| 카톡봇 양방향 | `POST /api/kakaobot/sync` 또는 `codex_todo.json` 동기화 단계 | 미완료 → 일감 큐, 끝난 일 → `done` (백업 후 원자적 교체) |
| 릴레이 결과 검증 | `24h-autonomous-cycle` 의 `verify` 단계 | `data/relay_verify.json` (바꾼 파일·검사·금지 패턴) |
| AS·보증 추적 | `24h-autonomous-cycle` 의 `warranty_scan` 단계 또는 [AS·보증] 탭 | `data/warranty.json` (D-30·D-7·무상점검·후기 후보) |
| 승인 게시 준비 | 대시보드 [승인 큐] → **승인분 준비** | `data/publish_packages/` · `data/publish_dispatch.json` (`ready`→`dispatched`→`posted`) |
| 알림 허브 | `24h-autonomous-cycle` 의 `alerts_collect` 단계 또는 🔔 | `data/alerts.json` · `data/alerts.log` (중복 억제·쿨다운·읽음/확인) |
| 모듈 프로필 | `python scripts/run_pipeline.py run pipelines/24h-autonomous-cycle.json --profile minimal` | 꺼진 단계는 `skipped`, 대시보드 탭 숨김 |
| PC 세팅 마법사 | `python scripts/setup_wizard.py` | `config/*.local.json` 초안 (기존 파일은 `--force` 없이는 안 건드림) |
| E2E 스모크 | `python scripts/smoke_e2e.py` | 임시 폴더에서 원싸이클→대사→보증→패키지→승인→리포트→API 한 번에 |
| 공정 단가·견적 | 대시보드 [경영·검색] → **계산** 또는 `POST /api/quotes/calc` | 자재·인건·권장 견적·마진 (`config/unit_prices.json`) |
| 현장 마진 | `GET /api/quotes` | 실수입 대비 예상 마진율 (단가표/비율 추정 구분) |
| 현장 체크리스트 | `GET/POST /api/checklists` | 공정별 필수 작업·전/중/후 사진 컷 누락 경고 |
| 고객 안내문 | `POST /api/templates/render` | 예약·시공 전·완료/보증·정산·후기 초안 (자동 발송 없음) |
| 통합 검색 | `GET /api/search?q=…` | 현장·사례·수금·보증·일감·게시·알림 한 번에 |
| 월간 경영 리포트 | `POST /api/monthly-report/generate` | `data/monthly_report_YYYY-MM.md` · `.html` |
| DB 안전 복구 | `python scripts/restore_db.py restore latest --yes` | 복구 전 현재 DB 자동 스냅샷 + 무결성 확인 |

### 5차 — 진단 · 정산 대사 · 일일 리포트

| 모듈 · 파일 | 역할 | 남는 곳 |
|---|---|---|
| `woocheol/doctor.py` · `scripts/doctor.py` | 프로그램·설정 파일·PC 경로·DB 스키마(v4, v1~v3 자동 마이그레이션)·디스크·백업 점검. 항목별 `ok`/`warn`/`fail` 과 복사할 `fix_hint` | `runs`(kind=env) |
| `woocheol/invoice_reconciler.py` | 작업내역서 금액과 수금(수금이력·payLog)을 현장·협력사로 대사 → 완납·부분입금·미입금·과입금·내역서 누락 + 위험도 | `data/reconcile.json` · `data/reports/정산_*.html` · 승인 큐(billing) |
| `woocheol/kakaobot_bridge.py` | `codex_todo.json` 미완료 → 일감 큐, 끝난 일 → `done` | `work_queue` · `codex_todo.json`(+`.bak-날짜`) |
| `woocheol/relay_supervisor.py` · `prompts/` | 역할별 프롬프트 3종, 결과 구조화 파싱(바꾼 파일·검사 통과/실패), 개인정보·금지 패턴 검사, retry/abort 판정 | `data/relay_verify.json` |
| `woocheol/daily_digest.py` | 지난 24시간 릴레이·일감·승인·막힌 현장·미수금·당근 예약·알림 리포트 | `data/daily_digest_YYYY-MM-DD.md` |

협력사 정산서는 **초안**입니다. 발송·결제는 `approval_queue` 승인 뒤에만 움직입니다.

### 6차 — AS·보증 · 승인 게시 · 알림 허브

| 모듈 · 파일 | 역할 | 남는 곳 |
|---|---|---|
| `woocheol/warranty_tracker.py` · `config/warranty.json` | 완료 현장(현장 앱 `projects`·`asLog`, 만물웹 사례, 사례 폴더)에 공정별 보증기간(방수 24개월·배관 12개월 등)을 적용. **D-30·D-7·만료**, 무상점검 시기, 직접 고객 후기 후보 | `data/warranty.json` · 원싸이클 7단계 보강 |
| `woocheol/auto_publisher.py` | `approval_queue` 에서 **`approved` 된 게시 건만** 만물웹 MD/JSON 번들·당근/카카오맵/메타/스레드 글 패키지로 준비. `ready`→`dispatched`→`posted` 이력 | `data/publish_packages/` · `data/publish_dispatch.json` |
| `woocheol/notifier.py` · `config/alerts.local.json`(선택) | 미수금 연체 · PR/CI 실패 · 릴레이 연속 실패/양쪽 한도 쿨다운 · 보증 임박 · 승인 대기 초과를 한 파일로. 같은 알림은 키로 묶어 쿨다운, 읽음/확인 지원. 웹훅 URL 은 `.local.json` 에서만 | `data/alerts.json` · `data/alerts.log` |

승인되지 않은 게시 건은 **파일조차 만들지 않습니다**(대기·거절·만료 모두). 실제 채널 발행은 사람이 합니다.

### 8·9·10차 — 견적·체크리스트·검색·월간 리포트

| 모듈 · 파일 | 역할 | 남는 곳 |
|---|---|---|
| `woocheol/quote_engine.py` · `config/unit_prices.json` | 공정별 자재·인건 단가(방수·배관·미장·단열·수전 등)로 빠른 견적. 내역서 품목과 실수입을 붙여 현장별 예상 마진율 (단가표/비율 추정 구분) | `data/quotes.json` · [경영·검색] 탭 |
| `woocheol/customer_templates.py` | 예약 확정·시공 전 안내(단수·소음·주차)·완료/보증·정산·후기 문구 초안. 개인정보·동호수 가드, `allow_contact` 로 본인 연락처만 경고로 낮춤. **자동 발송 없음** · 승인 큐(`other`) 후보만 | `data/` (파일 안 씀) · 승인 큐 |
| `woocheol/site_checklist.py` | 공정별 필수 작업과 사진 컷(전/중/후). 사진 장수를 받아 누락 컷 경고 | `data/checklists.json` |
| `woocheol/global_search.py` | 현장·사례·원싸이클·내역서·보증·일감·승인·게시·알림 통합 검색 (LIKE escape) | 응답만 |
| `woocheol/monthly_report.py` | 월 매출·수금·미수금·공정 분포·마진·홍보·릴레이·승인·보증·알림 8절 리포트 | `data/monthly_report_YYYY-MM.md` · `.html` · `.json` |
| `scripts/restore_db.py` | 백업 사전 점검(무결성·Jin 표) → 현재 DB 스냅샷 → 복구 → 재확인. `--yes` 없이는 안 함 | `data/backups/` |

월간 리포트의 마진은 내역서 품목이 있으면 단가표로, 없으면 `fallback_cost_ratio_pct`(기본 65%)로 **추정**합니다.
추정은 리포트에 `비율 추정`으로 표시됩니다.

### 7차 — 모듈 경량화 프로필 · PC 세팅 마법사 · 최종 통합 관제

| 모듈 · 파일 | 역할 |
|---|---|
| `woocheol/profile_manager.py` · `config/profiles.json` | `minimal` / `field_ops` / `marketing` / `full` 프리셋 + `config/features.local.json` 개별 토글. 꺼진 기능의 파이프라인 단계는 건너뛰고, 대시보드 탭은 숨김 |
| `scripts/setup_wizard.py` | `config/sources.local.json` · `relay.local.json` · `features.local.json` 초안을 대화형/`--non-interactive` 로 생성. 기존 파일 덮어쓰기 방지(`--force`), `--dry-run` |
| `scripts/smoke_e2e.py` | 임시 폴더 + 가상 현장으로 원싸이클→대사→보증→패키지→승인→게시 준비→알림→일일 리포트→대시보드 API 를 한 번에 검증 (모델 호출 없음) |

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
│  ├─ photo_sanitizer.py # JPEG EXIF·GPS·XMP 구간 제거 (화소 보존 확인)
│  ├─ estimate_parser.py # 공사내역서(.xlsx/.csv/.json) → 현장·사례
│  ├─ relay.py           # 24시간 3AI 릴레이 (클로드→코덱스1→코덱스2·쿨다운·체크포인트)
│  ├─ work_queue.py      # 일감 큐 (클로드가 정하고 코덱스가 집어 감)
│  ├─ approval_queue.py  # 대표 승인 큐 (병합·게시·돈)
│  ├─ one_cycle.py       # 원싸이클 7단계 판정 (카톡봇·현장앱·만물웹·사례 폴더)
│  ├─ doctor.py          # 환경 진단 (프로그램·설정·경로·DB·디스크·백업)
│  ├─ invoice_reconciler.py # 내역서-수금 대사 · 협력사 정산서 HTML 초안
│  ├─ kakaobot_bridge.py # codex_todo.json 양방향 (백업·원자적 교체·안전 중단)
│  ├─ relay_supervisor.py # 릴레이 프롬프트·구조화 파싱·금지 패턴 검사·재시도/중단
│  ├─ daily_digest.py    # 지난 24시간 일일 리포트 (Markdown/JSON)
│  ├─ billing_cycle.py   # 월초 마감 — 협력사별 빠진 내역서·미수금
│  ├─ photo_dedup.py     # 사진 중복 (SHA-256 + dHash) → photo-dups.csv
│  ├─ shorts_maker.py    # 9:16 1080x1920 쇼츠 (ffmpeg, 없으면 계획)
│  ├─ package_builder.py # 사례 폴더 한 번에 묶기 (사진·썸네일·초안)
│  ├─ publish_queue.py   # 채널 게시 큐·당근 하루 5건·코덱스 할 일
│  ├─ warranty_tracker.py # AS·보증기간·D-30/D-7·무상점검·후기 후보
│  ├─ auto_publisher.py  # 승인된 게시만 채널 패키지 (ready→dispatched→posted)
│  ├─ notifier.py        # 알림 허브 (미수금·CI·릴레이·보증·승인 대기, 중복 억제)
│  ├─ profile_manager.py # 모듈 프로필·기능 토글·탭/단계 숨김
│  ├─ quote_engine.py    # 공정 단가·빠른 견적·현장 마진
│  ├─ customer_templates.py # 예약·시공 전·완료/보증·정산·후기 안내문 (발송 없음)
│  ├─ site_checklist.py  # 공정별 필수 작업·사진 컷 체크리스트
│  ├─ global_search.py   # 현장·사례·수금·보증·일감·게시·알림 통합 검색
│  ├─ monthly_report.py  # 월간 경영 리포트 (MD·HTML·JSON)
│  └─ settings.py        # config/*.json 읽기·쓰기 (예산·가드·감시·저장소)
├─ config/
│  ├─ budget.json        # 하루 사용량 예산 · 상한(70%)
│  ├─ profiles.json      # 모듈 프로필 프리셋 (minimal·field_ops·marketing·full)
│  ├─ warranty.json      # 공정별 보증 개월 수 · 알림 창
│  ├─ unit_prices.json   # 공정별 자재비·인건비·기본 마진
│  ├─ guard_rules.json   # 금지 문구 · 개인정보 차단 규칙
│  ├─ watch_dirs.json    # 감시 폴더와 할 일
│  └─ repos.json         # 감시할 GitHub 저장소
├─ pipelines/
│  ├─ code-review-and-fix.json   # 계획 → 구현 → 테스트 → 교차 검토 → 보고서
│  ├─ site-qa-check.json         # 320px · 1280px 화면 검사 → 판정
│  ├─ case-publish-prep.json     # 사진 · PII · 초안 검사 → 판정
│  ├─ github-pr-watch.json       # PR · 실패 CI 확인 → 알림 → 판정
│  └─ quota-fallback-smoke.json  # 모델 호출 없는 자동 전환 점검
├─ prompts/              # 역할별 릴레이 프롬프트 (계획·실행·검토)
│  ├─ claude_planner.md
│  ├─ codex_worker.md
│  └─ codex_reviewer.md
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
│  ├─ sanitize_photos.py # 사진 EXIF·GPS 정리 (사본 / --inplace)
│  ├─ parse_estimate.py  # 공사내역서 읽기 → 현장·사례
│  ├─ verify_page.py     # 한 페이지 검증 (overflow · console 옵션)
│  ├─ test_alert.py      # 운영부 연결 확인용 테스트 알림
│  ├─ doctor.py          # 환경 진단 CLI (--json · --fix-hints)
│  ├─ setup_wizard.py    # PC 세팅 마법사 (config/*.local.json 초안)
│  ├─ smoke_e2e.py       # 원클릭 E2E 스모크 (임시 폴더, 모델 호출 없음)
│  ├─ restore_db.py      # DB 안전 복구 (스냅샷 먼저 · --yes 확인)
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

탭은 프로필에 따라 달라집니다(기본 `full` 은 열세 개).

| 탭 | 보이는 것 |
|---|---|
| 운영 홈 | 요약 카드(실행·성공률·알림·오늘 사용량 70%·현장·사례), 실행 목록 → 단계·지적 사항, 파이프라인 **실행**, 알림 **확인** |
| 현장·사례 | `sites`·`cases` 목록, **현장/사례 추가** 폼, **채널별 초안 만들기** + 가드 결과(막힘/주의)와 복사 버튼 |
| 사진·내역서 | 사진 폴더 **EXIF·GPS 정리**(미리보기·하위 폴더·APPn 전부), **공사내역서 읽기**(.xlsx/.csv/.json → 미리보기/반영, 품목 표) |
| 파이프라인 로그 | 실행을 고르면 단계별 출력과 `data/pipeline_logs/...` 산출물 로그를 브라우저에서 보기 |
| GitHub·워처 | 감시 폴더 설정 확인, **워처 1회 실행/미리보기**, **GitHub 검사**, 결과 목록 |
| 설정·백업 | 하루 예산·상한 저장, **지금 백업**, 백업 목록·크기 |
| AS·보증 | 보증 카드(현장·만료 임박·보증 끝남·무상점검·후기 후보), 현장별 보증 표, **보증 다시 계산** |
| 승인 큐 | 게시 큐 아래 **승인분 준비** — approved 만 만물웹 번들·채널 글 패키지로 (나머지는 만들지 않음) |
| 모듈 설정 | [설정·백업] 안에서 프로필 전환·기능별 사용 토글. 꺼진 탭은 자동으로 숨겨짐 |
| 경영·검색 | 통합 검색 · 빠른 견적 · 현장별 마진 · 공정별 체크리스트(사진 컷 경고) · 고객 안내문 초안(복사/승인 후보) · 월간 리포트(보기/파일 저장) |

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
`run_watcher.py` · `check_github.py` · `backup_db.py` · `sanitize_photos.py` · `parse_estimate.py` 만 합니다.
`runs.kind` 는 `pipeline` `review` `build` `inspect` `check` `verify` `qa` `sync` `sanitize` `estimate` 등입니다.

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

## 사진 EXIF · GPS 정리

현장사진에는 찍은 위치(GPS)·기기 이름·촬영 시각이 EXIF 로 들어 있습니다. 게시하기 전에
**화소는 그대로 두고 메타데이터 구간만** 떼어 낸 사본을 만듭니다.

```powershell
python .\scripts\sanitize_photos.py 현장사진                    # 사본 → 현장사진_clean\
python .\scripts\sanitize_photos.py 현장사진 --dry-run          # 무엇이 지워질지만
python .\scripts\sanitize_photos.py 현장사진 --out-dir data\사진_정리 --json
python .\scripts\sanitize_photos.py 현장사진 --inplace          # 원본 덮어쓰기 (되돌릴 수 없음)
```

- JPEG 구간(SOI · APPn · DQT · SOF · SOS+압축 데이터 · EOI)을 직접 읽어 **APP1(EXIF·XMP) ·
  APP13(IPTC) · COM(주석)** 을 지웁니다. `--strip all` 이면 APP0~APP15 + COM 까지 지웁니다
  (색 프로파일이 빠져 일부 뷰어에서 색이 달라 보일 수 있습니다).
- 지운 뒤 **다시 파싱해 남은 구간이 원본과 바이트 단위로 같은지** 확인한 다음에만 씁니다.
  본문 화소 데이터는 그대로입니다.
- EOI 뒤에 붙은 **내장 JPEG**(삼성·구글 모션포토)도 그 안의 메타데이터만 한 번 더 정리합니다.
  정리 전 사진은 꼬리 이미지에 GPS 가 남아 있을 수 있으니, 이 처리가 중요합니다.
  화소는 그대로지만 모션포토 재생은 안 될 수 있습니다. JPEG 이 아닌 꼬리(동영상 등)는 건드리지 않습니다.
- 원본은 기본적으로 그대로 둡니다. `--inplace` 는 원본을 덮어쓰므로 먼저 사본을 떠 두세요.
- `runs`(kind=`sanitize`)에 폴더 한 번 = 한 줄, GPS 위치 태그를 찾으면 `alerts`(severity=`warning`)에
  남깁니다. **GPS 좌표 값 자체는 저장하지 않습니다.**
- 출력 폴더(`현장사진_clean/`)는 `.gitignore` 로 막혀 있습니다.

## 공사내역서 · 견적서 가져오기

`.xlsx` · `.csv` · `.json` 내역서에서 **현장명 · 날짜 · 품목(품명·규격·수량·단가·금액) · 합계**를
읽어 `sites` · `cases` 에 넣습니다. xlsx 는 `zipfile` + `xml.etree.ElementTree` 로 직접 읽어
외부 패키지가 필요 없습니다 (공유 문자열·날짜 서식 포함).

```powershell
python .\scripts\parse_estimate.py 작업내역서\견적서.xlsx --dry-run
python .\scripts\parse_estimate.py 작업내역서\견적서.xlsx
python .\scripts\parse_estimate.py 내역.csv --sheet 1 --json
python .\scripts\parse_estimate.py 내역.json --site-key s1 --case-key c1
```

- 현장명·품목 표를 못 찾으면 `warnings` 에 이유를 남기고, 합계가 없으면 품목 금액을 더합니다.
  합계와 품목 합이 다르면 알려 줍니다.
- 키는 이름에서 만들어 **추가·갱신만** 합니다 (같은 파일을 다시 넣어도 중복이 생기지 않음).
  `--site-key` · `--case-key` 로 직접 지정할 수 있습니다.
- CSV 는 `utf-8-sig` → `cp949` 순서로 읽어 Windows 한글 엑셀 저장본도 처리합니다.
- `runs`(kind=`estimate`)에 한 줄, 사례 `data` 에 품목·합계 JSON, `notes` 에 "내역 N건 · 합계 …원"만
  남깁니다. 원본 절대 경로·고객 연락처는 저장하지 않습니다.
- 대시보드 **사진·내역서** 탭에서 폴더/파일 경로를 적고 미리보기 → 반영할 수 있습니다.
  대시보드는 저장소 폴더 밖의 경로를 거절합니다.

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
GitHub Actions(`.github/workflows/tests.yml`)가 push·PR 마다 Windows·Linux, Python 3.10·3.12 로 같은 테스트와 스모크(`scripts/smoke_e2e.py`)를 돌립니다.
Playwright 브라우저가 없으면 브라우저 테스트만 건너뜁니다.

## 기능을 줄이고 싶을 때

일단 필요한 만큼 만들고, 써 보면서 필요 없는 기능은 **한 덩어리씩** 뺄 수 있습니다.
모듈별 삭제 순서와 확인 명령은 [docs/모듈_삭제_가이드.md](docs/모듈_삭제_가이드.md) 에 있습니다.
Claude/Codex 에 맡길 감사 프롬프트는 [docs/클로드_코덱스_작업명령.md](docs/클로드_코덱스_작업명령.md) 5절에 있습니다.

지우기 전에 **프로필로 먼저 꺼 보세요.** `config/features.local.json` 에
`{"profile": "field_ops"}` 처럼 적거나 대시보드 [모듈 설정] 에서 토글하면,
파이프라인은 꺼진 단계를 건너뛰고 탭은 숨깁니다. 정말 필요 없을 때만 모듈을 지웁니다.

## 공개 저장소 주의

이 저장소는 **공개**입니다. 전화번호·이메일·비밀번호·API 키·고객/현장 자료를 커밋하지 마세요.

- `data/`, `현장데이터*.json`, `현장사진_clean/`, 로그, `.env` 는 `.gitignore` 로 막혀 있습니다.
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
