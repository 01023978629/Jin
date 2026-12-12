# LIVE 데이터 연결 — 구조와 갱신 방법

Jin UI v5는 이제 **데모 목업이 아니라 실제 연결 데이터**로 뜹니다.
화면은 `data/live-state.json` 한 파일만 읽고, 그 파일은 `scripts/` 의 두 스크립트가 실제 소스에서 만듭니다.

```
실제 소스 ──collect_live_sources.py──▶ sources/ ──build_live_state.py──▶ data/live-state.json ──▶ app.js
(캘린더·날씨·드라이브·깃허브)         (원천, 커밋 금지)      (가리기·검사·요약)        (커밋됨, 공개)
```

## 1. 화면이 데이터를 고르는 순서 (`data/boot.js`)

1. `localStorage['manmul-jin.mode']` 를 봅니다. 값이 없으면 **LIVE**.
2. LIVE면 `data/live-state.json` 을 `fetch` (5초 제한, 캐시 없이).
3. 성공하면 `window.MOCK_STATE` 를 LIVE 상태로 바꾸고 `app.js` 를 읽습니다. 상단 배지가 `LIVE · 12/12 14:22` 로 바뀝니다.
4. 실패하면(예: `file://` 로 열었거나 파일이 없음) **DEMO**로 내려갑니다. 배지는 `DEMO`, 설정 탭에 실패 이유가 보입니다.
5. 설정 탭 → **데이터 모드**에서 `LIVE 데이터 / 데모 데이터` 를 누르면 모드를 저장하고 새로고침합니다.
   `지금 새로고침` 은 페이지를 새로 열지 않고 `data/live-state.json` 만 다시 읽습니다.

저장(localStorage)은 **모드별로 키가 따로**입니다. 데모에서 만진 체크·승인이 LIVE 화면을 덮지 않고, LIVE로 갔다 와도 데모 저장이 사라지지 않습니다.

| 키 | 무엇을 담나 | 되돌리기 |
|---|---|---|
| `manmul-jin.mode` | 마지막으로 고른 모드(`live` / `demo`). 없으면 LIVE | 설정 → 데이터 모드 |
| `manmul-jin.v5.live` | LIVE 화면에서 만진 체크 · 승인 · 설정 · 보고 있던 탭/날짜 | 설정 → **LIVE 값으로 되돌리기** |
| `manmul-jin.v5.demo` | DEMO 화면에서 만진 같은 것들 (LIVE와 무관) | 설정 → **데모 초기화** |

* 저장값은 `{ v: 5, mode, state, ui }` 한 덩어리입니다. 읽을 때 `mode` 가 지금 모드와 다르면 쓰지 않습니다(안전장치). 키 이름에도 모드가 들어 있어 둘이 섞이지 않습니다.
* `data/boot.js` 가 모드를 확정한 뒤 `window.JIN_STORAGE_KEY` 로 그 모드의 키를 넘기고, `app.js` 는 그 키로 읽고 씁니다.
* 예전 통합 키 `manmul-jin.v5` 가 남아 있으면, **같은 모드일 때 한 번만** 새 키로 옮겨 옵니다. 옮긴 키는 지우지 않습니다(다른 모드 값이 들어 있을 수 있어서).
* DEMO → LIVE → DEMO 로 오가도 각자의 체크·승인이 그대로 남습니다.

## 2. 갱신 (PC 또는 백엔드)

```bash
python scripts/collect_live_sources.py --out sources          # 1) 원천 수집 (읽기 전용)
python scripts/build_live_state.py --sources sources          # 2) data/live-state.json 생성
python scripts/build_live_state.py --check                    # 3) 개인정보 검사만
```

화면의 **`↻ 지금 동기화`** 버튼은 `server.py` 가 위 1·2번을 그대로 실행합니다(`POST /api/sync`).
수집이 길어도 화면은 멈추지 않고 `/api/health` 의 `syncing` 을 지켜보다가 결과를 받습니다.
원천이 하나도 없거나 빌드가 실패하면 **기존 파일을 지우지 않고** 그대로 두고 이유만 로그에 남깁니다.

* `collect_live_sources.py` 는 `gog --readonly`, `weather`, `gh` 를 호출합니다. 이미 있는 `sources/*` 중 실패한 것만 건너뜁니다.
* Windows 작업 스케줄러에 위 두 줄을 30분 간격으로 걸어 두면 화면은 항상 30분 안쪽 데이터로 뜹니다.
* `git push` 는 `data/live-state.json` 만 하면 됩니다. `sources/` 는 `.gitignore` 에 있습니다.

### 손으로 넣는 원천 (선택)

| 파일 | 언제 |
|---|---|
| `sources/shorts.json` | 오늘 공개한 쇼츠 목록. 업로드 작업이 끝나면 `{date, items:[{no,title,url,case}]}` 로 저장합니다. |
| `sources/verified.json` | 관리자 화면에서 확인한 게시 결과(채널별 URL)와 원장 차이. 확인한 링크만 '게시 완료'가 됩니다. |
| `sources/.live-deny.txt` | 지우고 싶은 이름 목록(한 줄에 하나). 커밋하지 않습니다. |

## 3. 무엇이 '실제'이고 무엇이 '설정'인가

| 화면 | 값의 출처 |
|---|---|
| 날씨·미세먼지·시간별 예보 | Apple Weather + AirKorea (`weather` 명령) |
| 오늘 현장 · 루프 태스크 | 캘린더, 장부(`ledger.json`), 작업이력(`worklog.csv`), 문서 색인(`docs.json`), 게시기록, 쇼츠 목록 |
| 팀별 '오늘 처리 N / M건' | 실제 처리 건수(머지·커밋·장부 완료·사진·게시 줄) ÷ **일일 목표(설정값)** |
| 카톡봇 상태(읽음·오류) | `state.json` 의 `health` |
| PR·머지·CI | 깃허브 PR 상태(머지 시각·변경 줄 수) |
| 승인함 3건 | 12/18 경영안정바우처, 블로그 24편 수정안, 작업이력.csv 표기 |
| 일일 목표(12·6·6·12건), 70% 교대 기준, 자율 권한 | Jin 설정값(사람이 정한 규칙) |
| 정산 금액 | **넣지 않습니다.** 화면은 드라이브 원장에서만 읽습니다. |

