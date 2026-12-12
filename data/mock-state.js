/* ==========================================================================
   만물인테리어 24시 AI 운영 허브 — UI-First v5
   data/mock-state.js — 화면에 뿌릴 데모 데이터(목 상태)

   · 이 파일 하나가 "서버가 돌려줄 상태" 한 덩어리입니다.
   · 실제 API를 붙일 때는 GET /api/state 가 이 모양 그대로 JSON을 돌려주게 만들고
     app.js 의 loadState() 만 fetch 로 바꾸면 화면 코드는 그대로 씁니다.
   · 기준일은 2026-12-12(토). 루프 데이터는 주간(12/07 월 ~ 12/13 일) 일곱 날입니다.
   ========================================================================== */

window.MOCK_STATE = {
  demoDate: '2026-12-12',
  weekStart: '2026-12-07',

  profile: {
    name: '전우철',
    business: '만물인테리어',
    contact: '010-2397-8629',
    area: '대전'
  },

  /* ── 오늘 현장 (2·3단계에 녹아드는 부분) ─────────────────────────────── */
  today: {
    weather: { place: '대전', sky: '부분적으로 맑음', now: 8, min: 2, max: 10, pm: '보통', rain: '0%', wind: '북서 2m/s' },
    /* 오전·오후·저녁 미니 예보 스트립 */
    hours: [
      { label: '오전', time: '06–12', temp: 4, sky: '맑음', icon: 'sun', rain: '0%', wind: '2m/s' },
      { label: '오후', time: '12–18', temp: 9, sky: '부분 흐림', icon: 'cloud', rain: '10%', wind: '3m/s' },
      { label: '저녁', time: '18–24', temp: 5, sky: '맑음', icon: 'moon', rain: '0%', wind: '1m/s' }
    ],
    /* 오늘 현장 동선 */
    route: {
      total: '21km · 이동 46분',
      note: '오후 4시 전 자재 수령 · 법동 → 신흥동 순서',
      legs: [
        { at: '09:30', place: '법동 욕실 방수 2차', dong: '대덕구 법동', travel: '출발 09:00 · 22분' },
        { at: '14:00', place: '신흥동 우수관·분배기 정비', dong: '동구 신흥동', travel: '이동 24분 · 15:30 종료 예정' }
      ]
    },
    sites: [
      { time: '09:30', name: '법동 욕실 방수 2차', dong: '대덕구 법동', who: '코덱스2', status: '진행 중', caseId: 'c-beopdong' },
      { time: '14:00', name: '신흥동 우수관·분배기 정비', dong: '동구 신흥동', who: '코덱스2', status: '대기', caseId: 'c-sinheung' }
    ],
    /* 체크리스트 상태 — id 별로 true/false (localStorage 에 저장) */
    checks: {
      'st2-mat-1': true,
      'st2-mat-2': true,
      'st2-mat-3': false,
      'st2-mat-4': false,
      'st3-photo-1': false,
      'st3-photo-2': false,
      'st3-photo-3': false,
      'st3-photo-4': false,
      'st3-photo-5': false
    }
  },

  /* ── 2·3단계 체크리스트 정의 ─────────────────────────────────────────── */
  checklist: {
    2: [
      { id: 'st2-mat-1', label: '우레탄 2액형 2세트', tag: '자재' },
      { id: 'st2-mat-2', label: '프라이머 · 보강포', tag: '자재' },
      { id: 'st2-mat-3', label: '배수 트랩 · 실링재', tag: '자재' },
      { id: 'st2-mat-4', label: '견적 도면 · 레이저 줄자', tag: '공구' }
    ],
    3: [
      { id: 'st3-photo-1', label: '전 컷 3장 · 후 컷 3장 촬영', tag: '사진' },
      { id: 'st3-photo-2', label: 'EXIF/GPS 제거 사본 확인', tag: '사진' },
      { id: 'st3-photo-3', label: '7채널 초안 가드 통과 확인', tag: '게시' },
      { id: 'st3-photo-4', label: '쇼츠 9:16 1편 마감', tag: '영상' },
      { id: 'st3-photo-5', label: '게시기록 원장 줄 추가', tag: '원장' }
    ]
  },

  /* ── AI 팀 체계 ──────────────────────────────────────────────────────── */
  /* state: working(가동) · limit(한도 대기) · idle(대기) */
  teams: [
    {
      id: 'lead',
      name: '총괄 팀장',
      short: '총괄',
      who: '클로드',
      area: '배분 · 검수 · 승인 요청',
      desc: '대표님 지시를 두 팀에 나누고, 올라온 결과를 검수해 승인함에 올립니다. 한도에 닿은 팀의 일을 넘겨받습니다.',
      state: 'working',
      usage: 62,
      history: [54, 58, 61, 66, 63, 59, 62],
      since: '2026-12-10 21:00',
      shift: '한도 70%에서 코덱스1·2 사이를 오가며 남은 일을 인계받습니다',
      note: '오늘 3단계 게시 초안 검수 중'
    },
    {
      id: 'promo',
      name: '홍보·콘텐츠팀',
      short: '홍보팀',
      who: '코덱스1',
      area: '사진 → 7채널 초안 · 쇼츠 · 블로그',
      desc: '드라이브에 올라온 현장 사진을 7개 채널 초안과 9:16 쇼츠로 만듭니다. 가드(동·호수·금지 문구·연락처)를 통과한 것만 올립니다.',
      state: 'limit',
      usage: 70,
      history: [41, 52, 58, 64, 69, 70, 70],
      since: '2026-12-11 09:00',
      shift: '70%에서 총괄(클로드)로 교대 · 매일 00:00 리셋',
      note: '일일 한도 · 03:10 재개'
    },
    {
      id: 'field',
      name: '현장·정산·개발팀',
      short: '현장·정산팀',
      who: '코덱스2',
      area: '현장 일정 · 정산 · PR/CI · 대시보드',
      desc: '현장 일정과 내역서 대사, 미수금, 깃허브 PR·CI를 맡습니다. 정산표와 수금 내역을 대조해 잔금을 계산합니다.',
      state: 'working',
      usage: 58,
      history: [47, 50, 55, 52, 61, 57, 58],
      since: '2026-12-10 21:00',
      shift: '70%에서 총괄(클로드)로 교대 · 매일 00:00 리셋',
      note: 'manmool PR #266 CI 재확인 중'
    },
    {
      id: 'publish',
      name: '채널 실행팀',
      short: '채널실행',
      who: '피클',
      area: '게시 실행 · 예약 · 원장 기록',
      desc: '대표 승인이 끝난 결과를 7개 채널에 올리고, 예약 시간과 게시기록 원장을 남깁니다. 삭제·재게시는 대표님 확인을 받습니다.',
      state: 'working',
      usage: 44,
      history: [28, 33, 31, 39, 42, 40, 44],
      since: '2026-12-11 22:00',
      shift: '게시는 승인 뒤에만 · 하루 채널 한도(당근 5 · 유튜브 6)를 지킵니다',
      note: '대종로 7채널 예약 대기'
    }
  ],

  /* ── 일별 루프 5단계 정의 ────────────────────────────────────────────── */
  loopSteps: [
    { n: 1, title: '밤사이 수집·정리', short: '밤사이 정리', desc: '드라이브 · 깃허브 · 일정 스캔', owner: 'lead', icon: 'moon' },
    { n: 2, title: '아침 브리핑·출동 준비', short: '아침 브리핑', desc: '날씨 · 오늘 현장 · 출동 순서', owner: 'lead', icon: 'sun' },
    { n: 3, title: '낮 현장·사진·홍보', short: '낮 현장·홍보', desc: '현장 사진 → 7채널 초안 · 쇼츠', owner: 'promo', icon: 'camera' },
    { n: 4, title: '저녁 정산·미수금·A/S', short: '저녁 정산', desc: '내역서 대사 · 안내문 · 보증', owner: 'field', icon: 'won' },
    { n: 5, title: '마감 점검·다음 날 루프 준비', short: '마감 점검', desc: 'PR · 원장 · 내일 예약', owner: 'lead', icon: 'flag' }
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
          { t: '드라이브 주말 사진 3묶음 정리 · EXIF 제거', team: 'promo', status: '완료' },
          { t: '깃허브 3곳 열린 PR 확인', team: 'field', status: '완료' },
          { t: '주간 일정 6건 캘린더 스캔', team: 'lead', status: '완료' }
        ] },
        { tasks: [
          { t: '06:10 날씨·현장 2곳 브리핑', team: 'lead', status: '완료' },
          { t: '우레탄 · 실링재 주문', team: 'field', status: '완료' }
        ] },
        { tasks: [
          { t: '유성구 마당 방수 사진 → 초안', team: 'promo', status: '완료' },
          { t: '쇼츠 1편 편집', team: 'promo', status: '완료' }
        ] },
        { tasks: [
          { t: '내역서 3건 수금 대사', team: 'field', status: '완료' },
          { t: '미수금 1건 안내문 초안', team: 'field', status: '완료' }
        ] },
        { tasks: [
          { t: '게시기록 원장 마감', team: 'lead', status: '완료' },
          { t: '12/08 루프 예약', team: 'lead', status: '완료' }
        ] }
      ]
    },

    '2026-12-08': {
      note: '화요일 · 현장 2곳 · 정산 마감',
      steps: [
        { tasks: [
          { t: '드라이브 새 사진 1묶음 정리', team: 'promo', status: '완료' },
          { t: '깃허브 PR·CI 스캔', team: 'field', status: '완료' }
        ] },
        { tasks: [
          { t: '06:10 날씨·현장 브리핑', team: 'lead', status: '완료' },
          { t: '방수 자재 입고 확인', team: 'field', status: '완료' }
        ] },
        { tasks: [
          { t: '전민동 우수관 현장 사진 → 초안', team: 'promo', status: '완료' },
          { t: '9:16 쇼츠 2편 편집', team: 'promo', status: '완료' }
        ] },
        { tasks: [
          { t: '내역서 2건 대사', team: 'field', status: '완료' },
          { t: 'A/S 1건 방문 조율', team: 'lead', status: '완료' }
        ] },
        { tasks: [
          { t: '게시기록 원장 마감', team: 'lead', status: '완료' },
          { t: '12/09 예약 정리', team: 'lead', status: '완료' }
        ] }
      ]
    },

    '2026-12-09': {
      note: '수요일 · 사례 3편 게시',
      steps: [
        { tasks: [
          { t: '드라이브 새 사진 2묶음 정리', team: 'promo', status: '완료' },
          { t: '깃허브 PR·CI 스캔', team: 'field', status: '완료' }
        ] },
        { tasks: [
          { t: '06:10 날씨·현장 브리핑', team: 'lead', status: '완료' },
          { t: '도배 자재 확인', team: 'field', status: '완료' }
        ] },
        { tasks: [
          { t: '문화동 도배 사진 → 초안', team: 'promo', status: '완료' },
          { t: '쇼츠 1편 편집', team: 'promo', status: '완료' }
        ] },
        { tasks: [
          { t: '내역서 2건 대사', team: 'field', status: '완료' },
          { t: '미수금 안내문 1건', team: 'field', status: '완료' }
        ] },
        { tasks: [
          { t: '게시기록 원장 마감', team: 'lead', status: '완료' },
          { t: '12/10 예약 정리', team: 'lead', status: '완료' }
        ] }
      ]
    },

    '2026-12-10': {
      note: '목요일 · 내동 사례 4채널 게시',
      steps: [
        { tasks: [
          { t: '드라이브 새 사진 2묶음 정리', team: 'promo', status: '완료' },
          { t: '깃허브 PR·CI 스캔', team: 'field', status: '완료' }
        ] },
        { tasks: [
          { t: '06:10 날씨·현장 브리핑', team: 'lead', status: '완료' },
          { t: '내동 현장 자재 체크', team: 'field', status: '완료' }
        ] },
        { tasks: [
          { t: '내동 창가 바닥 사진 → 4채널 초안', team: 'promo', status: '완료' },
          { t: '쇼츠 9:16 2편 편집', team: 'promo', status: '완료' }
        ] },
        { tasks: [
          { t: '내역서 2건 수금 대사', team: 'field', status: '완료' }
        ] },
        { tasks: [
          { t: '게시기록 원장 마감', team: 'lead', status: '진행 중' }
        ] }
      ]
    },

    '2026-12-11': {
      note: '금요일 마감 · 오류 1건이 남아 있습니다',
      steps: [
        { tasks: [
          { t: '드라이브 새 사진 2묶음 감지 · EXIF/GPS 제거', team: 'promo', status: '완료' },
          { t: '깃허브 저장소 3곳 열린 PR 확인', team: 'field', status: '완료' },
          { t: '캘린더 12/12 일정 4건 스캔', team: 'lead', status: '완료' }
        ] },
        { tasks: [
          { t: '06:15 날씨·현장 2곳 브리핑 준비', team: 'lead', status: '완료' },
          { t: '우레탄 2액형 2세트 자재 체크', team: 'field', status: '완료' }
        ] },
        { tasks: [
          { t: '대종로 환기구 현장 사진 6장 확보', team: 'field', status: '완료' },
          { t: '7채널 초안 생성 (당근·카카오맵·메타·스레드·인스타·유튜브·만물웹)', team: 'promo', status: '완료' },
          { t: '9:16 쇼츠 28초 편집', team: 'promo', status: '완료' }
        ] },
        { tasks: [
          { t: '내역서 2건 수금 대사', team: 'field', status: '완료' },
          { t: '미수금 2건 안내문 초안', team: 'promo', status: '완료' },
          { t: '전민동 A/S 방문 예약', team: 'lead', status: '완료' }
        ] },
        { tasks: [
          { t: '게시기록 원장 12/11 대조 — 30줄 누락', team: 'promo', status: '오류' },
          { t: 'manmool PR #266 CI 확인', team: 'field', status: '완료' },
          { t: '12/12 예약·일정 정리', team: 'lead', status: '완료' }
        ] }
      ]
    },

    '2026-12-12': {
      note: '토요일 · 1단계가 돌고 있고, 승인 3건이 대기 중입니다',
      steps: [
        { tasks: [
          { t: '드라이브 새 사진 2묶음 감지 · EXIF/GPS 제거', team: 'promo', status: '완료',
            input: '드라이브 만물_바탕화면백업/현장사진 · 05:58 업로드 2묶음(10장)',
            output: 'EXIF/GPS 제거 사본 10장 · 사례 묶음 2건' },
          { t: '어젯밤 게시 4건 게시기록 원장 반영', team: 'publish', status: '완료',
            input: '홍보_게시기록.md · 12/11 저녁 게시 4건',
            output: '원장 4줄 추가 · 채널별 링크 기록' },
          { t: '깃허브 PR·CI 스캔 (manmool #266 · hyeonjang #254)', team: 'field', status: '진행 중',
            input: 'github 01023978629/manmool #266 · hyeonjang #254',
            output: 'CI 초록불 2건 · 머지 대기 1건', approval: 'ap1' },
          { t: 'hyeonjang PR #254 CI 재확인', team: 'field', status: '완료',
            input: 'hyeonjang #254 · Watchdog 안전장치 3곳',
            output: 'CI 통과 · 머지 승인만 남음' },
          { t: '오늘 일정 2건 캘린더 스캔', team: 'lead', status: '완료',
            input: '구글 캘린더 3dncjf@gmail.com · 12/12',
            output: '법동 09:30 · 신흥동 14:00' }
        ] },
        { tasks: [
          { t: '06:15 날씨·오늘 현장 2곳 브리핑', team: 'lead', status: '대기',
            input: '기상청·에어코리아 대전 · 캘린더 현장 2건',
            output: '아침 브리핑 1장 · 출동 순서' },
          { t: '방수 자재·공구 체크리스트', team: 'field', status: '대기',
            input: '자재 재고표 · 법동 현장 견적',
            output: '부족 자재 0건 · 출동 준비 완료' },
          { t: '담수 테스트 24시간 종료 확인', team: 'field', status: '대기',
            input: '법동 욕실 담수 12/11 16:20 시작',
            output: '아래층 누수 없음 판정' }
        ] },
        { tasks: [
          { t: '법동 욕실 방수 2차 · 신흥동 견적 방문', team: 'field', status: '대기', caseId: 'c-beopdong',
            input: '현장 2곳 · 오전 법동 / 오후 신흥동',
            output: '공정 사진 6장 · 견적서 초안' },
          { t: '현장 사진 → 7채널 초안', team: 'promo', status: '대기', caseId: 'c-beopdong',
            input: '법동 사진 4장 (전 2 · 후 2)',
            output: '7채널 초안 7개 · 가드 통과' },
          { t: '쇼츠 9:16 1편 편집', team: 'promo', status: '대기', caseId: 'c-beopdong',
            input: '법동 사진 4장 · 인준 중저음',
            output: '28초 MP4 · 설명 소리' }
        ] },
        { tasks: [
          { t: '미수금 2건 고객 안내문 발송', team: 'field', status: '대기',
            input: '정산표 2건 · 대종로 120만 / 내동 85만',
            output: '카톡 안내문 2건', approval: 'ap3' },
          { t: '내역서 2건 수금 대사', team: 'field', status: '대기',
            input: '내역서 2건 · 통장 입금 내역',
            output: '대사 결과 · 잔금 확정' },
          { t: 'A/S 2건 방문 조율', team: 'lead', status: '대기',
            input: '전민동 우수관 · 문화동 도배 보증 내',
            output: '12/13 09:00 · 12/14 14:00 방문' }
        ] },
        { tasks: [
          { t: 'manmool PR #266 머지', team: 'field', status: '대기',
            input: 'manmool #266 · 사례 3편 · CI 3/3 통과',
            output: '만물웹 배포 · 사례 3편 공개', approval: 'ap1' },
          { t: '게시기록 원장 마감', team: 'publish', status: '대기',
            input: '12/12 게시·예약 내역',
            output: '원장 마감 · 누락 0줄' },
          { t: '12/13 예약·다음 루프 준비', team: 'lead', status: '대기',
            input: '12/13 A/S 2건 · 유튜브 예약 10:30',
            output: '내일 루프 초안' }
        ] }
      ]
    },

    '2026-12-13': {
      note: '일요일 · A/S 2건만 잡혀 있는 날입니다',
      steps: [
        { tasks: [
          { t: '주말 드라이브·깃허브 스캔', team: 'lead', status: '대기' },
          { t: 'A/S 2건 일정 재확인', team: 'field', status: '대기' }
        ] },
        { tasks: [
          { t: '날씨·A/S 2곳 브리핑', team: 'lead', status: '대기' }
        ] },
        { tasks: [
          { t: '전민동 우수관 A/S 사진 → 초안', team: 'promo', status: '대기' },
          { t: '문화동 도배 A/S 기록', team: 'field', status: '대기' }
        ] },
        { tasks: [
          { t: 'A/S 보증 처리 · 고객 안내문', team: 'field', status: '대기' }
        ] },
        { tasks: [
          { t: '다음 주 루프 예약', team: 'lead', status: '대기' }
        ] }
      ]
    }
  },

  /* ── 팀 작업 큐 ──────────────────────────────────────────────────────── */
  /* status: 진행 중 · 대기 · 완료 · 오류 */
  queue: [
    { id: 'q1', title: '대종로 사례 7채널 초안 게시 대기', team: 'promo', who: '코덱스1', kind: '게시', status: '대기', waited: '48분' },
    { id: 'q2', title: 'manmool PR #266 CI 재확인', team: 'field', who: '코덱스2', kind: '깃허브', status: '진행 중', waited: '3분' },
    { id: 'q3', title: '게시기록 원장 12/11 누락 30줄 대조', team: 'promo', who: '코덱스1', kind: '원장', status: '오류', waited: '1시간', error: '원장 파일이 잠겨 있었습니다 — 다시 읽어야 합니다' },
    { id: 'q4', title: '미수금 안내문 2건 발송 준비', team: 'field', who: '코덱스2', kind: '발송', status: '대기', waited: '25분' },
    { id: 'q5', title: '12/12 아침 브리핑 초안', team: 'lead', who: '클로드', kind: '브리핑', status: '완료', waited: '—' },
    { id: 'q6', title: '법동 욕실 방수 2차 공정 사진 분류', team: 'field', who: '코덱스2', kind: '사진', status: '완료', waited: '—' },
    { id: 'q7', title: '대종로 7채널 예약 등록 (유튜브 10:30)', team: 'publish', who: '피클', kind: '예약', status: '대기', waited: '48분' },
    { id: 'q8', title: '게시기록 원장 줄 추가', team: 'publish', who: '피클', kind: '원장', status: '대기', waited: '20분' }
  ],

  /* ── 교대 로그 ───────────────────────────────────────────────────────── */
  shifts: [
    { at: '09:05', text: '코덱스1 → 피클: 대종로 초안 7개 인계 (승인 뒤 예약 등록)' },
    { at: '22:40', text: '코덱스1 일일 한도 70% 도달 → 남은 홍보 작업을 총괄(클로드)로 인계' },
    { at: '01:20', text: '코덱스2 → 총괄: manmool PR #266 CI 초록불 보고' },
    { at: '02:00', text: '총괄(클로드) → 홍보팀: 대종로 사례 7채널 초안 검수 요청' },
    { at: '03:10', text: '코덱스1 한도 리셋 예약 — 쇼츠 편집부터 재개' }
  ],

  /* ── 24시 팀 교대 타임라인 ─────────────────────────────────────────────── */
  /* start/end 는 HH:MM, 24:00은 자정 마감 */
  shiftPlan: {
    lanes: [
      { team: 'lead', blocks: [
        { start: '00:00', end: '06:00', label: '밤사이 수집 지휘', tone: 'night' },
        { start: '06:00', end: '09:00', label: '아침 브리핑', tone: 'live' },
        { start: '09:00', end: '18:00', label: '검수 · 승인 요청', tone: 'live' },
        { start: '21:00', end: '24:00', label: '마감 점검', tone: 'live' }
      ] },
      { team: 'promo', blocks: [
        { start: '00:00', end: '06:00', label: '쇼츠 편집', tone: 'night' },
        { start: '09:00', end: '22:40', label: '7채널 초안 · 쇼츠', tone: 'live' },
        { start: '22:40', end: '24:00', label: '한도 70% → 총괄 인계', tone: 'limit' }
      ] },
      { team: 'field', blocks: [
        { start: '06:00', end: '09:00', label: '출동 준비', tone: 'live' },
        { start: '09:00', end: '18:00', label: '현장 · 정산 · PR', tone: 'live' },
        { start: '18:00', end: '21:00', label: '내역서 대사', tone: 'live' }
      ] },
      { team: 'publish', blocks: [
        { start: '00:00', end: '06:00', label: '예약 · 원장', tone: 'night' },
        { start: '09:05', end: '10:30', label: '대종로 예약 등록', tone: 'live' },
        { start: '21:00', end: '24:00', label: '게시기록 마감', tone: 'live' }
      ] }
    ],
    /* 70% 한도에서 바통이 넘어간 지점 */
    limitMarks: [
      { at: '22:40', from: 'promo', text: '코덱스1 70% → 총괄 인계' }
    ]
  },

  /* ── 실시간 협업 핸드오프 피드 ──────────────────────────────────────────── */
  /* kind: 인계 · 검수 요청 · 승인 요청 · 보고 · 한도 교대 */
  handoffs: [
    { id: 'h5', at: '지금', from: 'lead', to: 'rep', kind: '승인 요청', title: '대종로 7채널 게시 승인', detail: '초안 7개 가드 통과 · 유튜브는 10:30 예약으로 들어갑니다. 대표님 승인만 남았습니다.', status: 'wait', caseId: 'c-daejongro', outputId: 'o-daejongro' },
    { id: 'h4', at: '22:40', from: 'promo', to: 'lead', kind: '한도 교대', title: '코덱스1 한도 70% → 홍보 작업 인계', detail: '남은 쇼츠 2편과 원장 대조 30줄을 총괄(클로드)이 받았습니다. 03:10 재개 예약.', status: 'done' },
    { id: 'h3', at: '09:05', from: 'promo', to: 'publish', kind: '인계', title: '대종로 초안 7개 → 채널 실행팀', detail: '승인 뒤 예약·게시로 넘깁니다. 유튜브 10:30 · 당근 5건 한도 안에서 등록합니다.', status: 'wait', caseId: 'c-daejongro', outputId: 'o-daejongro' },
    { id: 'h2', at: '02:00', from: 'lead', to: 'promo', kind: '검수 요청', title: '대종로 사례 7채널 초안 검수', detail: '문구 · 금액 · 링크 확인 요청. 가드 4종은 통과했고 사진 6장 중 5장만 씁니다.', status: 'done', caseId: 'c-daejongro' },
    { id: 'h1', at: '01:20', from: 'field', to: 'lead', kind: '보고', title: 'manmool PR #266 CI 초록불', detail: '테스트 30/30 · 320px 넘침 검사 통과. 머지는 대표님 결정으로 남겨 두었습니다.', status: 'done', outputId: 'o-pr266' }
  ],

  /* ── 승인 대기함 ─────────────────────────────────────────────────────── */
  /* status: pending · deferred · done */
  approvals: [
    { id: 'ap1', outputId: 'o-pr266', title: 'manmool PR #266 머지', detail: '대종로 사례 3편 · CI 통과 · 머지하면 만물웹에 바로 반영', kind: '깃허브', team: 'field', step: 5, date: '2026-12-12', wait: '1시간 12분 대기', status: 'pending' },
    { id: 'ap2', outputId: 'o-daejongro', title: '대종로 사례 7채널 게시', detail: '초안 7개 가드 통과 · 유튜브는 10:30 예약으로 들어갑니다', kind: '게시', team: 'promo', step: 3, date: '2026-12-12', wait: '48분 대기', status: 'pending' },
    { id: 'ap3', outputId: 'o-notice', title: '미수금 안내문 2건 발송', detail: '대종로 잔금 1,200,000원 · 내동 850,000원 · 계좌 확인 완료', kind: '발송', team: 'field', step: 4, date: '2026-12-12', wait: '25분 대기', status: 'pending' }
  ],

  /* ── 팀 결과물 ───────────────────────────────────────────────────────── */
  /* status: pending(승인 대기) · working(진행 중) · done(완료) · held(보류) */
  outputs: [
    { id: 'o-daejongro', type: 'promo', team: 'promo', caseId: 'c-daejongro', title: '대종로 식당 환기구 교체 · 7채널 초안', sub: '당근 · 카카오맵 · 메타 · 스레드 · 인스타 · 유튜브 · 만물웹', status: 'pending', approvalId: 'ap2', at: '12/11 23:40', step: 3 },
    { id: 'o-notice', type: 'notice', team: 'field', title: '미수금 고객 안내문 2건', sub: '대종로 잔금 1,200,000원 · 내동 850,000원', status: 'pending', approvalId: 'ap3', at: '12/12 00:31', step: 4, sites: ['s-daejongro', 's-naedong'] },
    { id: 'o-pr266', type: 'pr', team: 'field', title: 'manmool PR #266 머지', sub: '대종로 사례 3편 · CI 초록불 · 만물웹 반영', status: 'pending', approvalId: 'ap1', at: '12/12 02:00', step: 5, url: 'https://github.com/01023978629/manmool/pull/266',
      pr: {
        files: 4, add: 212, del: 38,
        scope: '만물웹 사례 3편 · 사이트맵 · 이미지 12장',
        checks: [
          { name: '테스트 30/30', ok: true },
          { name: '가로 넘침 320px 검사', ok: true },
          { name: '링크 · 이미지 경로 검사', ok: true }
        ],
        base: 'main', head: 'case/daero-3'
      } },
    { id: 'o-naedong', type: 'promo', team: 'promo', caseId: 'c-naedong', title: '내동 창가 바닥 보수 · 7채널 게시', sub: '당근 · 카카오맵 · 메타 · 스레드 · 인스타 · 유튜브 · 만물웹', status: 'done', at: '12/11 22:10', step: 3 },
    { id: 'o-beopdong', type: 'promo', team: 'promo', caseId: 'c-beopdong', title: '법동 욕실 방수 2차 · 7채널 초안', sub: '현장 사진 4장 정리됨 · 초안 작성 중', status: 'working', at: '12/12 02:31', step: 3 },
    { id: 'o-sinheung', type: 'promo', team: 'promo', caseId: 'c-sinheung', title: '신흥동 우수관·분배기 · 7채널 초안', sub: '현장 사진 4장(배관 2 · 분배기 2) · 낮 현장 뒤 마감', status: 'working', at: '12/12 11:20', step: 3 },
    { id: 'o-shorts', type: 'video', team: 'publish', title: '유튜브 예약 쇼츠 10편', sub: '12/12~12/14 10:30 · 게시기록 원장 등록 완료', status: 'done', at: '12/12 01:20', step: 3,
      slots: ['12/12 10:30', '12/13 10:30', '12/14 10:30'], reserved: 10 }
  ],

  /* ── 현장 사진 묶음 (7채널 초안) ─────────────────────────────────────── */
  cases: [
    {
      id: 'c-daejongro',
      title: '대종로 식당 환기구 교체',
      dong: '중구 대종로',
      trade: '창호 · 환기',
      date: '2026-12-11',
      photos: [
        { phase: 'before', caption: '노후 환기구', tone: 2, art: 'vent' },
        { phase: 'before', caption: '틈으로 새는 바람', tone: 5, art: 'vent' },
        { phase: 'before', caption: '철거 후', tone: 3, art: 'vent' },
        { phase: 'after', caption: '새 환기구', tone: 6, art: 'vent' },
        { phase: 'after', caption: '실링 마감', tone: 1, art: 'vent' },
        { phase: 'after', caption: '가동 확인', tone: 8, art: 'vent' }
      ],
      channels: {
        danggeun: {
          status: 'ready',
          title: '대전 중구 대종로 식당 환기구 교체',
          text:
            '식당 환기구가 낡아 바람이 새고 소음이 나던 자리입니다.\n' +
            '영업이 끝난 뒤 철거하고 새 환기구로 교체한 다음 실링까지 마감했습니다.\n\n' +
            '· 작업 기간 1일 (영업 종료 후)\n· 보증 12개월 (창호)\n· 010-2397-8629'
        },
        kakaomap: {
          status: 'ready',
          title: '【대전 중구 대종로】 식당 환기구 교체',
          text:
            '영업 중에 바람이 새고 소음이 나던 식당 환기구를 영업 종료 후 철거·교체했습니다.\n' +
            '기존 환기구 주변 단열이 비어 있어 새는 바람이 컸고, 새 제품으로 바꾸면서 주변 실링과 마감까지 함께 잡았습니다.\n' +
            '영업에 지장 없이 하루 만에 끝냈습니다. 보증 12개월, 상담 010-2397-8629.'
        },
        meta: {
          status: 'ready',
          title: '식당 환기구, 겨울에 바람 새면 난방비가 그대로',
          text:
            '환기구 틈으로 찬 바람이 들어오면 난방을 올려도 손님이 춥다고 느낍니다.\n' +
            '대전 중구 대종로 식당은 영업 종료 후 환기구를 교체하고 주변 실링까지 마감했습니다.\n' +
            '작업 전과 후를 사진으로 남겼습니다. 상담 010-2397-8629.'
        },
        threads: {
          status: 'ready',
          title: '',
          text:
            '식당 환기구 교체는 영업 끝나고 합니다.\n' +
            '대종로 현장, 철거 → 교체 → 실링까지 한 번에 마쳤어요.\n' +
            '보증 12개월. 010-2397-8629'
        },
        instagram: {
          status: 'ready',
          title: '',
          text:
            '식당 환기구 교체 🔧\n' +
            '영업 종료 후 철거 → 교체 → 실링 마감까지\n' +
            '찬 바람 새던 자리가 이제 막혔습니다.\n\n' +
            '#대전인테리어 #환기구교체 #대전중구 #식당인테리어 #만물인테리어'
        },
        youtube: {
          status: 'ready',
          title: '식당 환기구 교체 전후 | 대전 중구 대종로',
          text:
            '9:16 쇼츠 · 28초 · 설명 소리(인준 중저음)\n' +
            '[00:00] 바람 새던 환기구\n[00:07] 철거\n[00:14] 새 환기구 설치\n[00:21] 실링 마감\n[00:25] 가동 확인\n\n' +
            '설명: 영업 종료 후 하루 만에 환기구를 교체했습니다. 보증 12개월, 상담 010-2397-8629.'
        },
        manmool: {
          status: 'ready',
          title: '대전 중구 대종로 식당 환기구 교체 — 영업 지장 없이 하루에',
          text:
            '대전 중구 대종로 식당, 낡은 환기구를 교체한 현장입니다.\n\n' +
            '환기구 주변으로 찬 바람이 새고, 가동할 때 소음이 커진 상태였습니다. 영업 시간에는 손님 불편이 커서 작업을 영업 종료 후로 잡았습니다.\n\n' +
            '기존 환기구를 철거하고 새 제품을 설치한 뒤, 주변 단열과 실링을 다시 잡아 마감했습니다.\n\n' +
            '공정: 철거 · 환기구 설치 · 단열 보강 · 실링 마감\n보증: 12개월\n상담: 010-2397-8629'
        }
      }
    },
    {
      id: 'c-naedong',
      title: '내동 창가 바닥 보수',
      dong: '중구 내동',
      trade: '미장 · 바닥',
      date: '2026-12-11',
      photos: [
        { phase: 'before', caption: '창가 하부 들뜸', tone: 1, art: 'floor' },
        { phase: 'before', caption: '물 스며든 자리', tone: 2, art: 'floor' },
        { phase: 'before', caption: '걷어낸 바탕', tone: 3, art: 'floor' },
        { phase: 'after', caption: '방수 마감', tone: 4, art: 'floor' },
        { phase: 'after', caption: '미장 1차', tone: 5, art: 'floor' },
        { phase: 'after', caption: '바닥 마감', tone: 6, art: 'floor' },
        { phase: 'after', caption: '완료 컷', tone: 7, art: 'floor' },
        { phase: 'after', caption: '전후 비교', tone: 8, art: 'floor' }
      ],
      channels: {
        danggeun: {
          status: 'done',
          title: '대전 중구 내동 창가 바닥 보수',
          text:
            '창가 하부가 들떠서 물이 스며들던 자리입니다.\n' +
            '들뜬 부분을 걷어내고 바탕을 다시 잡은 뒤 방수와 미장으로 마감했습니다.\n\n' +
            '· 작업 기간 2일\n· 보증 12개월 (미장)\n· 대전 전 지역 방문 상담\n· 010-2397-8629'
        },
        kakaomap: {
          status: 'done',
          title: '【대전 중구 내동】 창가 바닥 보수',
          text:
            '겨울철 결로로 창가 하부 바닥이 들뜨는 경우가 많습니다.\n' +
            '그냥 두면 단열재까지 젖어 곰팡이로 번지기 때문에, 들뜬 부분을 걷어내고 바탕 정리 → 방수 → 미장 순서로 다시 잡았습니다.\n' +
            '사진에서 전후를 비교해 보세요. 보증 12개월, 상담 010-2397-8629.'
        },
        meta: {
          status: 'done',
          title: '창가 바닥 들뜸, 겨울 전에 잡아야 하는 이유',
          text:
            '창가 하부가 들뜨면 그 틈으로 결로수가 스며듭니다.\n' +
            '대전 중구 내동 현장은 들뜬 바탕을 걷어내고 방수·미장으로 마감했습니다.\n' +
            '작업 전과 후를 사진으로 남겨 두었습니다. 상담 010-2397-8629.'
        },
        threads: {
          status: 'done',
          title: '',
          text:
            '창가 바닥이 들떠 있으면 겨울에 더 벌어집니다.\n' +
            '대전 중구 내동, 들뜬 바탕 걷어내고 방수 → 미장으로 마감했어요.\n' +
            '보증 12개월. 010-2397-8629'
        },
        instagram: {
          status: 'done',
          title: '',
          text:
            '창가 하부 들뜸 보수 🔧\n' +
            '결로로 들뜬 바탕을 걷어내고 방수 → 미장 순서로 다시 잡았습니다.\n' +
            '두 번째 사진부터 전후 비교예요.\n\n' +
            '#대전인테리어 #대전누수 #창가바닥 #미장 #만물인테리어 #대전중구'
        },
        youtube: {
          status: 'done',
          title: '창가 바닥 들뜸 보수 전후 | 대전 중구 내동',
          text:
            '9:16 쇼츠 · 32초 · 설명 소리(인준 중저음)\n' +
            '[00:00] 창가 하부 들뜬 모습\n[00:06] 바탕 걷어내기\n[00:14] 방수 도포\n[00:22] 미장 마감\n[00:28] 완료 컷\n\n' +
            '설명: 결로로 들뜬 창가 바닥을 방수와 미장으로 다시 잡았습니다. 보증 12개월, 상담 010-2397-8629.'
        },
        manmool: {
          status: 'done',
          title: '대전 중구 내동 창가 바닥 보수 — 결로로 들뜬 바탕 다시 잡기',
          text:
            '대전 중구 내동 아파트, 창가 하부 바닥이 들떠 물이 스며들던 자리입니다.\n\n' +
            '겨울철 창가 쪽은 실내외 온도 차가 커서 결로가 생기기 쉽습니다. 결로수가 반복되면 바탕재가 들뜨고, 그 틈으로 물이 들어가 단열재까지 젖습니다.\n\n' +
            '이번 현장은 들뜬 부분을 모두 걷어내고 바탕을 건조시킨 뒤 방수 → 미장 → 마감 순서로 진행했습니다. 작업 기간은 2일입니다.\n\n' +
            '공정: 바탕 걷어내기 · 방수 · 미장 · 마감\n보증: 12개월\n상담: 010-2397-8629'
        }
      }
    },
    {
      id: 'c-beopdong',
      title: '법동 욕실 방수 2차',
      dong: '대덕구 법동',
      trade: '욕실 방수',
      date: '2026-12-12',
      photos: [
        { phase: 'before', caption: '1차 도포', tone: 4, art: 'waterproof' },
        { phase: 'before', caption: '배관 주위 보강 전', tone: 7, art: 'waterproof' },
        { phase: 'after', caption: '2차 도포', tone: 2, art: 'waterproof' },
        { phase: 'after', caption: '담수 테스트', tone: 5, art: 'waterproof' }
      ],
      channels: {
        danggeun: {
          status: 'draft',
          title: '대덕구 법동 욕실 방수 2차 시공',
          text:
            '욕실 바닥 방수 2차까지 마친 현장입니다.\n' +
            '1차 위에 2차를 덧발라 방수층을 두껍게 잡고, 배관 주위는 보강포로 한 번 더 감았습니다.\n\n' +
            '· 작업 기간 2일\n· 보증 24개월 (방수)\n· 010-2397-8629'
        },
        kakaomap: {
          status: 'draft',
          title: '【대덕구 법동】 욕실 방수 2차 시공',
          text:
            '욕실 방수는 한 번 바르고 끝내면 배관 주위에서 다시 새는 경우가 많습니다.\n' +
            '이번 현장은 1차 위에 2차를 덧발라 방수층을 두껍게 잡고, 배관과 모서리는 보강포로 보강했습니다.\n' +
            '담수 테스트 24시간까지 확인했습니다. 보증 24개월, 상담 010-2397-8629.'
        },
        meta: {
          status: 'draft',
          title: '욕실 방수는 2차까지 발라야 합니다',
          text:
            '욕실 방수를 1차만 바르고 마감하면 배관 주위부터 다시 젖습니다.\n' +
            '대덕구 법동 현장은 2차 도포와 보강까지 마치고 담수 테스트로 확인했습니다.\n' +
            '사진으로 공정을 남겼습니다. 상담 010-2397-8629.'
        },
        threads: {
          status: 'draft',
          title: '',
          text:
            '욕실 방수는 2차까지가 기본입니다.\n' +
            '법동 현장, 1차 위에 2차 덧바르고 배관 주위는 보강포로 감았어요.\n' +
            '보증 24개월. 010-2397-8629'
        },
        instagram: {
          status: 'draft',
          title: '',
          text:
            '욕실 방수 2차 🚿\n' +
            '1차 위에 2차 도포 → 배관 주위 보강 → 담수 테스트 24시간\n' +
            '보증 24개월로 진행했습니다.\n\n' +
            '#대전인테리어 #욕실방수 #대덕구 #법동 #만물인테리어'
        },
        youtube: {
          status: 'draft',
          title: '욕실 방수 2차 시공 | 대덕구 법동',
          text:
            '9:16 쇼츠 · 30초 · 설명 소리(인준 중저음)\n' +
            '[00:00] 욕실 바닥 정리\n[00:06] 1차 도포 확인\n[00:13] 2차 도포\n[00:21] 배관 보강\n[00:26] 담수 테스트\n\n' +
            '설명: 욕실 방수 2차와 담수 테스트까지 마쳤습니다. 보증 24개월, 상담 010-2397-8629.'
        },
        manmool: {
          status: 'draft',
          title: '대덕구 법동 욕실 방수 2차 — 배관 주위 보강까지',
          text:
            '대덕구 법동 아파트 욕실 방수 2차 시공 현장입니다.\n\n' +
            '욕실 누수의 대부분은 바닥 평면이 아니라 배관 관통부와 모서리에서 시작됩니다. 그래서 1차 도포가 끝난 뒤 2차를 덧발라 방수층을 두껍게 잡고, 배관 주위와 모서리는 보강포로 한 번 더 감았습니다.\n\n' +
            '마감 전 담수 테스트를 24시간 진행해 아래층 누수 여부까지 확인했습니다.\n\n' +
            '공정: 바탕 정리 · 프라이머 · 방수 1차 · 방수 2차 · 보강 · 담수 테스트\n보증: 24개월\n상담: 010-2397-8629'
        }
      }
    },
    {
      id: 'c-sinheung',
      title: '신흥동 베란다 우수관·분배기 정비',
      dong: '동구 신흥동',
      trade: '배관 · 우수관',
      date: '2026-12-12',
      photos: [
        { phase: 'before', caption: '누수 있는 노후 우수관', tone: 3, art: 'pipe' },
        { phase: 'before', caption: '부식한 분배기 밸브', tone: 5, art: 'valve' },
        { phase: 'after', caption: '새 우수관 · 클램프 고정', tone: 6, art: 'pipe' },
        { phase: 'after', caption: '분배기 교체 · 압력 확인', tone: 1, art: 'valve' }
      ],
      channels: {
        danggeun: {
          status: 'draft',
          title: '대전 동구 신흥동 우수관 분배기 정비',
          text:
            '베란다 우수관 연결부에서 물이 새고 분배기 밸브가 부식된 현장입니다.\n' +
            '우수관을 새 배관으로 교체하고 클램프로 고정한 뒤, 분배기까지 함께 정비했습니다.\n\n' +
            '· 작업 기간 1일\n· 보증 12개월 (배관)\n· 010-2397-8629'
        },
        kakaomap: {
          status: 'draft',
          title: '【대전 동구 신흥동】 우수관 · 분배기 정비',
          text:
            '베란다 우수관 연결부가 부식되어 물이 새는 현장이었습니다.\n' +
            '우수관을 새 배관으로 바꾸고 클램프로 고정했고, 함께 부식된 분배기 밸브도 새 것으로 교체했습니다.\n' +
            '마지막에 수압을 올려 누수 여부를 확인했습니다. 보증 12개월, 상담 010-2397-8629.'
        },
        meta: {
          status: 'draft',
          title: '베란다 우수관 누수는 분배기까지 같이 봐야 합니다',
          text:
            '베란다 우수관에서 물이 새면 분배기 주변까지 습기가 차면서 밸브가 먼저 부식됩니다.\n' +
            '대전 동구 신흥동 현장은 우수관 교체와 분배기 정비를 한 번에 진행했습니다.\n' +
            '작업 전후 사진을 남겼습니다. 상담 010-2397-8629.'
        },
        threads: {
          status: 'draft',
          title: '',
          text:
            '베란다 우수관 누수, 배관만 바꾸면 또 샐 수 있습니다.\n' +
            '신흥동 현장은 우수관 교체 + 분배기 정비를 같이 했어요.\n' +
            '보증 12개월. 010-2397-8629'
        },
        instagram: {
          status: 'draft',
          title: '',
          text:
            '베란다 우수관 · 분배기 정비 🔧\n' +
            '노후 우수관 교체 → 클램프 고정 → 분배기 밸브 교체 → 수압 확인\n' +
            '보증 12개월로 마무리했습니다.\n\n' +
            '#대전인테리어 #베란다누수 #우수관 #배관교체 #만물인테리어'
        },
        youtube: {
          status: 'draft',
          title: '베란다 우수관 · 분배기 정비 | 대전 동구 신흥동',
          text:
            '9:16 쇼츠 · 26초 · 설명 소리(인준 중저음)\n' +
            '[00:00] 누수 있는 우수관\n[00:06] 분배기 상태 확인\n[00:12] 새 배관 교체\n[00:19] 분배기 밸브 교체\n[00:23] 수압 확인\n\n' +
            '설명: 우수관과 분배기를 함께 정비하고 수압까지 확인했습니다. 보증 12개월, 상담 010-2397-8629.'
        },
        manmool: {
          status: 'draft',
          title: '대전 동구 신흥동 베란다 우수관·분배기 정비 — 누수 자리 한 번에',
          text:
            '대전 동구 신흥동 아파트 베란다, 우수관 연결부에서 물이 새던 현장입니다.\n\n' +
            '우수관 이음부가 부식되면서 물이 스며들었고, 바로 옆 분배기 밸브도 같이 상해 있었습니다. 배관만 바꾸면 다음에 분배기 쪽에서 다시 새기 때문에 두 가지를 한 번에 정비했습니다.\n\n' +
            '우수관을 새 배관으로 교체하고 클램프로 벽체에 고정했으며, 분배기 밸브와 핸들을 새 것으로 바꾼 뒤 수압을 올려 누수 여부를 확인했습니다.\n\n' +
            '공정: 우수관 철거 · 새 배관 교체 · 클램프 고정 · 분배기 교체 · 수압 확인\n보증: 12개월\n상담: 010-2397-8629'
        }
      }
    }
  ],

  /* ── 채널 규격 ──────────────────────────────────────────────────────── */
  channels: [
    { id: 'danggeun', name: '당근', full: '당근비즈니스', limit: 5, used: 1, account: '만물인테리어', state: 'on', note: '제목 30자 · 사진 5장', titleLimit: 30, bodyLimit: 1000, tag: '작업 사례' },
    { id: 'kakaomap', name: '카카오맵', full: '카카오맵 비즈니스', limit: 3, used: 1, account: '만물 앱', state: 'on', note: '블로그형 + 지도 동시 발행', titleLimit: 40, bodyLimit: 3000 },
    { id: 'meta', name: '메타', full: '메타 페이지', limit: 2, used: 1, account: '만물인테리어', state: 'on', note: '전체 공개 · 부스트 OFF', titleLimit: 120, bodyLimit: 2000 },
    { id: 'threads', name: '스레드', full: '스레드', limit: 3, used: 2, account: '@harin_8264', state: 'on', note: '15분 지나면 수정 불가', titleLimit: 0, bodyLimit: 500 },
    { id: 'instagram', name: '인스타', full: '인스타그램', limit: 0, used: 2, account: 'harin_8264', state: 'check', note: '사업 계정 전환 확인 필요', titleLimit: 0, bodyLimit: 2200 },
    { id: 'youtube', name: '유튜브', full: '유튜브 쇼츠', limit: 6, used: 6, account: '@이월탕탕', state: 'limit', note: '일일 한도 · 예약 10편', titleLimit: 100, bodyLimit: 5000 },
    { id: 'manmool', name: '만물웹', full: '만물웹 사례', limit: 3, used: 1, account: 'manmool', state: 'on', note: 'PR로 올라감', titleLimit: 80, bodyLimit: 8000 }
  ],

  /* ── 정산 (안내문 · 금액) ────────────────────────────────────────────── */
  sites: [
    { id: 's-daejongro', title: '식당 환기구 교체', dong: '중구 대종로', trade: '창호 · 환기', quote: 3200000, paid: 2000000, status: 'unpaid', doneAt: '2026-12-11', warrantyUntil: '2027-12-11', warrantyMonths: 12, memo: '잔금 안내 12/12 발송 예정' },
    { id: 's-naedong', title: '창가 바닥 보수', dong: '중구 내동', trade: '미장', quote: 850000, paid: 0, status: 'unpaid', doneAt: '2026-12-11', warrantyUntil: '2027-12-11', warrantyMonths: 12, memo: '완료 사진 전달 후 입금 약속' },
    { id: 's-beopdong', title: '욕실 방수 2차', dong: '대덕구 법동', trade: '방수', quote: 2400000, paid: 2400000, status: 'done', doneAt: '2026-12-12', warrantyUntil: '2028-12-12', warrantyMonths: 24, memo: '담수 테스트 24시간 후 확인' },
    { id: 's-sinheung', title: '우수관 배관 교체', dong: '동구 신흥동', trade: '배관', quote: 1800000, paid: 1800000, status: 'done', doneAt: '2026-12-05', warrantyUntil: '2027-12-05', warrantyMonths: 12, memo: '정산 완료' },
    { id: 's-jeonmin', title: '아파트 우수관 방수', dong: '유성구 전민동', trade: '방수', quote: 5600000, paid: 5600000, status: 'as', doneAt: '2025-12-13', warrantyUntil: '2027-12-13', warrantyMonths: 24, asNote: '옥상 우수관 연결부 재누수 · 12/13 09:00 방문 예약', memo: '보증 내 무상 처리' },
    { id: 's-munhwa', title: '도배 · 장판 마감', dong: '중구 문화동', trade: '도배 · 장판', quote: 2100000, paid: 2100000, status: 'as', doneAt: '2026-12-08', warrantyUntil: '2027-12-08', warrantyMonths: 12, asNote: '이음새 들뜸 3곳 · 방문 일정 조율 중', memo: '같은 제품으로 재시공' }
  ],

  /* ── 루프 규칙 · 설정 ───────────────────────────────────────────────── */
  settings: {
    schedule: [
      { n: 1, on: true, start: '00:00' },
      { n: 2, on: true, start: '06:00' },
      { n: 3, on: true, start: '09:00' },
      { n: 4, on: true, start: '18:00' },
      { n: 5, on: true, start: '21:00' }
    ],
    limit: { threshold: 70, autoSwitch: true, reset: '매일 00:00' },
    budget: { used: 43, limit: 70 },
    connections: [
      { id: 'drive', name: '구글 드라이브', detail: '만물_바탕화면백업 · 새 사진 감시', state: 'on', group: '자료' },
      { id: 'calendar', name: '구글 캘린더', detail: '3dncjf@gmail.com · 현장 앱 동기화', state: 'on', group: '자료' },
      { id: 'github', name: '깃허브', detail: '@01023978629 · 저장소 3개', state: 'on', group: '자료' },
      { id: 'danggeun', name: '당근비즈니스', detail: '만물인테리어 · 하루 5건', state: 'on', group: '홍보' },
      { id: 'kakaomap', name: '카카오맵', detail: '만물 앱 · 블로그형 + 지도 동시 발행', state: 'on', group: '홍보' },
      { id: 'meta', name: '메타 페이지', detail: '만물인테리어 · 부스트 OFF', state: 'on', group: '홍보' },
      { id: 'threads', name: '스레드', detail: '@harin_8264 · 15분 후 수정 불가', state: 'on', group: '홍보' },
      { id: 'instagram', name: '인스타그램', detail: 'harin_8264 · 사업 계정 전환 확인 필요', state: 'check', group: '홍보' },
      { id: 'youtube', name: '유튜브 쇼츠', detail: '@이월탕탕 · 일일 한도 · 예약 10편', state: 'limit', group: '홍보' },
      { id: 'manmool', name: '만물웹', detail: 'manmool · PR 2건 머지 대기', state: 'on', group: '홍보' }
    ],
    rules: [
      { id: 'r1', label: '동·호수 공개 금지', desc: '사진 · 문구 · 자막 모두', on: true },
      { id: 'r2', label: '고객 이름 · 원청 이름 금지', desc: '초안 가드가 자동 검사', on: true },
      { id: 'r3', label: '금지 문구 쓰지 않기', desc: '아래 금지 문구 목록으로 관리', on: true },
      { id: 'r4', label: '사진 EXIF · GPS 제거', desc: '원본은 그대로, 사본만 게시', on: true },
      { id: 'r5', label: '영상에 설명 소리 넣기', desc: '기본 목소리 인준 중저음', on: true }
    ],
    phrases: ['1인 직접 시공'],
    /* 자율 권한 매트릭스 — auto(자동 실행) / ask(대표 승인) */
    autonomy: [
      { id: 'photo', label: '새 사진 → 7채널 초안', desc: '드라이브 감시 · EXIF 제거 후 초안 생성', mode: 'auto' },
      { id: 'order', label: '팀 작업 배정 · 재실행', desc: '루프 태스크 실행과 큐 배정', mode: 'auto' },
      { id: 'backup', label: 'DB 백업 · 롤백', desc: '로컬 장부 자동 백업', mode: 'auto' },
      { id: 'publish', label: '채널 게시 · 예약', desc: '당근 · 카카오맵 · 메타 · 스레드 · 인스타 · 유튜브', mode: 'ask' },
      { id: 'notice', label: '고객 안내문 발송', desc: '미수금 · 정산 안내 카톡', mode: 'ask' },
      { id: 'merge', label: '깃허브 PR 머지', desc: '만물웹 · 현장 앱 배포', mode: 'ask' },
      { id: 'call', label: '전화 · 방문 예약', desc: '고객 · 거래처 연락', mode: 'ask' },
      { id: 'pay', label: '결제 · 자재 주문', desc: '자재 · 장비 구매', mode: 'ask' }
    ],
    contact: '010-2397-8629',
    newPhotoAuto: true,
    weekStrip: true,
    notify: { start: true, approve: true }
  }
};
