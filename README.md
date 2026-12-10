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
│  ├─ db.py              # SQLite 스키마·기록 (runs · findings · pipeline_steps · sites · cases · alerts · usage)
│  ├─ pipeline.py        # DAG 실행 엔진 (체크포인트 · 재개 · 모델 전환 · 사용량 가드)
│  ├─ checks.py          # 사진 순서 · 개인정보 · 초안 검사
│  └─ report.py          # 실행 보고서 (Markdown/JSON)
├─ pipelines/
│  ├─ code-review-and-fix.json   # 계획 → 구현 → 테스트 → 교차 검토 → 보고서
│  ├─ site-qa-check.json         # 320px · 1280px 화면 검사 → 판정
│  ├─ case-publish-prep.json     # 사진 · PII · 초안 검사 → 판정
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

- 요약 카드(실행·성공률·알림·오늘 사용량 70%·현장·사례)
- 실행 목록 → 선택하면 단계별 상태·제공자·오류·지적 사항
- 파이프라인 선택 → **실행** (백그라운드) · **오래된 실행 정리** · **보고서 내보내기**
- 알림 **확인**(ack) 처리
- 5초 자동 새로고침, 다크/라이트 테마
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
| `meta` | 스키마 버전 |

```python
import sqlite3
conn = sqlite3.connect(r"file:C:/work/woocheol/data/loop_runs.db?mode=ro", uri=True)
conn.row_factory = sqlite3.Row
for row in conn.execute("SELECT id, kind, title FROM alerts WHERE status = 'open' ORDER BY id DESC"):
    print(row["id"], row["kind"], row["title"])
```

운영부는 **읽기만** 하세요. 쓰기는 `run_loop.py` · `run_pipeline.py` · `qa_batch.py` · `sync_cases.py` 만 합니다.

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
