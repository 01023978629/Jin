# 만물인테리어 AI 팀 운영 허브 — Jin

Jin 은 **AI 팀(클로드 · 코덱스1 · 코덱스2 · 피클)이 하는 일을 관리하는 웹 대시보드**입니다.
하루를 **5단계 일별 루프**로 돌리고, 작업 지시 · 승인 · 실행 기록 · 계정 사용량 · 깃허브 PR 과 검사 상태를 한 화면에서 봅니다.
현장 · 홍보 · 정산 · 고객 안내는 **만물 현장 앱**과 **카톡봇**이 맡고, Jin 에는 넣지 않습니다.

화면은 `data/live-state.json` 한 파일만 읽고, 그 파일은 `scripts/` 가 깃허브에서 모아 만듭니다. (`docs/LIVE-DATA.md`)
서버 없이도 열리고(`file://` 는 DEMO로 내려감), 모바일은 하단 탭바 · PC는 좌측 사이드바로 갈아 끼웁니다.
탭은 **일별 루프 / AI 팀 체계 / 팀 결과·승인함 / 루프 규칙·설정** 네 개입니다.

## AI 관리에 집중 (2026-12-13)

만물 현장 앱 · 카톡봇과 겹치던 기능을 뺐습니다.

| 뺀 것 | 이제 어디서 보나 |
| --- | --- |
| 오늘 현장(날씨 · 동선 · 현장 목록 · 출동 체크리스트) | 만물 현장 앱 |
| 홍보(사례 카드 · 7채널 미리보기 · 홍보 초안 만들기 · 시공 그림 `data/site-art.js` · 금지 문구 검사) | 카톡봇 홍보 명령 |
| 미수금 안내문 | 만물 현장 앱 |
| 동기화의 캘린더 · 날씨 · 드라이브 장부 · 게시기록 · 쇼츠 모으기 | 동기화는 깃허브만 모읍니다 |
| AI 실행 엔진의 `content`(사례·초안) 유형과 `GET /api/outputs/{id}` | 없앰 (`/api/outputs` 는 404) |

남긴 것은 AI 팀과 24시 교대 타임라인, 작업 지시와 큐, 승인함, AI 실행 기록, 계정 사용량, 24시 자동 루프,
PC 진단, 실행 로그, 깃허브 PR 과 검사 상태입니다.

- 팀 이름: **총괄 팀장(클로드) · 코딩 지원팀(코덱스1) · 개발·점검팀(코덱스2) · 기록·마감팀(피클)**.
  상태 파일의 팀 id(`lead` · `promo` · `field` · `publish`)는 예전 저장값과 맞추려고 그대로 둡니다.
- 루프 5단계: **밤사이 수집 → 아침 점검 → 낮 작업 실행 → 저녁 검수·승인 → 마감 점검**.
- 브라우저 저장값 형식을 `v: 6` 으로 올렸습니다. 예전(`v: 5`) 저장값은 읽지 않고 버립니다(지운 기능의 값이 남지 않게).
  서버의 `data/runtime-state.json` 에 남아 있던 금지 문구 · 연락처 · 체크리스트 값은 읽을 때 빠집니다.
- `data/live-state.json` 은 Jin 저장소 PR 만으로 다시 만들었습니다. 만물웹 · 현장 앱 PR 은 PC 에서 동기화하면 채워집니다.
- PC 진단에서 `gog` · `weather` 점검을 뺐습니다. 동기화 안전 폴백은 PR 카드 수만 비교합니다.

## 윈도우 PC 에서 직접 돌리기 (2026-12-13)

Jin 은 대표님 윈도우 PC 에서 `server.py` 하나로 돕니다(24시 워커 · 스케줄러 · 동기화).

- **동기화 결과는 이 PC 전용 파일에 씁니다** — `data/live-state.local.json`(Git 제외).
  서버는 이 파일이 있으면 `/data/live-state.json` 주소로 이 파일을 내보내고, 없으면 저장소 파일을 내보냅니다.
  그래서 동기화를 몇 번 돌려도 커밋된 `data/live-state.json` 은 그대로라 `git pull` 이 막히지 않고,
  카톡봇 상태 같은 이 PC 만의 값이 공개 저장소로 올라가지 않습니다.
- **한글 깨짐 막기** — `gh` 출력과 하위 파이썬 출력을 UTF-8 로 읽습니다(윈도우 기본 cp949 로 읽으면 한글 PR 제목에서 수집이 실패했습니다).
  작업 스케줄러로 돌 때 `gh` · `git` · CLI 창이 깜빡이지 않게 합니다.
- **PR 검사 상태** — 수집기가 PR 마다 자동 검사 결과(`statusCheckRollup`)를 같이 가져와 PR 카드에 통과 · 실패 · 대기로 보여 줍니다.
- **모으는 저장소** — `Jin` · `manmool` · `hyeonjang` · `mm-kakaobot`. 저장소 하나가 권한 · 네트워크로 막히면 그 저장소만 지난 `sources/github.json` 값을 두고 나머지는 그대로 모읍니다(한 곳이 터져도 수집이 멈추지 않음). `mm-kakaobot` 은 비공개 저장소라, 공개 저장소에 올릴 `data/live-state.json` 을 다시 만들 때는 기본값이 이미 가립니다(`--public`).
- **깃허브를 하나도 못 읽으면**(인터넷 끊김 · `gh` 로그인 풀림) 지난 `sources/github.json` 을 그대로 둡니다.
- **카톡봇이 켜져 있는지** — `scripts/kakaobot_status.py` 가 카톡봇의 `status.json`(5초마다 씀 · v1.9.15 부터 `%LOCALAPPDATA%\mm-kakaobot\run`, 예전 판은 `data`)과 `data\pause.json`(`until` 이 안 지났을 때만 멈춤) 을 **읽기만** 해서
  켜짐 · 멈춤 중 · 꺼짐, 읽기 오류 난 방 개수, 사진 작업 대기 · 실패 건수만 만듭니다. **방 이름 · 보낸 사람 · 오류 글은 내보내지 않습니다.**
  - `설정 → 연결 → PC` 의 `카톡봇` 줄(동기화할 때 갱신)과 `PC 환경 진단`(누를 때 바로 읽음)에 나옵니다.
  - 상태 파일이 2분 넘게 안 바뀌면 꺼진 것으로 봅니다.
  - 폴더는 `문서\mm-kakaobot` 을 찾고, 다른 곳에 있으면 환경변수 `JIN_KAKAOBOT_DIR` 에 그 폴더를 적습니다. 실행 폴더가 다르면 `JIN_KAKAOBOT_RUN_DIR`.
- PC 진단은 11항목입니다(카톡봇 추가). `gh` 는 설치만이 아니라 GitHub 로그인까지 확인합니다.
- **실제 AI 실행은 기본 꺼짐** — `설정 → T3 라운드 루프` 의 `실제 AI 실행 허용` 을 켜야 코딩 지시의 만들기 단계가
  팀에 배정된 AI 계정의 CLI 를 부릅니다. 꺼져 있으면 로컬 점검(git · 문법 · 테스트)만 해서 구독 사용량을 쓰지 않습니다.
  값은 `data/runtime-state.json` 의 `settings.allowLiveCli` 에 두고 `POST /api/live-agents` 로만 바꿉니다.
  명령줄에서는 `python scripts/ai_runner.py --kind coding --live` 처럼 `--live` 를 붙여야 CLI 를 부릅니다.
  작업 폴더는 기본으로 `<저장소 부모>\jin-ai-worktrees` 아래에 만들고, `JIN_AI_WORKTREE_ROOT` 로 위치를 바꿀 수 있습니다.
  변경이 없으면 작업 폴더와 브랜치를 지우고, 변경이 있으면 남겨 둡니다.
  남은 작업 폴더는 `git worktree list` 로 확인하고, 변경을 처리한 뒤 `git worktree remove <작업 폴더>` 로 정리합니다.
- **팀별 AI 계정 · CLI 제한 시간** — 실행 허용 줄 아래에서 클로드 · 코덱스1·2·3 · 부르지 않음을 팀마다 고르고, 제한 시간을 정합니다(기본 10분).
  계정 준비 상태를 같은 화면에서 확인할 수 있으며, 변경은 이 PC 에서 `/api/agent-settings` 로 즉시 저장됩니다.
  **다츠1·2·3**(코덱스 앱 '다츠')과 **피클1~4**도 팀 계정 · 작업방 단계 담당으로 고를 수 있고, 이 팀에 지시가 가면 CLI 없이 그 지시 글로 단계 하나짜리 작업방을 만들어 그 에이전트 수신함에 넣습니다 — 큐에는 `○○에게 넘김(앱에서 답 받기)`으로 남습니다.
- **이 PC 화면에서 온 요청만 받기** — `127.0.0.1` 에 묶인 서버는 `Host` 가 `127.0.0.1:포트` · `localhost:포트` 이고,
  `Origin` 이 같은 주소이며, `/api/*` 의 `Sec-Fetch-Site` 가 `same-origin` · `none` 일 때만 받습니다(아니면 403).
  본문이 있는 `POST` 는 `application/json` 만 받습니다(아니면 415). 다른 웹사이트가 브라우저를 시켜 지시를 넣거나
  화면 데이터를 읽는 일(CSRF · DNS 리바인딩)을 막습니다.
- **동기화가 흔들려도 화면 지키기** — 수집기 자체가 실패하면 기존 LIVE 를 그대로 두고, 깃허브는 저장소마다 새로 읽어
  못 읽은 저장소는 지난 값을 유지합니다(원천 파일은 임시 파일에 다 쓴 뒤 바꿔치기).
  동기화하는 동안 화면에서 24시 루프를 끄면 그 값이 사이클 끝에 되살아나지 않습니다.
- **윈도우 실행 · 끄기** — `start_jin.bat` 과 `scripts\register_task.ps1` 은 진짜 파이썬(3.8+)을 찾아 씁니다
  (`.venv` → `py -3` → `python` → `%LOCALAPPDATA%\Python\pythoncore-*`, 스토어 바로가기는 건너뜀 · `JIN_PYTHON` 으로 지정 가능).
  8765 만 끄려면 `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\stop_jin.ps1` —
  8765 가 이 저장소의 Jin 인지 확인하고, 동기화 · 실행 중인 작업이 있으면 끄지 않습니다.

PC 에서 처음 한 번:
```powershell
gh auth login                      # 깃허브 PR · 검사 읽기 (읽기만 합니다)
start_jin.bat                      # 또는 scripts\register_task.ps1 로 로그인할 때 자동 시작
# 화면에서 ↻ 지금 동기화 → 설정 → 연결 에 깃허브 · 카톡봇 줄이 보이면 끝
```

## 작업방 · 칸반 `#rooms` (2026-12-14)

기존 화면 옆에 붙는 탭입니다. 요청 하나를 클로드 → 코덱스 → 피클이 단계마다 넘겨받고(수신함 파일 · MCP · 화면 등록),
단계마다 대표님이 승인합니다. 칸반 보드의 카드는 직접 옮기거나 작업방 진행을 따라갑니다.
작업방의 **자동 실행**을 켜면 클로드 · 코덱스 단계는 Jin 이 CLI 를 직접 불러 답을 받아 옵니다(`scripts/rooms_runner.py`) —
설정의 '실제 AI 실행 허용' 이 켜져 있을 때만 부르고, 글로 된 답만 받습니다.
텔레그램으로 연결한 휴대폰에서 `/새방 제목` 으로 **새 작업방도 만듭니다**(`scripts/rooms_telegram.py`) —
PC 화면에서 그 휴대폰에 켜 둔 때만 되고, 미리보기의 [만들기] 를 눌러야 만들어집니다.
작업방이 모든 단계를 마치면 휴대폰으로 **완료 알림**이 가고, `/결과 r1` 이나 [답 전체 받기] 로 **답 전체를 휴대폰에서 받습니다**
(휴대폰마다 PC 화면에서 끌 수 있습니다).
- 카톡 나와의 채팅 `피클 <할 일>` 로 만든 작업방(`origin`)에 **피클1 답**이 등록되면, 카톡봇 요청 폴더(`문서\mm-kakaobot\data\requests`)에 notify 한 장을 써서 나와의 채팅으로 알립니다 — 한 답에 한 번만(보낸 기록 `data/rooms-kakao-notify.json`), 화면 · 텔레그램에서 만든 방은 알리지 않습니다(`scripts/kakaobot_notify.py`).
- **작업방 ↔ PR · 검사 배지** — 요청 · 답 · 수정 요청 글의 깃허브 PR 주소(`https://github.com/<owner>/<repo>/pull/<n>`), `owner/repo#<n>`, `PR #<n>` 을 찾아 방에 `linkedPrs` 로 남기고, 목록 카드 · 방 머리 · 칸반 카드에 `#번호` 배지로 보여 줍니다(`scripts/rooms.py`). **방 하나에 12개(`MAX_LINKED_PRS`)를 넘게 쌓이면 오래된 참조부터 빠지고 최신 12개가 남습니다** — 배지는 그중 최신 4개를 앞에 보여 줍니다. LIVE 상태(`data/live-state.json`)에 같은 저장소 · 번호의 PR 이 있으면 검사 결과를 **통과(초록) · 실패(빨강) · 도는 중(호박)** 으로 붙입니다(`server.py` 의 `live_pr_ci` · `with_pr_ci`). 배지를 누르면 `https://github.com/<owner>/<repo>/pull/<n>` 꼴을 검증한 GitHub PR 페이지만 새 탭(`rel="noopener noreferrer"`)으로 열고, 주소가 어긋나거나 저장소를 모르면 링크하지 않습니다. 연결 PR 이 10개 이상이면 작업방 상세에 남은 자리(예: `PR 10/12개 연결됨 · 2자리 남음`)를, 12개로 가득 차면 해제 · 교체 안내를 보여 줍니다.
  저장소를 모르는 `PR #<n>` 은 번호만 보여 주고 링크를 지어내지 않으며, 그 글이 저장소를 하나만 말할 때만 그 저장소로 붙입니다. 예전에 받은 답에는 새 배지가 소급되지 않고, 그 뒤에 오는 글부터 붙습니다.
