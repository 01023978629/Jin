# 만물인테리어 24시 AI 운영 허브 — UI-First v2

현장·정산·홍보·24시간 AI 운영을 한 화면에서 보는 웹 대시보드 **UI 프로토타입**입니다.
백엔드 없이 `index.html` 하나로 열리고, 모바일은 하단 탭바 · PC는 좌측 사이드바로 갈아 끼웁니다.
탭은 **오늘 / 사진 → 홍보 / 현장·정산·A/S / 24시 AI / 설정** 다섯 개이고 모두 눌러서 동작합니다.

## 미리보기
- 파일로 바로 열기: `index.html`을 브라우저로 엽니다.
- 로컬 서버(권장):
  ```bash
  python3 -m http.server 8080
  # http://localhost:8080
  ```
- GitHub Pages: **Settings → Pages → Branch `main` / `/ (root)`** 를 켜면 <https://01023978629.github.io/Jin/> 에서 열립니다.
  (지금은 꺼져 있습니다.)

## 구조
```
index.html          화면 골격 (아이콘 스프라이트 · 사이드바 · 하단 탭바)
styles.css          반응형 스타일 — 860px 이하에서 하단 탭바
app.js              렌더 · 상호작용 · 초안 가드
data/mock-state.js  데모 데이터 = 서버가 돌려줄 상태 한 덩어리
```

실제 API를 붙일 때는 `data/mock-state.js`와 같은 모양으로 `GET /api/state`를 만들고
`app.js`의 `loadState()`만 `fetch`로 바꾸면 화면 코드는 그대로 씁니다.
승인·보류·설정 변경은 브라우저 localStorage에만 저장되고 **설정 → 데모 초기화**로 되돌립니다.
