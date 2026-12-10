"""사례 폴더 한 번에 묶기 — 사진 정리 · 전후 썸네일 · 채널별 초안 · 쇼츠 계획.

사례 폴더 하나(``YYYY-MM-DD_현장_공정/``)를 주면:

1. ``블로그사진/`` — EXIF·GPS 를 지운 사본 (원본은 그대로).
2. ``사례_썸네일.jpg`` — 작업 전·후를 나란히 붙인 비교 사진 (Pillow 없으면 SVG).
3. ``초안_채널별.json`` · ``초안_채널별.md`` — 만물웹 · 네이버 블로그 · 당근 · 카카오맵 ·
   메타 · 스레드 초안.
4. ``shorts/`` — 9:16 쇼츠 계획(또는 영상).
5. ``패키지_요약.md`` — 무엇을 만들었고 무엇이 막혔는지.

가드(``config/guard_rules.json`` + 이 모듈의 로봇 말투 목록):

- 동·호수, 전화번호, 고객 이름, ``1인 직접 시공`` → **막음**
- ``기록에 남아 있지 않아`` 같은 로봇 말투 → **막음**
- 당근 제목 30자 제한 → 넘치면 문장 단위로 자름

    from woocheol import package_builder
    result = package_builder.build_package("사례/2026-11-23_○○아파트_보일러노출밸브")
"""

from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from woocheol import case_generator, photo_sanitizer, shorts_maker

PHOTO_SUFFIXES = (".jpg", ".jpeg", ".png", ".webp", ".heic")
ESTIMATE_SUFFIXES = (".xlsx", ".xls", ".csv", ".pdf")
FOLDER_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})[_\s]+(.+?)(?:[_\s]+(.+))?$")
BEFORE_HINTS = ("전", "before", "이전", "b_", "_b", "작업전", "원인")
AFTER_HINTS = ("후", "after", "이후", "a_", "_a", "완료", "시공후")

#: 로봇 같은 말투 — 사례 글에서 막습니다.
ROBOTIC_PHRASES = (
    "기록에 남아 있지 않아",
    "기록이 남아 있지 않",
    "기록이 없어",
    "확인되지 않",
    "알 수 없습니다",
    "정보가 없습니다",
    "내용을 찾을 수 없",
    "데이터가 없습니다",
)

#: 채널 형식 — 제목·본문 제한
CHANNELS: dict[str, dict[str, Any]] = {
    "manmool": {"label": "만물웹", "title_limit": 70, "body_limit": 4000},
    "naver_blog": {"label": "네이버 블로그", "title_limit": 60, "body_limit": 20000},
    "danggeun": {"label": "당근비즈니스", "title_limit": 30, "body_limit": 500},
    "kakaomap": {"label": "카카오맵", "title_limit": None, "body_limit": 300},
    "meta": {"label": "메타", "title_limit": None, "body_limit": 2200},
    "threads": {"label": "스레드", "title_limit": None, "body_limit": 500},
}
CHANNEL_ORDER = ("manmool", "naver_blog", "danggeun", "kakaomap", "meta", "threads")

MASK = "***"


@dataclass
class FolderInfo:
    folder: str
    date: str | None = None
    site: str = ""
    work: str = ""
    area: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {"folder": self.folder, "date": self.date, "site": self.site,
                "work": self.work, "area": self.area}


def parse_folder_name(name: str) -> FolderInfo:
    """``2026-11-23_○○아파트_보일러노출밸브`` → 날짜·현장·공정."""
    text = Path(str(name)).name
    match = FOLDER_RE.match(text)
    if not match:
        return FolderInfo(folder=text, site=text)
    date, site, work = match.groups()
    site = site.replace("_", " ").strip()
    work = (work or "").replace("_", " ").strip()
    return FolderInfo(folder=text, date=date, site=site, work=work, area=_area_hint(site))


def _area_hint(site: str) -> str:
    """현장 이름에서 동네만 — 동·호수·번지는 쓰지 않습니다."""
    parts = [part for part in str(site).split() if part]
    for part in reversed(parts):
        if part.endswith(("동", "읍", "면", "가")) and not re.fullmatch(r"\d+동", part):
            return part
    return ""


