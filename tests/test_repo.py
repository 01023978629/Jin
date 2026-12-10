"""저장소 위생 검사 — 문법, 벤더 체크섬, 공개 저장소에 남으면 안 되는 값."""

import hashlib
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

VENDOR = ROOT / "vendor" / "claudex-loop"
SKIP_DIRS = {".git", "__pycache__", ".venv", "venv", "node_modules", "data", ".pytest_cache"}
TEXT_SUFFIXES = {".md", ".py", ".ps1", ".cmd", ".json", ".yml", ".yaml", ".txt", ".toml", ".cfg", ""}
SELF = Path(__file__).resolve()

REQUIRED = [
    "README.md",
    "LICENSE",
    "THIRD-PARTY-NOTICES.md",
    ".gitignore",
    "PLAN.example.md",
    "docs/운영부_연동.md",
    "docs/아키텍처.md",
    "docs/파이프라인_작성.md",
    "docs/대시보드.md",
    "docs/모듈_삭제_가이드.md",
    "docs/클로드_코덱스_작업명령.md",
    "scripts/run_loop.py",
    "scripts/run_loop.cmd",
    "scripts/install_skills.ps1",
    "scripts/register_task.ps1",
    "scripts/verify_page.py",
    "scripts/verify_vendor.py",
    "scripts/run_pipeline.py",
    "scripts/run_dashboard.py",
    "scripts/qa_batch.py",
    "scripts/sync_cases.py",
    "scripts/test_alert.py",
    "scripts/run_watcher.py",
    "scripts/generate_case_draft.py",
    "scripts/check_github.py",
    "scripts/backup_db.py",
    "scripts/upgrade_jin.py",
    "scripts/sanitize_photos.py",
    "scripts/parse_estimate.py",
    "scripts/start_all.ps1",
    "scripts/stop_all.ps1",
    "woocheol/__init__.py",
    "woocheol/db.py",
    "woocheol/pipeline.py",
    "woocheol/checks.py",
    "woocheol/report.py",
    "woocheol/watcher.py",
    "woocheol/case_generator.py",
    "woocheol/github_sync.py",
    "woocheol/backup.py",
    "woocheol/upgrade.py",
    "woocheol/settings.py",
    "woocheol/photo_sanitizer.py",
    "woocheol/warranty_tracker.py",
    "woocheol/auto_publisher.py",
    "woocheol/notifier.py",
    "woocheol/profile_manager.py",
    "woocheol/quote_engine.py",
    "woocheol/customer_templates.py",
    "woocheol/site_checklist.py",
    "woocheol/global_search.py",
    "woocheol/monthly_report.py",
    "woocheol/estimate_parser.py",
    "dashboard/__init__.py",
    "dashboard/server.py",
    "dashboard/index.html",
    "pipelines/code-review-and-fix.json",
    "pipelines/site-qa-check.json",
    "pipelines/case-publish-prep.json",
    "pipelines/quota-fallback-smoke.json",
    "pipelines/github-pr-watch.json",
    "config/budget.json",
    "config/guard_rules.json",
    "config/watch_dirs.json",
    "config/repos.json",
    "tests/test_watcher.py",
    "tests/test_case_generator.py",
    "tests/test_github_sync.py",
    "tests/test_backup.py",
    "tests/test_photo_sanitizer.py",
    "tests/test_warranty_tracker.py",
    "tests/test_auto_publisher.py",
    "tests/test_notifier.py",
    "tests/test_profile_manager.py",
    "tests/test_setup_wizard.py",
    "tests/test_smoke_e2e.py",
    "tests/test_quote_engine.py",
    "tests/test_customer_templates.py",
    "tests/test_site_checklist.py",
    "tests/test_global_search.py",
    "tests/test_monthly_report.py",
    "tests/test_restore_db.py",
    "scripts/setup_wizard.py",
    "scripts/smoke_e2e.py",
    "scripts/restore_db.py",
    "config/profiles.json",
    "config/warranty.json",
    "config/unit_prices.json",
    "tests/test_estimate_parser.py",
    "tests/fixtures/sample_files.py",
    "tests/fixtures/pipeline_steps.py",
    "tests/fixtures/fake_agent.py",
    "vendor/claudex-loop/LICENSE",
    "vendor/claudex-loop/CHECKSUMS.json",
    "vendor/claudex-loop/skills/claudex-loop/scripts/runner.py",
]

