# LIVE 데이터 연결 — 구조와 갱신 방법

Jin 화면은 `data/live-state.json` 한 파일만 읽고, 그 파일은 `scripts/` 의 두 스크립트가 깃허브에서 모아 만듭니다.
Jin 은 AI 팀 운영만 봅니다. 일정 · 날씨 · 장부 · 게시기록 · 홍보는 만물 현장 앱과 카톡봇이 맡으므로 모으지 않습니다(2026-12-13).

```
깃허브 · 카톡봇 상태 ──collect_live_sources.py──▶ sources/ ──build_live_state.py──▶ LIVE 상태 ──▶ app.js
(PR · 검사 · 커밋 · 켜짐/꺼짐)                  (원천, 커밋 금지)  (가리기·검사·요약)
```

LIVE 상태 파일은 두 개입니다.

| 파일 | 누가 만드나 | Git |
|---|---|---|
| `data/live-state.json` | 저장소에 커밋하는 공개본 (깃허브만, 카톡봇 상태 없음) | 커밋 |
| `data/live-state.local.json` | PC 의 `server.py` 동기화 (깃허브 + 카톡봇 상태) | 제외 |

`server.py` 는 `data/live-state.local.json` 이 있으면 `/data/live-state.json` 주소로 그 파일을 내보냅니다. 화면 코드는 그대로입니다.
GitHub Pages 처럼 서버가 없는 곳은 커밋된 공개본을 읽습니다.

## 1. 화면이 데이터를 고르는 순서 (`data/boot.js`)

1. `localStorage['manmul-jin.mode']` 를 봅니다. 값이 없으면 **LIVE**.
2. LIVE면 `data/live-state.json` 을 `fetch` (5초 제한, 캐시 없이).
3. 성공하면 `window.MOCK_STATE` 를 LIVE 상태로 바꾸고 `app.js` 를 읽습니다. 상단 배지가 `LIVE · 12/12 14:22` 로 바뀝니다.
4. 실패하면(예: `file://` 로 열었거나 파일이 없음) **DEMO**로 내려갑니다. 배지는 `DEMO`, 설정 탭에 실패 이유가 보입니다.
5. 설정 탭 → **데이터 모드**에서 `LIVE 데이터 / 데모 데이터` 를 누르면 모드를 저장하고 새로고침합니다.
   `지금 새로고침` 은 페이지를 새로 열지 않고 `data/live-state.json` 만 다시 읽습니다.

저장(localStorage)은 **모드별로 키가 따로**입니다. 데모에서 만진 승인·설정이 LIVE 화면을 덮지 않고, LIVE로 갔다 와도 데모 저장이 사라지지 않습니다.

| 키 | 무엇을 담나 | 되돌리기 |
|---|---|---|
| `manmul-jin.mode` | 마지막으로 고른 모드(`live` / `demo`). 없으면 LIVE | 설정 → 데이터 모드 |
| `manmul-jin.v5.live` | LIVE 화면에서 만진 승인 · 설정 · 보고 있던 탭/날짜 | 설정 → **LIVE 값으로 되돌리기** |
| `manmul-jin.v5.demo` | DEMO 화면에서 만진 같은 것들 (LIVE와 무관) | 설정 → **데모 초기화** |

* 저장값은 `{ v: 6, mode, state, ui }` 한 덩어리입니다. 읽을 때 `v` 가 6이 아니거나 `mode` 가 지금 모드와 다르면 쓰지 않습니다(안전장치). 키 이름에도 모드가 들어 있어 둘이 섞이지 않습니다.
* 12/13 에 `v` 를 5에서 6으로 올렸습니다. 현장 · 홍보 기능을 빼면서 예전 저장값(체크리스트 · 금지 문구 · 미리보기 상태)이 남지 않게 한 번 버립니다.
* `data/boot.js` 가 모드를 확정한 뒤 `window.JIN_STORAGE_KEY` 로 그 모드의 키를 넘기고, `app.js` 는 그 키로 읽고 씁니다.
* 예전 통합 키 `manmul-jin.v5` 가 남아 있으면, **같은 모드일 때 한 번만** 새 키로 옮겨 옵니다. 옮긴 키는 지우지 않습니다(다른 모드 값이 들어 있을 수 있어서).
* DEMO → LIVE → DEMO 로 오가도 각자의 승인·설정이 그대로 남습니다.