## 4. 개인정보 규칙 (공개 저장소)

`data/live-state.json` 은 공개 저장소에 올라갑니다. 그래서 변환기가 마지막에 검사를 돌리고, 걸리면 **파일을 쓰지 않고 멈춥니다**.

* 동·호수(`101동 1203호`), `116-2404` 같은 주소 꼴 번호 → `○○동 ○○호` 로 치환
* 고객·거래처 이름 → `○○` (기본 목록 + `.live-deny.txt`)
* 연락처는 `010-2397-8629` 하나만 허용
* 토큰·API 키 패턴이 보이면 중단
* 금액·계좌는 원천에서 읽지 않습니다

## 5. 스키마 (mock-state.js 와 동일 + 확장)

기존 키는 그대로입니다: `demoDate`, `weekStart`, `profile`, `today`, `checklist`, `teams`, `loopSteps`, `loops`, `queue`, `shifts`, `shiftPlan`, `handoffs`, `approvals`, `outputs`, `cases`, `channels`, `sites`, `settings`.

LIVE에서 더한 것:

```jsonc
{
  "live": {                       // 상단 배지·설정 카드가 읽는 동기화 정보
    "mode": "live",
    "generatedAt": "2026-12-12T14:22+09:00",
    "generatedLabel": "12/12 14:22",
    "sources": [{ "id": "calendar", "label": "구글 캘린더", "detail": "3dncjf · 향후 14일 7건", "at": "" }],
    "notes": ["동·호수, 고객 이름, 계좌·금액은 이 파일에 넣지 않습니다."],
    "collector": { "collectedAt": "...", "days": 14 }
  },
  "teams": [{ "count": 10, "target": 12, "unit": "건", "usage": 83, "history": [1,1,0,13,11,10,0] }],
  "settings": { "budget": { "used": 83, "limit": null, "caption": "2026-12 플러그인 호출", "note": "hub_usage.json · 마지막 12/12 11:01" } },
  "outputs": [{ "type": "blog|grant|file|video|pr|promo|notice", "slots": ["..."], "ledgerNote": "..." }]
}
```

`usage` 는 `count / target` 으로 계산한 값입니다. `limit` 이 없는 예산은 막대를 흐리게 두고 숫자만 보여 줍니다.

## 6. 확인

```bash
python scripts/build_live_state.py --check                     # 개인정보 검사
python /workspace/scratch/test_live.py                         # PC 1280×800 · 모바일 390×844 전수 테스트 (레포 밖)
python /workspace/scratch/test_pins_storage.py                 # 인계 핀 겹침 · 모드별 저장 분리 검사 (레포 밖)
```

## 7. 로컬 백엔드 (`server.py`)

```bash
python3 server.py --port 8765 --open     # macOS · Linux
start_jin.bat                            # Windows
```

| 파일 | 누가 쓰나 | Git |
| --- | --- | --- |
| `data/live-state.json` | `build_live_state.py` (동기화 버튼 · 스케줄) | 커밋 |
| `data/runtime-state.json` | `server.py` — 지시 큐 · 승인 결정 · 설정 · 체크 | 제외 |
| `data/command-queue.json` | `server.py` — 대표님 작업 지시 원장 | 제외 |
| `data/server-logs.json` | `server.py` — 실행 로그 (화면 드로어) | 제외 |

* 서버는 `index.html` 을 내보낼 때 `<meta name="jin-backend" content="local-backend">` 를 넣습니다.
  화면은 이 표시가 있을 때만 `/api/health` 를 확인하고, GitHub Pages 처럼 백엔드가 없는 곳에서는
  404 요청 없이 곧바로 **정적 미리보기**(localStorage)로 갑니다.
* **`sources/` 는 서버가 절대 내보내지 않습니다.** 정적 파일 경로에 `..` 가 있거나 숨김 파일이어도 403/404 입니다.
* 서버는 기본 `127.0.0.1` 에만 엽니다. 같은 네트워크에 열려면 `--host 0.0.0.0` 을 직접 주세요.
  그때는 `sources/` 가 막혀 있어도 런타임 파일에 지시·설정이 담기므로, 신뢰하는 네트워크에서만 쓰세요.

## 계정 사용량

로컬 서버의 **계정 사용량**에서 코덱스 1·2·3과 클로드 계정의 사용률, 기록 시각, 초기화 시각을 봅니다. 코덱스는 `~/.codex`, `~/.codex-2`, `~/.codex-3`의 세션 기록을 읽습니다.

클로드 한도는 T3 Code 프로필의 캐시에서 읽습니다. Jin을 시작할 때 기존 `T3CODE_HOME`을 상속하거나 로컬 `data/t3.json`의 `env.T3CODE_HOME`에 실제 T3 Code 프로필 경로를 지정합니다. T3 Code의 **Usage → Limits → Refresh limits**로 원천을 새로 읽을 수 있습니다. 허브의 **새로 확인**은 T3에 저장된 최신 기록을 불러옵니다. Claude Duet은 같은 구독 한도를 공유합니다. [Anthropic 안내](https://support.claude.com/en/articles/17631495-get-started-with-claude-duet)

로컬 서버를 `127.0.0.1`에 바인딩한 경우에만 사용량 API를 제공합니다.
