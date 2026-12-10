# Vendored copy — claudex-loop

이 폴더는 아래 저장소의 **읽기 전용 사본**입니다. 직접 고치지 말고,
필요하면 `scripts/verify_vendor.py` 로 원본과의 차이를 확인한 뒤 새 커밋으로 교체하세요.

| 항목 | 값 |
|---|---|
| 원본 | https://github.com/chaseai-yt/claudex-loop |
| 커밋 | `53cddc42e39346fb8c6d5d612281a3b1add14e66` (2026-10-14, `main`) |
| 라이선스 | MIT, Copyright (c) 2026 Chase AI — `LICENSE` 참고 |
| 가져온 날짜 | 2026-12-10 |

## 가져온 것

- `skills/claudex-loop/` — 워크플로 스킬, 참조 문서 2개, 공용 러너 `scripts/runner.py`
- `skills/claudex-route/` — 모델 라우팅·단발 핸드오프 스킬
- `skills/codex-build/`, `skills/codex-review/` — 명시적 Codex 호환 진입점
- `LICENSE`

## 가져오지 않은 것

- `legacy/` (옛 grill-me-codex / grill-with-docs-codex 스킬)
- `.claude-plugin/`, `.codex-plugin/` (플러그인 마켓플레이스 매니페스트)
- `scripts/validate.py`, `.github/workflows/`, `assets/`, `tests/`, `ACKNOWLEDGMENTS.md`

`legacy/` 를 뺐기 때문에 Matt Pocock(@mattpocock/skills)의 MIT 고지가 필요한 코드는
이 사본에 포함되어 있지 않습니다. 원본 LICENSE 문구는 그대로 유지했습니다.

## 수정 금지

`CHECKSUMS.json` 은 가져온 파일의 SHA-256 목록입니다. 사본을 고치면 체크섬 검사와
`tests/test_repo.py` 가 실패합니다. 업스트림 변경을 반영할 때는:

```bash
git clone --depth 1 https://github.com/chaseai-yt/claudex-loop.git /tmp/claudex
cp -R /tmp/claudex/skills/{claudex-loop,claudex-route,codex-build,codex-review} vendor/claudex-loop/skills/
cp /tmp/claudex/LICENSE vendor/claudex-loop/LICENSE
python scripts/verify_vendor.py --write    # 체크섬과 UPSTREAM.md 커밋을 갱신
```