## 2. 갱신 (PC 또는 백엔드)

```bash
python scripts/collect_live_sources.py --out sources          # 1) 원천 수집 (gh 로 읽기만)
python scripts/build_live_state.py --sources sources          # 2) data/live-state.json 생성 (기본 = 공개본 · 제목 가림)
python scripts/build_live_state.py --sources sources --local  # 이 PC 화면용 (live-state.local.json · 제목 그대로)
python scripts/build_live_state.py --check                    # 3) 개인정보 검사만
```

화면의 **`↻ 지금 동기화`** 버튼은 `server.py` 가 위 1·2번을 실행해 `data/live-state.local.json` 에 씁니다(`POST /api/sync`).
커밋된 `data/live-state.json` 은 건드리지 않으므로 PC 에서 `git pull` 이 막히지 않습니다.
수집이 길어도 화면은 멈추지 않고 `/api/health` 의 `syncing` 을 지켜보다가 결과를 받습니다.
원천이 하나도 없거나 빌드가 실패하면 **기존 파일을 지우지 않고** 그대로 두고 이유만 로그에 남깁니다.

* `collect_live_sources.py` 는 `gh pr list` · `gh api` 만 부릅니다. Jin · manmool · hyeonjang · mm-kakaobot 저장소의 PR(검사 상태 `statusCheckRollup` 포함)과 Jin 커밋을 `sources/github.json` 에, 수집 시각을 `sources/meta.json` 에 둡니다.
  윈도우에서는 `gh` 출력을 UTF-8 로 읽고 창을 띄우지 않습니다. 깃허브를 하나도 못 읽으면 지난 `github.json` 을 그대로 둡니다.
* 카톡봇 상태는 `scripts/kakaobot_status.py` 가 `문서\mm-kakaobot\data\status.json` · `pause.json` 을 읽어 `sources/kakaobot.json` 에 둡니다.
  켜짐 · 멈춤 중 · 꺼짐, 방 개수와 읽기 오류 난 방 개수, 사진 작업 대기 · 실패 건수만 씁니다. **방 이름 · 보낸 사람 · 오류 글은 쓰지 않습니다.**
  폴더가 다른 곳에 있으면 환경변수 `JIN_KAKAOBOT_DIR` 을 씁니다. 저장소 공개본을 손으로 만들 때는 `--skip kakaobot` 을 줍니다.
* 한 저장소를 읽지 못해도 나머지는 계속 모읍니다(그 저장소만 지난 값을 둡니다). 그 결과 PR 카드가 크게 줄면 서버가 기존 파일을 지킵니다(`source_gap`).
* `mm-kakaobot` 은 비공개 저장소입니다. **기본값이 안전한 쪽**입니다 — `build_live_state.py` 를 그냥 돌리면 공개 저장소에 올릴 파일로 보고
  그 저장소 PR 제목을 '비공개 저장소 PR' 로, 작업 브랜치 이름(`headRefName`)은 'private-branch' 로 가립니다(`--public` 을 붙여도 같습니다).
  이 PC 화면에서만 쓰는 `data/live-state.local.json` 만 `--local` 로 제목 · 브랜치 이름까지 그대로 만들며, 서버의 동기화(`/api/sync`)도 `--local` 로 부릅니다.
* `git push` 는 `data/live-state.json` 만 하면 됩니다. `sources/` 는 `.gitignore` 에 있습니다.

### 손으로 넣는 원천 (선택)

