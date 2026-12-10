실행 기록(SQLite)과 실행 산출물이 쌓이는 폴더입니다. **모두 git 에서 제외됩니다.**

- `loop_runs.db` — 실행·단계·현장·사례·알림 기록 (`scripts/run_loop.py`, `run_pipeline.py`, `qa_batch.py` 가 씀)
- `loop_runs.db-wal`, `loop_runs.db-shm` — SQLite WAL 파일
- `artifacts/` — 러너가 남기는 프롬프트·stdout/stderr·result.json
- `pipeline_logs/` — 파이프라인 단계별 출력 로그 (`<run_id>-<이름>/`)
- `reports/` — 파이프라인 보고서 (`run-0007.md`, `.json`)
- `screenshots/` — `verify_page.py` · `qa_batch.py` 가 찍는 화면 캡처
- `logs/` — 대시보드·트리거 로그
- `qa_urls.txt` — 화면 검사 대상 주소 목록 (한 줄에 하나)
- `dashboard.pid` — 실행 중인 대시보드 PID

현장·사례 원본 JSON 은 저장소 루트에 `현장데이터.json` 으로 두어도 git 에서 제외됩니다.
백업·공유할 때는 `scripts/sync_cases.py export` 로 내보낸 파일을 쓰세요.
