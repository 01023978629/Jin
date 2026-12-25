"""날짜가 아니라 '끝난 기준'으로 단계를 넘깁니다. 모르는 값은 끝난 것으로 치지 않습니다."""

STAGES = {
    "잃지 않기": {
        "code_kept": ("코드 보관본으로 되살려 보기", 1),
        "backup_restored": ("백업만으로 AI 비서실 켜 보기", 1),
        "site_faults_fixed": ("현장웹에서 자료를 잃는 오류 고치기", 2),
    },
    "실제로 쓰기": {
        "jobs_done": ("진짜 일 끝내기", 30),
        "used_as_is": ("고치지 않고 쓴 결과(%)", 80),
        "rows_ran": ("시간표가 스스로 돈 줄", 6),
    },
    "한 줄로 잇기": {
        "sites_joined": ("문의부터 수금까지 이어진 공사", 1),
        "text_found": ("안에 적힌 글로 찾은 자료", 1),
    },
    "스스로 챙기기": {
        "told_first": ("AI가 먼저 알린 일", 5),
        "picked_by_record": ("기록으로 AI를 고른 일", 10),
    },
}


def where(facts: dict) -> dict:
    """지금 몇 단계이고 무엇이 남았는지. 앞 단계가 남으면 뒤는 보지 않습니다."""
    for number, (name, needs) in enumerate(STAGES.items(), 1):
        left = []
        for key, (what, goal) in needs.items():
            now = facts.get(key)
            if now is None or now < goal:
                left.append(f"{what}: {'모름' if now is None else now} / {goal}")
        if left:
            line = f"지금 {number}단계 '{name}' · 남은 것 {len(left)}가지"
            return {"stage": number, "left": left, "line": line}
    return {"stage": len(STAGES) + 1, "left": [], "line": "네 단계를 모두 마쳤어요"}
