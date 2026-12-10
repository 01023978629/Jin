# woocheol

**운영부에 얹는 가장 가벼운 Claudex Loop.**
Claude Code와 Codex가 서로의 계획과 코드를 검토하는 작업 흐름(Claudex Loop)을,
지금 쓰는 Windows 운영부(Python · SQLite · Playwright · 작업 스케줄러) 위에서 그대로 돌립니다.

- 새 런타임 없음 — 파이썬 표준 라이브러리만 씁니다. `pip install` 할 것이 없습니다.
- 새 대시보드 없음 — 실행 이력은 `data/loop_runs.db` 한 파일에 쌓이고, 운영부가 그대로 읽습니다.
- Node-RED 없음, Stepwise 없음 — 이유는 아래에 적었습니다.

---

## 왜 이 구성인가

| 도구 | 판단 | 이유 |
|---|---|---|
| 기존 운영부 UI · Python · SQLite · Playwright · 작업 스케줄러 | **유지** | 이미 현장·내역서·일정·자동화가 이 위에서 돌고 있습니다. 새로 얹는 것은 파일 몇 개와 표 두 개뿐입니다. |
| **Claudex Loop** | **채택** | 계획을 먼저 교차 검토하고, 구현 뒤에는 다른 모델이 코드를 다시 봅니다. MIT 라이선스, 파이썬 3.10+ 표준 라이브러리만 사용. |
| Node-RED | 제외 | 이미 `cycles.py` 가 자동화를 돌리고 있어 흐름 편집기와 역할이 겹칩니다. Node 런타임을 하나 더 설치·관리해야 합니다. |
| Stepwise | 제외 | 재가동·이력 관리는 이 저장소의 SQLite 기록(`runs`·`findings`)이 같은 일을 합니다. Windows에서는 WSL 없이 바로 돌지 않습니다. |

도구 자체는 무료지만, 루프를 돌릴 때마다 **Claude Code / Codex 구독 한도(또는 API 비용)가 소모**됩니다.
검토는 읽기 전용으로 실행되고, 빌드만 파일을 고칩니다.

## 폴더 구조

```text
woocheol/
├─ scripts/
│  ├─ run_loop.py          # 러너 실행 + SQLite 기록 (운영부가 부르는 진입점)
│  ├─ run_loop.cmd         # 작업 스케줄러에서 부르기 쉬운 껍데기
│  ├─ install_skills.ps1   # Claude Code / Codex 스킬 설치
│  ├─ register_task.ps1    # 작업 스케줄러 등록·해제
│  ├─ verify_page.py       # Playwright 화면 검증 훅
│  └─ verify_vendor.py     # vendored 사본 체크섬 검사
├─ woocheol/db.py          # SQLite 스키마와 기록 함수
├─ tests/                  # 단위 테스트 (모델 호출 없음)
├─ vendor/claudex-loop/    # 원본 사본 (MIT, 수정 금지) — LICENSE·NOTICE·UPSTREAM·CHECKSUMS
├─ docs/운영부_연동.md      # 표 구조, SQL 예시, 스케줄러 설정
├─ data/                   # loop_runs.db · artifacts · screenshots (git 제외)
└─ PLAN.example.md         # 계획서 예시
```

## 준비물

- Windows 10/11
- Python **3.10+** (PATH 에 `python`)
- Git
- Claude Code CLI (`claude`) 와 Codex CLI (`codex`) — 둘 다 설치하고 로그인
- (선택) Playwright — 화면 검증 훅을 쓸 때만 `pip install playwright && playwright install chromium`

## 3단계 빠른 시작

**1) 스킬 설치** — 사본을 사용자 홈의 스킬 폴더로 복사합니다.

```powershell
git clone https://github.com/01023978629/Jin.git C:\work\woocheol
cd C:\work\woocheol
powershell -ExecutionPolicy Bypass -File .\scripts\install_skills.ps1
```

**2) CLI 로그인 확인**

```powershell
python .\scripts\run_loop.py doctor
claude auth status
codex login status
```

`doctor` 는 python · git · claude · codex · node · playwright · 러너 · SQLite 를 한 번에 점검하고
결과를 `runs`(kind=`env`)에 남깁니다. 필수 항목이 빠지면 종료 코드 1로 알려 줍니다.

**3) 계획 하나를 교차 검토**

```powershell
copy PLAN.example.md PLAN.md
python .\scripts\run_loop.py review --host claude --plan PLAN.md
```

성공하면 `data\loop_runs.db` 에 실행 한 줄과 판정(`APPROVED` / `REVISE` / `BLOCKED`)이 남습니다.
`REVISE` 는 실패가 아니라 "고칠 것이 있다"는 뜻이고, 지적 사항은 `findings` 표에 들어갑니다.

## 매일 자동으로 돌리기

작업 스케줄러에 등록합니다. (관리자 권한 불필요, 현재 사용자로 등록)

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\register_task.ps1 -At 07:30 -Plan PLAN.md -Agent claude -Mode review
powershell -ExecutionPolicy Bypass -File .\scripts\register_task.ps1 -Unregister
```

`schtasks` 로 직접 등록하려면:

```bat
schtasks /Create /TN "woocheol-loop-review" /SC DAILY /ST 07:30 ^
  /TR "cmd /c \"C:\work\woocheol\scripts\run_loop.cmd review --host claude --plan PLAN.md\""
