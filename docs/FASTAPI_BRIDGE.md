# FastAPI 업무 연동 브리지 (초안) — 피클 ↔ Jin(PC)

휴대폰의 피클이 PC(Win)의 Jin · 클로드에게 일을 넘기고, PC 가 남긴 결과를 다시 휴대폰에서 읽는
작은 HTTP 다리입니다. 이 문서만 보고 PC 에서 바로 띄울 수 있게 적었습니다.

- 모듈: `scripts/bridge_fastapi.py` (새 파일 · 기존 `server.py` · `app.js` · `ai_office.py` 와 무관)
- 시험: `tests/test_bridge_fastapi.py` (표준 라이브러리만으로 34건)
- 저장: `data/bridge_tasks.json` (런타임 파일 — Git 에 올리지 않습니다)
- 선택 설치: `requirements-bridge.txt` (`fastapi`, `uvicorn` — 없어도 아래 2번 표준 라이브러리 서버로 동작)

## 1. 준비 — 토큰

브리지는 `JIN_BRIDGE_TOKEN` 환경변수가 없으면 `/health` 를 뺀 모든 요청을 **503** 으로 거절합니다.
16자 이상의 무작위 값을 하나 만들어 PC 와 피클 양쪽에 같은 값을 둡니다.

PowerShell (PC):

```powershell
$env:JIN_BRIDGE_TOKEN = "여기에-16자-이상-무작위-토큰"
```

bash:

```bash
export JIN_BRIDGE_TOKEN='여기에-16자-이상-무작위-토큰'
```

> 토큰은 파일 · 저장소 · README 에 적지 말고 환경변수로만 넘깁니다. 바뀌면 즉시 이전 토큰은 **401** 이 됩니다
> (브리지는 요청마다 환경변수를 다시 읽습니다).

## 2. 실행 (PC · `127.0.0.1:8787` 에만 연다)

### 2-1. FastAPI + uvicorn (권장)

```powershell
pip install -r requirements-bridge.txt
python -m uvicorn bridge_fastapi:app --app-dir scripts --host 127.0.0.1 --port 8787
```

### 2-2. 설치 없이 표준 라이브러리 서버 (FastAPI 가 없어도 같은 규칙으로 동작)

```powershell
python scripts/bridge_fastapi.py --port 8787
# 저장 파일 바꾸기: python scripts/bridge_fastapi.py --port 8787 --data data/bridge_tasks.json
```

- `--server uvicorn` / `--server stdlib` 로 강제할 수 있고, 기본 `auto` 는 `fastapi` · `uvicorn` 이
  둘 다 있으면 uvicorn, 아니면 표준 라이브러리 서버를 씁니다.
- `create_app()` 은 fastapi 가 있으면 FastAPI 앱(`FastAPI`, 문서 화면 `/docs` · `/openapi.json` 은 꺼 둠)을,
  없으면 같은 규칙의 최소 ASGI 앱(`BridgeASGI`)을 돌려줍니다. 그래서 `uvicorn bridge_fastapi:app --app-dir scripts`
  는 어느 환경에서든 그대로 뜹니다.
- `--host` 기본값은 `127.0.0.1` 입니다. **`0.0.0.0` 으로 직접 열지 마세요** — 공인 HTTPS 는 아래 터널이 맡습니다.

## 3. 공인 HTTPS 열기 — cloudflared 퀵 터널

PC 에 `cloudflared` 가 있고 브리지가 `127.0.0.1:8787` 에 떠 있는 상태에서:

```powershell
cloudflared tunnel --url http://127.0.0.1:8787
```

출력에 나오는 `https://<무작위>.trycloudflare.com` 주소가 피클이 부르는 공인 HTTPS 주소입니다.
임시 터널이라 프로세스를 끄면 주소도 바뀝니다. 고정 주소가 필요하면 Cloudflare 계정의 이름 있는 터널
(`cloudflared tunnel create` · `cloudflared tunnel route dns`)을 쓰면 됩니다.

> ⚠️ 터널 주소는 **인터넷 누구나 도달할 수 있는 공개 주소**입니다. 토큰 없이 열면(또는 `JIN_BRIDGE_TOKEN` 을
> 비우면) 브리지가 스스로 503 으로 막지만, 절대 무인증으로 공개하지 마세요. 주소가 새어 나가도 토큰이
> 없으면 읽기 · 쓰기 모두 401 입니다. 주소를 바꾸려면 터널을 껐다 켜면 됩니다.

## 4. 호출 방법

공통
- 인증(필수): `Authorization: Bearer <JIN_BRIDGE_TOKEN>` — `/health` 만 예외
- 본문: UTF-8 JSON 객체, 최대 512 KiB (`MAX_BODY`)
- 응답: `application/json; charset=utf-8`, `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`