- **PR 검사 변화 감시** — 동기화가 성공할 때마다 작업방 `linkedPrs` 를 깃허브 원천과 맞춰 **CI 통과→실패** 와 **병합** 전이를 활동 로그에 남기고 동기화 응답의 `watchSummary` 로 돌려줍니다(`scripts/linked_prs.py` · `RoomStore.watch_prs`). 최초 관측 · 같은 상태 반복은 기록하지 않습니다. 중단(`stopped`)한 방은 감시에서 뺍니다.
- **작업방 PR 직접 연결 · 해제** — 작업방 상세의 PR 입력칸에 번호(`42`) · `#42` · `owner/repo#42` · GitHub PR 주소(`/files` · `?w=1` · `#issuecomment-…` 꼬리 포함)를 넣고 [연결](입력칸에서 Enter 도 됨), 각 PR 옆 [해제] (`POST /api/rooms/<id>/link_pr` · `unlink_pr`, 이 PC 화면에서만). 직접 연결한 항목은 `manual: True` 로 남아 자동 참조가 쌓여도 12개 상한에서 밀리지 않고, 다시 연결해도 받아 둔 `ciState` · `mergedAt` · `lastResult` 를 유지합니다(수동 12개가 차면 409). 연결 직후 `sources/github.json` 에 있으면 `ciState` · `mergedAt` · `observedAt` 를 바로 붙이고, 화면에는 직접 연결 · 자동 구분 배지와 CI 상태 배지(`pending` · `pass` · `fail` · `merged`) · 병합 · 확인 시각을 보여 줍니다. 동기화 응답의 `watchSummary.count > 0` 이면 같은 동기화 시각에는 한 번만 토스트로 '연결 PR 변화 N건' 을 알리고, 바뀐 작업방(`roomId`)이 있으면 누르면 그 작업방으로 갑니다.
자세한 내용은 [docs/ROOMS.md](docs/ROOMS.md).

## 자동 감시 — 멈춘 작업방 · 연결 오류 (2026-12-18 · 계획 2차)

24시 엔진이 돌아도 **사람이 답을 안 보거나 연결이 끊긴 채 조용히 멈춰 있는 일**은 알려 주지 않았습니다.
`scripts/watchdog.py` 가 60초(설정)마다 두 가지만 살펴 카톡 나와의 채팅으로 한 번씩 알립니다.

- **멈춘 작업방** — 일시 정지(`paused`)가 아닌 진행 중 방이 답 · 승인을 기다리는 단계에서 기준 시간(기본 30분) 넘게
  아무 움직임(활동 · 메시지 · 답 · 단계 시작/완료)이 없을 때. 일시 정지 · 중단 · 완료한 방은 뺍니다.
  피클1~4 답 대기에는 별도 기준 `pickleStaleMin`(기본 180분 · 30~1440분)을 적용합니다. 대표 승인 대기와 그 외 답 대기는 `staleMin` 을 따릅니다.
- **연결 오류** — **켜 둔 연결만** 봅니다(꺼 둔 기능은 오류가 아닙니다).
  피클 드라이브(폴더 없음 · 쓰기 실패) · 휴대폰 공기계(연결 끊김 · 확인 실패) · 텔레그램 중계(중계 오류 · 보내지 못한 휴대폰) ·
  카톡봇(방 읽기 오류 · 사진 작업 실패). 카톡봇이 **꺼져 있는 것**은 PC 를 끄면 함께 꺼지는 것이 정상이라 기본으로 알리지 않고,
  설정의 '카톡봇이 꺼져 있어도 알림' 을 켰을 때만 알립니다.
- 같은 문제가 **연속 점검에서 `alertStreak` 회**(기본 3회 · 1~10회) 감지되면 첫 알림을 보냅니다.
  문제가 풀리면 연속 횟수를 0으로 돌립니다. 기준을 채운 문제만 밤 요약에 모으며, 대기 중 재시도와 쿨다운 재알림은 기존 주기를 따릅니다.
- 같은 방 · 같은 연결로 매 점검마다 울리지 않게 **쿨다운**(기본 60분)을 두고, **문제가 풀려도 그 기록을 쿨다운 동안 남겨 둡니다** —
  잠깐 풀렸다 다시 생기는 문제(flapping)로 같은 알림이 되풀이되지 않게 하려는 것입니다. 쿨다운이 지난 풀린 기록만 칩니다.
- **한 시간에 알리는 양**(기본 3건 · 0이면 제한 없음)과 **밤 쉬는 시간**(기본 23:00~07:00 KST · 시작 = 끝이면 끔)을 둡니다.
  밤 동안 생긴 알림은 보내지 않고 모아 두었다가, 쉬는 시간이 끝나면 **한 장으로 요약해** 한 번만 보냅니다(밤사이 모두 풀렸으면 보내지 않음).
  한 시간 상한을 넘은 알림은 버리지 않고 다음 시간으로 미룹니다. 두 값 모두 설정 카드에서 바꿉니다.
- 카톡봇 폴더가 없어 못 넣은 알림은 `pending` 으로 두었다가 60초 뒤 다시 넣고, **카톡봇이 꺼져 있어 요청만 넣고 아직 가지 않은 알림은
  `queued` 로 구분해 `sent`(보냄)로 적지 않습니다** — 카드에 '아직 가지 않은 알림 N건' 으로 보입니다.
  카톡봇이 다시 켜져 요청 파일을 처리하면(요청 폴더에 미처리 파일이 없으면) 그 `queued` 알림을 `sent` 로 승격해
  '아직 가지 않은 알림' 이 풀립니다. 요청에는 발송 시각에 쿨다운을 더한 만료 시각(`until`, KST)을 싣습니다.
  밤 요약은 아침에 요청을 넣는 시각부터 계산합니다. 카톡봇이 `skipped: "stale"` 을 남기면 유효기간 안에서만 재대기하고, 기한이 지났으면 만료로 기록합니다.
- 화면 상단에 **감시 N건** 배지가 뜨고, 설정 화면의 **자동 감시** 카드에서 문제 목록 · 기준 시간 · 쿨다운 · 한 시간 상한 · 밤 쉬는 시간 ·
  카톡봇 꺼짐 알림 · [지금 한 번 점검] 을 다룹니다. 카드에는 **핵심 스위치와 현재 기준 요약 한 줄만 기본으로** 보이고,
  세부 설정(기준 시간 · 피클 작업방 기준 · 연속 감지 횟수 · 쿨다운 · 한 시간 상한 · 밤 쉬는 시간 · 카톡봇 꺼짐 알림)은 **[세부 설정 펼치기]** 버튼으로
  접고 펼칩니다 — 좁은 화면에서 카드가 길어지지 않게 하려는 것입니다. 서버는 `GET /api/health` 의 `watchdog` 과 `GET/POST /api/watchdog` 로 내보냅니다.
- 알림 · 상태 · 로그에 **방 제목 · 고객 이름 · 동·호수 · 전화번호를 넣지 않습니다** — 방은 id 와 단계 이름으로만 부르고,
  단계 이름 · 연결 오류 글에 섞여 들어온 전화번호 · 동·호수도 가립니다. 연결 오류 글의 경로 · 주소도 가립니다.
  설정은 `data/watchdog.json`, 마지막 점검 기록은 `data/watchdog-state.json`(둘 다 Git 제외).
- `--no-worker` 로 띄우면 감시 스레드는 돌지 않고, [지금 한 번 점검] · `python scripts/watchdog.py --tick` 으로 시험할 수 있습니다.

## 아침 · 저녁 자동 브리핑 (2026-12-18 · 계획 3차)

하루가 24시 루프로 돌아도, 대표님이 **아침에 한 번 · 저녁에 한 번** 보면 되는 것만 짧게 모아 주는 글이 없었습니다.
`scripts/daily_briefing.py` 가 서버 스레드로 60초마다 시각을 보다가, 5단계 시간표의 **2단계 아침 점검 · 4단계 저녁 검수·승인**
시작 시각(기본 06:17 · 18:00 — 화면에서 시각을 바꾸면 그대로 따라갑니다)에 맞춰 카톡 '나와의 채팅' 에 한 장을 남깁니다.

- 담는 것 — ⓪ PR 자료의 **기준 시각**(`GitHub 자료 12/16 09:00 기준` — LIVE 상태의 `generatedAt` · `generatedLabel` 을 읽고,
  없거나 12시간보다 오래되면 `— 자료가 오래됨` 을 붙입니다. 옛 동기화를 오늘 것처럼 읽지 않게 하려는 것입니다)
  ① 열린 PR(저장소 · 번호 · 초안 표시)과 검사 통과 / 실패 / 대기 건수(저장소가 여럿이면 저장소별 한 줄)
  ② 답 · 승인을 기다리는 작업방 수와 멈춘 방 수(감시와 같은 '멈춤' 규칙) ③ 자동 감시 스냅샷(감시 중 문제 · 연결 오류 요약)
  ④ 오늘 머지 건수(있을 때만).
- **2 · 4단계를 시간표에서 끄면 그 브리핑도 함께 꺼집니다** — 자동 발송에서 빼고, 카드 · 화면 설명에 '단계 꺼짐' 으로 보입니다
  (화면의 [지금 브리핑 만들기] 로 눈으로 보는 것은 그대로 됩니다).
- **같은 날짜의 같은 슬롯(morning · evening)은 하루 한 번만** 보냅니다 — 보낸 기록을 `data/briefing-state.json` 에 남기고,
  카톡 큐에서도 같은 열쇠(`briefing:<날짜>:<슬롯>`)를 다시 쓰지 않습니다. 서버를 다시 켜도 또 보내지 않습니다.
  PC 가 하루 종일 꺼져 있었으면 그날 **가장 최근 슬롯 하나만** 보냅니다(아침 · 저녁을 두 장 보내지 않습니다).
  카톡봇 폴더가 없어 못 넣은 브리핑은 `pending` 으로 두었다가 60초 뒤 다시 넣고, **카톡봇이 꺼져 있어 요청만 넣고 아직 가지 않은 브리핑은
  '보냄'으로 적지 않고 `queued` 로 남깁니다**(카드에 '카톡봇 꺼짐 — 켜지면 감'). 카톡봇이 다시 켜져 요청 파일을 처리하면
  (요청 폴더에 미처리 파일이 없으면) 결과를 확인해 `sentAt` · `delivery: sent` 로 승격하고 `lastSentAt` 도 채웁니다.
  요청의 `until` 은 다음 활성 슬롯 시작 시각 또는 당일이 끝나는 자정(KST)입니다. `skipped: "stale"` 결과는 유효기간 안에서만 재대기합니다.
- 슬롯 시각을 `00:00` 으로 둔 경우(자정)도 `[지금 브리핑 만들기]` 의 자동 슬롯 판별이 `is not None` 비교로 저녁 슬롯을 고릅니다.
- 화면 — **일별 루프** 탭 위쪽의 **아침 · 저녁 브리핑** 카드에서 최근 미리보기와 오늘 보냈는지를 봅니다.
  [지금 브리핑 만들기] 는 **미리보기만** 만들고, [카톡으로 받기] 는 지금 슬롯을 오늘 보낸 것으로 남겨 시각이 되어도 또 보내지 않습니다.
  서버는 `GET /api/health` 의 `briefing` 과 `GET/POST /api/briefing` 으로 내보냅니다(만들기 · 보내기 · 설정은 이 PC 화면에서만).
- **방 제목 · 고객 이름 · 동·호수 · 전화번호 · 경로를 넣지 않습니다** — 작업방은 건수로만, PR 은 저장소 · 번호로만 셉니다.
  설정은 `data/briefing.json`(켜기 · 카톡 보냄 · 시각 직접 지정), 보낸 기록 · 최근 미리보기는 `data/briefing-state.json`
  (둘 다 Git 제외 · 정적 서빙 차단).
- `--no-worker` 로 띄우면 브리핑 스레드는 돌지 않고, `python scripts/daily_briefing.py --slot morning` 으로 만들어 볼 수 있습니다.

## PC 절전 방지와 자원 점검

Windows에서는 명령 큐나 작업방 AI 실행 중, 동기화 중에 시스템 절전을 막습니다. 화면은 꺼질 수 있습니다.
시간대도 추가하려면 `data/keepawake.example.json`을 `data/keepawake.local.json`으로 복사하고 PC 시각으로 고치세요.
`days`는 `"daily"` 또는 시작 요일 목록(`["mon", "fri"]`)입니다. 종료가 시작보다 이르면 다음 날까지 적용됩니다.
파일이 없거나 `enabled`가 false이면 작업 중에만 적용합니다. 서버 종료 시 해제합니다.

60초마다 갱신하며 `GET /api/keepawake`에서 상태·이유·다음 시간대를, `GET /api/health`의 `pc`에서 메모리와 절전 방지 상태를 봅니다.
`py -3 scripts/doctor.py`는 물리 메모리 여유 15% 미만, 커밋 사용 90% 초과, 저장소 디스크 여유 5GB 미만일 때 경고합니다.

## 상태 자동 백업 · 복구 + /api/health 예외 요약 (2026-12-18 · 계획 12차)

24시 루프가 돌면서 `data/` 의 핵심 상태 JSON 이 조용히 덮어써지거나 깨지면 되돌릴 방법이 없었습니다.
`scripts/state_backup.py` 가 24시 루프 사이클(기본 30분)마다 런타임 상태를 `data/backups/YYYYMMDD-HHMM/` 로 백업하고 최근 7일만 남깁니다.

- **백업 대상 12종** — `rooms.json` · `runtime-state.json` · `command-queue.json` · `watchdog.json` · `watchdog-state.json` ·
  `briefing.json` · `briefing-state.json` · `rooms-kakao-notify.json` · `pickle-drive.json` · `droidpod.json` · `droidpod-inbox.json` · `telegram.json`.
