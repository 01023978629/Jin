# 만물인테리어 24시 AI 운영 허브 — UI-First v5

하루를 **5단계 일별 루프**로 돌리고, 그 일을 **AI 팀 체계**가 나눠 맡는 웹 대시보드입니다.
이제 **데모 목업이 아니라 실제 연결 데이터**로 뜹니다 — 캘린더 · 날씨 · 드라이브 장부 · 깃허브 · 게시기록 · 쇼츠를
`scripts/` 가 모아 `data/live-state.json` 으로 만들고, 화면은 그 한 파일만 읽습니다. (`docs/LIVE-DATA.md`)
서버 없이도 열리고(`file://` 는 DEMO로 내려감), 모바일은 하단 탭바 · PC는 좌측 사이드바로 갈아 끼웁니다.
탭은 **일별 루프 / AI 팀 체계 / 팀 결과·승인함 / 루프 규칙·설정** 네 개이고 모두 눌러서 동작합니다.

v5는 "실전 운영실"을 목표로 네 가지를 더했습니다.
① 시공 현장이 **공정별 커스텀 SVG 일러스트**로 보이고 **전/후를 손으로 밀어 비교**합니다.
② AI 팀의 **24시 교대 타임라인**과 **실시간 핸드오프 피드**로 바통이 넘어간 자리를 봅니다.
③ **⌘K/Ctrl+K 커맨드 팔레트**와 모바일 **퀵 액션**으로 1초 안에 찾아갑니다.
④ **자율 권한 매트릭스**와 **금지 문구 가드 미리보기**로 루프 규칙을 실제로 제어합니다.

## 1. 일별 루프 `#loop`
- **히어로** — `지금 도는 루프 · N단계`, 남은 시간과 다음 단계 시각, `대표님 승인 대기 N건`(눌러서 승인함),
  팀별 가동 표시(클로드 · 코덱스1 · 코덱스2 · 피클), 24시간 5단계 루프 바.
- **날짜 스위처 + 주간 스트립** — `◀ 어제 · 오늘 · 내일 ▶` 아래에 월~일 7일 상태 도트와 `5/5` 진행 표시.
- **단계 카드 5개** — 담당 팀 · 상태 · 태스크. 태스크를 누르면 **태스크 상세 시트**가 열립니다.
- **오늘 현장 (2단계)** — 대전 날씨와 함께 **오전·오후·저녁 미니 예보 스트립**(기온 · 하늘 · 강수 · 시간대)과
  **오늘 동선 요약**(현장 2곳 · 총 이동거리/시간 · 현장별 출발·이동 시간 · 메모)을 보여 줍니다.
- **낮 현장·홍보 (3단계)** — 오늘 올릴 사진 묶음을 **공정 일러스트 썸네일**로 보여 주고,
  출동 자재·공구 / 현장·게시 체크리스트가 실제로 체크·저장됩니다.
- `지금 실행` · `마치기` · `재시도` · `승인`이 단계 상태와 교대 로그를 실제로 바꿉니다.

### 시공 일러스트 & 전/후 비교
- `data/site-art.js`가 공정별 SVG를 그립니다 — **환풍기 덕트 · 욕실 도막방수(1차/2차) · 베란다 우수관 · 분배기 밸브 · 창가 바닥 미장**.
  전(녹·틈·누수·들뜸)과 후(새 부품·실링·보강·마감)를 색과 형태로 구분해, 썸네일만 봐도 무슨 시공인지 읽힙니다.
- 홍보 카드의 사진 줄과 채널 미리보기의 사진 타일은 모두 그라데이션 대신 이 일러스트로 바뀌었습니다.
  일러스트를 누르면 **현장 사진 시트**가 크게 열립니다.
- **채널 미리보기 시트 맨 위**에 `시공 전 ↔ 후` **드래그 비교 슬라이더**가 있습니다.
  가운데 손잡이를 좌우로 밀면(마우스·손가락·키보드 ←→) 전과 후가 갈라져 보이고, `컷 1·2·3`으로 대표 컷을 바꿉니다.
