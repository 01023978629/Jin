"""직접 고른 로컬 파일만 MarkItDown CLI로 읽습니다."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile

DATA = Path(__file__).resolve().parents[1] / "data"
EXTENSIONS = {".pdf", ".docx", ".xlsx", ".pptx", ".csv", ".txt", ".md"}
TEXT_EXTENSIONS = {".csv", ".txt", ".md"}
MAX_BYTES = 25 * 1024 * 1024
MAX_CHARS = 60_000
TIMEOUT = 60


def _decode_text(raw):
    """텍스트 파일 바이트를 UTF-8 문자열로 맞춥니다. UTF-8(BOM) → UTF-16(BOM) → CP949 → 대체 문자."""
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return raw.decode("utf-16")
        except UnicodeDecodeError:
            pass
    for encoding in ("utf-8-sig", "cp949"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def validate_roots(values):
    if not isinstance(values, list) or len(values) > 10:
        raise ValueError("첨부 허용 폴더는 목록으로 최대 10개까지 지정하세요.")
    roots = []
    for value in values:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("폴더 경로를 문자열로 입력하세요.")
        try:
            folder = Path(value.strip()).resolve(strict=True)
            if not folder.is_dir():
                raise ValueError
        except (ValueError, OSError, RuntimeError):
            raise ValueError("존재하는 폴더 경로를 입력하세요.") from None
        roots.append(str(folder))
    return roots


def roots():
    try:
        settings = json.loads((DATA / "attach.local.json").read_text(encoding="utf-8"))
        return validate_roots(settings["attachRoots"])
    except (OSError, ValueError, TypeError, KeyError):
        return []


def _launcher():
    exe = shutil.which("markitdown")
    if exe:
        return [exe], "PATH"
    if os.environ.get("APPDATA"):
        matches = (Path(os.environ["APPDATA"]) / "Python").glob("Python3*/Scripts/markitdown.exe")
        for path in sorted(matches, reverse=True):
            if path.is_file():
                return [str(path)], "APPDATA"
    py = shutil.which("py")
    return ([py, "-3", "-m", "markitdown"], "py -3 -m markitdown") if py else ([], "")


def _run(args, cwd, timeout):
    if __package__:
        from . import ai_runner
    else:
        import ai_runner
    return ai_runner.run_cmd(ai_runner.batch_args(args), cwd, timeout=timeout,
                             env={"PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"},
                             input_text="", answer_limit=MAX_CHARS + 1, preserve_stdout=True)


def status():
    args, how = _launcher()
    result = dict(ready=False, how=how, version="", reason="마크잇다운을 찾지 못했어요.")
    if args:
        try:
            rc, out, err, _ = _run(args + ["--version"], DATA, 30)
        except ValueError:
            return result
        if not rc:
            result.update(ready=True, version=(out or err).strip().split(" ")[-1][:60], reason="")
    return result


def convert(path):
    result = dict(ok=False, name="", ext="", bytes=0, chars=0, text="", truncated=False, reason="")
    try:
        allowed = roots()
        if not allowed:
            raise ValueError("첨부 허용 폴더를 먼저 설정하세요.")
        if not isinstance(path, str) or not path.strip():
            raise ValueError("파일 경로를 입력하세요.")
        path = path.strip()
        if "\x00" in path:
            raise ValueError("파일 경로를 확인하세요.")
        try:
            source = Path(path).resolve(strict=True)
        except FileNotFoundError:
            raise ValueError("파일을 찾을 수 없어요. 경로와 파일 이름을 확인하세요.") from None
        except (OSError, RuntimeError):
            raise ValueError("파일 경로를 확인하세요.") from None
        if not any(source.is_relative_to(root) for root in allowed) or not source.is_file():
            raise ValueError("허용 폴더 안의 파일만 첨부할 수 있어요.")
        ext = source.suffix.lower()
        if ext not in EXTENSIONS:
            raise ValueError("PDF, DOCX, XLSX, PPTX, CSV, TXT, MD 파일만 첨부할 수 있어요.")
        if source.stat().st_size > MAX_BYTES:
            raise ValueError("파일은 25MB까지 첨부할 수 있어요.")
        with source.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError("파일은 25MB까지 첨부할 수 있어요.")
        if not raw:
            raise ValueError("빈 파일은 첨부할 수 없어요.")
        result.update(name=source.name, ext=ext, bytes=len(raw))
        cache = DATA / "convert-cache"
        cache.mkdir(parents=True, exist_ok=True)
        # 확장자에 따라 변환기가 달라집니다. 해시를 구한 바로 그 바이트만 넘깁니다.
        target = cache / (hashlib.sha256(raw).hexdigest() + ext + ".raw.txt")
        text = None
        try:
            text = target.read_text(encoding="utf-8")
        except FileNotFoundError:
            pass
        except UnicodeDecodeError:
            # 중간에 끊겨 깨진 캐시는 버리고 원본에서 다시 만듭니다.
            text = None
        if not text:
            # 캐시가 없거나, 인코딩이 깨졌거나, 0바이트로 손상된 경우 원본에서 다시 만듭니다.
            args, _ = _launcher()
            if not args:
                raise ValueError("마크잇다운을 찾지 못했어요.")
            with tempfile.TemporaryDirectory(dir=cache, prefix="convert-", ignore_cleanup_errors=True) as tmp:
                tmp_path = Path(tmp)
                try:
                    file = tmp_path / ("document" + ext)
                    if ext in TEXT_EXTENSIONS:
                        # CP949·BOM이 섞인 텍스트도 변환기가 UTF-8로 읽도록 맞춥니다.
                        file.write_bytes(_decode_text(raw).encode("utf-8"))
                    else:
                        file.write_bytes(raw)
                    rc, text, _, _ = _run(args + [file.name], tmp, TIMEOUT)
                    if rc == 124:
                        raise ValueError("변환 시간 60초를 넘겼어요.")
                    if rc:
                        raise ValueError("변환하지 못했어요. 파일과 마크잇다운 설치를 확인하세요.")
                    staged = tmp_path / "result.tmp"
                    staged.write_bytes(text[:MAX_CHARS + 1].encode("utf-8"))
                    os.replace(staged, target)
                finally:
                    # 변환이 실패해도 .tmp가 남지 않게 한 번 더 챙깁니다.
                    for leftover in tmp_path.glob("*.tmp"):
                        try:
                            leftover.unlink()
                        except OSError:
                            pass
        cut = len(text) > MAX_CHARS
        text = text[:MAX_CHARS].strip() + ("\n(뒤는 잘림)" if cut else "")
        result.update(ok=True, text=text, chars=len(text), truncated=cut)
    except ValueError as exc:
        result["reason"] = str(exc)
    except (OSError, RuntimeError):
        result["reason"] = "파일을 읽거나 저장할 수 없어요. 경로와 권한을 확인하세요."
    return result


def attachments(items):
    if not isinstance(items, list) or len(items) > 5:
        raise ValueError("첨부는 목록으로 최대 5개까지 가능합니다.")
    docs = []
    for item in items:
        doc = convert(item.get("path") if isinstance(item, dict) else None)
        if not doc["ok"]:
            raise ValueError(doc["reason"])
        docs.append({key: doc[key] for key in ("name", "chars", "truncated", "text")})
    return docs