```

스케줄러가 창을 닫거나 PC 가 꺼져 끝을 못 남긴 실행은 `running` 으로 남습니다. 정리:

```powershell
python .\scripts\run_loop.py status --mark-stale
```

## 명령

`run_loop.py` 가 정의하지 않은 옵션은 전부 원본 러너에 그대로 전달됩니다.

| 명령 | 하는 일 |
|---|---|
| `doctor` | 환경 점검 (python·git·claude·codex·playwright·러너·DB) |
| `review --host claude --plan PLAN.md` | 계획을 반대쪽 모델이 검토 (`host=codex` 면 Claude 가 검토) |
| `build --host claude --plan PLAN.md --approval <result.json> --proof "python -m unittest"` | 승인된 계획을 구현 |
| `inspect --host claude --plan PLAN.md --base <커밋>` | 구현 결과를 반대쪽 모델이 새 세션에서 검사 |
| `check ... --approval <result.json>` | 계획 해시가 승인본과 같은지 확인 |
| `roles --host claude` | 역할 배분만 출력 |
| `status [--limit 10] [--json]` | 최근 실행 이력 |

자주 쓰는 형태:

```powershell
# 검토 → (수정) → 승인본으로 빌드
python .\scripts\run_loop.py review  --host claude --plan PLAN.md
python .\scripts\run_loop.py build   --host claude --plan PLAN.md `
  --approval data\artifacts\20261210-073000-review\claudex-xxxx\result.json `
  --proof "python -m unittest discover -s tests"

# 다른 저장소를 검토할 때
python .\scripts\run_loop.py review --host codex --repo C:\work\manmool --plan docs\PLAN.md

# 운영부에서 상태만 볼 때
python .\scripts\run_loop.py status --limit 5 --json
```

- `--artifacts` 를 주지 않으면 산출물은 `data\artifacts\` 에 쌓입니다.
  대상 저장소가 이 저장소 자신이면 체크아웃을 더럽히지 않도록 임시 폴더를 씁니다.
- `--model`, `--effort` 등 러너 옵션은 그대로 넘어갑니다. 지정하지 않으면 각 CLI 설정을 씁니다.
- 검토는 읽기 전용(Codex `-s read-only`, Claude `Read,Glob,Grep`)이고, 빌드만 파일을 고칩니다.

## 기록(SQLite) — 운영부에서 읽기

`data\loop_runs.db` 한 파일입니다. 스키마는 `woocheol/db.py` 에 있고, 자세한 표와 SQL 은
[docs/운영부_연동.md](docs/운영부_연동.md) 에 정리했습니다.

```python
# 운영부 코드에서
import sqlite3
conn = sqlite3.connect(r"C:\work\woocheol\data\loop_runs.db")
conn.row_factory = sqlite3.Row
for row in conn.execute("SELECT id, kind, status, verdict, started_at FROM runs "
                        "ORDER BY id DESC LIMIT 20"):
    print(row["id"], row["kind"], row["status"], row["verdict"])
```

| 표 | 한 줄이 뜻하는 것 |
|---|---|
| `runs` | 실행 한 번 (종류, 상태, 판정, 소요 시간, 오류, 산출물 경로) |
| `findings` | 그 실행에서 나온 지적 사항 (심각도, 파일, 근거, 고치는 법) |
| `meta` | 스키마 버전 |

운영부는 **읽기만** 하세요. 쓰기는 `run_loop.py` · `verify_page.py` 만 합니다.

## Playwright 화면 검증 훅

```powershell
python .\scripts\verify_page.py --url https://example.com --expect "로그인"
python .\scripts\verify_page.py --url https://example.com --selector "main h1" --shot-dir data\screenshots
```

페이지가 뜨고 문구/요소가 보이면 0, 아니면 1, playwright 가 없으면 3 으로 끝납니다.
결과와 스크린샷 경로는 `runs`(kind=`verify`)에 남습니다.

## 테스트

```powershell
python -m unittest discover -s tests -v
python .\scripts\verify_vendor.py
```

테스트는 가짜 러너와 임시 저장소만 씁니다. 모델을 호출하지 않으므로 구독 한도를 쓰지 않습니다.
GitHub Actions 로 돌리려면 `.github/workflows/tests.yml` 을 추가하면 됩니다
(Windows·Linux, Python 3.10·3.12 에서 같은 테스트를 돌리는 워크플로).

## 공개 저장소 주의

이 저장소는 **공개**입니다. 전화번호·이메일·비밀번호·API 키·고객/현장 자료를 커밋하지 마세요.

- `data/*.db`, `data/artifacts/`, `data/screenshots/`, 로그, `.env` 는 `.gitignore` 로 막혀 있습니다.
- 실행 산출물에는 계획 원문과 코드 diff 가 들어갑니다. 커밋하지 않습니다.
- `python -m unittest discover -s tests` 의 `test_no_secrets_in_public_files` 가 커밋 전에
  전화번호·이메일·키 모양의 문자열을 잡아냅니다.

## 라이선스와 출처

- 이 저장소: MIT (`LICENSE`)
- `vendor/claudex-loop/`: [chaseai-yt/claudex-loop](https://github.com/chaseai-yt/claudex-loop),
  MIT © 2026 **Chase AI**, 커밋 `53cddc4` 사본. 원본 LICENSE 와 `NOTICE.md` 를 그대로 두었습니다.
  자세한 범위는 [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).
- 사본은 직접 고치지 마세요. 업스트림을 다시 복사하고 `python scripts\verify_vendor.py --write --commit <sha>`
  로 체크섬을 갱신합니다.