- **인스타 릴스 / 유튜브 쇼츠 미리보기** — 9:16 프레임에 **나레이션 톤 배지(인준 중저음)**,
  **재생 진행 바**(데모 5×), **자막 프리뷰**(장면별 `[00:07] 철거`), 장면 칩을 넣었습니다.
  재생을 누르면 진행 바와 자막이 함께 흐르고, 장면 칩을 누르면 그 장면으로 점프합니다.

## 2. AI 팀 체계 `#team`
- 조직도: **총괄 결정(전우철 대표) → 총괄 팀장(클로드) → 홍보·콘텐츠팀(코덱스1) / 현장·정산·개발팀(코덱스2) / 채널 실행팀(피클)**.
- **24시 교대 타임라인** — 00~24시 축 위에 네 팀의 가동 구간(야간 · 가동 · 한도 교대)을 겹쳐 그립니다.
  지금 시각 선, 70%에서 바통이 넘어간 지점, 인계 핀(누르면 그 핸드오프 상세)이 표시됩니다.
- **실시간 핸드오프 피드** — `코덱스2 → 클로드 보고`, `클로드 → 코덱스1 검수 요청`, `코덱스1 → 피클 인계`,
  `코덱스1 → 클로드 한도 교대`, `클로드 → 대표님 승인 요청`을 시간·종류·상태와 함께 보여 주고, 누르면 상세 시트가 열립니다.
  팀에 작업을 지시하면 `대표님 → 그 팀` 핸드오프가 피드 맨 위에 바로 쌓입니다.
- **팀 간 협업 파이프라인** — `사진 수집 → 초안 생성 → 총괄 검수 → 대표 승인 → 채널 게시` 단계별 건수와 지금 걸린 일.
- 팀 카드 4개: 담당 영역, 상태, 한도 게이지(70% 기준선), 현재 맡은 루프 작업, 작업 큐·지시 바로가기.
- 작업 지시: 한 줄 입력 + 빠른 지시 칩 → 그 팀 작업 큐와 지금 돌고 있는 루프 단계에 동시에 들어갑니다.

## 3. 팀 결과 · 승인함 `#outputs`
- 팀 결과를 필터(전체 / 승인 대기 / 홍보팀 / 현장·정산팀 / 완료)로 모아 봅니다.
- 홍보 카드에는 사례별 **전/후 일러스트 6컷**, 채널 칩, 가드 결과가 함께 나옵니다.
- **7채널 미리보기 시트** — 당근 · 카카오맵 · 메타 · 스레드 · 인스타 릴스 · 유튜브 쇼츠 · 만물웹을 채널 규격대로 그려 보고,
  옆에 **가드 점검**(동·호수 / 금지 문구 / 연락처 / EXIF·GPS)과 제목·본문·사진 수 규격을 표시합니다.
- **미수금 안내문** — 정산 요약표와 카톡 복사용 문구, 두 건 전체 보기·복사.
- **PR 카드** — 변경 파일 수, 추가/삭제 줄, CI 검사, 영향 범위, PR 상세.
- **승인 대기 전체 확인** — 체크한 건을 한 번에 승인. 개별 `승인 실행` · `수정` · `보류`, 보류 건은 `다시 올리기`.
- 설정에서 **자동 실행**으로 바꾼 종류의 승인 건에는 `자동 실행` 칩이 붙습니다.
- 가드에 걸린 초안은 승인되지 않고 해당 채널 편집 시트가 열립니다.

## 4. 루프 규칙 · 설정 `#settings`
- 5단계 시간표 ON/OFF와 시작 시각(HH:MM) — 바꾸면 루프 바와 현재 단계가 즉시 따라갑니다.
- **자율 권한 매트릭스** — 8개 항목(새 사진 초안 · 팀 작업 배정 · DB 백업 · 채널 게시 · 안내문 발송 · PR 머지 · 전화/방문 · 결제/자재)을
  `자동` / `승인`으로 바꿉니다. 되돌리기 힘든 일을 `자동`으로 돌리면 경고와 함께 로그만 남는다는 안내가 나옵니다.