### `GET /health` — 인증 없음

```bash
curl https://<터널주소>.trycloudflare.com/health
# {"ok": true, "service": "jin-bridge"}
```

### `GET /api/bridge/tasks` — 작업 목록 (최신 등록이 먼저)

쿼리 필터(모두 선택):

| 이름 | 값 | 설명 |
| --- | --- | --- |
| `status` | `todo` · `doing` · `done` · `failed` (쉼표로 여러 개) | 상태 |
| `source` | 예: `pickle`, `pc` | 보낸 쪽 |
| `target` | 예: `pc`, `pickle` | 받는 쪽 |
| `priority` | `low` · `normal` · `high` · `urgent` | 우선순위 |
| `limit` | 1~500 | 최대 개수 |

```bash
curl -H "Authorization: Bearer $JIN_BRIDGE_TOKEN" \
  "https://<터널주소>.trycloudflare.com/api/bridge/tasks?status=todo&target=pc"
```

응답:

```json
{
  "ok": true,
  "service": "jin-bridge",
  "count": 1,
  "total": 3,
  "counts": {"todo": 1, "doing": 0, "done": 2, "failed": 0},
  "tasks": [
    {
      "id": "bt-2cbd0bb12b",
      "title": "욕실 방수 견적 정리",
      "body": "101동 욕실 우수관 점검 후 견적",
      "source": "pickle",
      "target": "pc",
      "priority": "normal",
      "status": "todo",
      "result": "",
      "createdAt": "2026-12-22T04:41:35+09:00",
      "updatedAt": "2026-12-22T04:41:35+09:00",
      "history": [{"at": "2026-12-22T04:41:35+09:00", "status": "todo", "note": "등록"}]
    }
  ]
}
```

### `POST /api/bridge/tasks` — 작업 등록 (피클 → PC, 또는 PC → 피클)

| 필드 | 필수 | 기본값 | 설명 |
| --- | --- | --- | --- |
| `title` | ✔ | — | 200자까지, 비울 수 없음 |
| `body` | | `""` | 20,000자까지 |
| `source` | | `pickle` | 보낸 쪽 이름 (40자까지, 소문자로 정리) |
| `target` | | `pc` | 받는 쪽 이름 (40자까지) |
| `priority` | | `normal` | `low` · `normal` · `high` · `urgent` |

```bash
curl -X POST "https://<터널주소>.trycloudflare.com/api/bridge/tasks" \
  -H "Authorization: Bearer $JIN_BRIDGE_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"title":"욕실 방수 견적 정리","body":"101동 욕실 우수관 점검 후 견적","source":"pickle","target":"pc","priority":"high"}'
# 201 {"ok": true, "task": {... "status": "todo" ...}}
```

PowerShell 은 `curl.exe` 를 쓰거나:

```powershell
$h = @{ Authorization = "Bearer $env:JIN_BRIDGE_TOKEN" }
$b = @{ title = "욕실 방수 견적 정리"; body = "101동 욕실 우수관 점검 후 견적"; priority = "high" } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "https://<터널주소>.trycloudflare.com/api/bridge/tasks" `
  -Headers $h -ContentType "application/json; charset=utf-8" -Body ([Text.Encoding]::UTF8.GetBytes($b))
```

### `POST /api/bridge/tasks/{task_id}/result` — 상태 변경 + 결과 메시지

| 필드 | 설명 |
| --- | --- |
| `status` | `todo` · `doing` · `done` · `failed` (선택 — 보내면 바꿈) |
| `result` | 결과 메시지 (20,000자까지, `message` 라는 이름도 받음) |

`status` 와 `result` 중 하나는 있어야 합니다. 결과 글만 보내면 상태는 그대로 둡니다.
바뀐 내용은 `history` 에 최근 50건까지 남습니다.

```bash
curl -X POST "https://<터널주소>.trycloudflare.com/api/bridge/tasks/bt-2cbd0bb12b/result" \
  -H "Authorization: Bearer $JIN_BRIDGE_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"status":"done","result":"견적서 정리해서 답장에 올렸습니다"}'