| 파일 | 언제 |
|---|---|
| `sources/.live-deny.txt` | PR 제목 · 커밋 메시지에서 가리고 싶은 이름 목록(한 줄에 하나). 커밋하지 않습니다. |

## 3. 무엇이 '실제'이고 무엇이 '설정'인가

| 화면 | 값의 출처 |
|---|---|
| PR 카드 · 검사 상태 · 변경 줄 수 | 깃허브 PR(열린 PR 은 진행 중, 7일 안에 병합된 PR 은 완료) |
| 루프 태스크 · 팀별 '오늘 처리 N건' · 7일 이력 | 그날 병합된 PR 과 Jin 커밋 수 |
| 카톡봇 켜짐 · 방 오류 개수 | 이 PC 카톡봇의 `status.json` (설정 → 연결 → PC, PC 진단) · 공개본에는 없음 |
| 계정 사용량 | 이 PC 의 코덱스 세션 기록과 T3 Code 캐시 (아래 '계정 사용량', 로컬 서버에서만) |
| 시간표 · 70% 교대 기준 · 자율 권한 | Jin 설정값(사람이 정한 규칙) |
| 승인함 | 대표님이 화면에서 올리고 결정한 건 (LIVE 파일은 비어 있게 만듭니다) |

## 4. 개인정보 규칙 (공개 저장소)

`data/live-state.json` 은 공개 저장소에 올라갑니다. 그래서 변환기가 마지막에 검사를 돌리고, 걸리면 **파일을 쓰지 않고 멈춥니다**.

* 동·호수와 주소 꼴 번호 → `○○동 ○○호` 로 치환
* 고객·거래처 이름 → `○○` (Git 이 무시하는 `sources/.live-deny.txt` 에서만 읽고, 저장소에는 이름을 두지 않습니다)
* 도로명 주소(`○○로 12`), 이메일, 단지명과 날짜가 함께 있는 표현도 검사합니다
* 걸리면 종류와 개수만 출력합니다 — 찾은 값 자체는 로그에 다시 적지 않습니다
* 연락처는 대표 번호 하나만 허용
* 토큰·API 키 패턴이 보이면 중단
* 금액·계좌는 원천에서 읽지 않습니다

## 5. 스키마 (mock-state.js 와 동일 + 확장)

키: `schema`, `demoDate`, `weekStart`, `live`, `profile`, `teams`, `loopSteps`, `loops`, `queue`, `shifts`, `shiftPlan`, `handoffs`, `approvals`, `outputs`, `settings`.
12/13 에 `today`, `checklist`, `cases`, `channels`, `sites` 를 뺐습니다.

```jsonc
{
  "live": {                       // 상단 배지 · 설정 카드가 읽는 동기화 정보
    "mode": "live",
    "generatedAt": "2026-12-13T19:28+09:00",
    "generatedLabel": "12/13 19:28",
    "sources": [{ "id": "github", "label": "깃허브", "detail": "PR 3건 · 열린 PR 1건 · Jin 커밋 30건", "at": "19:28" }],
    "notes": ["Jin 은 AI 팀 운영만 봅니다. ..."],
    "collector": { "collectedAt": "...", "days": 14 }
  },
  "teams": [{ "id": "lead", "name": "총괄 팀장", "who": "클로드", "count": 1, "usage": 11, "history": [0,0,1,0,0,2,1] }],
  "outputs": [{ "id": "pr-jin-3", "type": "pr", "status": "working", "repo": "Jin", "prNumber": 3,
                "url": "https://github.com/...", "pr": { "files": 6, "add": 120, "del": 8, "checks": [{ "name": "...", "ok": true }] } }],
  "settings": { "connections": [{ "id": "github", "group": "자료" }], "autonomy": [{ "id": "order" }, { "id": "merge" }] }
}
```

`settings.budget` 은 넣지 않습니다. 없으면 화면은 팀 평균 사용률을 대신 보여 줍니다.
검사 상태 `ok` 는 `true`(통과) · `false`(실패) · `null`(아직 도는 중)입니다.