- **금지 문구 태그 관리** — 직접 추가·삭제하고, `최저가 · 원청 · 전국 1위` 같은 빠른 추가 칩도 있습니다.
  추가한 금지어는 **승인함 가드 검사에 즉시 반영**됩니다.
- **가드 미리보기** — 초안 문구를 붙여 넣으면 동·호수 / 금지 문구 / 연락처를 그 자리에서 검사해
  통과·위반을 항목별로 보여 줍니다.
- 70% 한도 교대 규칙(기준 % 조절, 자동 교대 ON/OFF, 팀별 사용률), 연결 상태 10개, 주간 스트립·알림, 데모 초기화.

## 5. 어디서든 1초 탐색
- 상단 `🔍 검색` 버튼 또는 **`⌘K` / `Ctrl+K`** — 커맨드 팔레트가 열립니다.
  **현장명(대종로 · 법동 · 내동 · 신흥동) · 태스크 · 팀원(클로드/코덱스1/2/피클) · PR 번호(#266) · 승인 건 · 화면**을 치면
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
  헤더에 `● 서버 연결됨` · `↻ 지금 동기화` · `실행 로그` 가 붙고, 지시·승인·설정·체크가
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
app.js                 렌더 · 상호작용 · 단계 상태 계산 · 초안 가드 · 시트 · 팔레트 · 전후 슬라이더
server.py              로컬 백엔드 — 정적 서빙 + 24시 큐 워커 · 자동 스케줄러 + /api (표준 라이브러리만)
start_jin.bat          Windows용 실행 파일 (server.py 를 띄우고 브라우저를 엽니다)
data/boot.js           시작할 데이터 고르기 (LIVE fetch → 실패하면 DEMO)
data/live-state.json   실제 연결 데이터로 만든 상태 (LIVE)
data/mock-state.js     데모 데이터 (DEMO)
data/site-art.js       공정별 커스텀 SVG 현장 일러스트 (vent · waterproof · pipe · valve · floor)
scripts/collect_live_sources.py   원천 수집 (캘린더·날씨·깃허브·드라이브 → sources/)
scripts/build_live_state.py       LIVE 상태 생성 + 개인정보 검사 (sources/ → data/live-state.json)
scripts/doctor.py                 PC 환경 자가 진단 (python · git · gog · gh · weather · CLI · 저장소 · 포트 · HTTP 가드)
scripts/register_task.ps1         Windows 작업 스케줄러에 JinServer 상주 등록 / 해제 / 상태
docs/LIVE-DATA.md      연동 구조 · 갱신 방법 · 무엇이 실제 값인지
data/runtime-state.json  (서버가 만듦 · Git 제외) 지시 큐 · 승인 결정 · 설정 · 체크
data/command-queue.json  (서버가 만듦 · Git 제외) 대표님 작업 지시 원장
data/server-logs.json    (서버가 만듦 · Git 제외) 실행 로그 (화면의 '실행 로그' 드로어)
```

### 데모 / LIVE 전환
- 상단 배지: LIVE면 `LIVE · 12/12 14:22`, 데모면 `DEMO`.
- **설정 → 데이터 모드**에서 `LIVE 데이터 / 데모 데이터` 를 고르고, `지금 새로고침` 으로 `data/live-state.json` 만 다시 읽습니다.
- LIVE 갱신: `python scripts/collect_live_sources.py --out sources && python scripts/build_live_state.py --sources sources`

### 상태 모양
| 키 | 뜻 |
| --- | --- |
| `teams[]` | 팀(lead/promo/field/publish) · 담당자 · 상태 · 사용률 · 7일 이력 |
| `shiftPlan` | 24시 교대 타임라인 레인별 가동 구간과 70% 한도 교대 지점 |
| `handoffs[]` | 팀 사이 핸드오프 기록(시각 · 보낸/받는 팀 · 종류 · 상태) |
| `loopSteps[]` | 5단계 이름 · 시간대 설명 · 기본 담당 팀 |
| `loops[날짜].steps[].tasks[]` | 날짜별 단계와 태스크(상태: 완료·진행 중·대기·오류, 입력/산출물, 연결 승인·사례) |
| `today` / `checklist` | 오늘 날씨·시간대 예보·동선·현장 2곳, 단계별 체크리스트와 체크 상태 |
| `cases[].photos[]` | 사례 사진(전/후 · `art` 공정 종류) — 카드·미리보기·비교 슬라이더에 쓰임 |
| `approvals[]` | 되돌리기 힘든 일(머지·게시·발송)의 승인 대기함 |
| `outputs[]` | 팀 결과물(초안 묶음·안내문·PR·쇼츠)과 승인 연결, PR 지표 |
| `queue[]` / `shifts[]` | 팀 작업 큐와 교대 로그 |
| `settings.autonomy` | 자율 권한 매트릭스(자동 / 승인) |
| `settings` | 시간표 · 한도 규칙 · 연결 · 금지 규칙 · 화면/알림 |

단계 상태는 저장하지 않고 **태스크 + 승인 대기**에서 계산합니다.
실제 API를 붙일 때는 `data/mock-state.js`와 같은 모양으로 `GET /api/state`를 만들고
`app.js`의 `loadState()`만 `fetch`로 바꾸면 화면 코드는 그대로 씁니다.

승인·보류·설정·체크 상태는 브라우저 `localStorage` 에만 저장되고, 키는 모드별로 나뉩니다 —
LIVE `manmul-jin.v5.live` · DEMO `manmul-jin.v5.demo` (고른 모드는 `manmul-jin.mode`).
**설정 → LIVE 값으로 되돌리기 / 데모 초기화** 로 그 모드 저장만 지웁니다.

### 키보드
`⌘K` / `Ctrl+K` 빠른 검색 · `↑↓` 결과 이동 · `Enter` 열기 · `Esc` 닫기 · `1~4` 화면 이동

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
| `GET/POST /api/runtime` | 브라우저에서 내린 **지시 큐 · 승인 결정 · 가드/자율 설정 · 체크리스트**를 `data/runtime-state.json` 에 영속 저장 |
| `POST /api/actions/command` | 작업 지시를 `data/command-queue.json` 에 기록하고 실행 로그를 돌려줍니다 |
| `POST /api/actions/decision` | 승인 / 보류 / 재시도 / 다시 올림 결정을 기록합니다 |
| `GET /api/logs` | 최근 백엔드 실행 로그 (동기화 · 지시 · 결정 · 저장) |

**화면 쪽**
- 헤더: `● 서버 연결됨` / `정적 미리보기` 상태 점(모바일은 `연결`·`정적` 글자) · **`↻ 지금 동기화`**(로딩 스피너 → 완료 토스트
  "최신 데이터로 동기화했어요") · **`실행 로그`**(건수 배지).
- **실행 로그 드로어**(PC 좌측 / 모바일 아래에서 올라옴): 서버가 실제로 실행한 일이 시간순으로 쌓입니다
  — `원천 수집 시작 → 원천 N개 저장 → LIVE 상태 생성 시작 → 동기화 완료(초)` · `작업 지시 접수` · `대표 결정 · 승인`.
- 작업 지시·승인에는 저장 위치가 붙습니다 — 서버 연결 시 **`서버 저장됨`**, 정적 모드면 **`브라우저 임시 저장`**.
  새로고침해도 서버에 남은 지시·설정·체크가 되살아납니다(`localStorage` 를 지워도 복원).

**안전장치**
- `sources/` 는 **서버가 절대 내보내지 않습니다**(동·호수·고객 이름이 들어갈 수 있는 원천).
- 원천이 하나도 없거나 빌드가 실패하면 **기존 `data/live-state.json` 을 지우지 않고** 그대로 둡니다(안전 폴백).
  새 파일은 임시 파일에 만든 뒤 형식·개인정보 검사를 통과해야 바꿔치기합니다.
- 런타임 파일 3종은 `.gitignore` 에 있어 커밋되지 않습니다. 서버가 없으면 화면은 지금처럼 `localStorage` 로 계속 돕니다.
- 서버는 기본 `127.0.0.1` 에만 열립니다. 같은 와이파이에 공개하려면 `--host 0.0.0.0` 을 직접 주세요.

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
| 그 밖의 지시 | 초안 | `dry-run` | 외부로 아무것도 보내지 않고 초안만 기록 (연락처·동호수·주민번호 표현은 감지해 알림) |
| 승인·재시도 결정이 넣은 후속 작업 | 게시 전 가드 | `local-check` | 건 제목으로 금지 문구 · 연락처 · 동·호수 · 주민번호를 다시 봐 `통과` / `확인 필요` 로 남깁니다 |

- **AI 팀 70% 자동 교대**: 팀별 오늘 사용률 = LIVE 팀 사용률(기준값) + 오늘 워커가 맡은 작업 × 5%p.
  설정 상한(기본 70%)에 닿은 팀이면 **클로드 → 코덱스1 → 코덱스2 → 피클** 순서로 다음 가용 팀에 넘기고,
  실행 로그에 `한도 교대 · 클로드 → 코덱스1 (클로드 100% ≥ 70% 기준)` 처럼 **사유를 남깁니다**.
  (실제 모델 콘솔의 잔여량을 읽는 값이 아니라, 이 허브가 아는 작업량으로 만든 추정치입니다.)
- `POST /api/actions/command/{id}/cancel` — 대기 중이면 바로 취소(실행 안 함), 실행 중이면 **취소 요청**을 남겨
  하던 단계까지만 마치고 `canceled` 로 끝냅니다.
- `POST /api/actions/command/{id}/retry` — 끝난 작업을 **대기열 맨 앞**으로 되돌리고 `재실행 N회` 를 남깁니다.

**② 24시 루프 스케줄러 (`LoopScheduler`, 백그라운드 스레드)**
- `runtime-state.json` 의 `scheduler` 설정을 따릅니다 — `enabled`(기본 켜짐) · `sync_interval_min`(기본 30분) · `auto_stage_check`.
- `nextAt` 이 되면 **동기화 1회 + 지금 루프 단계 점검**(1~5단계: 00:00 야간 점검 · 06:17 아침 브리핑 · 09:00 낮 현장·홍보 ·
  18:00 저녁 정산 · 22:00 마감 점검은 LIVE 시간표 값을 따릅니다)을 돌고 `lastCycleAt` · `nextAt` · `cycles` · `lastCycle` 을 남깁니다.
- `POST /api/scheduler` 로 켜기/끄기 · 주기 변경 · `run_now`(지금 1회) 를 할 수 있고, 모든 사이클은 실행 로그에 남습니다.

**③ PC 환경 자가 진단 (`scripts/doctor.py` + `GET /api/doctor`)**
- 12항목: `python` · `git`(저장소 여부) · `gh` · `gog` · `weather` · `claude` · `codex` · `data/live-state.json`(신선도·형식) ·
  `sources/`(원천 개수) · `data/` 쓰기 권한 · 포트 바인딩(이 서버가 쓰는지 / 비었는지) · HTTP 가드(`sources/` · 런타임 JSON 이 403/404 인지).
- 응답은 **절대 경로 · 사용자 이름 · 계정 · 토큰을 내보내지 않습니다.** 경로는 `data/live-state.json` 같은 저장소 기준 이름만 씁니다.
- 없는 CLI 는 실패가 아니라 `확인`으로 두고, 계속 돕는 방법(내장 로컬 점검)을 힌트로 답니다.

**④ 승인 결정 후속 연동**
- `POST /api/actions/decision` 에서 `approve` 는 **`승인 후속 · {제목} 게시 전 점검`**, `retry` 는 **`재점검 · {제목}`** 을
  큐에 넣고(`source: decision`) 실행 로그에 바로 남깁니다. 그 후속 작업은 워커가 **게시 전 가드**(금지 문구 · 연락처 · 동·호수 ·
  주민번호)를 다시 보고 `통과` 또는 `확인 필요(1인 직접 시공)` 로 결과를 남깁니다. 승인함 화면의 큐 패널에서 도는 모습을 볼 수 있습니다.

**API (v5.4 추가분)**

| API | 하는 일 |
| --- | --- |
| `GET /api/queue` | 큐 항목 + 통계(대기/실행/완료/실패/취소) + 워커 상태 + 스케줄러 상태 (화면이 2.5초마다 폴링) |
| `GET /api/scheduler` | 스케줄러 설정 · 지금 단계 · 다음 실행 · 팀별 사용률 · 교대 기준 |
| `POST /api/scheduler` | `enabled` · `sync_interval_min` · `auto_stage_check` · `run_now` |
| `GET /api/doctor` | PC 진단 12항목 JSON (짧게 캐시) |

**화면 (v5.4)**
- **헤더 아래 24시 바** — `24시 자동 루프 ON/OFF` 스위치, `다음 18:21 · 15분마다 동기화 · 4단계 저녁 정산`, 팀별 사용률 칩과
  70% 기준선이 그어진 게이지, `주기(15/30/60/120분)` · `지금 1회` · `PC 진단` 버튼.
- **실시간 작업 큐 카드** — `AI 팀 체계`(전체 8건)와 `팀 결과·승인함`(최근 3건) 화면. 방금 보낸 지시가
  **대기 중 → 실행 중 → 완료/실패/취소**로 2.5초 폴링으로 바뀌고, 각 줄에 **취소 · 재실행** 버튼이 있습니다.
- **실행 로그 드로어** — 로그 위에 큐 패널(작업 · 팀 · mode · 소요 · 재실행 횟수)이 함께 뜨고, 로그 종류에 `루프 · 교대`가 추가됐습니다.
- **설정 → PC 환경 진단** — `내 PC 연결 점검 (Doctor)` 를 누르면 12항목 체크리스트(정상/확인/실패 · 설치 힌트)가 뜹니다.
- **설정 → 24시 자동 루프** — 켜기/끄기 · 주기 · 지금 단계 · 다음 실행 · 사이클 횟수 · 팀 사용률 표 · 단계 점검 스위치 · 지금 1회.

**Windows 에 24시간 상주시키기**
```powershell
powershell -ExecutionPolicy Bypass -File scripts\register_task.ps1            # 로그인할 때 자동 시작 (관리자 권한 불필요)
powershell -ExecutionPolicy Bypass -File scripts\register_task.ps1 -Status    # 마지막/다음 실행 시각
powershell -ExecutionPolicy Bypass -File scripts\register_task.ps1 -Unregister
```
`server.py` 하나에 워커 · 스케줄러가 같이 들어 있어서, 이 작업 하나만 살아 있으면 24시 엔진이 계속 돕니다.
잠깐 점검만 하고 싶으면 `python server.py --no-worker` 로 HTTP 만 띄웁니다.

**안전 (v5.4 에서도 그대로)**
- 워커는 **이 PC 안에서 읽고 만드는 일만** 합니다. 게시 · 전송 · 결제 같은 외부 행동은 하지 않고 `dry-run` 으로 남깁니다.
- 원천이 일부만 모여 사례·결과물이 크게 줄면(40% 미만) **기존 `data/live-state.json` 을 그대로 둡니다** (`source_gap` 안전 폴백).
  24시 자동 루프가 드라이브 수집 실패를 만나도 대표님이 보던 화면이 망가지지 않습니다.
- `sources/` · 런타임 JSON 3종 · `..` 경로는 계속 HTTP 로 나가지 않습니다(403/404). 서버는 기본 `127.0.0.1` 전용입니다.
- `data/live-state.json` 은 테스트 · 동기화로 덮어써도 **레포 원본은 커밋에서 보존**합니다.

**검증 (2026-12-12)** — 실제 `server.py` + Playwright.
- API 통합 43/43 · UI 전수 68/68 통과. PC 1280×800 · 모바일 390×844 · 정적 폴백(`http.server`) 모두 **JS 콘솔 오류 0건 · 가로 넘침 0px**.
- 확인한 것: 지시 → 워커 실행(동기화 12~15초 · 진단 · dry-run) · 한도 교대 로그 · 취소/재실행 · 스케줄러 켜기/끄기 · 주기 변경 ·
  지금 1회 사이클 · 승인 후속 큐 · 진단 12항목 · 드로어 큐 패널 · 정적 모드 안내.
- 스크린샷: `downloads/jin_v54_pc.png` · `jin_v54_team_queue.png` · `jin_v54_log.png` · `jin_v54_mobile.png` ·
  `jin_v54_mobile_queue.png` · `jin_v54_doctor.png` · `jin_v54_sched.png`

---

## v5.5 — 실제 AI 코딩 · 초안 실행 엔진 (2026-12-12)

v5.4 가 큐와 스케줄러로 **일을 굴리는 틀**이었다면, v5.5 는 그 일을 **실제로 하는 엔진**입니다.
일반 지시가 `dry-run` 기록만 남기던 자리에 `scripts/ai_runner.py` 가 들어갔습니다. 표준 라이브러리만 쓰고 외부 패키지는 0개입니다.

### 1. 실행 유형 · 대상 저장소
지시 한 줄과 함께 **실행 유형**을 고릅니다 (`24시 AI에 작업 지시` 카드 · 모바일 `빠른 지시` 모달).

| 유형 | 하는 일 | 모드 |
| --- | --- | --- |
| `자동` | 문장을 읽어 아래 중 알맞은 실행기를 고릅니다 | — |
| `💻 코딩·테스트` | `claude`/`codex` CLI 가 있으면 비대화형(60초 제한)으로 실행하고, 없으면 `git status`·최근 커밋·`git diff --stat`·`py_compile`·`unittest`·`data/*.json`·`node --check` 를 실제로 돌립니다 | `live-cli` / `local-check` |
| `📝 사례·초안` | `data/live-state.json` 의 최신 현장과 금지 규칙으로 **7채널 마크다운 초안 파일**을 만들고 가드를 검증합니다. 게시는 하지 않고 초안만 남깁니다 | `generated-draft` |
| `🔄 동기화` | 원천 수집 → `data/live-state.json` 생성을 실제로 돌립니다 | `live-sync` / `sync-fallback` |
| `🩺 PC 진단` | `scripts/doctor.py` 12항목을 돌립니다 | `local-check` |

- 코딩 대상은 `Jin` · `manmool` · `hyeonjang` 중에서 고릅니다.
- 대상을 고르지 않으면 `자동` 이고, `자동` 일 때 코딩·동기화·진단은 **코덱스2(현장·정산·개발팀)**, 사례·초안은 **코덱스1(홍보·콘텐츠팀)** 로 배정됩니다.
- 대표님이 팀을 직접 고르면 그 선택을 그대로 씁니다.

### 2. 실행 상세 (`상세·결과 보기`)
큐 워커 줄과 `팀 결과·승인함` 의 **AI 실행 기록** 카드에서 상세를 엽니다.

- **모드 배지** — `live-cli` · `local-check` · `초안 생성` · `dry-run` · `동기화` · `sync-fallback`
- **프롬프트 · 터미널 출력 · 표준 오류** — 실제 stdout/stderr (경로 · 토큰 · 개인정보 마스킹)
- **`git diff --stat` · `git status --short`** — 저장소에 남은 변경
- **점검 항목** — git · py_compile · unittest · JSON · CLI 실행 결과를 정상/확인으로
- **생성된 초안** — 본문 그대로 + **가드 칩**(동·호수 · 금지 문구 · 고객명·원청명 · 연락처) + **`초안 복사`**
- **`재실행`** — 연결된 큐 작업을 다시 대기열에 넣습니다

### 3. 저장 위치
| 파일 | 내용 |
| --- | --- |
| `data/ai-runs/{run_id}.json` | 실행 상세(프롬프트 · 모드 · 종료코드 · 소요시간 · 출력 · diff · 초안 ID · 가드) — **API 로만** 읽습니다 |
| `data/generated/{run_id}.md` | 사례·블로그·쇼츠 초안 본문 — **API 로만** 읽습니다 (`/api/outputs/{id}`) |
| `data/repo-paths.json` | (선택) 대상 저장소 경로. 없으면 형제 폴더 · `JIN_REPO_<NAME>` 환경변수 순으로 찾습니다 |

두 폴더는 `.gitignore` 에 있고 HTTP 로는 403 입니다. `data/live-state.json` 은 동기화가 성공했을 때만 새 파일로 바꿔치기하며, 레포 원본은 커밋에서 건드리지 않습니다.

### 4. API (v5.5 추가분)
| API | 하는 일 |
| --- | --- |
| `POST /api/actions/command` | `text` · `team` · `who` 에 **`kind`**(auto/coding/content/sync/doctor) · **`repo`**(Jin/manmool/hyeonjang) 추가 |
| `GET /api/runs?limit=20` | 최근 실행 기록 목록(요약 · 모드 · ok · 초안 ID) |
| `GET /api/runs/{id}` | 실행 상세 전체 |
| `GET /api/outputs/{id}` | 생성된 초안 본문 (안전 파일명만) |
| `GET /api/health` | `ai.engine` · `ai.runs` · `ai.outputs` 추가 |

### 5. 안전
- 외부 **게시 · 전송 · 결제 · 푸시 · 커밋**은 하지 않습니다. 초안과 점검 결과만 만듭니다.
- 실행 기록의 절대 경로 · 홈 경로 · 토큰(`ghp_` · `sk-` · `xox` · `Bearer`) · 주민번호 · 동·호수 · 이메일은 마스킹합니다.
- CLI 가 없는 PC 에서도 죽지 않고 `local-check` 로 내려갑니다.
- `data/ai-runs/` · `data/generated/` · `sources/` · 런타임 JSON 은 정적 서빙에서 403/404 입니다.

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
| `tests/test_account_usage.py` | 계정 사용량 읽기 (v5.7, PR #2) |
| `tests/test_api.py` | 저장소를 임시 폴더로 복사해 `server.py` 를 실제로 띄우고 HTTP 로 확인 — 상태 · 정적 서빙과 `sources/`·런타임 파일 차단 · `loop_rules` 저장/보정 · 지시 접수 → 조회 → 일시정지 거절 → 취소 · 잘못된 입력 400 · 큐/실행 기록/스케줄러/로그 · 계정 사용량 로컬 전용 · 워커가 초안 지시를 끝까지 실행 |

- 진짜 `data/` 파일, 홈 폴더의 계정 기록, 네트워크는 건드리지 않습니다. `/api/sync` 는 외부 명령을 부르므로 돌리지 않습니다.
- GitHub Actions(`.github/workflows/tests.yml`)가 push · PR 마다 Linux · Windows × Python 3.10 · 3.12 에서 위 검사와 `node --check` 를 돌립니다.
- 화면(Playwright) 전수 검사 스크립트(`test_v56_ui.py` 등)는 아직 저장소 밖에 있습니다. 찾으면 `tests/ui/` 로 옮겨 주세요.