def list_photos(folder: str | Path, *, recursive: bool = True) -> list[Path]:
    root = Path(folder)
    if not root.is_dir():
        return []
    iterator = root.rglob("*") if recursive else root.glob("*")
    return [
        path for path in sorted(iterator)
        if path.is_file() and path.suffix.lower() in PHOTO_SUFFIXES
        and "블로그사진" not in path.parts
    ]


def classify_photos(photos: Sequence[Path]) -> dict[str, list[Path]]:
    """이름에 '전/후'가 있으면 그대로, 없으면 앞 절반을 전·뒤 절반을 후로 봅니다."""
    before: list[Path] = []
    after: list[Path] = []
    for path in photos:
        lowered = path.stem.lower()
        if any(hint in lowered for hint in AFTER_HINTS):
            after.append(path)
        elif any(hint in lowered for hint in BEFORE_HINTS):
            before.append(path)
    if not before and not after:
        half = max(1, len(photos) // 2)
        before, after = list(photos[:half]), list(photos[half:])
    elif not before:
        before = list(photos[:1])
    elif not after:
        after = list(photos[-1:])
    return {"before": before, "after": after}


# ---------------------------------------------------------------- 썸네일


def build_thumbnail(
    before: str | Path | None,
    after: str | Path | None,
    out: str | Path,
    *,
    labels: tuple[str, str] = ("전", "후"),
    width: int = 900,
    gap: int = 24,
) -> dict[str, Any]:
    """작업 전·후를 나란히 붙인 비교 사진. Pillow 가 없으면 SVG 로 만듭니다."""
    target = Path(out)
    target.parent.mkdir(parents=True, exist_ok=True)
    if not before and not after:
        return {"ok": False, "reason": "전·후 사진이 없습니다", "path": None}
    try:
        from PIL import Image, ImageDraw, ImageFont
    except Exception:  # noqa: BLE001 - Pillow 없음
        return _svg_thumbnail(before, after, target, labels)

    images = []
    for source in (before, after):
        if not source:
            images.append(None)
            continue
        try:
            images.append(Image.open(source).convert("RGB"))
        except Exception:  # noqa: BLE001
            images.append(None)
    if all(image is None for image in images):
        return _svg_thumbnail(before, after, target, labels)

    scaled = []
    for image in images:
        if image is None:
            continue
        ratio = width / image.width
        scaled.append(image.resize((width, max(1, int(image.height * ratio)))))
    height = min(image.height for image in scaled)
    columns = len(scaled)
    canvas = Image.new("RGB", (width * columns + gap * (columns + 1), height + gap * 2), (255, 255, 255))
    draw = ImageDraw.Draw(canvas)
    try:
        font = ImageFont.truetype("arial.ttf", 48)
    except Exception:  # noqa: BLE001
        font = ImageFont.load_default()
    position = gap
    for index, image in enumerate(scaled):
        top = gap + max(0, (height - image.height) // 2)
        canvas.paste(image.crop((0, 0, width, min(height, image.height))), (position, top))
        label = labels[index] if index < len(labels) else ""
        if label:
            draw.rectangle([position + 12, top + 12, position + 92, top + 76], fill=(0, 0, 0))
            draw.text((position + 30, top + 20), label, fill=(255, 255, 255), font=font)
        position += width + gap
    suffix = target.suffix.lower() or ".jpg"
    if suffix not in (".jpg", ".jpeg", ".png"):
        target = target.with_suffix(".jpg")
    canvas.save(target, quality=90)
    return {"ok": True, "path": str(target), "engine": "pillow",
            "width": canvas.width, "height": canvas.height}


def _svg_thumbnail(before, after, target: Path, labels: tuple[str, str]) -> dict[str, Any]:
    """Pillow 가 없을 때 — 브라우저·잉크스케이프로 열 수 있는 SVG."""
    target = target.with_suffix(".svg")
    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="900" viewBox="0 0 1200 900">',
        '<rect width="1200" height="900" fill="#ffffff"/>',
    ]
    for index, source in enumerate((before, after)):
        x = 20 + index * 590
        label = labels[index] if index < len(labels) else ""
        if source:
            parts.append(
                f'<image x="{x}" y="20" width="570" height="800" preserveAspectRatio="xMidYMid slice" '
                f'href="{Path(source).name}"/>'
            )
        else:
            parts.append(f'<rect x="{x}" y="20" width="570" height="800" fill="#eeeeee"/>')
        parts.append(f'<rect x="{x + 10}" y="30" width="80" height="60" fill="#000000"/>')
        parts.append(f'<text x="{x + 34}" y="72" font-size="40" fill="#ffffff">{label}</text>')
    parts.append("</svg>")
    target.write_text("\n".join(parts) + "\n", encoding="utf-8")
    return {"ok": True, "path": str(target), "engine": "svg", "width": 1200, "height": 900}


# ---------------------------------------------------------------- 가드·초안


def load_rules(root: str | Path | None = None) -> tuple[dict[str, Any], list[str]]:
    rules, warnings = case_generator.load_rules(root)
    robotic = rules.get("robotic_phrases")
    if not isinstance(robotic, list) or not robotic:
        rules["robotic_phrases"] = list(ROBOTIC_PHRASES)
    return rules, warnings


def guard_text(text: str, rules: Mapping[str, Any]) -> list[dict[str, Any]]:
    """개인정보·금지 문구 + 로봇 말투를 한 번에 봅니다."""
    issues = [issue.as_dict() for issue in case_generator.guard(text, rules)]
    for phrase in rules.get("robotic_phrases") or ROBOTIC_PHRASES:
        phrase = str(phrase).strip()
        if phrase and phrase in text:
            issues.append(
                {
                    "code": "robotic_phrase",
                    "severity": "block",
                    "label": "로봇 말투",
                    "match": phrase,
                    "hint": "사람이 쓴 것처럼 다시 쓰세요 (예: '사진으로 남아 있습니다')",
                }
            )
    return issues


def mask_text(text: str, rules: Mapping[str, Any]) -> str:
    masked = case_generator.mask(text, rules)
    for phrase in rules.get("robotic_phrases") or ROBOTIC_PHRASES:
        phrase = str(phrase).strip()
        if phrase:
            masked = masked.replace(phrase, MASK)
    return masked


def _tags(words: Iterable[str]) -> str:
    seen: list[str] = []
    for word in words:
        clean = str(word or "").strip().replace(" ", "")
        if clean and clean not in seen:
            seen.append(clean)
    return " ".join(f"#{word}" for word in seen)


def compose(
    channel: str,
    info: FolderInfo,
    *,
    photos: Mapping[str, int] | None = None,
    estimate: str | None = None,
    note: str = "",
) -> tuple[str | None, str]:
    """채널 하나의 (제목, 본문). 로봇 말투 없이 사람이 쓴 것처럼."""
    photos = dict(photos or {})
    total = int(photos.get("total") or 0)
    before = int(photos.get("before") or 0)
    after = int(photos.get("after") or 0)
    site = info.site or "현장"
    work = info.work or "작업"
    place = info.area or site
    where = f"{place} {site}" if place and place != site else site
    date = info.date or ""
    date_text = date.replace("-", ".") if date else ""
    tags = _tags([work, place, "인테리어", "방수", "배관"])

    if channel == "manmool":
        title = f"대전 {where} {work}".strip()
        body = "\n".join(
            [
                f"[현장] {where}" + (f" · {date_text}" if date_text else ""),
                f"[작업] {work}",
                "",
                f"{where}에서 {work} 작업을 마쳤습니다. 작업 전 상태와 마친 뒤 모습을 사진으로 남겼습니다"
                + (f" (전 {before}장 · 후 {after}장)" if before or after else "") + ".",
                "",
                "[사진]",
                "- 작업 전: 문제가 있던 자리",
                "- 작업 후: 마감한 모습",
                "",
                "같은 증상이 있으면 현장을 보고 방법과 일정을 정합니다.",
                f"문의: 만물인테리어 ({where}·대전)",
            ]
        )
        if note:
            body += "\n\n[메모]\n" + note
        return title, body

    if channel == "naver_blog":
        title = f"{where} {work} 시공 후기" + (f" ({date_text})" if date_text else "")
        lines = [
            f"{where}에서 {work} 작업을 했습니다.",
            "",
            "[현장]",
            f"- 곳: {where}",
            f"- 날짜: {date_text or '작업일 기준'}",
            "",
            "[작업 내용]",
            f"- {work}",
            f"- 사진: 전 {before}장 · 후 {after}장" if (before or after) else "- 사진: 작업 전·후",
        ]
        if estimate:
            lines += ["", "[내역서]", f"- {estimate}"]
        lines += [
            "",
            "[진행 순서]",
            "1. 현장 확인과 원인 파악",
            "2. 방법·자재·일정 안내",
            "3. 작업과 마감 확인",
            "4. 정리와 사용 안내",
            "",
            "[사진 설명]",
            f"- 전: 원래 상태 (사진 {before}장)" if before else "- 전: 원래 상태",
            f"- 후: 작업을 마친 모습 (사진 {after}장)" if after else "- 후: 작업을 마친 모습",
            "",
            "비슷한 증상으로 고민이면 편하게 문의해 주세요. 현장을 보고 정확한 방법을 알려 드립니다.",
            "",
            tags,
        ]
        if note:
            lines += ["", "[현장 메모]", note]
        return title, "\n".join(lines)

    if channel == "danggeun":
        title = f"{where} {work}".strip()
        body = "\n".join(
            [
                f"{where} {work} 작업했습니다.",
                f"전 {before}장·후 {after}장 사진 올렸습니다." if (before or after) else "사진 올렸습니다.",
                "견적·일정은 채팅으로 문의해 주세요.",
                _tags([work, place, "대전"]),
            ]
        )
        return title, body

    if channel == "kakaomap":
        body = "\n".join(
            [
                f"{where} {work} 후기입니다.",
                f"{place}에서 작업했고 사진도 남겼습니다.",
                "문의는 매장 채팅으로 주세요.",
            ]
        )
        return None, body

    if channel == "meta":
        body = "\n".join(
            [
                f"{where} {work} 작업했습니다.",
                "",
                f"전 {before}장, 후 {after}장 사진 그대로 올립니다." if (before or after) else "사진 그대로 올립니다.",
                "같은 증상 있으면 메시지 주세요.",
                _tags([work, place, "대전인테리어"]),
            ]
        )
        return None, body

    # threads
    body = "\n".join(
        [
            f"{where} {work} 끝냈습니다.",
            "작업 전·후 사진 이어서 올립니다.",
            "비슷한 증상 있으면 댓글이나 DM 주세요. 동네는 말씀 주시면 됩니다.",
        ]
    )
    return None, body


def _fit(text: str | None, limit: int | None) -> tuple[str | None, bool]:
    if text is None or limit is None or len(text) <= limit:
        return text, False
    cut = text[:limit]
    for mark in (".", "!", "?", "\n"):
        index = cut.rfind(mark)
        if index >= int(limit * 0.6):
            return cut[: index + 1].rstrip(), True
    return cut.rstrip(), True


def build_drafts(
    info: FolderInfo,
    *,
    photos: Mapping[str, int] | None = None,
    estimate: str | None = None,
    note: str = "",
    rules: Mapping[str, Any] | None = None,
    channels: Sequence[str] | None = None,
) -> dict[str, Any]:
    """채널별 초안 + 가드 결과."""
    rules = dict(rules or load_rules()[0])
    keys = list(channels or CHANNEL_ORDER)
    unknown = [key for key in keys if key not in CHANNELS]
    if unknown:
        raise ValueError(f"알 수 없는 채널: {', '.join(unknown)}")
    drafts = []
    for key in keys:
        title, body = compose(key, info, photos=photos, estimate=estimate, note=note)
        title, title_trimmed = _fit(title, CHANNELS[key]["title_limit"])
        body, body_trimmed = _fit(body, CHANNELS[key]["body_limit"])
        issues = guard_text(f"{title or ''}\n{body}", rules)
        status = "blocked" if any(item["severity"] == "block" for item in issues) else (
            "warn" if issues else "ok"
        )
        drafts.append(
            {
                "channel": key,
                "label": CHANNELS[key]["label"],
                "title": mask_text(title, rules) if title else title,
                "body": mask_text(body, rules),
                "title_limit": CHANNELS[key]["title_limit"],
                "body_limit": CHANNELS[key]["body_limit"],
                "status": status,
                "trimmed": bool(title_trimmed or body_trimmed),
                "lengths": {"title": len(title or ""), "body": len(body)},
                "issues": issues,
            }
        )
    return {
        "ok": all(draft["status"] != "blocked" for draft in drafts),
        "site": info.site,
        "work": info.work,
        "date": info.date,
        "drafts": drafts,
        "blocked": sum(1 for draft in drafts if draft["status"] == "blocked"),
        "warn": sum(1 for draft in drafts if draft["status"] == "warn"),
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }


def drafts_markdown(result: Mapping[str, Any]) -> str:
    lines = [f"# {result.get('date') or ''} {result.get('site') or ''} {result.get('work') or ''}".strip(), ""]
    for draft in result.get("drafts") or []:
        lines.append(f"## {draft['label']} ({draft['channel']}) — {draft['status']}")
        if draft.get("title"):
            lines.append(f"**제목**: {draft['title']}")
        lines.append("")
        lines.append("```text")
        lines.append(str(draft.get("body") or ""))
        lines.append("```")
        for issue in draft.get("issues") or []:
            lines.append(f"- ⚠ {issue['label']}: `{issue['match']}` — {issue['hint']}")
        lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------- 묶기


def _sanitize(source: Path, target: Path) -> dict[str, Any]:
    """EXIF·GPS 를 지운 사본. JPEG 가 아니면 그대로 복사하고 알립니다."""
    result = photo_sanitizer.sanitize_file(source, out_path=target)
    if result.ok and result.written:
        return {"file": target.name, "ok": True, "stripped": list(result.stripped),
                "gps": bool(result.gps), "bytes": result.bytes_out}
    if source.suffix.lower() in (".jpg", ".jpeg"):
        return {"file": target.name, "ok": False, "error": result.error}
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        return {"file": target.name, "ok": True, "copied": True,
                "note": "JPEG 가 아니어서 메타데이터 정리 없이 복사했습니다"}
    except OSError as exc:
        return {"file": target.name, "ok": False, "error": str(exc)}


def build_package(
    folder: str | Path,
    *,
    out_dir: str | Path | None = None,
    rules: Mapping[str, Any] | None = None,
    dry_run: bool = False,
    make_shorts: bool = True,
    note: str = "",
    channels: Sequence[str] | None = None,
) -> dict[str, Any]:
    """사례 폴더 하나를 묶습니다. 원본 폴더는 건드리지 않습니다(사본·초안만)."""
    root = Path(folder).expanduser()
    if not root.is_dir():
        raise FileNotFoundError(f"폴더가 없습니다: {root}")
    info = parse_folder_name(root.name)
    rules = dict(rules or load_rules()[0])
    photos = list_photos(root)
    split = classify_photos(photos)
    target = Path(out_dir).expanduser() if out_dir else root
    blog_dir = target / "블로그사진"
    estimate = next(
        (path.name for path in sorted(root.rglob("*"))
         if path.is_file() and path.suffix.lower() in ESTIMATE_SUFFIXES),
        None,
    )
    draft = build_drafts(
        info,
        photos={"total": len(photos), "before": len(split["before"]), "after": len(split["after"])},
        estimate=estimate,
        note=note,
        rules=rules,
        channels=channels,
    )

    summary: dict[str, Any] = {
        "ok": True,
        "dry_run": bool(dry_run),
        "folder": root.name,
        "out_dir": str(target),
        "site": info.site,
        "work": info.work,
        "date": info.date,
        "photos": {"total": len(photos), "before": len(split["before"]), "after": len(split["after"])},
        "estimate": estimate,
        "drafts": draft,
        "outputs": {},
        "warnings": [],
    }
    if not photos:
        summary["warnings"].append("사진이 없습니다 — 사진을 넣은 뒤 다시 묶으세요")
    if draft["blocked"]:
        summary["warnings"].append(f"초안 {draft['blocked']}개가 가드에 걸렸습니다 (가린 채 저장)")

    if dry_run:
        summary["plan"] = {
            "blog_photos": [path.name for path in photos],
            "thumbnail": {"before": split["before"][0].name if split["before"] else None,
                          "after": split["after"][0].name if split["after"] else None},
            "drafts": [channel["channel"] for channel in draft["drafts"]],
            "shorts": bool(make_shorts and photos),
        }
        return summary

    cleaned: list[dict[str, Any]] = []
    if photos:
        blog_dir.mkdir(parents=True, exist_ok=True)
        for index, source in enumerate(photos, 1):
            suffix = source.suffix.lower() if source.suffix.lower() in (".jpg", ".jpeg") else ".jpg"
            name = f"{index:02d}_{source.stem}{suffix}" if suffix == ".jpg" else f"{index:02d}_{source.name}"
            cleaned.append(_sanitize(source, blog_dir / name))
    summary["outputs"]["blog_photos"] = str(blog_dir)
    summary["cleaned"] = cleaned

    thumbnail = build_thumbnail(
        split["before"][0] if split["before"] else None,
        split["after"][0] if split["after"] else None,
        target / "사례_썸네일.jpg",
    )
    summary["outputs"]["thumbnail"] = thumbnail

    drafts_json = target / "초안_채널별.json"
    drafts_json.write_text(json.dumps(draft, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    drafts_md = target / "초안_채널별.md"
    drafts_md.write_text(drafts_markdown(draft), encoding="utf-8")
    summary["outputs"]["drafts_json"] = str(drafts_json)
    summary["outputs"]["drafts_md"] = str(drafts_md)

    if make_shorts and photos:
        shorts_out = target / "shorts" / f"{root.name}_shorts.mp4"
        shorts = shorts_maker.build_shorts(blog_dir if cleaned else root, shorts_out)
        plan_path = target / "shorts" / "쇼츠_계획.json"
        try:
            plan_path.parent.mkdir(parents=True, exist_ok=True)
            plan_path.write_text(
                json.dumps(shorts.get("plan") or shorts, ensure_ascii=False, indent=2, default=str) + "\n",
                encoding="utf-8",
            )
        except OSError:
            plan_path = None
        summary["shorts"] = {
            "ok": bool(shorts.get("ok")),
            "dry_run": bool(shorts.get("dry_run")),
            "reason": shorts.get("reason"),
            "out": shorts.get("out"),
            "plan": str(plan_path) if plan_path else None,
        }
        summary["outputs"]["shorts"] = str(plan_path) if plan_path else None
        if not shorts.get("ok"):
            summary["warnings"].append(f"쇼츠: {shorts.get('reason')}")

    lines = [
        f"# 사례 패키지 — {info.date or ''} {info.site} {info.work}".strip(),
        "",
        f"- 폴더: `{root.name}`",
        f"- 사진: 모두 {len(photos)}장 (전 {len(split['before'])} · 후 {len(split['after'])})",
        f"- 내역서: {estimate or '없음'}",
        "",
        "## 만든 것",
        f"- 블로그사진: {len(cleaned)}장 (EXIF·GPS 정리)",
        f"- 썸네일: {Path(thumbnail.get('path') or '').name or '없음'} ({thumbnail.get('engine')})",
        f"- 초안: {', '.join(draft['channel'] for draft in draft['drafts'])}",
        f"- 쇼츠: {(summary.get('shorts') or {}).get('reason') or (summary.get('shorts') or {}).get('out') or '안 만듦'}",
        "",
        "## 막힌 것",
    ]
    lines += [f"- {warning}" for warning in summary["warnings"]] or ["- 없음"]
    lines += [
        "",
        "## 다음",
        "1. 초안을 읽고 대표 확인",
        "2. 승인하면 만물웹 공개 · 당근·메타·카카오맵 게시 (클로드)",
        "3. 네이버 블로그·클립·플레이스는 코덱스에게 맡김",
    ]
    summary_md = target / "패키지_요약.md"
    summary_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    summary["outputs"]["summary"] = str(summary_md)
    return summary


def package_step(params: Mapping[str, Any], given: Mapping[str, Any]) -> dict[str, Any]:
    """파이프라인 단계 — 사례 폴더 묶기."""
    folder = Path(str(params.get("folder") or ""))
    if not folder.is_absolute():
        folder = Path(str(given.get("workdir") or ".")) / folder
    result = build_package(
        folder,
        out_dir=params.get("out_dir"),
        dry_run=bool(params.get("dry_run")),
        make_shorts=bool(params.get("shorts", True)),
    )
    return {
        "ok": bool(result.get("ok")),
        "site": result.get("site"),
        "photos": result.get("photos"),
        "blocked": (result.get("drafts") or {}).get("blocked", 0),
        "warnings": result.get("warnings") or [],
        "outputs": result.get("outputs") if not result.get("dry_run") else None,
    }