- **원자적 백업** — 임시 폴더(`.tmp-YYYYMMDD-HHMM`)에 JSON 을 검증해 복사하고 `manifest.json`(생성 시각 · 파일 목록 · 건너뜀)을 남긴 뒤 한 번에 이름을 바꿉니다.
  깨진 JSON 은 백업하지 않고 `skipped` 로 기록합니다. 같은 분에 다시 돌면 같은 폴더를 새 내용으로 바꿉니다.
- **7일 보존** — `YYYYMMDD-HHMM` 꼴 백업 폴더만 보고 7일(`--keep-days`)을 넘긴 것만 지웁니다. 비정규 이름 폴더는 건드리지 않습니다.
- **복구 `--restore [YYYYMMDD-HHMM|latest]`** — 형식이 아닌 이름(`../server.py` 등)은 거부하고, 백업 안 파일 하나라도 JSON 이 깨졌으면
  `corrupted_backup` 으로 중단해 기존 `data/` 파일을 하나도 덮어쓰지 않습니다. 모든 파일을 임시 파일에 먼저 쓴 뒤 `os.replace` 로 바꾸며,
  `manifest.json` 은 `data/` 로 되돌리지 않습니다. `--dry-run` 은 대상만 확인합니다. `--json` 으로 결과를 JSON 으로 받습니다.
- **보안 가드** — 백업 사본에는 토큰 · 폴더 경로가 들어 있는 파일(`droidpod.json` · `pickle-drive.json` · `telegram.json` 등)이 있으므로
  `.gitignore` 에 `data/backups/` 를 넣고, `server.py` 정적 가드(`DENY_DIRS`)도 `("data", "backups")` 를 403 으로 막습니다.
- **PC 진단 `check_backup()`** — `data/backups/` 없음 · 보존된 백업 없음 · 최근 백업에 상태 JSON 없음 · 마지막 백업이 24시간을 넘김 → `확인(warn)`,
  정상이면 `최근 N분/시간 전 (YYYYMMDD-HHMM) · 보존 N건` 으로 `정상(ok)` 입니다.
- **`/api/health` 의 `errors`** — `record_swallowed_error()` 가 워커(`worker`) · 스케줄러(`scheduler`) · HTTP GET/POST(`http_get` · `http_post`) ·
  `read_json`(`FileNotFoundError` 제외)에서 조용히 삼킨 예외를 최근 100건까지 메모리에 남기고
  `{"last24h": N, "recent": [...최대 5건], "summary": "최근 24시간 예외 N건 (...)"}` 로 요약합니다.
  오류 글의 절대 경로(드라이브 · `/Users` · `/home` 등)는 `(경로 가림)` 으로 가리며, 휴대폰 보기(`viewOnly`)에는 `recent` 목록을 빼고 `last24h` · `summary` 만 내려보냅니다.
- `--no-worker` 로 띄우면 자동 백업은 돌지 않습니다. `python scripts/state_backup.py --json` 으로 지금 한 번 백업할 수 있습니다.

## 공용 예외 기록과 HTTP 라우트 분리 (계획 13차)

`scripts/error_log.py` 가 서버와 같은 프로세스에서 도는 스크립트의 예외를 최근 100건까지 메모리에 담습니다.
`GET /api/health` 의 `errors.last24h` 는 최근 24시간 건수, `summary` 는 가장 잦은 `where` 3개, `recent` 는 최신 5건을 보여 줍니다.
오류 글의 드라이브 경로 · UNC 경로 · `/Users` · `/home` 등은 `(경로 가림)` 으로 바꾼 뒤 120자까지만 남깁니다.
휴대폰 보기에는 `last24h` 와 `summary` 만 내려보냅니다.

| 기록 위치 | `where` |
|---|---|
| 서버 | `read_json`, `backup`, `worker`, `scheduler`, `http_get`, `http_post`, `run_cmd`, `run_doctor`, `run_command_action`, `app_agent_handoff`, `do_sync.pr_cards`, `do_sync.watch_prs` |
| 서버 모듈 초기화 | `import.ai_runner`, `import.state_backup`, `import.rooms`, `import.rooms_runner`, `import.droidpod_link`, `import.rooms_drive`, `import.watchdog`, `import.daily_briefing` |
| 자동 감시 | `watchdog.kakaobot_status`, `watchdog.safe_status.<name>`, `watchdog.scan_rooms`, `watchdog.notice_file`, `watchdog.notify`, `watchdog.log`, `watchdog.loop`, `watchdog.loop_settings`, `watchdog.import`, `watchdog.import_notify` |
| 브리핑 | `briefing.stale_count`, `briefing.schedule`, `briefing.live`, `briefing.rooms`, `briefing.stale_minutes`, `briefing.watchdog_status`, `briefing.drive_status`, `briefing.drive_waiting`, `briefing.bot_state`, `briefing.notice_file`, `briefing.notify`, `briefing.promote_queued`, `briefing.due_slot`, `briefing.log`, `briefing.loop`, `briefing.loop_settings`, `briefing.import`, `briefing.import_notify`, `briefing.import_watchdog` |
| AI 실행 | `ai_runner.read_json`, `ai_runner.mask`, `ai_runner.run_cli`, `ai_runner.kill_tree`, `ai_runner.pause_check`, `ai_runner.stop_check`, `ai_runner.json_check`, `ai_runner.review_hook`, `ai_runner.coding`, `ai_runner.run` |
| 작업방 | `rooms.import_notify`, `rooms.notify`, `rooms.log`, `rooms.ingest_loop` |

`scripts/server_helpers.py` 로 HTTP 응답과 JSON 본문 파싱을, `scripts/http_rooms.py` 로 작업방 · 자동 감시 라우트의 구현을 옮겼습니다.
`server.py` 는 요청마다 현재 의존성을 넘기며 기존 동작 · API 계약 · 비PC 쓰기 요청의 `403 local_only` 가드를 유지합니다.

## 휴대폰에서 Jin 화면 보기 (2026-12-15)

같은 와이파이에 연결한 휴대폰에서 Jin 화면을 **보기 전용**으로 엽니다. 인터넷에는 열지 않습니다.

1. PC 의 Jin 화면 → **설정** → **휴대폰에서 Jin 화면 보기** 스위치를 켭니다.
2. 카드에 나오는 주소(`http://192.168.x.x:8766/` 꼴)를 휴대폰 인터넷 주소창에 그대로 넣습니다. [복사] 로 복사해 휴대폰에 보내도 됩니다.
3. 처음 켤 때 윈도우가 방화벽에서 허용할지 물으면 **허용**을 눌러야 휴대폰에서 열립니다.

- 휴대폰에서는 **보기만** 됩니다 — 일별 루프 · AI 팀 · 결과/승인함 · 작업방 글 · 실행 기록을 읽습니다.
  지시 · 승인 · 동기화 · 설정 · 작업방 쓰기처럼 바꾸는 요청(POST)은 서버가 `403 local_only` 로 거절하고, 화면도 누르면 바로 알려 줍니다.
  텔레그램 설정과 계정 사용량은 휴대폰에서 보이지 않습니다. 휴대폰 공기계(DroidPod) 설정 · 받은 알림과,
  그 답장 초안 작업방처럼 이 PC 에서만 다루는 방(손님 글이 든 방)도 휴대폰에는 없는 것처럼 나오지 않습니다.
  휴대폰에서 일을 시키려면 지금처럼 텔레그램(`/새방`)을 씁니다.
  테마 · 주간 스트립 · 알림 스위치처럼 **그 휴대폰 화면의 표시만 바꾸는 것**은 휴대폰에서도 되고, 그 휴대폰에만 남습니다.
- 스위치를 켜면 서버가 `포트 + 1`(기본 8766, 쓰는 중이면 다음 번호)에 보기 전용 문을 하나 더 엽니다.
  원래 주소(`127.0.0.1:8765`)는 그대로 이 PC 에서만 열립니다. 스위치는 `data/runtime-state.json` 에 저장되어
  Jin 을 다시 켜도 그대로이고, 끄면 문이 바로 닫힙니다(`GET/POST /api/phone-view` — 이 PC 화면에서만).
- 같은 와이파이의 다른 기기도 주소를 알면 볼 수 있습니다. 카페 · 공용 와이파이에서는 꺼 두세요.
- 공유기가 PC 주소를 바꾸면 주소 숫자가 달라집니다 — 안 열리면 PC 화면에서 주소를 다시 확인하세요.
- 보기 전용 문은 주소창에 숫자 주소(또는 이 PC 이름)를 넣은 요청만 받습니다 — 남의 사이트가 휴대폰 브라우저를 시켜
  화면 데이터를 읽어 가지 못하게 합니다.

## 휴대폰 공기계 연결(DroidPod) (2026-12-16)

