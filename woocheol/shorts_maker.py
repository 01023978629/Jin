"""9:16 쇼츠 만들기 — 세로 1080×1920 MP4 한 편.

사례 사진을 순서대로 2.5초씩 넘기며 세로 영상으로 만듭니다. 처음 사진에 제목을
얹고(선택), 끝에 한 번 더 로고 자리를 둘 수 있습니다. 인코더는 PC 에 깔린
``ffmpeg`` 를 씁니다.

- ``ffmpeg`` 가 없으면 **실패가 아니라 계획**을 돌려줍니다(``dry_run``). 계획에는
  사진 순서·길이·필터·명령줄이 들어 있어서, PC 에서 그대로 돌리거나 나중에
  ``ffmpeg`` 를 설치한 뒤 다시 부르면 됩니다.
- 세로가 아닌 사진은 가운데를 기준으로 잘라 채웁니다(위아래가 잘릴 수 있음 → 경고).
- 결과는 ``shorts/`` 폴더에 ``<사례>_shorts.mp4`` 로 남습니다.

    from woocheol import shorts_maker
    plan = shorts_maker.build_plan("사례/2026-11-23_○○아파트_보일러노출밸브", "out.mp4")
    result = shorts_maker.build_shorts("사례/...", "out.mp4")
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping, Sequence

WIDTH = 1080
HEIGHT = 1920
FPS = 30
PER_IMAGE_S = 2.5
PHOTO_SUFFIXES = (".jpg", ".jpeg", ".png", ".webp")
MAX_IMAGES = 12
DEFAULT_TIMEOUT_S = 900

#: 세로 영상에 맞춘 필터 — 비율 유지하며 채우고 가운데 자르기.
VIDEO_FILTER = (
    f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase,"
    f"crop={WIDTH}:{HEIGHT},setsar=1,fps={FPS}"
)


@dataclass
class ShortsPlan:
    """쇼츠 한 편의 계획 (ffmpeg 없이도 만들 수 있음)."""

    folder: str
    out: str
    images: list[str] = field(default_factory=list)
    per_image_s: float = PER_IMAGE_S
    fps: int = FPS
    width: int = WIDTH
    height: int = HEIGHT
    title: str | None = None
    bgm: str | None = None
    ffmpeg: str | None = None
    warnings: list[str] = field(default_factory=list)

    @property
    def total_s(self) -> float:
        return round(len(self.images) * self.per_image_s, 2)

    def concat_body(self) -> str:
        lines = ["ffconcat version 1.0"]
        for image in self.images:
            lines.append(f"file '{_escape(image)}'")
            lines.append(f"duration {self.per_image_s}")
        if self.images:
            lines.append(f"file '{_escape(self.images[-1])}'")
        return "\n".join(lines) + "\n"

    def argv(self, list_file: str | os.PathLike[str] | None = None) -> list[str]:
        """ffmpeg 명령줄."""
        binary = self.ffmpeg or "ffmpeg"
        argv = [
            binary, "-y",
            "-f", "concat", "-safe", "0", "-i", str(list_file or "<list.txt>"),
            "-vf", VIDEO_FILTER,
            "-c:v", "libx264", "-preset", "medium", "-crf", "20",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart",
            "-r", str(self.fps),
        ]
        if self.bgm:
            argv += ["-i", self.bgm, "-shortest", "-c:a", "aac", "-b:a", "128k"]
        argv.append(self.out)
        return argv

    def as_dict(self) -> dict[str, Any]:
        return {
            "folder": self.folder,
            "out": self.out,
            "images": self.images,
            "per_image_s": self.per_image_s,
            "total_s": self.total_s,
            "width": self.width,
            "height": self.height,
            "aspect": "9:16",
            "fps": self.fps,
            "title": self.title,
            "bgm": self.bgm,
            "ffmpeg": self.ffmpeg,
            "warnings": self.warnings,
            "argv": self.argv(),
            "concat": self.concat_body(),
        }


def _escape(value: str) -> str:
    return str(value).replace("\\", "/").replace("'", "'\\''")


def ffmpeg_binary(override: str | None = None) -> str | None:
    if override:
        return override
    found = shutil.which("ffmpeg")
    if found:
        return found
    for candidate in (r"C:\ffmpeg\bin\ffmpeg.exe", "/usr/local/bin/ffmpeg", "/opt/homebrew/bin/ffmpeg"):
        if Path(candidate).is_file():
            return candidate
    return None


def ffmpeg_available(override: str | None = None) -> bool:
    return ffmpeg_binary(override) is not None


def collect_images(
    folder: str | os.PathLike[str], *, recursive: bool = True, limit: int = MAX_IMAGES
) -> list[Path]:
    root = Path(folder).expanduser()
    if not root.is_dir():
        return []
    iterator = root.rglob("*") if recursive else root.glob("*")
    images = [path for path in sorted(iterator)
              if path.is_file() and path.suffix.lower() in PHOTO_SUFFIXES]
    # 블로그사진(정리본)이 있으면 그쪽을 먼저 씁니다.
    cleaned = [path for path in images if "블로그사진" in path.parts or "clean" in path.name.lower()]
    chosen = cleaned or images
    return chosen[: int(limit)] if limit and limit > 0 else chosen


def build_plan(
    folder: str | os.PathLike[str],
    out: str | os.PathLike[str] | None = None,
    *,
    per_image_s: float = PER_IMAGE_S,
    title: str | None = None,
    bgm: str | None = None,
    fps: int = FPS,
    ffmpeg: str | None = None,
    images: Sequence[str | os.PathLike[str]] | None = None,
) -> ShortsPlan:
    """폴더 사진 → 쇼츠 계획. 사진이 없으면 경고를 담아 돌려줍니다."""
    source = Path(folder).expanduser()
    chosen = [str(Path(item)) for item in images] if images is not None else [
        str(path) for path in collect_images(source, limit=0)
    ]
    target = Path(out) if out else source / "shorts" / f"{source.name}_shorts.mp4"
    if per_image_s <= 0:
        raise ValueError("per_image_s 는 0보다 커야 합니다")
    if fps < 1:
        raise ValueError("fps 는 1 이상이어야 합니다")
    warnings: list[str] = []
    if not chosen:
        warnings.append("사진이 없습니다 — 사진을 넣은 뒤 다시 만드세요")
    if len(chosen) > MAX_IMAGES:
        warnings.append(f"사진이 {len(chosen)}장입니다. 앞 {MAX_IMAGES}장만 씁니다")
        chosen = chosen[:MAX_IMAGES]
    if chosen and len(chosen) < 3:
        warnings.append("사진이 3장보다 적어 짧은 영상이 됩니다")
    binary = ffmpeg_binary(ffmpeg)
    if binary is None:
        warnings.append("ffmpeg 가 없어 계획만 만들었습니다 (PC 에 설치하면 그대로 실행됩니다)")
    return ShortsPlan(
        folder=str(source),
        out=str(target if target.is_absolute() else Path.cwd() / target),
        images=chosen,
        per_image_s=float(per_image_s),
        fps=int(fps),
        title=title,
        bgm=str(bgm) if bgm else None,
        ffmpeg=binary,
        warnings=warnings,
    )


def write_plan(plan: ShortsPlan, path: str | os.PathLike[str]) -> Path:
    target = Path(path).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = plan.as_dict()
    payload["plan_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return target


def build_shorts(
    folder: str | os.PathLike[str],
    out: str | os.PathLike[str] | None = None,
    *,
    per_image_s: float = PER_IMAGE_S,
    title: str | None = None,
    bgm: str | None = None,
    fps: int = FPS,
    ffmpeg: str | None = None,
    dry_run: bool = False,
    timeout_s: int = DEFAULT_TIMEOUT_S,
) -> dict[str, Any]:
    """쇼츠를 만듭니다. ffmpeg 가 없거나 ``dry_run`` 이면 계획만 돌려줍니다."""
    plan = build_plan(folder, out, per_image_s=per_image_s, title=title, bgm=bgm, fps=fps, ffmpeg=ffmpeg)
    payload = plan.as_dict()
    if dry_run or plan.ffmpeg is None or not plan.images:
        return {
            "ok": False,
            "dry_run": True,
            "reason": "미리보기" if dry_run else (
                "ffmpeg 가 없습니다" if plan.ffmpeg is None else "사진이 없습니다"
            ),
            "plan": payload,
        }
    target = Path(plan.out)
    target.parent.mkdir(parents=True, exist_ok=True)
    list_file = target.parent / f".{target.stem}.ffconcat"
    try:
        list_file.write_text(plan.concat_body(), encoding="utf-8")
        argv = plan.argv(list_file)
        proc = subprocess.run(
            argv, stdin=subprocess.DEVNULL, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=int(timeout_s),
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "dry_run": False, "reason": f"시간 초과 ({timeout_s}초)", "plan": payload}
    except OSError as exc:
        return {"ok": False, "dry_run": False, "reason": f"ffmpeg 를 실행하지 못했습니다: {exc}", "plan": payload}
    finally:
        try:
            list_file.unlink()
        except OSError:
            pass
    output = ((proc.stdout or "") + (proc.stderr or ""))[-2000:]
    if proc.returncode != 0 or not target.is_file():
        return {"ok": False, "dry_run": False, "reason": f"ffmpeg 종료 코드 {proc.returncode}",
                "log": output, "plan": payload}
    return {
        "ok": True,
        "dry_run": False,
        "out": str(target),
        "bytes": target.stat().st_size,
        "duration_s": plan.total_s,
        "plan": payload,
        "log": output[-500:],
    }


def duration_of(path: str | os.PathLike[str], *, ffprobe: str | None = None) -> float | None:
    """MP4 길이(초). ffprobe 가 없으면 None."""
    binary = ffprobe or shutil.which("ffprobe")
    if not binary or not Path(path).is_file():
        return None
    try:
        proc = subprocess.run(
            [binary, "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
            capture_output=True, text=True, timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    try:
        return round(float((proc.stdout or "").strip()), 2)
    except ValueError:
        return None


def shorts_step(params: Mapping[str, Any], given: Mapping[str, Any]) -> dict[str, Any]:
    """파이프라인 단계 — 사례 폴더에서 쇼츠(또는 계획)."""
    folder = Path(str(params.get("folder") or ""))
    if not folder.is_absolute():
        folder = Path(str(given.get("workdir") or ".")) / folder
    result = build_shorts(
        folder,
        params.get("out"),
        per_image_s=float(params.get("per_image_s") or PER_IMAGE_S),
        title=params.get("title"),
        bgm=params.get("bgm"),
        dry_run=bool(params.get("dry_run")),
    )
    plan_path = None
    if params.get("plan_out"):
        target = Path(str(params["plan_out"]))
        if not target.is_absolute():
            target = Path(str(given.get("workdir") or ".")) / target
        plan_path = str(write_plan_shim(result, target))
    return {
        "ok": bool(result.get("ok")) or bool(result.get("dry_run")),
        "dry_run": result.get("dry_run"),
        "reason": result.get("reason"),
        "out": result.get("out"),
        "images": len((result.get("plan") or {}).get("images") or []),
        "duration_s": (result.get("plan") or {}).get("total_s"),
        "plan": plan_path,
    }


def write_plan_shim(result: Mapping[str, Any], target: Path) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps({**dict(result), "plan_at": datetime.now().astimezone().isoformat(timespec="seconds")},
                   ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return target