## 6. 확인

```bash
python scripts/build_live_state.py --check                     # 개인정보 검사
python -m unittest discover -s tests                           # 단위 + API 통합 (외부 호출 없음)
```

## 7. 로컬 백엔드 (`server.py`)

```bash
python3 server.py --port 8765 --open     # macOS · Linux
start_jin.bat                            # Windows
```

| 파일 | 누가 쓰나 | Git |
| --- | --- | --- |
| `data/live-state.json` | `build_live_state.py` 를 손으로 돌린 공개본 | 커밋 |
| `data/live-state.local.json` | `server.py` 동기화 (버튼 · 24시 스케줄) — 있으면 이 파일을 내보냄 | 제외 |
| `data/runtime-state.json` | `server.py` — 지시 큐 · 승인 결정 · 설정 | 제외 |
| `data/command-queue.json` | `server.py` — 대표님 작업 지시 원장 | 제외 |
| `data/server-logs.json` | `server.py` — 실행 로그 (화면 드로어) | 제외 |

* 서버는 `index.html` 을 내보낼 때 `<meta name="jin-backend" content="local-backend">` 를 넣습니다.
  화면은 이 표시가 있을 때만 `/api/health` 를 확인하고, GitHub Pages 처럼 백엔드가 없는 곳에서는
  404 요청 없이 곧바로 **정적 미리보기**(localStorage)로 갑니다.
* **`sources/` 는 서버가 절대 내보내지 않습니다.** 정적 파일 경로에 `..` 가 있거나 숨김 파일이어도 403/404 입니다.
* 서버는 기본 `127.0.0.1` 에만 엽니다. 같은 네트워크에 열려면 `--host 0.0.0.0` 을 직접 주세요.
  그때는 `sources/` 가 막혀 있어도 런타임 파일에 지시·설정이 담기므로, 신뢰하는 네트워크에서만 쓰세요.

## 계정 사용량

로컬 서버의 **계정 사용량**에서 코덱스 1·2·3과 클로드 계정의 사용률, 기록 시각, 초기화 시각을 봅니다. 코덱스는 기본적으로 5분마다 실시간으로 확인합니다. **새로 확인**을 누르면 바로 다시 묻습니다. 실시간 응답을 기다리는 동안 세션 기록을 표시하면 **기록 기준 · 확인 중**이라고 적습니다.

코덱스는 `~/.codex`, `~/.codex-2`, `~/.codex-3`에서 각각 `auth.json`이 마지막으로 갱신된 시각부터의 기록만 사용합니다. 로그인 파일을 갱신하면 같은 계정이어도 새 기록이나 실시간 응답이 올 때까지 사용률이 비어 있을 수 있습니다.

한도 오류의 재시도 시각이 5시간·주간 중 한 창의 초기화 시각과 일치하면 해당 창만 100%로 표시합니다. 어느 창인지 구분할 수 없으면 **한도 닿음(창 모름)**으로 표시합니다. 이때 상세 화면의 이전 수치는 오류가 나기 전에 관측한 값입니다.

클로드 한도는 T3 Code 프로필의 캐시에서 읽습니다. Jin을 시작할 때 기존 `T3CODE_HOME`을 상속하거나 로컬 `data/t3.json`의 `env.T3CODE_HOME`에 실제 T3 Code 프로필 경로를 지정합니다. T3 Code의 **Usage → Limits → Refresh limits**로 원천을 새로 읽을 수 있습니다. 허브의 **새로 확인**은 T3에 저장된 최신 기록을 불러옵니다. Claude Duet은 같은 구독 한도를 공유합니다. [Anthropic 안내](https://support.claude.com/en/articles/17631495-get-started-with-claude-duet)

로컬 서버를 `127.0.0.1`에 바인딩한 경우에만 사용량 API를 제공합니다.