남는 안드로이드 휴대폰(공기계)에 [DroidPod](https://github.com/HyunSeob/droidpod)(MIT) 앱을 깔면 그 휴대폰이 원격 MCP 서버가 됩니다.
Jin 은 그 휴대폰에 온 알림(기본은 카카오톡만)을 받아 PC 화면에 모아 보여 주고, **대표님이 글을 확인하고 [보내기]를 누를 때만** 그 알림에 답장합니다.
작업방 탭 오른쪽 위 **[휴대폰 공기계]** 에서 씁니다(`scripts/droidpod_link.py` · `/api/droidpod`).
**기본은 꺼져 있습니다** — 주소를 넣고 연결하기 전에는 Jin 이 휴대폰에 아무것도 묻지 않습니다.

준비 (처음 한 번)
1. 이 일에만 쓸 **공기계**를 준비합니다 — 안드로이드 9 이상 ARM 휴대폰. 대표님이 평소 쓰는 휴대폰에는 깔지 않습니다.
2. APK 는 DroidPod 공식 [설치 페이지](https://hyunseob.github.io/droidpod/install.html)나 [GitHub Releases](https://github.com/HyunSeob/droidpod/releases)에서만 받습니다.
   다른 곳(카페 · 블로그 · 메신저)에서 받은 APK 는 깔지 않습니다.
3. 앱 안내대로 알림 · **접근성(Accessibility)** · **알림 접근(Notification access)** · 배터리 최적화 제외를 켭니다.
   안드로이드 13 이상은 먼저 `앱 정보 → ⋮ → 제한된 설정 허용` 이 필요할 수 있습니다.
4. 휴대폰을 Tailscale 에 로그인시키고 MagicDNS · HTTPS 인증서를 켭니다.
   **권장은 Tailnet Only** — Jin PC 에도 Tailscale 을 깔아 같은 테일넷에 넣으면 휴대폰이 인터넷에 열리지 않습니다.
   PC 에 Tailscale 을 깔 수 없을 때만 Public Funnel(인터넷에 공개 · OAuth 와 6자리 코드가 지킴)을 씁니다. 앱에 **LIVE** 가 뜰 때까지 기다립니다.
5. Jin 화면 [휴대폰 공기계] 에 앱의 **MCP URL**(`https://기기.테일넷.ts.net/mcp`)을 넣고 저장한 뒤 [연결 시작] 을 누릅니다.
   답장까지 하려면 누르기 전에 '답장 보내기도 허용'을 켭니다.
6. Jin 화면에 **요청 코드**와 **동의 페이지 링크**가 뜹니다. 링크를 열어 주소가 MCP URL 과 같은 https 주소인지, 요청 코드와 권한이 같은지 확인한 뒤,
   휴대폰 DroidPod 화면의 **6자리 코드는 그 동의 페이지에만** 넣습니다. 6자리 코드는 Jin · 채팅 · 텔레그램 · AI 에게 알려 주지 않습니다(Jin 은 묻지도 받지도 않습니다).
   요청 코드는 정해진 시간(보통 10분) 안에 승인해야 하고, 거절하면 Jin 이 스스로 다시 요청하지 않습니다.

권한 · 연결
- 기본은 **읽기만**(`phone:read`) 요청합니다. '답장 보내기도 허용'을 켜고 연결해야 `phone:control` 을 같이 요청합니다.
  동의 페이지에서 읽기만으로 줄일 수 있고, Jin 은 휴대폰이 실제로 준 권한을 적어 두고 그 권한이 없으면 [보내기]를 막습니다.
- 연결은 RFC 8628 Device Flow 입니다. 연결 정보(`/.well-known/oauth-authorization-server`)의 발급자와 모든 주소가 MCP URL 과 같은 https 주소가 아니면 연결하지 않고,
  다른 주소로 넘기는 답은 따라가지 않습니다. 토큰(30일)은 끝나기 전에 Jin 이 새로 받습니다. 휴대폰에서 취소했거나 90일 넘게 안 쓰면 '다시 연결'이 뜹니다.
- Jin 의 [연결 끊기] 는 이 PC 의 토큰만 지웁니다. 휴대폰 DroidPod 앱의 연결 목록에서도 Jin 을 지워(Revoke) 주세요.

쓰는 법
- '알림 받아 오기'를 켜 두면 정한 주기(기본 60초 · 20초 이상)마다 알림을 묻고, 허용한 앱(기본 `com.kakao.talk`) 것만 받은 알림함에 최근 200개까지 모읍니다(같은 알림은 한 번만).
- 알림을 눌러 답장 칸에 글을 쓰거나 고치고 **[보내기]를 두 번**(한 번 더 누르면 보내요) 누르면 휴대폰이 그 알림의 답장 칸으로 보냅니다.
  같은 글은 다시 눌러도 한 번만 갑니다(`operation_id`). 결과가 '보냈는지 모름'이면 다시 누르기 전에 휴대폰 카카오톡에서 확인합니다.
- [답장 초안 만들기] 는 그 알림을 표시로 감싼 '자료'로 넣은 작업방을 만들어 초안만 받습니다(이 PC 의 클로드 · 코덱스 · 피클1 에게만).
  이 작업방은 **이 PC 에서만** 다루고 텔레그램으로 요청 · 승인 · 완료 알림 · `/결과` 를 보내지 않습니다(`pcOnly`).
  초안이 오면 [초안 가져오기] 로 답장 칸에 옮겨 읽고 고친 뒤 보냅니다. 초안을 맡긴 AI 에게는 알림 글이 갑니다.
- 토큰 · 기기 코드는 `data/droidpod.json`, 받은 알림은 `data/droidpod-inbox.json` 에만 둡니다(깃 제외 · 정적 서빙 막음 · 화면 API 로도 토큰은 나가지 않음).
  실행 로그에는 알림 글 · 보낸 사람 · 코드를 남기지 않습니다. 설정과 알림은 이 PC 의 Jin 화면에서만 열립니다.

안전
- **전용 공기계**에 **남에게 맡겨도 되는 계정만** 둡니다. 접근성 권한은 휴대폰 화면의 모든 것을 보고 누를 수 있습니다.
- DroidPod 의 **Sensitive App Guard**(은행 · 결제 · 인증 앱 막기)는 켠 채로 둡니다 — 목록에 없는 앱은 막지 못합니다.
- 잠깐 멈추려면 휴대폰 DroidPod 의 **Pause**, 모든 연결을 끊으려면 **Revoke All** 을 누릅니다.
- 카카오톡을 프로그램으로 읽고 답하는 일은 카카오 이용약관에 어긋날 수 있습니다 — 대표님 책임으로 쓰고, 막혀도 괜찮은 번호 · 계정을 씁니다.
- 알림 글은 손님 쪽에서 온 글이라 AI 를 속이려는 글(프롬프트 인젝션)일 수 있습니다. Jin 은 그 글을 실행하지 않고, 저절로 답하지 않고,
  **대표님이 [보내기]를 누르기 전에는 아무것도 보내지 않습니다.**

## 피클1 요청 · 답 — 구글 드라이브 (2026-12-17)

피클 앱은 이 PC 의 Jin(`127.0.0.1:8765` · 수신함)에 직접 붙지 못합니다. 지금은 사람이 요청 글을 피클 채팅에 붙이고
답을 Jin 의 '답변 등록' 으로 넣습니다. **피클 드라이브**는 그 사이를 구글 드라이브 동기화 폴더로 잇습니다(`scripts/rooms_drive.py` · `/api/pickle-drive`).

- 설정 → **피클 드라이브** 카드에서 스위치를 켜고 폴더를 정합니다. 기본은 **꺼짐**, 기본 폴더는 `G:\내 드라이브\Jin_피클`
  (Drive for desktop 이 만드는 `내 드라이브`). **폴더가 실제로 있고 쓸 수 있을 때만 켜집니다** — 켤 때 폴더에 한 번 써 보고, 안 되면 켜지 않고 이유를 보여 줍니다.
- 켜져 있으면 **30초마다**(설정에서 30초 · 1분 · 2분 · 5분 · 10분) 한 번씩 봅니다.
  1. **피클1 몫으로 지금 답을 기다리는 단계만** 요청 글을 `<폴더>\요청\rN-k.request.md` 로 복사합니다(내용이 같으면 건너뜀).
     복사본에서는 **전화번호 · 계좌번호 · 동·호수(101동 1001호 꼴)** 를 가립니다 — Jin 이 실행 기록에 쓰는 가림 함수(`ai_runner.mask_text`)를 그대로 쓰고 계좌번호 · 전화번호를 더 가립니다.
  2. `<폴더>\답\rN-k.answer.md` 가 있으면 `data/rooms-inbox/rN-k.answer.md` 로 넘겨 **기존 수신 길**로 반영합니다. 카톡 알림(#29) · 승인 · 다음 단계는 예전 그대로입니다.
     넘긴 원본은 `<폴더>\_처리함\` 으로 옮깁니다(지우지 않음 · 이름이 겹치면 시각과 번호를 붙임).
  3. 단계가 끝나거나 중단(일시 정지 포함)되면 `<폴더>\요청\` 의 그 요청도 `_처리함` 으로 옮깁니다. 다시 시작하면 다음 확인 때 새로 복사합니다.
- 답 파일은 이름이 `rN-k.answer.md` 꼴이고, **지금 피클1 몫으로 기다리는 단계 것만**, **20KB(20480바이트) 이하**만 받습니다.
  나머지는 그대로 두고 실행 로그에 한 줄만 남깁니다(같은 파일로 다시 시끄럽지 않게 한 번만). 아직 올리는 중인 빈 파일도 다음 확인 때 다시 봅니다.
- **클로드 · 코덱스 · 다츠 · 피클2~4 방은 드라이브로 보내지 않습니다.** 피클1 몫만 오갑니다.
- 드라이브 폴더가 없거나 못 쓰면 실행 로그 한 줄 + 카드에 상태만 보이고, **서버는 멈추지 않고 그대로** 돕니다.
- 설정은 `data/pickle-drive.json`(깃 제외 · 정적 서빙 막음)에 두고, 보기 · 바꾸기는 이 PC 의 Jin 화면에서만 됩니다(휴대폰 보기에서는 카드가 보이지 않음).
  `/api/health` 의 `pickleDrive` 에 상태(켜짐 · 폴더 확인 · 마지막 확인 · 오류)가 함께 실립니다. 쓰지 않으려면 `JIN_PICKLE_DRIVE_OFF=1` 로 서버를 띄웁니다.

피클 쪽에서는 같은 폴더의 `요청` 을 주기적으로 읽어 `답` 에 같은 이름으로 올리면 됩니다. 요청 글의 '지킬 것' 줄(설치 · 병합 · 게시 · 돈이 드는 일은 대표 확인, 고객 이름 · 동호수 · 전화번호는 답에 넣지 않음)을 그대로 따릅니다.

## 1. 일별 루프 `#loop`
- **히어로** — `지금 도는 루프 · N단계`, 남은 시간과 다음 단계 시각, `대표님 승인 대기 N건`(눌러서 승인함),
  팀별 가동 표시(클로드 · 코덱스1 · 코덱스2 · 피클), 24시간 5단계 루프 바.
- **날짜 스위처 + 주간 스트립** — `◀ 어제 · 오늘 · 내일 ▶` 아래에 월~일 7일 상태 도트와 `5/5` 진행 표시.
  `어제` · `내일` 은 기록이 없는 날도 엽니다(빈 날은 `남은 기록이 없습니다` · `아직 잡힌 일이 없습니다` 로 표시).
- 화면을 열어 둔 채 단계 시각이 지나면 `지금 도는 루프 · N단계` 표시가 15초 안에 따라갑니다(글을 쓰는 중 · 시트가 열린 동안은 미룸).
- **단계 카드 5개** — 담당 팀 · 상태 · 태스크. 태스크를 누르면 **태스크 상세 시트**가 열립니다.
- **LIVE** 에서는 단계마다 버튼 하나가 그 단계의 진짜 동작을 합니다(오늘 날짜에서만) —
  1단계 `지금 동기화` · 2단계 `PC 진단 보기` · 3단계 `지시 내리기`(AI 팀 탭의 지시 창) ·
  4단계 `결과 검수하기`(기다리는 결과가 있는 필터로 엶) · 5단계 `루프 1회 돌리기`.
  LIVE 태스크는 깃허브 · PC 기록을 요약한 줄이라 한 줄만 따로 돌릴 수 없어, 단계의 실제 동작에 이어 둡니다.
  동기화가 이미 돌고 있을 때 `지금 동기화` 를 누르면 돌고 있다고 알려 줍니다.
  태스크 상세 시트의 버튼도 같은 동작입니다. 휴대폰 보기에서는 보기뿐인 2 · 4단계 버튼만 됩니다.
- **데모**에서는 `지금 실행` · `마치기` · `재시도` · `승인`이 샘플 데이터의 단계 상태와 교대 로그를 바꿉니다.
- 머지와 커밋 · PR 은 대표님 승인 뒤에만 실행됩니다.

## 2. AI 팀 체계 `#team`
- 조직도: **총괄 결정(대표) → 총괄 팀장(클로드) → 코딩 지원팀(코덱스1) / 개발·점검팀(코덱스2) / 기록·마감팀(피클)**.
- **24시 교대 타임라인** — 00~24시 축 위에 네 팀의 가동 구간(야간 · 가동 · 한도 교대)을 겹쳐 그립니다.
  지금 시각 선, 교대 기준(기본 70%)에서 바통이 넘어간 지점, 인계 핀(누르면 그 핸드오프 상세)이 표시됩니다.
- **실시간 핸드오프 피드** — 팀 사이 보고 · 검수 요청 · 한도 교대 · 승인 요청을 시간 · 종류 · 상태와 함께 보여 줍니다.
  팀에 작업을 지시하면 `대표님 → 그 팀` 핸드오프가 피드 맨 위에 바로 쌓입니다.
- 팀 카드 4개: 담당 영역, 상태, 한도 게이지(교대 기준선), 현재 맡은 루프 작업, 작업 큐 · 지시 바로가기.
- 작업 지시: 한 줄 입력 + 빠른 지시 칩(`Jin 테스트 돌려줘` · `열린 PR 점검` · `PC 진단` · `지금 동기화`)
  → 그 팀 작업 큐와 지금 돌고 있는 루프 단계에 동시에 들어갑니다.

## 3. 팀 결과 · 승인함 `#outputs`
- 필터: **전체 / 승인 대기 / 진행 중 / 완료**.
- **PR 카드** — 저장소 · PR 번호 · 변경 파일 수 · 추가/삭제 줄 · 검사 상태(통과 · 실패 · 대기) · 영향 범위.
  `PR 상세` 시트에서 검사 목록을 보고, 승인 대기면 `머지 승인`, 아니면 `깃허브에서 열기`로 PR 페이지를 엽니다.
- **AI 실행 기록** 카드와 실시간 작업 큐(서버 연결 시).
- **승인 대기 전체 확인** — 체크한 건을 한 번에 승인. 개별 `승인 실행` · `수정` · `보류`, 보류 건은 `다시 올리기`.
- 설정에서 **자동 실행**으로 바꾼 종류의 승인 건에는 `자동 실행` 칩이 붙습니다.

## 4. 루프 규칙 · 설정 `#settings`
- 5단계 시간표 ON/OFF와 시작 시각(HH:MM) — 바꾸면 루프 바와 현재 단계가 즉시 따라갑니다.
  서버가 붙어 있으면 PC 서버의 24시 자동 루프도 이 시간표로 지금 단계를 셉니다(끈 단계는 건너뜀, 모두 끄면 `켜진 단계 없음`).
- **자율 권한** — `팀 작업 배정 · 재실행` 과 `깃허브 PR 머지` 를 `자동` / `승인`으로 바꿉니다.
  머지를 `자동`으로 돌리면 경고와 함께 로그만 남는다는 안내가 나옵니다.
- **한도 교대 규칙** — 기준 % 조절, `한도에 닿으면 다음 모델로 교대` 스위치, 팀별 사용률.
  서버가 붙어 있으면 기준과 스위치가 PC 서버에 저장되고, 서버가 새 지시를 맡길 팀을 고를 때 그대로 따릅니다.
  스위치를 끄면 한도를 넘어도 지시한 팀이 그대로 맡습니다(일시정지한 팀은 그대로 비켜 감). 다른 브라우저 · 다시 연 화면에도 같은 값이 보입니다.
- **연결 상태** — 깃허브 · 카톡봇 같은 연결을 `연결됨` · `꺼짐` · `확인 필요` · `한도` 로 보여 주기만 합니다(스위치 아님).
  동기화할 때 다시 확인하고, LIVE 에서는 `지금 다시 확인` 으로 바로 동기화를 돌립니다.
- **화면 · 알림** — 주간 스트립, `루프 시작 알림`(지금 단계가 바뀌면), `승인 요청 알림`(승인할 일이 새로 들어오면).
  알림은 **Jin 화면을 열어 둔 동안 그 화면에만** 뜹니다. 휴대폰으로 보내는 알림이 아닙니다.
  화면을 열 때 이미 있던 건, 한 번 알린 건, 시간표를 직접 바꿔서 단계가 달라진 것은 알리지 않습니다. 이 브라우저에만 저장됩니다.
- **피클 드라이브** — 피클1 몫 작업방 요청 · 답을 구글 드라이브 폴더로 주고받습니다(스위치 · 폴더 칸 · 확인 주기). 폴더가 없으면 켜지 않고 이유를 보여 줍니다. 자세한 내용은 위의 '피클1 요청 · 답 — 구글 드라이브'.
- 계정 사용량, PC 환경 진단, 24시 자동 루프, T3 라운드 루프 · 중단 조건, 휴대폰에서 Jin 화면 보기(보기 전용), 데모 초기화.

## 5. 어디서든 1초 탐색
- 상단 `🔍 검색` 버튼 또는 **`⌘K` / `Ctrl+K`** — 커맨드 팔레트가 열립니다.
  **태스크 · 팀원(클로드/코덱스1/2/피클) · PR 번호 · 승인 건 · 화면**을 치면
  바로 그 화면이나 시트로 이동합니다. `↑↓` 이동, `Enter` 열기, `Esc` 닫기.
- 모바일 우측 하단 **퀵 액션**(`+`) — `빠른 지시`(팀 탭의 지시창으로)와 `승인함 바로가기`(승인 대기 필터)를
  하단 탭바를 가리지 않는 위치에서 한 손으로 누릅니다. 승인 대기 건수 배지가 붙습니다.

## 미리보기
- **로컬 백엔드 (권장 · 버튼이 실제로 서버에서 돌아갑니다)**
  ```bash
  python3 server.py --port 8765 --open     # macOS · Linux
  start_jin.bat                            # Windows (더블클릭)
  # http://127.0.0.1:8765
  ```
  헤더에 `● 서버 연결됨` · `↻ 지금 동기화` · `실행 로그` 가 붙고, 지시·승인·설정이
  `data/runtime-state.json` 에 남습니다. 5장 참고.
- 정적 서버 (백엔드 없이 화면만):
  ```bash
  python3 -m http.server 8080
  # http://localhost:8080 — 자동으로 '정적 미리보기' 모드, 저장은 브라우저 localStorage
  ```
- 파일로 바로 열기: `index.html`을 브라우저로 엽니다 (DEMO).
- GitHub Pages: **Settings → Pages → Branch `main` / `/ (root)`** 를 켜면 <https://01023978629.github.io/Jin/> 에서 열립니다.

## 구조
```
index.html             화면 골격 (아이콘 스프라이트 · 사이드바 · 하단 탭바 · 시트 · 팔레트 · 퀵 액션)
styles.css             반응형 스타일 — 860px 이하에서 하단 탭바 4개
app.js                 렌더 · 상호작용 · 단계 상태 계산 · 승인 · 시트 · 팔레트
server.py              로컬 백엔드 — 정적 서빙 + 24시 큐 워커 · 자동 스케줄러 + /api (표준 라이브러리만)
start_jin.bat          Windows용 실행 파일 (server.py 를 띄우고 브라우저를 엽니다)
data/boot.js           시작할 데이터 고르기 (LIVE fetch → 실패하면 DEMO)
data/live-state.json   깃허브에서 만든 상태 (LIVE · 커밋됨)
data/live-state.local.json  (서버가 만듦 · Git 제외) 이 PC 에서 동기화한 상태 — 있으면 이쪽을 내보냄
data/mock-state.js     데모 데이터 (DEMO)
scripts/collect_live_sources.py   원천 수집 (깃허브 PR · 검사 · Jin 커밋 → sources/)
scripts/build_live_state.py       LIVE 상태 생성 + 개인정보 검사 (sources/ → data/live-state.json)
scripts/ai_runner.py              AI 실행 엔진 (코딩 · 동기화 · PC 진단 · CLI 점검 · T3 라운드 루프)
scripts/account_usage.py          계정 사용량 읽기 (로컬 전용)
scripts/doctor.py                 PC 환경 자가 진단 (python · git · gh · CLI · LIVE 데이터 · 원천 · 상태 백업 · 쓰기 · 포트 · HTTP 가드)
scripts/state_backup.py           런타임 상태 JSON 롤링 백업(7일 보존) · --restore 안전 복구 (계획 12차)
scripts/error_log.py              공용 예외 기록 · 경로 가림 · /api/health 요약
scripts/server_helpers.py         HTTP 응답 · JSON 본문 파싱 믹스인
scripts/http_rooms.py             작업방 · 자동 감시 HTTP 라우트
scripts/kakaobot_status.py        카톡봇 켜짐 · 멈춤 · 방 오류 개수 요약 (읽기만 · 이름 없음)
scripts/console.py                콘솔 출력 도우미 — cp949 콘솔이 못 찍는 글자로 스크립트가 멈추지 않게
scripts/rooms_drive.py            피클1 작업방 요청 · 답을 구글 드라이브 폴더로 (가림 · 20KB · _처리함)
scripts/register_task.ps1         Windows 작업 스케줄러에 JinServer 상주 등록 / 해제 / 상태
docs/LIVE-DATA.md      연동 구조 · 갱신 방법 · 무엇이 실제 값인지
data/runtime-state.json  (서버가 만듦 · Git 제외) 지시 큐 · 승인 결정 · 설정
data/command-queue.json  (서버가 만듦 · Git 제외) 대표님 작업 지시 원장
data/server-logs.json    (서버가 만듦 · Git 제외) 실행 로그 (화면의 '실행 로그' 드로어)
data/pickle-drive.json   (서버가 만듦 · Git 제외) 피클 드라이브 켜기 · 폴더 · 확인 주기
```

### 데모 / LIVE 전환
- 상단 배지: LIVE면 `LIVE · 12/12 14:22`, 데모면 `DEMO`.
- **설정 → 데이터 모드**에서 `LIVE 데이터 / 데모 데이터` 를 고르고, `지금 새로고침` 으로 `data/live-state.json` 만 다시 읽습니다.
- LIVE 갱신: 화면의 `↻ 지금 동기화`(서버가 `data/live-state.local.json` 에 씀). 저장소 파일을 손으로 다시 만들 때는
  `python scripts/collect_live_sources.py --out sources --skip kakaobot && python scripts/build_live_state.py --sources sources`
  (기본값이 안전한 쪽입니다 — 그냥 돌리면 공개본이라 비공개 저장소 `mm-kakaobot` PR 제목을 '비공개 저장소 PR' 로, 작업 브랜치 이름
  `headRefName` 은 'private-branch' 로 가립니다. `--public` 을 붙여도 같습니다. PC 화면용 `live-state.local.json` 만 `--local` 로
  제목 · 브랜치 이름까지 그대로 만듭니다 — 서버 동기화가 그렇게 부릅니다.)
- 서버가 LIVE 파일을 새로 만들면(24시 자동 루프 · 루프 1회 · 큐의 동기화 지시) **열려 있는 화면이 몇 초 안에 따라갑니다.**
  2.5초마다 받는 `/api/queue` 의 `liveAt`(파일 도장)이 바뀌면 파일을 다시 읽고, 내용이 다를 때만 화면을 바꿉니다.
  글을 쓰는 중이거나 시트가 열려 있으면 끝날 때까지 미룹니다. 다시 연 화면도 저장본이 옛 파일을 바탕으로 했으면 새 파일을 씁니다.
  어느 경우든 화면에서 바꿔 둔 것(시간표 · 알림 · 일시정지 · 한도 · 내린 지시 · 교대 로그)은 이어 붙입니다.
- **데모 데이터를 보는 중**에 `↻ 지금 동기화` 를 누르면 서버의 LIVE 파일만 새로 만들고 화면은 데모 그대로 둡니다
  (서버가 없으면 LIVE 데이터로 바꾼 뒤 누르라고 알려 줍니다). 표시는 DEMO 인데 내용만 LIVE 로 바뀌는 일이 없습니다.

### 상태 모양
| 키 | 뜻 |
| --- | --- |
| `teams[]` | 팀(id: lead/promo/field/publish) · 이름 · 담당자 · 상태 · 사용률 · 7일 이력 |
| `shiftPlan` | 24시 교대 타임라인 레인별 가동 구간과 70% 한도 교대 지점 |
| `handoffs[]` | 팀 사이 핸드오프 기록(시각 · 보낸/받는 팀 · 종류 · 상태) |
| `loopSteps[]` | 5단계 이름 · 시간대 설명 · 기본 담당 팀 |
| `loops[날짜].steps[].tasks[]` | 날짜별 단계와 태스크(상태: 완료·진행 중·대기·오류, 입력/산출물, 연결 승인) |
| `approvals[]` | 되돌리기 힘든 일(PR 머지)의 승인 대기함 |
| `outputs[]` | 팀 결과물(`type: pr` PR 카드 · `type: file` 점검 기록)과 승인 연결, PR 지표 · 검사 목록 |
| `queue[]` / `shifts[]` | 팀 작업 큐와 교대 로그 |
| `settings.autonomy` | 자율 권한(작업 배정 · PR 머지, 자동 / 승인) |
| `settings` | 시간표 · 한도 규칙 · 연결 · 화면/알림 (`budget` 은 있을 때만) |

단계 상태는 저장하지 않고 **태스크 + 승인 대기**에서 계산합니다.
실제 API를 붙일 때는 `data/mock-state.js`와 같은 모양으로 `GET /api/state`를 만들고
`app.js`의 `loadState()`만 `fetch`로 바꾸면 화면 코드는 그대로 씁니다.

승인·보류·설정 상태는 브라우저 `localStorage` 에 저장되고(서버가 있으면 서버에도), 키는 모드별로 나뉩니다 —
LIVE `manmul-jin.v5.live` · DEMO `manmul-jin.v5.demo` (고른 모드는 `manmul-jin.mode`).
**설정 → LIVE 값으로 되돌리기 / 데모 초기화** 로 그 모드 저장만 지웁니다. 저장값 형식은 `v: 6` 입니다.

### 키보드
`⌘K` / `Ctrl+K` 빠른 검색 · `↑↓` 결과 이동 · `Enter` 열기 · `Esc` 닫기 · `1~4` 화면 이동

## 지난 버전 기록

아래는 버전마다 붙인 것과 그때의 검증 기록입니다. 12/13 에 뺀 현장 · 홍보 · 초안 · 금지 문구 검사는 지금 코드에 없고,
지금 동작과 다른 표와 설명은 고쳐 두었습니다.

### v5 검증
- Playwright로 PC 1280×800 · 모바일 390×844 전수 테스트: **96/96 통과**, **JS 콘솔 오류 0건**, **가로 넘침 0px**.
- 스크린샷: `downloads/jin_v5_loop_pc.png` · `jin_v5_loop_mobile.png` · `jin_v5_team_pc.png` · `jin_v5_preview_pc.png`
  (추가: `jin_v5_reel_pc.png` · `jin_v5_settings_pc.png` · `jin_v5_cmdk_pc.png` · `jin_v5_team_mobile.png` · `jin_v5_fab_mobile.png`)

### LIVE 연결 검증 (v5.1)
- 실제 데이터(12/12 14:22 동기화) 상태로 PC · 모바일 전수 테스트 — 결과는 `downloads/jin_live_loop_pc.png` ·
  `jin_live_outputs_pc.png` · `jin_live_loop_mobile.png` 와 함께 보고서에 남겼습니다.
- 테스트: `python /workspace/scratch/test_live.py` (레포 밖, 재현용) — LIVE 배지 · 탭 4개 · 주간 스트립 · 태스크/팀원/핸드오프 시트 ·
  승인함/미리보기/가드 · ⌘K 검색 · LIVE↔DEMO 전환 · `file://` 폴백까지 확인합니다.

### 인계 핀 겹침 · 모드별 저장 분리 (v5.2)
- **인계 핀**: 24시 교대 타임라인에서 핀 두 개가 같은 시각(또는 20px 안쪽)에 놓이면
  `layoutShiftPins()` 가 실제 폭을 재서 아래 줄로 내리고, 제 축까지 옅은 선으로 이어 둡니다.
  겹친 핀이 서로를 가리지 않아 **둘 다 누를 수 있습니다** (화면 폭이 바뀌면 다시 배치).
- **저장 키 분리**: `manmul-jin.v5.live` / `manmul-jin.v5.demo`. DEMO에서 연습한 체크·승인·설정이
  LIVE 탭 전환으로 덮어쓰이거나 사라지지 않습니다. 예전 통합 키 `manmul-jin.v5`는 같은 모드일 때 한 번만 옮겨 옵니다.
  자세한 표는 `docs/LIVE-DATA.md` 1장.
- 테스트: `python /workspace/scratch/test_pins_storage.py` — PC 1280×800 · 모바일 390×844에서
  핀 5개가 서로 겹치지 않고 각자 열리는지, DEMO↔LIVE를 두 번 오가도 각자 체크·문구가 남는지, 옛 키 이동까지 **63/63 통과**.
  스크린샷: `downloads/jin_v52_pins_pc.png` · `jin_v52_pins_mobile.png`

### 로컬 백엔드 + 실시간 UX (v5.3)

화면만 있던 v5.2 에 **실제로 도는 백엔드**(`server.py`)와, 그게 도는 걸 눈으로 보는 UX 를 붙였습니다.
외부 패키지 없이 Python 3 표준 라이브러리만 씁니다.

| API | 하는 일 |
| --- | --- |
| `GET /api/health` | 서버 연결 · 모드(`local-backend`) · 마지막 동기화 · 큐/로그 건수 · 원천 파일 목록 |
| `POST /api/sync` | `collect_live_sources.py` → `build_live_state.py` 를 **실제로 실행**해 `data/live-state.json` 을 새로 만듭니다 |
| `GET/POST /api/runtime` | 브라우저에서 내린 **지시 큐 · 승인 결정 · 자율 권한 · 시간표 · 한도 설정**을 `data/runtime-state.json` 에 영속 저장 |
| `POST /api/actions/command` | 작업 지시를 `data/command-queue.json` 에 기록하고 실행 로그를 돌려줍니다 |
| `POST /api/actions/decision` | 승인 / 보류 / 재시도 / 다시 올림 결정을 기록합니다 |
| `GET /api/logs` | 최근 백엔드 실행 로그 (동기화 · 지시 · 결정 · 저장) |
| `GET/POST /api/watchdog` | 자동 감시 상태 · 설정 — `{enabled, staleMin, pickleStaleMin, alertStreak, cooldownMin, maxPerHour, quietStart, quietEnd, watchKakaobotOff}`(값은 이 PC 화면에서만 바꿈 · `{tick: true}` 로 지금 한 번 점검) |
| `GET/POST /api/briefing` | 아침·저녁 브리핑 상태 · 설정 — `{enabled, sendKakao, morningAt, eveningAt, pollSec}` · `{build: true, slot, send}` 로 미리보기 · 카톡 보내기 |

**화면 쪽**
- 헤더: `● 서버 연결됨` / `정적 미리보기` 상태 점(모바일은 `연결`·`정적` 글자) · **`↻ 지금 동기화`**(로딩 스피너 → 완료 토스트
  "최신 데이터로 동기화했어요") · **`실행 로그`**(건수 배지).
- **실행 로그 드로어**(PC 좌측 / 모바일 아래에서 올라옴): 서버가 실제로 실행한 일이 시간순으로 쌓입니다
  — `원천 수집 시작 → 원천 N개 저장 → LIVE 상태 생성 시작 → 동기화 완료(초)` · `작업 지시 접수` · `대표 결정 · 승인`.
- 작업 지시·승인에는 저장 위치가 붙습니다 — 서버 연결 시 **`서버 저장됨`**, 정적 모드면 **`브라우저 임시 저장`**.
  새로고침해도 서버에 남은 지시·설정이 되살아납니다(`localStorage` 를 지워도 복원).

**안전장치**
- `sources/` 는 **서버가 절대 내보내지 않습니다**(동·호수·고객 이름이 들어갈 수 있는 원천).
  윈도우에서 이름의 대소문자 · 끝의 점 · 짧은 이름(`SOURCE~1`)으로 바꿔 불러도 막습니다 — `data/telegram.json` 처럼 막아 둔 다른 파일도 같습니다.
- 원천이 하나도 없거나 빌드가 실패하면 **기존 `data/live-state.json` 을 지우지 않고** 그대로 둡니다(안전 폴백).
  새 파일은 임시 파일에 만든 뒤 형식·개인정보 검사를 통과해야 바꿔치기합니다.
- 런타임 파일 3종은 `.gitignore` 에 있어 커밋되지 않습니다. 서버가 없으면 화면은 지금처럼 `localStorage` 로 계속 돕니다.
- 서버는 기본 `127.0.0.1` 에만 열립니다. 휴대폰에서 보려면 설정의 **휴대폰에서 Jin 화면 보기** 를 켜세요
  (서버 전체를 여는 `--host 0.0.0.0` 도 그대로 됩니다). 어느 쪽으로 열어도 다른 기기는 **보기만** 됩니다 —
  지시 · 승인 · 동기화 · 실제 AI 실행 스위치 · AI 계정 설정 · 작업방/칸반 바꾸기 같은 바꾸는 요청(POST)은 전부
  이 PC 의 화면(주소창 `127.0.0.1` · `localhost`)에서만 되고, 계정 사용량 · 텔레그램 설정은 보기도 이 PC 에서만 됩니다 —
  요청을 보낸 주소가 이 PC 자신인지 봅니다.

**검증 (2026-12-12)** — 서버를 실제로 띄우고 Playwright 로 PC 1280×800 · 모바일 390×844 **43/43 통과**:
`/api/health` 배지 · `↻ 지금 동기화` → `/api/sync` → 실행 로그 증가 · 지시가 `command-queue.json` 에 기록 ·
승인이 `runtime-state.json` 결정 로그에 기록 · `localStorage` 삭제 후 새로고침 복원 · 정적 모드(`http.server`) 폴백 콘솔 오류 0건 ·
가로 넘침 0px · JS 콘솔 오류 0건. 스크린샷: `downloads/jin_ux_backend_pc.png` · `downloads/jin_ux_backend_mobile.png`.

### 24시 자율 실행 엔진 · 큐 워커 · PC 진단 (v5.4)

v5.3 까지는 `POST /api/actions/command` 가 지시를 `data/command-queue.json` 에 **쌓기만** 했습니다.
v5.4 는 그 큐를 실제로 집어 가는 **워커**, 시간이 되면 스스로 도는 **24시 스케줄러**, 이 PC 가 돌 수 있는지 보는 **진단**을 붙였습니다.
여전히 Python 3 표준 라이브러리만 씁니다 (`pip install` 0개).

**① 작업 큐 워커 (`CommandWorker`, 백그라운드 스레드)**
- `queued` 항목을 **오래된 것부터** 집어 `running` → `done` / `failed` 로 옮기고
  `started_at` · `finished_at` · `duration_ms` · `result_summary` · `executor`(누가 맡았는지)를 남깁니다.
- 지시 한 줄을 읽어 실행기를 고릅니다.

| 지시에 이런 말이 있으면 | 실행기 | `mode` | 하는 일 |
| --- | --- | --- | --- |
| 동기화 · 새로고침 · sync · 수집 · 업데이트 | 동기화 | `live-sync` / `sync-fallback` | `collect_live_sources.py` → `build_live_state.py` 실제 실행 (원천이 없거나 줄면 기존 LIVE 보존) |
| 진단 · doctor · 점검 · PC 상태 | PC 진단 | `local-check` | `scripts/doctor.py --json` 결과를 요약 (`정상 N · 확인 N · 실패 N`) |
| claude · 클로드 · codex · 코덱스 · cli | CLI 점검 | `live-cli` / `local-check` | CLI 가 있으면 `--version` 으로 연결 확인, 없으면 내장 로컬 점검으로 **명확히 구분** |
| 그 밖의 지시 | 기록 | `dry-run` | 외부로 아무것도 보내지 않고 지시만 기록 (연락처·동호수·주민번호 표현은 감지해 알림) |
| 재시도 결정이 넣은 후속 작업 | `재점검 · {제목}` | 위 규칙대로 | 결정한 건의 제목으로 다시 실행합니다 |

- **AI 팀 70% 자동 교대**: 팀별 오늘 사용률 = LIVE 팀 사용률(기준값) + 오늘 워커가 맡은 작업 × 5%p.
  설정 상한(기본 70%)에 닿은 팀이면 **클로드 → 코덱스1 → 코덱스2 → 피클** 순서로 다음 가용 팀에 넘기고,
  실행 로그에 `한도 교대 · 클로드 → 코덱스1 (클로드 100% ≥ 70% 기준)` 처럼 **사유를 남깁니다**.
  (실제 모델 콘솔의 잔여량을 읽는 값이 아니라, 이 허브가 아는 작업량으로 만든 추정치입니다.)
  설정의 `한도에 닿으면 다음 모델로 교대` 를 끄면(`runtime-state.json` 의 `settings.limit.autoSwitch: false`) 한도를 보지 않고
  요청한 팀이 그대로 맡으며, 한도를 넘긴 채 맡았을 때는 로그에 `한도 교대 꺼짐 — 클로드 가 한도를 넘긴 채 맡습니다` 를 남깁니다.
  `/api/queue` · `/api/scheduler` 의 `autoSwitch` 로 지금 값을 돌려줍니다.
- **팀 일시정지**: AI 팀 상세의 `일시정지` 를 누르면 `runtime-state.json` 의 `settings.pausedTeams` 에 남고,
  워커는 그 팀을 건너뛰어 새 지시를 체인의 다음 팀에 맡깁니다(로그 `일시정지 교대 · 클로드 → 코덱스1`).
  이미 도는 일은 그대로 끝나고, 적어도 한 팀은 남겨 둬야 해서 마지막 팀은 멈출 수 없습니다. `다시 맡기기` 로 풉니다.
- `POST /api/actions/command/{id}/cancel` — 대기 중이면 바로 취소(실행 안 함), 실행 중이면 **취소 요청**을 남겨
  하던 단계까지만 마치고 `canceled` 로 끝냅니다.
- `POST /api/actions/command/{id}/retry` — 끝난 작업을 **대기열 맨 앞**으로 되돌리고 `재실행 N회` 를 남깁니다.

**② 24시 루프 스케줄러 (`LoopScheduler`, 백그라운드 스레드)**
- `runtime-state.json` 의 `scheduler` 설정을 따릅니다 — `enabled`(기본 켜짐) · `sync_interval_min`(기본 30분) · `auto_stage_check`.
- `nextAt` 이 되면 **동기화 1회 + 지금 루프 단계 점검**(1~5단계: 00:00 밤사이 수집 · 06:17 아침 점검 · 09:00 낮 작업 실행 ·
  18:00 저녁 검수·승인 · 21:00 마감 점검은 LIVE 시간표 값 위에 화면에서 바꾼 시각 · 켜기/끄기를 얹어 따릅니다)을 돌고
  `lastCycleAt` · `nextAt` · `cycles` · `lastCycle` 을 남깁니다.
- `POST /api/scheduler` 로 켜기/끄기 · 주기 변경 · `run_now`(지금 1회) 를 할 수 있고, 모든 사이클은 실행 로그에 남습니다.

**③ PC 환경 자가 진단 (`scripts/doctor.py` + `GET /api/doctor`)**
- 11항목: `python` · `git`(저장소 여부) · `gh` · `claude` · `codex` · LIVE 데이터(신선도·형식) · 카톡봇 ·
  `sources/`(원천 개수) · `data/` 쓰기 권한 · 포트 바인딩(이 서버가 쓰는지 / 비었는지) · HTTP 가드(`sources/` · 런타임 JSON 이 403/404 인지).
- 응답은 **절대 경로 · 사용자 이름 · 계정 · 토큰을 내보내지 않습니다.** 경로는 `data/live-state.json` 같은 저장소 기준 이름만 씁니다.
- 없는 CLI 는 실패가 아니라 `확인`으로 두고, 계속 돕는 방법(내장 로컬 점검)을 힌트로 답니다.

**④ 승인 결정 후속 연동**
- `POST /api/actions/decision` 에서 `retry` 는 **`재점검 · {제목}`** 을 큐에 넣고(`source: decision`) 실행 로그에 바로 남깁니다.
  `approve` 는 결정만 기록합니다. 게시 · 발송 같은 바깥 일은 Jin 이 하지 않습니다.

**API (v5.4 추가분)**

| API | 하는 일 |
| --- | --- |
| `GET /api/queue` | 큐 항목 + 통계(대기/실행/완료/실패/취소) + 워커 상태 + 스케줄러 상태 (화면이 2.5초마다 폴링) |
| `GET /api/scheduler` | 스케줄러 설정 · 지금 단계 · 다음 실행 · 팀별 사용률 · 교대 기준 |
| `POST /api/scheduler` | `enabled` · `sync_interval_min` · `auto_stage_check` · `run_now` |
| `GET /api/doctor` | PC 진단 11항목 JSON (짧게 캐시) |

**화면 (v5.4)**
- **헤더 아래 24시 바** — `24시 자동 루프 ON/OFF` 스위치, `다음 18:21 · 15분마다 동기화 · 4단계 저녁 정산`, 팀별 사용률 칩과
  70% 기준선이 그어진 게이지, `주기(15/30/60/120분)` · `지금 1회` · `PC 진단` 버튼.
- **실시간 작업 큐 카드** — `AI 팀 체계`(전체 8건)와 `팀 결과·승인함`(최근 3건) 화면. 방금 보낸 지시가
  **대기 중 → 실행 중 → 완료/실패/취소**로 2.5초 폴링으로 바뀌고, 각 줄에 **취소 · 재실행** 버튼이 있습니다.
- **실행 로그 드로어** — 로그 위에 큐 패널(작업 · 팀 · mode · 소요 · 재실행 횟수)이 함께 뜨고, 로그 종류에 `루프 · 교대`가 추가됐습니다.
- **설정 → PC 환경 진단** — `내 PC 연결 점검 (Doctor)` 를 누르면 11항목 체크리스트(정상/확인/실패 · 설치 힌트)가 뜹니다.
- **설정 → 24시 자동 루프** — 켜기/끄기 · 주기 · 지금 단계 · 다음 실행 · 사이클 횟수 · 팀 사용률 표 · 단계 점검 스위치 · 지금 1회.

**Windows 에 24시간 상주시키기**
```powershell
powershell -ExecutionPolicy Bypass -File scripts\register_task.ps1            # 로그인할 때 자동 시작 (관리자 권한 불필요)
powershell -ExecutionPolicy Bypass -File scripts\register_task.ps1 -Status    # 마지막/다음 실행 시각
powershell -ExecutionPolicy Bypass -File scripts\register_task.ps1 -Unregister
```
`server.py` 하나에 워커 · 스케줄러가 같이 들어 있어서, 이 작업 하나만 살아 있으면 24시 엔진이 계속 돕니다.
잠깐 점검만 하고 싶으면 `python server.py --no-worker` 로 HTTP 만 띄웁니다.

### 허브 지킴이 (Windows, 선택)

로그인 중 10분마다 JinKeeper가 허브를 확인합니다. 포트가 비었을 때만 다시 켜며, 연속 실패 시 최근 1시간에 3번까지만 시도합니다. 다른 프로그램이나 응답이 늦은 허브는 그대로 둡니다.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\register_task.ps1 -Keeper
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\register_task.ps1 -Keeper -Status
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\register_task.ps1 -Keeper -Unregister
```

일부러 끌 때는 `powershell -NoProfile -ExecutionPolicy Bypass -File scripts\stop_jin.ps1`을 사용하세요. 중지 표시(`data/keeper-hold.local.json`)가 남아 자동 복구를 쉽니다. 직접 허브를 다시 켜면 다음 정상 확인 때 표시가 지워집니다. 확인 기록은 `data/keeper.log`에 남습니다.

**안전 (v5.4 에서도 그대로)**
- 워커는 **이 PC 안에서 읽고 만드는 일만** 합니다. 게시 · 전송 · 결제 같은 외부 행동은 하지 않고 `dry-run` 으로 남깁니다.
- 원천이 일부만 모여 PR 카드가 크게 줄면(40% 미만) **기존 `data/live-state.json` 을 그대로 둡니다** (`source_gap` 안전 폴백).
  24시 자동 루프가 깃허브 조회 실패를 만나도 대표님이 보던 화면이 망가지지 않습니다.
- `sources/` · 런타임 JSON 3종 · `..` 경로는 계속 HTTP 로 나가지 않습니다(403/404). 서버는 기본 `127.0.0.1` 전용입니다.
- `data/live-state.json` 은 테스트 · 동기화로 덮어써도 **레포 원본은 커밋에서 보존**합니다.

**검증 (2026-12-12)** — 실제 `server.py` + Playwright.
- API 통합 43/43 · UI 전수 68/68 통과. PC 1280×800 · 모바일 390×844 · 정적 폴백(`http.server`) 모두 **JS 콘솔 오류 0건 · 가로 넘침 0px**.
- 확인한 것: 지시 → 워커 실행(동기화 12~15초 · 진단 · dry-run) · 한도 교대 로그 · 취소/재실행 · 스케줄러 켜기/끄기 · 주기 변경 ·
  지금 1회 사이클 · 승인 후속 큐 · 진단 12항목 · 드로어 큐 패널 · 정적 모드 안내.
- 스크린샷: `downloads/jin_v54_pc.png` · `jin_v54_team_queue.png` · `jin_v54_log.png` · `jin_v54_mobile.png` ·
  `jin_v54_mobile_queue.png` · `jin_v54_doctor.png` · `jin_v54_sched.png`

---

## v5.5 — 실제 AI 코딩 실행 엔진 (2026-12-12)

v5.4 가 큐와 스케줄러로 **일을 굴리는 틀**이었다면, v5.5 는 그 일을 **실제로 하는 엔진**입니다.
일반 지시가 `dry-run` 기록만 남기던 자리에 `scripts/ai_runner.py` 가 들어갔습니다. 표준 라이브러리만 쓰고 외부 패키지는 0개입니다.

### 1. 실행 유형 · 대상 저장소
지시 한 줄과 함께 **실행 유형**을 고릅니다 (`24시 AI에 작업 지시` 카드 · 모바일 `빠른 지시` 모달).

| 유형 | 하는 일 | 모드 |
| --- | --- | --- |
| `자동` | 문장을 읽어 아래 중 알맞은 실행기를 고릅니다 | — |
| `💻 코딩·테스트` | `claude`/`codex` CLI 가 있으면 비대화형(60초 제한)으로 실행하고, 없으면 `git status`·최근 커밋·`git diff --stat`·`py_compile`·`unittest`·`data/*.json`·`node --check` 를 실제로 돌립니다 | `live-cli` / `local-check` |
| `🔄 동기화` | 원천 수집 → `data/live-state.json` 생성을 실제로 돌립니다 | `live-sync` / `sync-fallback` |
| `🩺 PC 진단` | `scripts/doctor.py` 12항목을 돌립니다 | `local-check` |

- 코딩 대상은 `Jin` · `manmool` · `hyeonjang` 중에서 고릅니다.
- 유형을 고르지 않으면 `자동` 이고, 코딩·동기화·진단은 **코덱스2(개발·점검팀)** 로 배정됩니다.
- 대표님이 팀을 직접 고르면 그 선택을 그대로 씁니다.

### 2. 실행 상세 (`상세·결과 보기`)
큐 워커 줄과 `팀 결과·승인함` 의 **AI 실행 기록** 카드에서 상세를 엽니다.

- **모드 배지** — `live-cli` · `local-check` · `dry-run` · `동기화` · `sync-fallback`
- **프롬프트 · 터미널 출력 · 표준 오류** — 실제 stdout/stderr (경로 · 토큰 · 개인정보 마스킹)
- **`git diff --stat` · `git status --short`** — 저장소에 남은 변경
- **점검 항목** — git · py_compile · unittest · JSON · CLI 실행 결과를 정상/확인으로
- **`재실행`** — 연결된 큐 작업을 다시 대기열에 넣습니다

### 3. 저장 위치
| 파일 | 내용 |
| --- | --- |
| `data/ai-runs/{run_id}.json` | 실행 상세(프롬프트 · 모드 · 종료코드 · 소요시간 · 출력 · diff) — **API 로만** 읽습니다 |
| `data/repo-paths.json` | (선택) 대상 저장소 경로. 없으면 형제 폴더 · `JIN_REPO_<NAME>` 환경변수 순으로 찾습니다 |

`data/ai-runs/` 는 `.gitignore` 에 있고 HTTP 로는 403 입니다. `data/live-state.json` 은 동기화가 성공했을 때만 새 파일로 바꿔치기하며, 레포 원본은 커밋에서 건드리지 않습니다.

### 4. API (v5.5 추가분)
| API | 하는 일 |
| --- | --- |
| `POST /api/actions/command` | `text` · `team` · `who` 에 **`kind`**(auto/coding/sync/doctor) · **`repo`**(Jin/manmool/hyeonjang) 추가 |
| `GET /api/runs?limit=20` | 최근 실행 기록 목록(요약 · 모드 · ok) |
| `GET /api/runs/{id}` | 실행 상세 전체 |
| `GET /api/health` | `ai.engine` · `ai.runs` 추가 |

### 5. 안전
- 외부 **게시 · 전송 · 결제 · 푸시 · 커밋**은 하지 않습니다. 점검 결과와 기록만 만듭니다.
- 실행 기록의 절대 경로 · 홈 경로 · 토큰(`ghp_` · `sk-` · `xox` · `Bearer`) · 주민번호 · 동·호수 · 이메일은 마스킹합니다.
- CLI 가 없는 PC 에서도 죽지 않고 `local-check` 로 내려갑니다.
- `data/ai-runs/` · `sources/` · 런타임 JSON 은 정적 서빙에서 403/404 입니다.

### 6. 검증 (2026-12-12)
- **API 통합 46/46** · **UI 전수 54/54** 통과. PC 1280×800 · 모바일 390×844 · 정적 폴백(`http.server`) 모두 **JS 콘솔 오류 0건 · 가로 넘침 0px**.
- 확인한 것: content 초안 7채널 + 가드 통과 · coding local-check(git/py_compile/unittest/JSON) · 다른 저장소(manmool) · 없는 저장소 실패 기록 · auto 추론 · doctor · sync 실행기 · 가짜 `claude` CLI 로 live-cli · 민감정보 마스킹 · `/api/runs` · `/api/outputs` · 정적 403.
- UI: 실행 유형 칩 5개 · 저장소 선택 · 지시 모달(모바일) · 상세 모달의 모드 배지/터미널/diff/점검/초안/복사/재실행 · 실행 기록 카드.
- 스크린샷: `downloads/jin_v55_pc_coding.png` · `jin_v55_pc_detail.png` · `jin_v55_pc_draft.png` · `jin_v55_mobile.png` · `jin_v55_mobile_detail.png` · `jin_v55_static.png`

---

## v5.6 — T3 라운드 검증 루프 · 중단 조건 · 라이트/다크 (2026-12-12)

v5.5 의 코딩 실행은 **한 번 만들고 한 번 검토**했습니다. v5.6 은 그 자리를
**1 · 만들기 → 2 · 검토하기 → 판정** 을 통과할 때까지 되풀이하는 **T3 라운드 루프**로 바꿨습니다.
정적 시안이 아니라 `scripts/ai_runner.py` + `server.py` 안에서 실제로 도는 루프입니다.

### 1. 라운드 루프
| 단계 | 하는 일 | 기록 |
| --- | --- | --- |
| **1 · 만들기** | `claude` CLI 가 있으면 비대화형(60초)으로 실행하고, 없으면 점검 대상(변경점 · 파일 수 · git 상태)을 실제로 준비합니다 | `make.mode`(`live-cli`/`local-check`) · 변경 파일 · diff · 소요 |
| **2 · 검토하기** | `py_compile` · `unittest` · `git diff --stat` · `data/*.json` · JS 문법(`node --check`, 없으면 간이 구조 검사)을 실제로 돌립니다 | `issues_found`(+목록) · `tests_passed`/`tests_total` · 검사 항목 |
| **판정** | 아래 중단 조건 4종을 그대로 적용해 `passed` · `retry` · `stopped` 를 정합니다 | `verdict` · 이유 · 다음 라운드 |

- 통과하지 못하면 **고칠 점을 들고 1번으로 돌아갑니다**(`retry`). 2라운드부터는 그 고칠 점이 CLI 프롬프트에 그대로 들어갑니다.
- 기본값은 **켜짐 · 최대 3라운드**(1~5). 지시할 때 `loop: {enabled, maxRounds}` 로 한 건마다 바꿀 수 있습니다.
- 통과하면 `ask_before_commit_pr` 규칙에 따라 **`pending_approval`(커밋·PR 승인 대기)** 로 넘어갑니다. 엔진은 커밋·푸시를 직접 하지 않습니다.

### 2. 중단 조건 4종 — `data/runtime-state.json` 의 `loop_rules`
| 키 | 기본 | 뜻 |
| --- | --- | --- |
| `require_tests_pass` | `true` | 테스트(`py_compile`·`unittest`)가 통과해야 통과 |
| `require_zero_issues` | `true` | 고칠 점이 0건이어야 통과 |
| `stop_on_no_progress` | `true` | 이전 라운드보다 고칠 점이 줄지 않으면 반복 대신 **안전 중단**(`stopped_no_progress`) |
| `ask_before_commit_pr` | `true` | 커밋·PR 은 자동 실행하지 않고 **승인 대기**로 넘김 |
| `maxRounds` | `3` | 최대 라운드(1~5). 다 돌면 `stopped_max_rounds` |

- `루프 규칙 · 설정` 탭의 **`T3 라운드 루프 · 중단 조건`** 카드에서 체크박스 4개 + 최대 라운드 `−/+` 로 바꿉니다.
  바꾸는 즉시 `POST /api/runtime` 으로 저장되고 카드 아래에 **`✓ 서버 저장됨 · data/runtime-state.json`** 이 표시됩니다.
- 서버가 없으면(정적 미리보기) 같은 값이 브라우저에 남고 **`브라우저 임시 저장`** 으로 표시됩니다.

### 3. 일시정지 / 재개
- `POST /api/actions/command/{id}/pause` · `/resume` — **실행 중인 루프**를 단계 사이(만들기 앞 · 검토 앞 · 판정 앞)에서 멈추고 다시 폅니다.
- 큐 줄에 **`일시정지` / `재개`** 버튼이 생기고, 멈춰 있는 동안 `paused: true` · `일시정지` 표시, 큐 통계에 `paused` 가 잡힙니다. 실행 로그에 `루프 일시정지` · `루프 재개`(멈춘 시간)가 남습니다.
- 대기 중(`queued`)이거나 끝난 작업에 누르면 `409 not_running` 과 이유를 돌려줍니다.

### 4. 라이트 / 다크 모드
- 헤더의 **해/달 버튼**으로 바꿉니다. `<html data-theme="light|dark">` + `localStorage('manmul-jin.theme')` + `POST /api/runtime {ui:{theme}}` 로 저장되어 다른 브라우저에서도 같은 모드로 뜹니다(브라우저에 저장값이 없을 때만 서버 값을 씀).
- 다크 모드는 라이트 화면을 그대로 두고 **변수 + 바탕색만** 갈아 끼웁니다 — 카드 · 배지 · 모달 · 시트 · 표 · 차트(미터/스파크) · 상단바 · 하단 탭바 · 간트 블록 · 칸반까지.
- 자동 검사(아래 7번)로 **양쪽 모드 가로 넘침 0px · 본문 대비 3:1 미만 0건 · 다크에 밝게 남는 판 0건**을 확인합니다.

### 5. API (v5.6 추가분)
| API | 하는 일 |
| --- | --- |
| `POST /api/actions/command` | **`loop`**(`{enabled, maxRounds}` 또는 `true/false`) 추가 — 없으면 켜짐·3라운드 |
| `POST /api/actions/command/{id}/pause` · `/resume` | 실행 중 루프 일시정지 · 재개 |
| `GET /api/actions/command/{id}` | 작업 하나의 지금 상태(일시정지 포함) |
| `POST /api/runtime` | **`loop_rules`** 저장(불리언 4 + `maxRounds`, 범위 보정) · **`ui.theme`** |
| `GET /api/runtime` · `/api/health` | `loop_rules` · `loop.paused` · `queue.paused` |
| `GET /api/runs` · `/api/runs/{id}` | `loopEnabled` · `loopStatus` · `loopRounds` · `loopMax`, 상세에는 **`loop.rounds[]`**(make/review/verdict) |

### 6. 파일 · 테스트
| 파일 | 내용 |
| --- | --- |
| `scripts/ai_runner.py` | `normalize_loop_rules` · `_make_pass` · `_review_pass` · `_verdict_of` · `_coding_loop` · `_js_structure_problems` |
| `server.py` | `loop_rules` 정규화 · `pause_gate` · `pause_item` · `/pause` · `/resume` |
| `tests/test_loop_engine.py` | 규칙 정규화 · 판정 7경로 · 실제 `_review_pass` · **1라운드 실패 → 2라운드 통과**(훅) · 진전 없음 중단 · 최대 라운드 · 일시정지 게이트 · 취소 · 루프 끔 |
| `tests/test_server_loop.py` | `loop_rules` 저장/보정 · `enqueue` 의 `loop` · `pause`/`resume` 상태 · `pause_gate` 가 실제로 기다렸다 재개 · `queue_stats.paused` |

`python3 -m unittest discover -s tests -q` → **28개 통과**(약 4.5초). 이 테스트가 라운드마다 검토 단계에서 실제로 돌아 `tests_passed/tests_total` 이 됩니다.
모의 검증 훅(`hooks=`)은 **테스트에서만** 넘기고 운영 경로는 넘기지 않습니다 — 운영 중 허위 라운드 기록을 만들지 않습니다.

### 7. 검증 (2026-12-12)
- **단위 28/28** · **API 통합 36/36**(`test_v56_api.py --strict-git`, 커밋 뒤 재확인) · **UI 전수 57/57**(`test_v56_ui.py`).
- UI: PC 1280×800 라이트·다크 · 모바일 390×844 다크 · 정적 폴백(`http.server`) — **JS 콘솔 오류 0건 · 가로 넘침 0px · 대비 3:1 미만 0건 · 다크 밝은 판 0건**.
- 확인한 것: 테마 토글(localStorage·서버) · T3 토글/스테퍼(1~5) · `loop_rules` 저장과 되읽기 · 실행 상세의 **3단 스텝 카드 + 라운드 탭 전환** · 큐의 **일시정지 → 서버 paused → 재개** · 정적 모드의 임시 저장 표시 · 정적 403/404 · `data/live-state.json` 원본 보존.
- 실제 라운드 기록: 이 저장소(테스트 28/28, 고칠 점 0)는 **1라운드 통과 · 승인 대기**, 문법 오류가 있는 검증 저장소는 **1라운드 되돌림 → 2라운드 진전 없음(안전 중단)**.
- 스크린샷: `downloads/jin_v56_dark_loop.png` · `jin_v56_light_loop.png` · `jin_v56_detail_rounds.png` · `jin_v56_mobile_dark.png`(+ `jin_v56_settings_dark.png` · `jin_v56_mobile_settings_dark.png` · `jin_v56_static_dark_settings.png`)

---

## 검사 — 저장소 안에서 돌리기 (2026-12-13)

```bash
python -m unittest discover -s tests -v       # 단위 + API 통합 (약 20초, 외부 호출 없음)
python scripts/build_live_state.py --check    # data/live-state.json 개인정보 검사
```

| 파일 | 무엇을 보나 |
| --- | --- |
| `tests/test_loop_engine.py` · `tests/test_server_loop.py` | v5.6 루프 규칙 · 판정 · 일시정지 (함수 단위) |
| `tests/test_account_usage.py` | 계정 사용량 읽기 (PR #2) |
| `tests/test_api.py` | 저장소를 임시 폴더로 복사해 `server.py` 를 실제로 띄우고 HTTP 로 확인 — 상태 · 정적 서빙과 `sources/`·런타임 파일·`data/backups/` 차단(403) · `loop_rules` 저장/보정 · 지시 접수 → 조회 → 일시정지 거절 → 취소 · 잘못된 입력 400 · 큐/실행 기록/스케줄러/로그 · 계정 사용량 로컬 전용 · 워커가 일반 지시를 끝까지 실행(dry-run) · `content` 유형 400 · `/api/outputs` 404 · 이 PC 의 `live-state.local.json` 을 대신 내보내고 저장소 파일은 그대로 · `/api/health` `errors`(24시간 필터 · 최대 5건 · 경로 가림 · 휴대폰 보기 `recent` 생략) · `read_json` 깨진 파일 기록 |
| `tests/test_state_backup.py` | 런타임 상태 자동 백업 · 복구 (Jin 계획 12차) — 누락 · 깨진 JSON 혼합 백업(`skipped`) · 같은 분 재백업 교체 · 7일 보존 경계(8일 전 삭제 · 7일 경계 · 6일 23시간 전 · 비정규 폴더 유지) · `--restore` 안전장치(`../` 거부 · 손상된 백업이 하나라도 있으면 덮어쓰지 않고 중단 · 빈 백업 거부 · `manifest.json` 미복사 · dry-run 무변경 · latest 선택) · CLI `--json` · `--restore` · `--dry-run` |
| `tests/test_error_log.py` | 공용 기록 한도 · 경로 가림 · 24시간 요약 · 서버와 같은 객체 사용 |
| `tests/test_error_wiring.py` | 스크립트의 예외 시 반환값과 실제 `/api/health`의 예외 기록 |
| `tests/test_server_split.py` | HTTP 응답 헤더 · 본문 오류 · 호출 시점 의존성 · 비PC POST 403 |
| `tests/test_pr_ci_tracking.py` | PR · 검사 추적 (Jin 계획 1차 · 6차 보완) — 수집기가 `mm-kakaobot` 을 검사 상태와 함께 모으고 한 저장소가 터져도 나머지를 마저 모으는지(가짜 `gh`) · 카톡봇 PR 이 결과물 · 개발·점검팀 루프에 들어가는지 · 기본값(공개본)과 `--local` 의 제목 · 작업 브랜치 이름(`headRefName`) 가리기(명령줄까지) · 작업방 답 · 요청 · 수정 요청 글의 PR 주소 · `owner/repo#n` · `PR #n` 추출과 중복 · **상한 12개는 최신 참조 우선**(오래된 것부터 빠짐) · 알 수 없는 번호는 링크를 지어내지 않음 · 실제 서버에서 LIVE 검사 배지(통과 · 실패) |
| `tests/test_rooms_followups.py` | 작업방 · 텔레그램 뒷손질 — 한 휴대폰이 막혀도 다른 휴대폰 · 받기는 계속 · 화면을 닫아도 답 파일 반영(실제 서버) · cp949 콘솔에서 서버 · 진단 스크립트가 멈추지 않음. 와이파이 공개 모드에서 이 PC 화면만 통과하는지는 `tests/test_rooms_review.py` |
| `tests/test_rooms_autorun.py` | 작업방 자동 실행 — 진짜 AI 는 부르지 않고 가짜 `claude` · `codex` 로 확인. 스위치가 꺼져 있으면 부르지 않음 · 한 번에 하나씩 오래 기다린 순서 · 수정 요청/중단/화면 등록 뒤 늦게 온 답은 버림 · 일시 정지 중 답은 두었다가 반영 · 실패하면 스스로 다시 하지 않음 · 코덱스는 읽기 전용 · 실제 서버에서 답 등록까지 |
| `tests/test_rooms_phone_create.py` | 휴대폰(텔레그램)에서 새 작업방 만들기 — 가짜 텔레그램으로만 확인. 켜지 않은 휴대폰 · 연결 안 된 대화방은 못 만듦 · 미리보기의 [만들기] 를 눌러야 만들어짐 · 지난 미리보기 · 30분 지난 미리보기는 듣지 않음 · `단계:` · `승인:` 읽기 · 자동 실행으로 만들기는 따로 켜고 '실제 AI 실행 허용' 이 켜져 있을 때만 · 한 시간에 12개까지 · 설정 API 는 이 PC 에서만 |
| `tests/test_rooms_phone_results.py` | 휴대폰(텔레그램)에서 결과 받기 — 가짜 텔레그램으로만 확인. 작업방이 끝나면 완료 알림이 한 번만 · 알림에는 답 앞부분만 · `/결과` 와 버튼으로 달라고 할 때만 답 전체 · 긴 답은 나눠서 [이어서 받기] · 텔레그램 글자 수 한도 안 · 끈 휴대폰 · 연결 안 된 대화방에는 안 감 · 예전에 끝난 방은 몰아 보내지 않음 · 설정 API 는 이 PC 에서만 |
| `tests/test_phone_view.py` | 휴대폰에서 Jin 화면 보기 — 실제 서버로 확인. 기본은 꺼짐 · 스위치는 이 PC 화면에서만 · 켜면 보기 전용 문이 열리고 끄면 닫힘 · 그 문으로는 읽기만 되고 바꾸는 요청은 전부 403 · 텔레그램 설정 · 계정 사용량 · PC 폴더 경로는 안 보임 · 남의 도메인 이름으로는 못 읽음 · Jin 을 다시 켜도 스위치가 그대로 · `--host 0.0.0.0` 으로 열어도 다른 기기는 지시 · 승인 · 동기화를 못 함 · 막아 둔 파일은 이름을 바꿔 불러도(대소문자 · 끝의 점 · 짧은 이름) 그 문으로 안 나옴 · 이 PC 에서만 다루는 작업방(휴대폰 공기계 답장 초안)은 그 문으로 목록에도 글에도 안 나옴 |
| `tests/test_droidpod.py` | 휴대폰 공기계(DroidPod) — 이 PC 에 띄운 가짜 DroidPod 으로만 확인. https · `/mcp` 주소만 · 연결 정보의 주소가 다르면 거절 · 기본 읽기 권한(답장은 켰을 때만 · 동의 페이지에서 줄인 권한을 따름) · authorization_pending → slow_down(+5초) → 승인 · 거절하면 다시 요청하지 않음 · 토큰 회전과 취소 · MCP JSON 답과 SSE 답 · 세션이 끝나면 한 번 다시 열기 · 같은 알림 한 번만 · 허용한 앱만 · 권한 · 답장 열쇠 없으면 안 보냄 · 같은 글은 같은 operation_id 로 한 번만 · 상태 API 에 토큰 · 코드 없음 · 정적 서빙 막기 · 답장 초안 작업방은 텔레그램으로 안 감 |
| `tests/test_settings_switches.py` | 설정 스위치가 실제 동작으로 이어지는지 — 한도 교대 스위치를 끄면 서버가 한도를 넘긴 팀에도 그대로 맡김(일시정지한 팀은 비켜 감) · 이상한 값을 보내도 서버가 그대로 · 실제 서버에 저장되고 `/api/queue` · `/api/scheduler` 로 돌아옴 · 알림은 처음 본 것만 한 번(node 로 계산 실행) · 연결 상태는 스위치가 아님 · 휴대폰은 표시 스위치만 · 데모 화면의 동기화는 화면을 바꾸지 않음 |
| `tests/test_rooms_drive.py` | 피클 드라이브 — 실제 `G:\` 없이 임시 폴더로만 확인. 기본은 꺼짐 · G:\… · 30초 · 폴더가 없거나 파일이면 켜지 않음 · 켜면 요청/답/_처리함 폴더를 만듦 · 피클1 몫만 복사(클로드 · 코덱스 · 다츠 · 피클2~4 · 일시 정지 방은 제외) · 같은 요청은 다시 쓰지 않음 · 전화번호 · 계좌번호 · 동·호수 가리기(날짜는 그대로) · 답은 이름 · 기다리는 단계 · 20KB 세 가지를 보고 수신함으로 넘긴 뒤 원본을 _처리함 으로 · 끝난 단계의 요청 정리 · 같은 시각의 답 두 개가 겹치지 않음 · 빈 파일은 다음 확인 · 폴더가 사라져도 서버가 멈추지 않음 · 실제 서버로 `/api/pickle-drive` · `/api/health` · 설정 파일 정적 차단 |
| `tests/test_kakaobot_status.py` | 카톡봇 상태 요약(켜짐 · 꺼짐 · 멈춤 · 방 오류 · 사진 작업 · 깨진 파일) · LIVE 연결 줄 · **방 이름 · 오류 글이 밖으로 안 나가는지** |
| `tests/test_watchdog.py` | 자동 감시 (Jin 계획 2차 · 5차 · 6차 보완) — 멈춘 작업방 · 켜 둔 연결의 오류만 · 꺼 둔 기능은 오탐하지 않음 · 쿨다운 · **풀린 문제 기록을 쿨다운 동안 남겨 깜빡이는 문제로 되풀이 알리지 않음** · **한 시간 알림 상한과 다음 시간으로 미루기** · **밤 쉬는 시간 보류와 아침 요약 한 장** · **`quietStart == quietEnd` 로 밤 쉬는 시간을 끄면 모아 둔 알림을 한 장만 발송** · **아침 요약이 한 시간 상한에 걸리면 다음 시간으로 미뤄 한 장만 발송** · 카톡봇 폴더가 없으면 pending 뒤 다시 · **카톡봇이 꺼져 있으면 보냄이 아니라 queued · 봇이 다시 켜져 요청 파일을 처리하면 sent 로 승격(queuedCount 해소)** · 알림 · 상태에 방 제목 · 전화번호 · 동·호수 · 경로가 새지 않음 · 실제 서버의 `/api/watchdog` 설정 · 화면 카드(node) — **세부 설정 접기/펼치기** |
| `tests/test_daily_briefing.py` | 아침 · 저녁 자동 브리핑 (Jin 계획 3차 · 5차 · 6차 보완) — 시각은 2 · 4단계 시간표를 따르고 화면 설정이 이김 · 2 · 4단계를 끄면 그 브리핑도 자동으로 꺼짐 · PR 자료 기준 시각(`GitHub 자료 12/16 09:00 기준`)과 '자료가 오래됨' · 열린 PR · 검사 통과/실패/대기 · 오늘 머지 · 답 · 승인 대기 · 멈춘 방을 제목 없이 번호 · 건수로만 · 같은 날 같은 슬롯은 한 번(서버를 다시 켜도) · 하루 종일 꺼져 있었으면 최근 슬롯 하나만 · 카톡봇 폴더가 없으면 pending 뒤 다시 · **카톡봇이 꺼져 있으면 '보냄'이 아니라 queued · 봇이 처리하면 sent 로 승격** · **`eveningAt="00:00"` 자정도 저녁 슬롯으로 판별** · 미리보기는 카톡을 안 보내고 [카톡으로 받기] 는 그 슬롯을 오늘 보냄으로 · 실제 서버의 `/api/briefing` · 설정 파일 정적 차단 · 화면 카드(node — 휴대폰 보기 queued · 단계 꺼짐 태그 포함) |

- 진짜 `data/` 파일, 홈 폴더의 계정 기록, 네트워크는 건드리지 않습니다. `/api/sync` 는 외부 명령을 부르므로 돌리지 않습니다.
- GitHub Actions(`.github/workflows/tests.yml`)가 push · PR 마다 Linux · Windows × Python 3.10 · 3.12 에서 위 검사와 `node --check` 를 돌립니다.
  같은 테스트를 콘솔 글자판을 cp949 로 바꿔 한 번 더 돌립니다 — 한글 윈도우에서 출력을 파일 · 다른 프로그램으로 넘길 때
  `—` · `✓` 같은 글자로 멈추는 일을 미리 잡습니다(`PYTHONIOENCODING=cp949 python -m unittest discover -s tests`).
- 화면(Playwright) 전수 검사 스크립트(`test_v56_ui.py` 등)는 아직 저장소 밖에 있습니다. 찾으면 `tests/ui/` 로 옮겨 주세요.

## 아침 설치 도우미

Windows 설치본의 깨끗한 main에서 검토한 PR을 기반 PR부터 적습니다. 각 SHA는 40자리 전체 값으로 바꾸고, 백업은 저장소 밖의 비공개 폴더에 둡니다.

```powershell
py -3 scripts/install_prs.py --pr 46:<HEAD_SHA> --pr 47:<HEAD_SHA> --backup-root D:\JinBackup --json
```

기본은 main과 GitHub 상태를 읽고 계획만 보여 줍니다. 설치 승인을 받은 뒤에만 `--apply`를 붙입니다. PR마다 합친 상태로 UTF-8과 CP949 전체 시험을 하고, 재시작 가능 여부를 확인한 뒤 저장소와 data, 설정을 백업합니다. 병합 후 fast-forward와 재시작, 진단을 거쳐 백업 폴더에 `설치결과.md`를 남깁니다. 설정 차이는 경고로 표시합니다. 설치 후 실패하면 로컬 코드를 이전 커밋으로 되돌리고 재시작합니다. GitHub 병합은 유지되며 data는 자동으로 덮어쓰지 않습니다.

저장소 루트에서 `powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -File scripts/restart_jin.ps1 -WhatIf`로 같은 설치본의 허브인지 확인할 수 있습니다. 실행 정책 예외는 해당 PowerShell 프로세스에만 적용됩니다. 기본 포트는 8765이며 바쁘면 최대 10분 기다립니다(`-Port`, `-WaitMinutes`).
