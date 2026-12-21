"""Local Jin integration. Only the GitHub CLI child receives Git authentication."""
import os
import subprocess
from functools import lru_cache

GH = r"C:\Program Files\GitHub CLI\gh.exe"
GCM = r"C:\Program Files\Common Files\Git\mingw64\bin\git-credential-manager.exe"
ACCOUNT = "01023978629"
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)

@lru_cache(maxsize=1)
def github_env():
    private = dict(os.environ, GCM_INTERACTIVE="never", GIT_TERMINAL_PROMPT="0")
    query = f"protocol=https\nhost=github.com\nusername={ACCOUNT}\n\n"
    result = subprocess.run([GCM, "get"], input=query, text=True, encoding="utf-8",
                            capture_output=True, timeout=15, env=private, creationflags=FLAGS)
    fields = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
    if result.returncode or fields.get("username") != ACCOUNT or not fields.get("password"):
        raise RuntimeError("GitHub account unavailable in Git Credential Manager")
    private.pop("GH_DEBUG", None)
    private.update(GH_TOKEN=fields["password"], GH_HOST="github.com", GH_PROMPT_DISABLED="1")
    check = subprocess.run([GH, "api", "--hostname", "github.com", "user", "--jq", ".login"],
                           env=private, capture_output=True, timeout=15, creationflags=FLAGS)
    if check.returncode or check.stdout.strip() != ACCOUNT.encode():
        raise RuntimeError("GitHub account verification failed")
    return private
