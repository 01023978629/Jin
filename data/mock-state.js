/* ==========================================================================
   만물인테리어 24시 AI 운영 허브 — data/mock-state.js
   화면에 뿌릴 데모 데이터(목 상태)

   · Jin 은 AI 팀 운영만 봅니다. 현장 · 홍보 · 정산은 만물 현장 앱과 카톡봇이 맡습니다.
   · 이 파일 하나가 "서버가 돌려줄 상태" 한 덩어리입니다. LIVE 의 data/live-state.json 과
     같은 모양이라 화면 코드는 그대로 씁니다.
   · 기준일은 2026-12-12(토). 루프 데이터는 주간(12/07 월 ~ 12/13 일) 일곱 날입니다.
   · PR 번호와 제목은 화면을 보여 주기 위한 예시입니다.
   ========================================================================== */

window.MOCK_STATE = {
  schema: 2,
  demoDate: '2026-12-12',
  weekStart: '2026-12-07',

  profile: {
    name: '전우철',
    business: '만물인테리어',
    area: '대전'
  },

  teams: [
    {
      id: 'lead',
      name: '총괄 팀장',
      short: '총괄',
      who: '클로드',
      area: '배분 · 검수 · 승인 요청',
      desc: '대표님 지시를 팀에 나누고, 올라온 결과를 검수해 승인함에 올립니다. 한도에 닿은 팀의 일을 넘겨받습니다.',
      state: 'working',
      usage: 62,
      history: [54, 58, 61, 66, 63, 59, 62],
      since: '2026-12-10 21:00',
      shift: '한도 70%에서 코덱스1·2·3 사이를 오가며 남은 일을 인계받습니다',
      note: 'Jin PR #12 검사 결과 검수 중'
    },
    {
      id: 'promo',
      name: '코딩 지원팀',
      short: '지원팀',
      who: '코덱스1',
      area: '코딩 보조 · 교대 대기',
      desc: '개발·점검팀의 코딩을 나눠 받고, 한도에 닿은 팀의 일을 이어서 맡습니다.',
      state: 'limit',
      usage: 70,
      history: [41, 52, 58, 64, 69, 70, 70],
      since: '2026-12-11 09:00',
      shift: '70%에서 다음 가용 팀으로 교대 · 매일 00:00 리셋',
      note: '일일 한도 · 03:10 재개'
    },
    {
      id: 'field',
      name: '개발·점검팀',
      short: '개발팀',
      who: '코덱스2',
      area: '코딩 · PR · 검사 · PC 진단',
      desc: '코딩 · 동기화 · PC 진단 지시를 맡고, 깃허브 PR 과 자동 검사 상태를 챙깁니다.',
      state: 'working',
      usage: 58,
      history: [47, 50, 55, 52, 61, 57, 58],
      since: '2026-12-10 21:00',
      shift: '70%에서 코덱스3로 교대 · 매일 00:00 리셋',
      note: 'hyeonjang PR #31 검사 재확인 중'
    },
    {
      id: 'review',
      name: '검토·시험팀',
      short: '검토팀',
      who: '코덱스3',
      area: '교차 검토 · 사본 시험 · 설치 후보 점검',
      desc: '작업 사본에서 변경 사항을 교차 검토하고 시험해 설치 후보를 점검합니다.',
      state: 'idle',
      count: 0, target: 6, unit: '건',
      usage: 0,
      history: [0, 0, 0, 0, 0, 0, 0],
      since: '',
      shift: '일일 목표 6건 · 한도에 닿으면 피클 · 레몬으로 교대',
      note: '검토 요청 대기'
    },
    {
      id: 'meta',
      name: '메타 AI팀',
      short: '메타팀',
      who: '뮤즈',
      area: '코딩 보조 · 교차 의견 · 글 다듬기',
      desc: '메타의 뮤즈 코드(Muse Code)예요. Jin 이 코덱스처럼 직접 부르고, 코딩 보조와 다른 회사 AI 의 교차 의견, 홍보 글 다듬기를 맡아요. 바깥으로 게시하지는 않습니다.',
      state: 'idle',
      count: 0,
      target: 0,
      unit: '건',
      usage: 0,
      history: [0, 0, 0, 0, 0, 0, 0],
      since: '',
      shift: '작업방에서 선택할 때만 실행 · 자동 교대 제외',
      note: '유료 계정 · 작업방 요청 대기'
    },
    {
      id: 'publish',
      name: '기록·마감팀',
      short: '마감팀',
      who: '피클 · 레몬',
      area: '실행 기록 · 마감 점검 · 내일 예약',
      desc: '피클이 일을 나누고 레몬 AI 도 함께 맡아요(협업). 하루 실행 기록을 모아 마감 점검을 하고 다음 날 예약을 챙깁니다. 바깥으로 게시하거나 보내는 일은 하지 않습니다.',
      state: 'working',
      usage: 44,
      history: [28, 33, 31, 39, 42, 40, 44],
      since: '2026-12-11 22:00',
      shift: '마감 점검은 21:00부터 · 머지와 커밋은 대표 승인 뒤에만',
      note: '12/12 실행 기록 정리 중'
    }
  ],

  /* ── 일별 루프 5단계 정의 ────────────────────────────────────────────── */
  loopSteps: [
    { n: 1, title: '밤사이 수집', short: '밤사이 수집', desc: '깃허브 · PC 기록 동기화', owner: 'lead', icon: 'moon' },
    { n: 2, title: '아침 점검', short: '아침 점검', desc: 'PC 진단 · 계정 사용량 · 열린 PR', owner: 'lead', icon: 'sun' },
    { n: 3, title: '낮 작업 실행', short: '낮 작업', desc: '작업 큐 · 코딩 · 테스트 실행', owner: 'field', icon: 'bolt' },
    { n: 4, title: '저녁 검수·승인', short: '저녁 검수', desc: '실행 결과 검수 · 승인함', owner: 'lead', icon: 'approve' },
    { n: 5, title: '마감 점검·다음 날 준비', short: '마감 점검', desc: 'PR · 검사 · 내일 예약', owner: 'lead', icon: 'flag' }
  ],

  /* ── 날짜별 루프 ──────────────────────────────────────────────────────
     step.tasks[].status: 완료 · 진행 중 · 대기 · 오류
     (단계 상태는 태스크와 승인 대기함에서 자동으로 계산합니다)
     ------------------------------------------------------------------ */
  loops: {
    '2026-12-07': {
      note: '월요일 · 주간 루프 시작',
      steps: [
        { tasks: [
          { t: '깃허브 3곳 PR · 커밋 동기화', team: 'lead', status: '완료' },
          { t: '주말 실행 기록 정리', team: 'publish', status: '완료' }
        ] },
        { tasks: [
          { t: 'PC 진단 · 포트 · CLI 점검', team: 'field', status: '완료' },
          { t: '계정 사용량 확인', team: 'lead', status: '완료' }
        ] },
        { tasks: [
          { t: 'Jin 서버 테스트 돌리기', team: 'field', status: '완료' },
          { t: '현장 앱 화면 버그 코딩', team: 'promo', status: '완료' }
        ] },
        { tasks: [
          { t: '실행 결과 검수 3건', team: 'lead', status: '완료' }
        ] },
        { tasks: [
          { t: '열린 PR 검사 상태 점검', team: 'field', status: '완료' },
          { t: '12/08 루프 예약', team: 'publish', status: '완료' }
        ] }
      ]
    },

    '2026-12-08': {
      note: '화요일 · PR 2건 검토',
      steps: [
        { tasks: [
          { t: '깃허브 PR · 커밋 동기화', team: 'lead', status: '완료' }
        ] },
        { tasks: [
          { t: 'PC 진단', team: 'field', status: '완료' },
          { t: '열린 PR 2건 확인', team: 'lead', status: '완료' }
        ] },
        { tasks: [
          { t: '만물웹 목록 페이지 코딩', team: 'field', status: '완료' },
          { t: '테스트 실패 2건 고치기', team: 'promo', status: '완료' }
        ] },
        { tasks: [
          { t: '실행 결과 검수 · 승인 요청', team: 'lead', status: '완료' }
        ] },
        { tasks: [
          { t: '실행 기록 마감', team: 'publish', status: '완료' },
          { t: '12/09 루프 예약', team: 'publish', status: '완료' }
        ] }
      ]
    },

    '2026-12-09': {
      note: '수요일 · 동기화 한 번 실패',
      steps: [
        { tasks: [
          { t: '깃허브 PR · 커밋 동기화', team: 'lead', status: '오류' }
        ] },
        { tasks: [
          { t: 'PC 진단 · gh 로그인 확인', team: 'field', status: '완료' }
        ] },
        { tasks: [
          { t: '동기화 다시 돌리기', team: 'field', status: '완료' },
          { t: '현장 앱 저장 오류 코딩', team: 'field', status: '완료' }
        ] },
        { tasks: [
          { t: '실행 결과 검수 2건', team: 'lead', status: '완료' }
        ] },
        { tasks: [
          { t: '실행 기록 마감', team: 'publish', status: '완료' }
        ] }
      ]
    },

    '2026-12-10': {
      note: '목요일 · 테스트 정리',
      steps: [
        { tasks: [
          { t: '깃허브 PR · 커밋 동기화', team: 'lead', status: '완료' }
        ] },
        { tasks: [
          { t: 'PC 진단', team: 'field', status: '완료' },
          { t: '계정 사용량 확인', team: 'lead', status: '완료' }
        ] },
        { tasks: [
          { t: 'Jin 테스트 묶음 정리', team: 'field', status: '완료' },
          { t: '24시 루프 설정 화면 코딩', team: 'promo', status: '완료' }
        ] },
        { tasks: [
          { t: '실행 결과 검수 · 머지 요청 1건', team: 'lead', status: '완료' }
        ] },
        { tasks: [
          { t: '열린 PR 검사 상태 점검', team: 'field', status: '완료' },
          { t: '12/11 루프 예약', team: 'publish', status: '완료' }
        ] }
      ]
    },

    '2026-12-11': {
      note: '금요일 · 코덱스1 한도 교대',
      steps: [
        { tasks: [
          { t: '깃허브 PR · 커밋 동기화', team: 'lead', status: '완료' }
        ] },
        { tasks: [
          { t: 'PC 진단', team: 'field', status: '완료' }
        ] },
        { tasks: [
          { t: '계정 사용량 화면 코딩', team: 'promo', status: '완료' },
          { t: '한도 70% → 총괄로 인계', team: 'lead', status: '완료' }
        ] },
        { tasks: [
          { t: '실행 결과 검수 2건', team: 'lead', status: '완료' }
        ] },
        { tasks: [
          { t: '실행 기록 마감', team: 'publish', status: '완료' },
          { t: '12/12 루프 예약', team: 'publish', status: '완료' }
        ] }
      ]
    },

    '2026-12-12': {
      note: '토요일 · PR 머지 2건 승인 대기',
      steps: [
        { tasks: [
          { t: '깃허브 3곳 PR · 커밋 동기화', team: 'lead', status: '완료' },
          { t: '밤사이 실행 기록 모으기', team: 'publish', status: '완료' }
        ] },
        { tasks: [
          { t: 'PC 진단 · 포트 · CLI 점검', team: 'field', status: '완료' },
          { t: '계정 사용량 확인', team: 'lead', status: '완료' }
        ] },
        { tasks: [
          { t: 'hyeonjang PR #31 검사 재확인', team: 'field', status: '진행 중' },
          { t: 'Jin 동기화 스크립트 테스트', team: 'field', status: '진행 중' },
          { t: '실행 기록 화면 다듬기', team: 'promo', status: '대기' }
        ] },
        { tasks: [
          { t: 'Jin PR #12 머지 승인 요청', team: 'lead', status: '대기', approval: 'ap1' },
          { t: 'hyeonjang PR #31 머지 승인 요청', team: 'lead', status: '대기', approval: 'ap2' }
        ] },
        { tasks: [
          { t: '열린 PR 검사 상태 점검', team: 'field', status: '대기' },
          { t: '12/13 루프 예약', team: 'publish', status: '대기' }
        ] }
      ]
    },

    '2026-12-13': {
      note: '일요일 · 가벼운 점검만',
      steps: [
        { tasks: [
          { t: '깃허브 PR · 커밋 동기화', team: 'lead', status: '대기' }
        ] },
        { tasks: [
          { t: 'PC 진단', team: 'field', status: '대기' }
        ] },
        { tasks: [
          { t: '주간 테스트 한 번 돌리기', team: 'field', status: '대기' }
        ] },
        { tasks: [
          { t: '주간 실행 결과 검수', team: 'lead', status: '대기' }
        ] },
        { tasks: [
          { t: '다음 주 루프 예약', team: 'publish', status: '대기' }
        ] }
      ]
    }
  },

  /* ── 팀 작업 큐 ──────────────────────────────────────────────────────── */
  /* status: 진행 중 · 대기 · 완료 · 오류 */
  queue: [
    { id: 'q1', title: 'hyeonjang PR #31 검사 재확인', team: 'field', who: '코덱스2', kind: '깃허브', status: '진행 중', waited: '3분' },
    { id: 'q2', title: 'Jin 동기화 스크립트 테스트', team: 'field', who: '코덱스2', kind: '테스트', status: '진행 중', waited: '12분' },
    { id: 'q3', title: '밤사이 동기화 다시 돌리기', team: 'lead', who: '클로드', kind: '동기화', status: '오류', waited: '1시간', error: 'gh 로그인이 풀려 있었습니다 — PC에서 gh auth login 후 다시 돌려 주세요' },
    { id: 'q4', title: '실행 기록 화면 다듬기', team: 'promo', who: '코덱스1', kind: '코딩', status: '대기', waited: '25분' },
    { id: 'q5', title: 'PC 진단 · 포트 · CLI 점검', team: 'field', who: '코덱스2', kind: '진단', status: '완료', waited: '—' },
    { id: 'q6', title: '12/12 실행 기록 정리', team: 'publish', who: '피클 · 레몬', kind: '기록', status: '대기', waited: '20분' }
  ],

  /* ── 교대 로그 ───────────────────────────────────────────────────────── */
  shifts: [
    { at: '09:05', text: '코덱스2 → 총괄: Jin PR #12 검사 4곳 통과 보고' },
    { at: '22:40', text: '코덱스1 일일 한도 70% 도달 → 남은 코딩을 코덱스2에 인계' },
    { at: '01:20', text: '총괄 → 개발·점검팀: hyeonjang PR #31 검사 재확인 요청' },
    { at: '03:10', text: '코덱스1 한도 리셋 예약 — 실행 기록 화면부터 재개' }
  ],

  /* ── 24시 팀 교대 타임라인 ─────────────────────────────────────────────── */
  /* start/end 는 HH:MM, 24:00은 자정 마감 */
  shiftPlan: {
    lanes: [
      { team: 'lead', blocks: [
        { start: '00:00', end: '06:00', label: '밤사이 수집', tone: 'night' },
        { start: '06:00', end: '09:00', label: '아침 점검', tone: 'live' },
        { start: '09:00', end: '18:00', label: '검수 · 승인 요청', tone: 'live' },
        { start: '21:00', end: '24:00', label: '마감 점검', tone: 'live' }
      ] },
      { team: 'promo', blocks: [
        { start: '09:00', end: '22:40', label: '코딩 보조', tone: 'live' },
        { start: '22:40', end: '24:00', label: '한도 70% → 코덱스2 인계', tone: 'limit' }
      ] },
      { team: 'field', blocks: [
        { start: '06:00', end: '09:00', label: 'PC 진단', tone: 'live' },
        { start: '09:00', end: '18:00', label: '코딩 · 테스트 · PR', tone: 'live' },
        { start: '18:00', end: '21:00', label: '검사 재확인', tone: 'live' }
      ] },
      { team: 'review', blocks: [
        { start: '09:00', end: '18:00', label: '교차 검토 · 사본 시험', tone: 'live' }
      ] },
      { team: 'meta', blocks: [] },
      { team: 'publish', blocks: [
        { start: '00:00', end: '06:00', label: '실행 기록 모으기', tone: 'night' },
        { start: '21:00', end: '24:00', label: '마감 · 내일 예약', tone: 'live' }
      ] }
    ],
    /* 70% 한도에서 바통이 넘어간 지점 */
    limitMarks: [
      { at: '22:40', from: 'promo', text: '코덱스1 70% → 코덱스2 인계' }
    ]
  },

  /* ── 실시간 협업 핸드오프 피드 ──────────────────────────────────────────── */
  /* kind: 인계 · 검수 요청 · 승인 요청 · 보고 · 한도 교대 */
  handoffs: [
    { id: 'h4', at: '지금', from: 'lead', to: 'rep', kind: '승인 요청', title: 'Jin PR #12 머지 승인', detail: '검사 4곳 통과 · 바뀐 파일 6개. 대표님 승인만 남았습니다.', status: 'wait', outputId: 'o-jin12' },
    { id: 'h3', at: '22:40', from: 'promo', to: 'field', kind: '한도 교대', title: '코덱스1 한도 70% → 코딩 인계', detail: '남은 화면 다듬기 1건을 코덱스2가 받았습니다. 03:10 재개 예약.', status: 'done' },
    { id: 'h2', at: '09:05', from: 'field', to: 'lead', kind: '보고', title: 'Jin PR #12 검사 통과', detail: '윈도우 · 우분투 × 파이썬 2버전, 4곳 모두 통과했습니다. 머지는 대표님 결정으로 남겨 두었습니다.', status: 'done', outputId: 'o-jin12' },
    { id: 'h1', at: '01:20', from: 'lead', to: 'field', kind: '검수 요청', title: 'hyeonjang PR #31 검사 재확인', detail: '검사 1곳이 아직 도는 중입니다. 끝나면 결과를 올려 주세요.', status: 'wait', outputId: 'o-hj31' }
  ],

  /* ── 승인 대기함 ─────────────────────────────────────────────────────── */
  /* status: pending · deferred · done */
  approvals: [
    { id: 'ap1', outputId: 'o-jin12', title: 'Jin PR #12 머지', detail: '검사 4곳 통과 · 바뀐 파일 6개', kind: '깃허브', team: 'field', step: 4, date: '2026-12-12', wait: '1시간 12분 대기', status: 'pending' },
    { id: 'ap2', outputId: 'o-hj31', title: 'hyeonjang PR #31 머지', detail: '검사 1곳 도는 중 · 끝나면 머지 가능', kind: '깃허브', team: 'field', step: 4, date: '2026-12-12', wait: '25분 대기', status: 'pending' }
  ],

  /* ── 팀 결과물 ───────────────────────────────────────────────────────── */
  /* type: pr(깃허브 PR) · file(자료 정리)
     status: pending(승인 대기) · working(진행 중) · done(완료) · held(보류) */
  outputs: [
    { id: 'o-jin12', type: 'pr', repo: 'Jin', prNumber: 12, team: 'field', title: 'Jin PR #12 · 동기화 스크립트 정리', sub: '검사 4곳 통과 · 머지 대기', status: 'pending', approvalId: 'ap1', at: '12/12 09:05', step: 4,
      url: 'https://github.com/01023978629/Jin/pull/12',
      pr: {
        files: 6, add: 214, del: 96,
        scope: '동기화 스크립트 · 서버 · 테스트',
        checks: [
          { name: 'tests (ubuntu-latest, 3.10)', ok: true },
          { name: 'tests (ubuntu-latest, 3.12)', ok: true },
          { name: 'tests (windows-latest, 3.10)', ok: true },
          { name: 'tests (windows-latest, 3.12)', ok: true }
        ],
        base: 'main', head: 'feature/sync',
        fileList: ['scripts/collect_live_sources.py', 'scripts/build_live_state.py', 'server.py', 'tests/test_api.py', 'README.md', 'docs/LIVE-DATA.md']
      } },
    { id: 'o-hj31', type: 'pr', repo: 'hyeonjang', prNumber: 31, team: 'field', title: 'hyeonjang PR #31 · 저장 오류 고침', sub: '검사 1곳 도는 중', status: 'pending', approvalId: 'ap2', at: '12/12 01:20', step: 4,
      url: 'https://github.com/01023978629/hyeonjang/pull/31',
      pr: {
        files: 2, add: 38, del: 11,
        checks: [
          { name: 'tests', ok: true },
          { name: 'lint', ok: null }
        ],
        base: 'main', head: 'fix/save-error'
      } },
    { id: 'o-mm270', type: 'pr', repo: 'manmool', prNumber: 270, team: 'lead', title: 'manmool PR #270 · 목록 페이지 속도 개선', sub: '검토 대기 · 병합은 깃허브에서', status: 'working', at: '12/11 18:40', step: 4,
      url: 'https://github.com/01023978629/manmool/pull/270',
      pr: { files: 3, add: 61, del: 24, checks: [{ name: 'tests', ok: false }], base: 'main', head: 'perf/list' } },
    { id: 'o-jin11', type: 'pr', repo: 'Jin', prNumber: 11, team: 'field', title: 'Jin PR #11 · 검사 모으기', sub: '12/11 병합', status: 'done', at: '12/11 17:09', step: 5,
      url: 'https://github.com/01023978629/Jin/pull/11',
      pr: { files: 3, add: 420, del: 12, checks: [{ name: 'tests', ok: true }], base: 'main', head: 'feature/tests' } },
    { id: 'o-doctor', type: 'file', team: 'field', title: 'PC 진단 결과 · 12/12', sub: 'Python · Git · gh · 포트 8765 모두 정상', status: 'done', at: '12/12 06:20', step: 2,
      slots: ['06:20 진단'], note: '절대 경로와 계정 이름은 내보내지 않았습니다.' }
  ],

  /* ── 루프 규칙 · 설정 ───────────────────────────────────────────────── */
  settings: {
    schedule: [
      { n: 1, on: true, start: '00:00' },
      { n: 2, on: true, start: '06:17' },
      { n: 3, on: true, start: '09:00' },
      { n: 4, on: true, start: '18:00' },
      { n: 5, on: true, start: '21:00' }
    ],
    limit: { threshold: 70, autoSwitch: true, reset: '매일 00:00' },
    connections: [
      { id: 'github', name: '깃허브', detail: '@01023978629 · 저장소 3개', state: 'on', group: '자료' },
      { id: 'pc', name: '이 PC', detail: 'server.py · 24시 루프 · PC 진단', state: 'on', group: 'PC' },
      { id: 'kakaobot', name: '카톡봇', detail: '켜짐 · 읽기 오류 1곳 · 방 5곳 중 정상 4곳 · 마지막 기록 14:20', state: 'check', group: 'PC' }
    ],
    /* 자율 권한 매트릭스 — auto(자동 실행) / ask(대표 승인) */
    autonomy: [
      { id: 'order', label: '팀 작업 배정 · 재실행', desc: '루프 태스크 실행과 큐 배정', mode: 'auto' },
      { id: 'merge', label: '깃허브 PR 머지', desc: 'Jin · 만물웹 · 현장 앱', mode: 'ask' }
    ],
    weekStrip: true,
    notify: { start: true, approve: true }
  }
};

/* boot.js가 LIVE로 교체한 뒤에도 이전 저장본을 보완할 팀 정보는 남깁니다. */
window.JIN_TEAM_DEFAULTS = window.MOCK_STATE.teams;