# 200 {"ok": true, "task": {... "status": "done", "result": "견적서 정리해서 올렸습니다" ...}}
```

### 상태 코드

| 코드 | `error` | 뜻 |
| --- | --- | --- |
| 200 · 201 | — | 조회 · 결과 저장 · 새 작업 등록 |
| 400 | `invalid_title` · `invalid_body` · `invalid_priority` · `invalid_status` · `invalid_limit` · `empty_update` 등 | 본문 · 필드가 규칙에 맞지 않음 |
| 401 | `unauthorized` | `Authorization: Bearer <토큰>` 없음 · 틀림 (`WWW-Authenticate: Bearer`) |
| 404 | `not_found` | 없는 작업 · 없는 경로 |
| 405 | `method_not_allowed` | 그 경로에 없는 메서드 (`Allow` 헤더 포함) |
| 413 | `body_too_large` | 본문이 512 KiB 초과 |
| 500 | `server_error` | 처리 중 예외 (원본은 저장 파일 그대로) |
| 503 | `bridge_disabled` | `JIN_BRIDGE_TOKEN` 미설정 — 안전 차단 |

## 5. 저장 — `data/bridge_tasks.json`

- 형식: `{"version": 1, "tasks": [...]}`
- 쓰기: 같은 폴더의 `bridge_tasks.json.tmp` 에 UTF-8 로 쓰고 `flush` · `fsync` 뒤 `os.replace` 로 한 번에 바꿉니다.
  중간에 실패해도 원본은 그대로 남고, `.tmp` 는 `data/*.tmp` 규칙으로 이미 Git 제외입니다.
- 읽기: UTF-8(BOM 포함) → UTF-8 → **cp949**(윈도우 메모장) 순서로 읽습니다. 새로 저장하면 UTF-8 이 됩니다.
- 깨진 JSON · 모양이 틀린 파일은 지우지 않고 `bridge_tasks.json.corrupt` 로 옮겨 둔 뒤 빈 목록으로 시작합니다.
- 한 프로세스 안에서는 `threading.Lock` 으로, 저장 · 응답에는 `copy.deepcopy` 로 사본을 써서
  돌려준 객체를 손대도 저장본이 바뀌지 않습니다.
- `data/bridge_tasks.json` 은 런타임 파일입니다. 이번 초안 PR 은 열린 다른 PR 들이 `.gitignore` 를 함께
  고치고 있어 `.gitignore` 를 건드리지 않았습니다. 머지 뒤 `data/bridge_tasks.json` · `data/bridge_tasks.json.corrupt`
  도 `.gitignore` 와 `server.py` 정적 차단 목록에 넣는 후속 작업이 필요합니다.

## 6. 클로드(PC) 가 읽고 바로 하는 순서

1. `pip install -r requirements-bridge.txt` (이미 있으면 생략) — 없어도 2번 명령은 동작합니다.
2. `$env:JIN_BRIDGE_TOKEN = "<토큰>"` 후
   `python -m uvicorn bridge_fastapi:app --app-dir scripts --host 127.0.0.1 --port 8787`
3. 다른 창에서 `cloudflared tunnel --url http://127.0.0.1:8787` → 나온 `https://…trycloudflare.com` 주소를 피클에 전달
4. `curl https://<주소>/health` 가 `{"ok": true, "service": "jin-bridge"}` 인지 확인
5. 피클은 `GET /api/bridge/tasks?target=pc&status=todo` 로 새 작업을 가져가고,
   `POST /api/bridge/tasks/{id}/result` 로 `doing` → `done`/`failed` 와 결과를 남깁니다.

## 7. 시험

```bash
python -m unittest tests/test_bridge_fastapi.py
python -m compileall -q server.py scripts tests
```

시험은 표준 라이브러리만으로 돕니다(fastapi · uvicorn · httpx 불필요).
`fastapi` 가 설치된 환경에서는 같은 시험이 FastAPI 앱 경로까지 함께 확인합니다.
- 인증(503 · 401 · 헤더 대소문자 · 토큰 교체), 등록 검증, 목록 필터, 결과 상태 전이, 경로 방어
- 표준 라이브러리 HTTP 서버 실제 왕복, ASGI 호출(`create_app()`), 저장 원자성 · cp949 · 깨진 파일 격리

## 8. 초안 상태 · 남은 일

- 이 PR 은 **새 모듈 4개 파일만** 더합니다: `scripts/bridge_fastapi.py`, `tests/test_bridge_fastapi.py`,
  `docs/FASTAPI_BRIDGE.md`, `requirements-bridge.txt`. 기존 `server.py` · `app.js` · `styles.css` ·
  `scripts/ai_office.py` · `README.md` 는 건드리지 않았습니다.
- 아직 `server.py` · 휴대폰 화면(app.js)과는 연결하지 않았습니다. 다음 단계로 피클(모바일)이 이 API 를
  부르는 클라이언트와, Jin 화면에 브리지 작업 카드를 붙이는 작업이 남아 있습니다.
- 터널 주소는 임시(`trycloudflare.com`)라 프로세스마다 바뀝니다. 고정이 필요하면 이름 있는 터널을 쓰세요.