# 이 파일 자체는 검사 패턴을 담고 있으므로 건너뜁니다.
ALLOWED_EMAIL_PARTS = ("example.com", "example.invalid", "users.noreply.github.com", "git@github.com")
REPO_URL_HANDLE = "github.com/01023978629/"
# 저장소 소유자 이름은 GitHub 계정 이름(@01023978629)이라 전화번호 패턴과 모양이 같습니다.
# 이 계정은 README 의 공개 저장소 주소로 이미 공개된 신원이므로, "계정이름/저장소" 형태와
# GitHub 주소 안의 값은 허용합니다.
PUBLIC_GITHUB_HANDLE = "01023978629"
SECRET_PATTERNS = [
    ("전화번호", re.compile(r"(?<!\d)01[016789][-.\s]?\d{3,4}[-.\s]?\d{4}(?!\d)")),
    ("이메일", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    (
        "API 키",
        re.compile(
            r"\b(sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}"
            r"|AKIA[0-9A-Z]{16}|xox[baprs]-[A-Za-z0-9-]{10,})\b"
        ),
    ),
    ("개인키", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
]


def tracked_text_files():
    for path in sorted(ROOT.rglob("*")):
        if not path.is_file() or path.resolve() == SELF:
            continue
        if any(part in SKIP_DIRS for part in path.relative_to(ROOT).parts):
            continue
        if path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        yield path


class RepositoryTests(unittest.TestCase):
    def test_required_files_exist(self):
        for name in REQUIRED:
            with self.subTest(name=name):
                self.assertTrue((ROOT / name).is_file(), name)

    def test_python_files_compile(self):
        for path in (ROOT / "scripts").glob("*.py"):
            with self.subTest(path=path.name):
                compile(path.read_text(encoding="utf-8"), str(path), "exec")
        for folder in ("woocheol", "tests", "dashboard"):
            for path in (ROOT / folder).rglob("*.py"):
                with self.subTest(path=str(path.relative_to(ROOT))):
                    compile(path.read_text(encoding="utf-8"), str(path), "exec")

    def test_no_secrets_in_public_files(self):
        problems = []
        for path in tracked_text_files():
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            for number, line in enumerate(text.splitlines(), 1):
                for label, pattern in SECRET_PATTERNS:
                    for match in pattern.finditer(line):
                        value = match.group(0)
                        if label == "이메일" and any(part in value for part in ALLOWED_EMAIL_PARTS):
                            continue
                        if label == "전화번호" and REPO_URL_HANDLE in line:
                            # 이 저장소의 공개 GitHub 주소에 들어 있는 계정 이름입니다.
                            continue
                        if (
                            label == "전화번호"
                            and value == PUBLIC_GITHUB_HANDLE
                            and f"{PUBLIC_GITHUB_HANDLE}/" in line
                        ):
                            # 공개 GitHub 계정 이름(저장소 소유자)입니다.
                            continue
                        problems.append(f"{path.relative_to(ROOT)}:{number}: {label} 의심 → {value}")
        self.assertEqual(problems, [], "\n".join(problems))

    def test_vendor_checksums_match(self):
        manifest = json.loads((VENDOR / "CHECKSUMS.json").read_text(encoding="utf-8"))
        recorded = manifest["files"]
        actual = {}
        for path in sorted(VENDOR.rglob("*")):
            if not path.is_file() or path.name in {"CHECKSUMS.json", "NOTICE.md", "UPSTREAM.md"}:
                continue
            if "__pycache__" in path.parts:
                continue
            actual[path.relative_to(VENDOR).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
        self.assertEqual(sorted(actual), sorted(recorded), "사본 파일 목록이 체크섬과 다릅니다")
        changed = [name for name in recorded if recorded[name] != actual[name]]
        self.assertEqual(changed, [], "벤더 사본이 수정되었습니다: " + ", ".join(changed))
        self.assertRegex(manifest.get("commit") or "", r"^[0-9a-f]{7,40}$")

    def test_vendored_skills_keep_valid_frontmatter(self):
        skills = sorted((VENDOR / "skills").glob("*/SKILL.md"))
        self.assertGreaterEqual(len(skills), 4)
        for path in skills:
            with self.subTest(skill=path.parent.name):
                text = path.read_text(encoding="utf-8")
                self.assertTrue(text.startswith("---\n"), "frontmatter 가 없습니다")
                block = text.split("---", 2)[1]
                fields = {}
                for line in block.splitlines():
                    if ":" in line and not line.startswith(" "):
                        key, value = line.split(":", 1)
                        fields[key.strip()] = value.strip().strip('"')
                self.assertEqual(fields.get("name"), path.parent.name)
                description = fields.get("description", "")
                self.assertTrue(description)
                self.assertLessEqual(len(description), 1024)

    def test_ci_workflow_is_valid_when_present(self):
        # 연동 앱에 workflows 권한이 없으면 이 파일을 올릴 수 없어 선택 사항으로 둡니다.
        workflow = ROOT / ".github" / "workflows" / "tests.yml"
        if not workflow.is_file():
            self.skipTest("CI 워크플로 파일이 없습니다")
        text = workflow.read_text(encoding="utf-8")
        self.assertIn("unittest discover", text)
        self.assertIn("windows-latest", text)

    def test_readme_documents_quick_start(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        for needle in (
            "install_skills.ps1","run_loop.py doctor","register_task.ps1","loop_runs.db",
            "run_pipeline.py","run_dashboard.py","qa_batch.py","sync_cases.py",
            "max_usage_pct","70%","클로드_코덱스_작업명령",
            "run_watcher.py","generate_case_draft.py","check_github.py",
            "backup_db.py","upgrade_jin.py","watch_dirs.json","guard_rules.json",
            "sanitize_photos.py","parse_estimate.py","photo_sanitizer","estimate_parser",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, readme)

    def test_run_kinds_cover_phase3(self):
        import importlib

        for name in ("woocheol.db", "woocheol.photo_sanitizer", "woocheol.estimate_parser"):
            with self.subTest(module=name):
                self.assertIsNotNone(importlib.import_module(name))
        from woocheol import db

        for kind in ("sanitize", "estimate"):
            self.assertIn(kind, db.KINDS)

    def test_gitignore_keeps_customer_data_out(self):
        ignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
        for pattern in (
            "data/*.json", "data/pipeline_logs/", "data/logs/", "현장데이터*.json",
            "data/backups/", "data/case_drafts/", "config/*.local.json",
            "현장사진_clean/", "data/photos_clean/",
        ):
            with self.subTest(pattern=pattern):
                self.assertIn(pattern, ignore)

    def test_pipeline_templates_within_public_rules(self):
        for path in sorted((ROOT / "pipelines").glob("*.json")):
            with self.subTest(path=path.name):
                text = path.read_text(encoding="utf-8")
                self.assertIn('"max_usage_pct": 70', text)
                data = json.loads(text)
                self.assertEqual(data.get("max_usage_pct"), 70)
                self.assertTrue(data.get("steps"))


if __name__ == "__main__":
    unittest.main()
