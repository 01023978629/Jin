/* ==========================================================================
   만물인테리어 24시 AI 운영 허브 — UI-First v2
   data/mock-state.js — 화면에 뿌릴 데모 데이터(목 상태)

   · 이 파일 하나가 "서버가 돌려줄 상태" 한 덩어리입니다.
   · 실제 API를 붙일 때는 GET /api/state 가 이 모양 그대로 JSON을 돌려주게 만들고
     app.js 의 loadState() 만 fetch 로 바꾸면 화면 코드는 그대로 씁니다.
   · 날짜는 데모 기준일(2026-12-12)로 고정했습니다. D-day는 실행 시점에 계산합니다.
   ========================================================================== */

window.MOCK_STATE = {
  demoDate: "2026-12-12",

  profile: {
    name: "전우철",
    business: "만물인테리어",
    contact: "010-2397-8629",
    area: "대전",
    greeting: "좋은 아침이에요"
  },

  /* ── 오늘 탭 ─────────────────────────────────────────────────────────── */
  weather: {
    place: "대전",
    condition: "부분적으로 맑음",
    icon: "partly",
    temp: 3,
    feels: 1,
    min: 2,
    max: 10,
    humidity: 62,
    wind: 2.1,
    dustLabel: "보통",
    dustValue: 42,
    hourly: [
      { t: "09시", temp: 4, icon: "partly" },
      { t: "12시", temp: 8, icon: "sun" },
      { t: "15시", temp: 10, icon: "sun" },
      { t: "18시", temp: 6, icon: "cloud" },
      { t: "21시", temp: 4, icon: "cloud" }
    ],
    note: "오후 3시부터 바람 3m/s. 야외 방수 마감은 15시 전에 끝내는 게 좋아요."
  },

  schedule: [
    {
      id: "sch1",
      day: "today",
      dayLabel: "오늘",
      time: "09:30",
      endTime: "16:00",
      siteId: "s-beopdong",
      title: "법동 욕실 방수 2차",
      trade: "욕실 방수",
      dong: "대덕구 법동",
      people: 2,
      state: "예정",
      tasks: ["바탕 정리 · 프라이머", "방수 2차 도포", "담수 테스트 24시간"],
      note: "자재 우레탄 2액형 2세트 · 트럭에 실어 두었습니다."
    },
    {
      id: "sch2",
      day: "today",
      dayLabel: "오늘",
      time: "14:00",
      endTime: "15:00",
      siteId: "s-ojung",
      title: "우수관 배관 교체 견적 방문",
      trade: "견적",
      dong: "동구 신흥동",
      people: 1,
      state: "예정",
      tasks: ["현장 사진 6장 확보", "배관 경로 확인", "견적서 당일 발송"],
      note: "보내 둔 견적이 3일째 회신 없음 — 이번 방문에서 직접 여쭤보기."
    },
    {
      id: "sch3",
      day: "tomorrow",
      dayLabel: "내일",
      time: "09:00",
      endTime: "12:00",
      siteId: "s-jeonmin",
      title: "우수관 연결부 보수 (A/S)",
      trade: "A/S",
      dong: "유성구 전민동",
      people: 2,
      state: "확정",
      tasks: ["재누수 부위 확인", "연결부 실링 보강", "보증 처리 기록"],
      note: "보증 기간 내 — 무상 처리. 방문 전 연락 남겨 두었습니다."
    },
    {
      id: "sch4",
      day: "tomorrow",
      dayLabel: "내일",
      time: "13:30",
      endTime: "17:00",
      siteId: "s-munhwa",
      title: "도배 이음새 보수 (A/S)",
      trade: "A/S",
      dong: "중구 문화동",
      people: 1,
      state: "조율 중",
      tasks: ["들뜬 이음새 3곳", "같은 제품으로 재시공"],
      note: "오후 1시 30분 이후 가능한지 오늘 오전에 확정."
    }
  ],

  alerts: [
    {
      id: "al1",
      kind: "미수금",
      title: "미수금 2건 · 2,050,000원",
      sub: "대종로 잔금 1,200,000 · 내동 850,000",
      badge: "2",
      tone: "warn",
      target: { tab: "sites", filter: "unpaid" }
    },
    {
      id: "al2",
      kind: "견적",
      title: "견적 회신 대기 1건",
      sub: "동구 신흥동 · 보낸 지 3일",
      badge: "1",
      tone: "info",
      target: { tab: "sites", filter: "all" }
    },
    {
      id: "al3",
      kind: "PR",
      title: "PR 머지 승인 대기 2건",
      sub: "manmool #266 · hyeonjang #254 · CI 초록불",
      badge: "2",
      tone: "info",
      target: { tab: "ai" }
    },
    {
      id: "al4",
      kind: "예약",
      title: "유튜브 예약 10편",
      sub: "12/12~12/14 10:30 · 한도 회복 후 자동 업로드",
      badge: "10",
      tone: "ok",
      target: { tab: "promo" }
    }
  ],

  aiBrief: {
    at: "02:10",
    headline: "밤사이 게시 4건 끝냈고, 새 사진 2묶음 초안까지 만들어 뒀어요.",
    bullets: [
      "드라이브 새 사진 2묶음(내동 창가 바닥 8장 · 대종로 환기구 12장) → 7개 채널 초안 생성 완료",
      "어젯밤 게시 4건 완료 — 당근 1 · 메타 1 · 스레드 1 · 인스타 1",
      "코덱스1이 일일 한도(70%)에 닿아 코덱스2로 교대, 남은 작업 3건 이월",
      "미수금 2건 고객 안내문 초안 준비됨 — 보내기만 하면 됩니다"
    ],
    next: "오늘 09:00 전에 내동 사례 승인만 해 주시면 오전 중으로 7개 채널에 나갑니다."
  },

  /* ── 사진 → 홍보 탭 ──────────────────────────────────────────────────── */
  /* 상태: draft(초안) → ready(승인·게시 대기) → done(게시 완료) / held(보류) */
  cases: [
    {
      id: "c-naedong",
      title: "내동 창가 바닥 보수",
      dong: "중구 내동",
      trade: "미장 · 바닥",
      date: "2026-12-11",
      photos: [
        { phase: "before", caption: "창가 하부 들뜸", tone: 1 },
        { phase: "before", caption: "물 스며든 자리", tone: 2 },
        { phase: "before", caption: "걷어낸 바탕", tone: 3 },
        { phase: "after", caption: "방수 마감", tone: 4 },
        { phase: "after", caption: "미장 1차", tone: 5 },
        { phase: "after", caption: "바닥 마감", tone: 6 },
        { phase: "after", caption: "완료 컷", tone: 7 },
        { phase: "after", caption: "전후 비교", tone: 8 }
      ],
      channels: {
        danggeun: {
          status: "draft",
          title: "대전 중구 내동 창가 바닥 보수",
          text:
            "창가 하부가 들떠서 물이 스며들던 자리입니다.\n" +
            "들뜬 부분을 걷어내고 바탕을 다시 잡은 뒤 방수와 미장으로 마감했습니다.\n\n" +
            "· 작업 기간 2일\n· 보증 12개월 (미장)\n· 대전 전 지역 방문 상담\n· 010-2397-8629"
        },
        kakaomap: {
          status: "draft",
          title: "【대전 중구 내동】 창가 바닥 보수",
          text:
            "겨울철 결로로 창가 하부 바닥이 들뜨는 경우가 많습니다.\n" +
            "그냥 두면 단열재까지 젖어 곰팡이로 번지기 때문에, 들뜬 부분을 걷어내고 바탕 정리 → 방수 → 미장 순서로 다시 잡았습니다.\n" +
            "사진에서 전후를 비교해 보세요. 보증 12개월, 상담 010-2397-8629."
        },
        meta: {
          status: "draft",
          title: "창가 바닥 들뜸, 겨울 전에 잡아야 하는 이유",
          text:
            "창가 하부가 들뜨면 그 틈으로 결로수가 스며듭니다.\n" +
            "대전 중구 내동 현장은 들뜬 바탕을 걷어내고 방수·미장으로 마감했습니다.\n" +
            "작업 전과 후를 사진으로 남겨 두었습니다. 상담 010-2397-8629."
        },
        threads: {
          status: "draft",
          title: "",
          text:
            "창가 바닥이 들떠 있으면 겨울에 더 벌어집니다.\n" +
            "대전 중구 내동, 들뜬 바탕 걷어내고 방수 → 미장으로 마감했어요.\n" +
            "보증 12개월. 010-2397-8629"
        },
        instagram: {
          status: "draft",
          title: "",
          text:
            "창가 하부 들뜸 보수 🔧\n" +
            "결로로 들뜬 바탕을 걷어내고 방수 → 미장 순서로 다시 잡았습니다.\n" +
            "두 번째 사진부터 전후 비교예요.\n\n" +
            "#대전인테리어 #대전누수 #창가바닥 #미장 #만물인테리어 #대전중구"
        },
        youtube: {
          status: "draft",
          title: "창가 바닥 들뜸 보수 전후 | 대전 중구 내동",
          text:
            "9:16 쇼츠 · 32초 · 설명 소리(인준 중저음)\n" +
            "[00:00] 창가 하부 들뜬 모습\n[00:06] 바탕 걷어내기\n[00:14] 방수 도포\n[00:22] 미장 마감\n[00:28] 완료 컷\n\n" +
            "설명: 결로로 들뜬 창가 바닥을 방수와 미장으로 다시 잡았습니다. 보증 12개월, 상담 010-2397-8629."
        },
        manmool: {
          status: "draft",
          title: "대전 중구 내동 창가 바닥 보수 — 결로로 들뜬 바탕 다시 잡기",
          text:
            "대전 중구 내동 아파트, 창가 하부 바닥이 들떠 물이 스며들던 자리입니다.\n\n" +
            "겨울철 창가 쪽은 실내외 온도 차가 커서 결로가 생기기 쉽습니다. 결로수가 반복되면 바탕재가 들뜨고, 그 틈으로 물이 들어가 단열재까지 젖습니다.\n\n" +
            "이번 현장은 들뜬 부분을 모두 걷어내고 바탕을 건조시킨 뒤 방수 → 미장 → 마감 순서로 진행했습니다. 작업 기간은 2일입니다.\n\n" +
            "공정: 바탕 걷어내기 · 방수 · 미장 · 마감\n보증: 12개월\n상담: 010-2397-8629"
        }
      }
    },
    {
      id: "c-daejongro",
      title: "대종로 식당 환기구 교체",
      dong: "중구 대종로",
      trade: "창호 · 환기",
      date: "2026-12-11",
      photos: [
        { phase: "before", caption: "노후 환기구", tone: 2 },
        { phase: "before", caption: "틈으로 새는 바람", tone: 5 },
        { phase: "before", caption: "철거 후", tone: 3 },
        { phase: "after", caption: "새 환기구", tone: 6 },
        { phase: "after", caption: "실링 마감", tone: 1 },
        { phase: "after", caption: "가동 확인", tone: 8 }
      ],
      channels: {
        danggeun: {
          status: "ready",
          title: "대전 중구 대종로 식당 환기구 교체",
          text:
            "식당 환기구가 낡아 바람이 새고 소음이 나던 자리입니다.\n" +
            "영업이 끝난 뒤 철거하고 새 환기구로 교체한 다음 실링까지 마감했습니다.\n\n" +
            "· 작업 기간 1일 (영업 종료 후)\n· 보증 12개월 (창호)\n· 010-2397-8629"
        },
        kakaomap: {
          status: "ready",
          title: "【대전 중구 대종로】 식당 환기구 교체",
          text:
            "영업 중에 바람이 새고 소음이 나던 식당 환기구를 영업 종료 후 철거·교체했습니다.\n" +
            "기존 환기구 주변 단열이 비어 있어 새는 바람이 컸고, 새 제품으로 바꾸면서 주변 실링과 마감까지 함께 잡았습니다.\n" +
            "영업에 지장 없이 하루 만에 끝냈습니다. 보증 12개월, 상담 010-2397-8629."
        },
        meta: {
          status: "ready",
          title: "식당 환기구, 겨울에 바람 새면 난방비가 그대로",
          text:
            "환기구 틈으로 찬 바람이 들어오면 난방을 올려도 손님이 춥다고 느낍니다.\n" +
            "대전 중구 대종로 식당은 영업 종료 후 환기구를 교체하고 주변 실링까지 마감했습니다.\n" +
            "작업 전과 후를 사진으로 남겼습니다. 상담 010-2397-8629."
        },
        threads: {
          status: "ready",
          title: "",
          text:
            "식당 환기구 교체는 영업 끝나고 합니다.\n" +
            "대종로 현장, 철거 → 교체 → 실링까지 한 번에 마쳤어요.\n" +
            "보증 12개월. 010-2397-8629"
        },
        instagram: {
          status: "ready",
          title: "",
          text:
            "식당 환기구 교체 🔧\n" +
            "영업 종료 후 철거 → 교체 → 실링 마감까지\n" +
            "찬 바람 새던 자리가 이제 막혔습니다.\n\n" +
            "#대전인테리어 #환기구교체 #대전중구 #식당인테리어 #만물인테리어"
        },
        youtube: {
          status: "ready",
          title: "식당 환기구 교체 전후 | 대전 중구 대종로",
          text:
            "9:16 쇼츠 · 28초 · 설명 소리(인준 중저음)\n" +
            "[00:00] 바람 새던 환기구\n[00:07] 철거\n[00:14] 새 환기구 설치\n[00:21] 실링 마감\n[00:25] 가동 확인\n\n" +
            "설명: 영업 종료 후 하루 만에 환기구를 교체했습니다. 보증 12개월, 상담 010-2397-8629."
        },
        manmool: {
          status: "held",
          title: "대전 중구 대종로 식당 환기구 교체 — 영업 지장 없이 하루에",
          text:
            "대전 중구 대종로 식당, 낡은 환기구를 교체한 현장입니다.\n\n" +
            "환기구 주변으로 찬 바람이 새고, 가동할 때 소음이 커진 상태였습니다. 영업 시간에는 손님 불편이 커서 작업을 영업 종료 후로 잡았습니다.\n\n" +
            "기존 환기구를 철거하고 새 제품을 설치한 뒤, 주변 단열과 실링을 다시 잡아 마감했습니다.\n\n" +
            "공정: 철거 · 환기구 설치 · 단열 보강 · 실링 마감\n보증: 12개월\n상담: 010-2397-8629"
        }
      }
    },
    {
      id: "c-beopdong",
      title: "법동 욕실 방수 2차",
      dong: "대덕구 법동",
      trade: "욕실 방수",
      date: "2026-12-12",
      photos: [
        { phase: "before", caption: "1차 도포", tone: 4 },
        { phase: "before", caption: "배관 주위", tone: 7 },
        { phase: "after", caption: "2차 도포", tone: 2 },
        { phase: "after", caption: "담수 대기", tone: 5 }
      ],
      channels: {
        danggeun: {
          status: "draft",
          title: "대덕구 법동 욕실 방수 2차 시공",
          text:
            "욕실 바닥 방수 2차까지 마친 현장입니다.\n" +
            "1차 위에 2차를 덧발라 방수층을 두껍게 잡고, 배관 주위는 보강포로 한 번 더 감았습니다.\n\n" +
            "· 작업 기간 2일\n· 보증 24개월 (방수)\n· 010-2397-8629"
        },
        kakaomap: {
          status: "draft",
          title: "【대덕구 법동】 욕실 방수 2차 시공",
          text:
            "욕실 방수는 한 번 바르고 끝내면 배관 주위에서 다시 새는 경우가 많습니다.\n" +
            "이번 현장은 1차 위에 2차를 덧발라 방수층을 두껍게 잡고, 배관과 모서리는 보강포로 보강했습니다.\n" +
            "담수 테스트 24시간까지 확인했습니다. 보증 24개월, 상담 010-2397-8629."
        },
        meta: {
          status: "draft",
          title: "욕실 방수는 2차까지 발라야 합니다",
          text:
            "욕실 방수를 1차만 바르고 마감하면 배관 주위부터 다시 젖습니다.\n" +
            "대덕구 법동 현장은 2차 도포와 보강까지 마치고 담수 테스트로 확인했습니다.\n" +
            "사진으로 공정을 남겼습니다. 상담 010-2397-8629."
        },
        threads: {
          status: "draft",
          title: "",
          text:
            "욕실 방수는 2차까지가 기본입니다.\n" +
            "법동 현장, 1차 위에 2차 덧바르고 배관 주위는 보강포로 감았어요.\n" +
            "보증 24개월. 010-2397-8629"
        },
        instagram: {
          status: "draft",
          title: "",
          text:
            "욕실 방수 2차 🚿\n" +
            "1차 위에 2차 도포 → 배관 주위 보강 → 담수 테스트 24시간\n" +
            "보증 24개월로 진행했습니다.\n\n" +
            "#대전인테리어 #욕실방수 #대덕구 #법동 #만물인테리어"
        },
        youtube: {
          status: "draft",
          title: "욕실 방수 2차 시공 | 대덕구 법동",
          text:
            "9:16 쇼츠 · 30초 · 설명 소리(인준 중저음)\n" +
            "[00:00] 욕실 바닥 정리\n[00:06] 1차 도포 확인\n[00:13] 2차 도포\n[00:21] 배관 보강\n[00:26] 담수 테스트\n\n" +
            "설명: 욕실 방수 2차와 담수 테스트까지 마쳤습니다. 보증 24개월, 상담 010-2397-8629."
        },
        manmool: {
          status: "draft",
          title: "대덕구 법동 욕실 방수 2차 — 배관 주위 보강까지",
          text:
            "대덕구 법동 아파트 욕실 방수 2차 시공 현장입니다.\n\n" +
            "욕실 누수의 대부분은 바닥 평면이 아니라 배관 관통부와 모서리에서 시작됩니다. 그래서 1차 도포가 끝난 뒤 2차를 덧발라 방수층을 두껍게 잡고, 배관 주위와 모서리는 보강포로 한 번 더 감았습니다.\n\n" +
            "마감 전 담수 테스트를 24시간 진행해 아래층 누수 여부까지 확인했습니다.\n\n" +
            "공정: 바탕 정리 · 프라이머 · 방수 1차 · 방수 2차 · 보강 · 담수 테스트\n보증: 24개월\n상담: 010-2397-8629"
        }
      }
    }
  ],

  channels: [
    { id: "danggeun", name: "당근", full: "당근비즈니스", limit: 5, used: 1, account: "만물인테리어", state: "on", note: "제목 30자 · 사진 5장" },
    { id: "kakaomap", name: "카카오맵", full: "카카오맵 비즈니스", limit: 3, used: 1, account: "만물 앱", state: "on", note: "블로그형 + 지도 동시 발행" },
    { id: "meta", name: "메타", full: "메타 페이지", limit: 2, used: 1, account: "만물인테리어", state: "on", note: "전체 공개 · 부스트 OFF" },
    { id: "threads", name: "스레드", full: "스레드", limit: 3, used: 2, account: "@harin_8264", state: "on", note: "15분 지나면 수정 불가" },
    { id: "instagram", name: "인스타", full: "인스타그램", limit: 0, used: 2, account: "harin_8264", state: "check", note: "사업 계정 전환 확인 필요" },
    { id: "youtube", name: "유튜브", full: "유튜브 쇼츠", limit: 6, used: 6, account: "@이월탕탕", state: "limit", note: "일일 한도 · 예약 10편" },
    { id: "manmool", name: "만물웹", full: "만물웹 사례", limit: 3, used: 1, account: "manmool", state: "on", note: "PR로 올라감" }
  ],

  /* ── 현장 · 정산 · A/S 탭 ────────────────────────────────────────────── */
  sites: [
    {
      id: "s-daejongro",
      title: "식당 환기구 교체",
      dong: "중구 대종로",
      trade: "창호 · 환기",
      quote: 3200000,
      paid: 2000000,
      status: "unpaid",
      doneAt: "2026-12-11",
      warrantyUntil: "2027-12-11",
      warrantyMonths: 12,
      memo: "잔금 안내 12/12 발송 예정"
    },
    {
      id: "s-naedong",
      title: "창가 바닥 보수",
      dong: "중구 내동",
      trade: "미장",
      quote: 850000,
      paid: 0,
      status: "unpaid",
      doneAt: "2026-12-11",
      warrantyUntil: "2027-12-11",
      warrantyMonths: 12,
      memo: "완료 사진 전달 후 입금 약속"
    },
    {
      id: "s-beopdong",
      title: "욕실 방수 2차",
      dong: "대덕구 법동",
      trade: "방수",
      quote: 2400000,
      paid: 2400000,
      status: "done",
      doneAt: "2026-12-12",
      warrantyUntil: "2028-12-12",
      warrantyMonths: 24,
      memo: "담수 테스트 24시간 후 확인"
    },
    {
      id: "s-sinheung",
      title: "우수관 배관 교체",
      dong: "동구 신흥동",
      trade: "배관",
      quote: 1800000,
      paid: 1800000,
      status: "done",
      doneAt: "2026-12-05",
      warrantyUntil: "2027-12-05",
      warrantyMonths: 12,
      memo: "정산 완료"
    },
    {
      id: "s-jeonmin",
      title: "아파트 우수관 방수",
      dong: "유성구 전민동",
      trade: "방수",
      quote: 5600000,
      paid: 5600000,
      status: "as",
      doneAt: "2025-12-13",
      warrantyUntil: "2027-12-13",
      warrantyMonths: 24,
      asNote: "옥상 우수관 연결부 재누수 · 12/13 09:00 방문 예약",
      memo: "보증 내 무상 처리"
    },
    {
      id: "s-munhwa",
      title: "도배 · 장판 마감",
      dong: "중구 문화동",
      trade: "도배 · 장판",
      quote: 2100000,
      paid: 2100000,
      status: "as",
      doneAt: "2026-12-08",
      warrantyUntil: "2027-12-08",
      warrantyMonths: 12,
      asNote: "이음새 들뜸 3곳 · 방문 일정 조율 중",
      memo: "같은 제품으로 재시공"
    }
  ],

  /* ── 24시 AI 탭 ─────────────────────────────────────────────────────── */
  relay: {
    updatedAt: "02:20",
    paused: false,
    mode: "3AI 릴레이 · 클로드 메인 / 코덱스1·2 실무",
    budget: { used: 43, limit: 70, unit: "호출" },
    workers: [
      { id: "claude", name: "클로드", role: "메인 · 검토", state: "working", usage: 62, note: "사례 초안 검수 중" },
      { id: "codex1", name: "코덱스1", role: "핵심 실무", state: "limit", usage: 70, note: "일일 한도 · 03:10 재개" },
      { id: "codex2", name: "코덱스2", role: "핵심 실무", state: "idle", usage: 58, note: "다음 작업 대기" }
    ],
    queue: [
      { id: "q1", title: "내동 창가 바닥 · 7개 채널 초안 검수", worker: "클로드", kind: "검수", waited: "12분" },
      { id: "q2", title: "대종로 환기구 · 쇼츠 9:16 생성 (인준 중저음)", worker: "코덱스2", kind: "영상", waited: "8분" },
      { id: "q3", title: "홍보_게시기록 원장 12/11 누락 30줄 대조", worker: "코덱스2", kind: "원장", waited: "25분" },
      { id: "q4", title: "manmool PR #266 CI 재확인", worker: "클로드", kind: "깃허브", waited: "3분" }
    ],
    routines: [
      { id: "photo", name: "드라이브 새 사진 감지 → 7채널 초안 생성", desc: "새 사진 묶음이 올라오면 EXIF·GPS 지운 사본으로 7개 채널 초안까지", cadence: "상시", on: true, last: "02:31", next: "사진 올라오면" },
      { id: "brief", name: "매일 06:15 현장·날씨 브리핑", desc: "대전 날씨 + 오늘·내일 현장 일정 요약을 아침에 준비", cadence: "매일 06:15", on: true, last: "12/11 06:15", next: "12/12 06:15" },
      { id: "shorts", name: "매일 10:30 유튜브 예약 쇼츠 업로드", desc: "예약 대기 쇼츠를 10:30에 올리고 게시기록 원장에 남김", cadence: "매일 10:30", on: true, last: "12/11 10:30", next: "12/12 10:30" },
      { id: "ci", name: "깃허브 PR · CI 상태 점검", desc: "열린 PR·CI 실패를 확인하고 손대야 할 건 승인 대기함에 올림", cadence: "1시간마다", on: true, last: "02:00", next: "03:00" },
      { id: "unpaid", name: "미수금 D+3 안내문 대기열 확인", desc: "D+3이 지난 미수금 고객 안내문을 대기열에 올림", cadence: "매일 09:00", on: false, last: "12/11 09:00", next: "12/12 09:00" }
    ],
    approvals: [
      { id: "ap1", title: "manmool PR #266 머지", detail: "대종로 환기구 사례 · CI 통과 · 머지하면 만물웹에 바로 반영", kind: "깃허브", wait: "1시간 12분 대기", state: "pending" },
      { id: "ap2", title: "스레드 12/11 사례 글 수정·재게시", detail: "치수 문구 수정본으로 다시 올리기 (기존 글 삭제 후)", kind: "재게시", wait: "48분 대기", state: "pending" },
      { id: "ap3", title: "미수금 안내문 2건 발송", detail: "내동 · 도안동 · 금액과 계좌는 확인 완료", kind: "발송", wait: "25분 대기", state: "pending" }
    ],
    logs: [
      { at: "02:05", worker: "코덱스1", text: "스레드 초안 4건 생성 · 가드 위반 0건", result: "ok" },
      { at: "01:48", worker: "클로드", text: "대종로 사례 만물웹 PR 준비 → 보류 처리", result: "hold" },
      { at: "01:20", worker: "코덱스2", text: "유튜브 예약 10편 등록 · 12/12~12/14 10:30", result: "ok" },
      { at: "01:12", worker: "코덱스1", text: "네이버 블로그 로그인 차단 → 수동 캡처 전환 안내", result: "error", retry: true },
      { at: "00:57", worker: "코덱스1", text: "드라이브 새 사진 2묶음 감지 · EXIF/GPS 제거", result: "ok" },
      { at: "00:31", worker: "클로드", text: "미수금 2건 안내문 초안 생성", result: "ok" },
      { at: "23:52", worker: "코덱스2", text: "인스타 릴스 캡션 2건 수정 반영", result: "ok" },
      { at: "23:14", worker: "클로드", text: "원장 71,506바이트 기록 · 12/11분 대조 필요", result: "warn" },
      { at: "22:40", worker: "코덱스1", text: "한도 70% 도달 → 코덱스2로 교대", result: "limit" }
    ]
  },

  /* ── 설정 탭 ────────────────────────────────────────────────────────── */
  settings: {
    connections: [
      { id: "drive", name: "구글 드라이브", detail: "만물_바탕화면백업 · 새 사진 감시", state: "on", group: "자료" },
      { id: "calendar", name: "구글 캘린더", detail: "3dncjf@gmail.com · 현장 앱 동기화", state: "on", group: "자료" },
      { id: "github", name: "깃허브", detail: "@01023978629 · 저장소 3개", state: "on", group: "자료" },
      { id: "danggeun", name: "당근비즈니스", detail: "만물인테리어 · 하루 5건", state: "on", group: "홍보" },
      { id: "kakaomap", name: "카카오맵", detail: "만물 앱 · 블로그형 + 지도 동시 발행", state: "on", group: "홍보" },
      { id: "meta", name: "메타 페이지", detail: "만물인테리어 · 부스트 OFF", state: "on", group: "홍보" },
      { id: "threads", name: "스레드", detail: "@harin_8264 · 15분 후 수정 불가", state: "on", group: "홍보" },
      { id: "instagram", name: "인스타그램", detail: "harin_8264 · 사업 계정 전환 확인 필요", state: "check", group: "홍보" },
      { id: "youtube", name: "유튜브 쇼츠", detail: "@이월탕탕 · 일일 한도 · 예약 10편", state: "limit", group: "홍보" },
      { id: "manmool", name: "만물웹", detail: "manmool · PR 2건 머지 대기", state: "on", group: "홍보" }
    ],
    contact: "010-2397-8629",
    rules: [
      { id: "r1", label: "동·호수 공개 금지", desc: "사진 · 문구 · 자막 모두", on: true },
      { id: "r2", label: "고객 이름 · 원청 이름 금지", desc: "초안 가드가 자동 검사", on: true },
      { id: "r3", label: "금지 문구 쓰지 않기", desc: "아래 금지 문구 목록으로 관리", on: true },
      { id: "r4", label: "사진 EXIF · GPS 제거", desc: "원본은 그대로, 사본만 게시", on: true },
      { id: "r5", label: "영상에 설명 소리 넣기", desc: "기본 목소리 인준 중저음", on: true }
    ],
    phrases: ["1인 직접 시공"],
    maxUsagePct: 70,
    newPhotoAuto: true
  }
};
