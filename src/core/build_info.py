"""실행 중인 코드의 git 커밋과 GitHub 최신 커밋 비교.

대시보드 우측 상단에 '지금 돌고 있는 봇이 어느 커밋으로 실행됐는지'를 보여 주고,
GitHub main의 최신 코드와 같은지 확인하기 위한 유틸리티.

- 커밋은 git 명령 없이 .git 폴더 파일(HEAD, refs, packed-refs)을 직접 읽는다.
  docker-compose가 레포 폴더를 /app에 그대로 마운트하므로 컨테이너 안에서도 읽힌다.
  .git이 없는 환경에서는 환경변수 APP_GIT_COMMIT 값을 쓴다.
- 봇(main.py)은 시작할 때 커밋을 data/bot_runtime.json에 기록한다. git pull만 하고
  재시작하지 않으면 .git은 새 커밋을 가리키지만 봇은 옛 코드로 돌기 때문에,
  '실행 중인 커밋'은 이 파일을 기준으로 본다.
- GitHub main에는 시장 국면 데이터 자동 갱신 커밋([skip ci], docs/data/만 변경)이
  2시간마다 쌓인다. 이 커밋들만 앞서 있으면 코드는 최신이므로 '최신'으로 판정한다.
"""

import json
import os
import re
import time
from typing import Iterable, Optional

import requests

GITHUB_API = "https://api.github.com"
DEFAULT_REPO = "leemgs/stock-quant-trader-kis"
# 이 경로만 바뀐 커밋은 코드 변경이 아니므로 최신 여부 판정에서 무시한다.
DATA_ONLY_PREFIXES = ("docs/data/",)
_SHA_RE = re.compile(r"^[0-9a-f]{40}$")


# ── 로컬 커밋 읽기 ───────────────────────────────────────────────────────────
def _git_dir(repo_dir: str) -> Optional[str]:
    path = os.path.join(repo_dir, ".git")
    if os.path.isdir(path):
        return path
    if os.path.isfile(path):  # worktree/submodule: "gitdir: <path>"
        try:
            with open(path, "r", encoding="utf-8") as f:
                line = f.read().strip()
            if line.startswith("gitdir:"):
                target = line.split(":", 1)[1].strip()
                if not os.path.isabs(target):
                    target = os.path.join(repo_dir, target)
                return target if os.path.isdir(target) else None
        except OSError:
            return None
    return None


def read_git_commit(repo_dir: str = ".") -> Optional[str]:
    """repo_dir의 HEAD 커밋(40자리)을 반환한다. 읽을 수 없으면 None."""
    env = os.getenv("APP_GIT_COMMIT", "").strip().lower()
    gdir = _git_dir(repo_dir)
    if gdir is None:
        return env if _SHA_RE.match(env) else None
    try:
        with open(os.path.join(gdir, "HEAD"), "r", encoding="utf-8") as f:
            head = f.read().strip()
    except OSError:
        return env if _SHA_RE.match(env) else None
    if _SHA_RE.match(head):  # detached HEAD
        return head
    if not head.startswith("ref:"):
        return None
    ref = head.split(":", 1)[1].strip()
    ref_path = os.path.join(gdir, *ref.split("/"))
    try:
        with open(ref_path, "r", encoding="utf-8") as f:
            sha = f.read().strip()
        if _SHA_RE.match(sha):
            return sha
    except OSError:
        pass
    try:
        with open(os.path.join(gdir, "packed-refs"), "r", encoding="utf-8") as f:
            for line in f:
                parts = line.strip().split(" ")
                if len(parts) == 2 and parts[1] == ref and _SHA_RE.match(parts[0]):
                    return parts[0]
    except OSError:
        pass
    return None


def read_github_repo(repo_dir: str = ".") -> str:
    """origin 원격 주소에서 owner/repo를 얻는다. 실패하면 환경변수 또는 기본값."""
    env = os.getenv("GITHUB_REPO", "").strip()
    if env:
        return env
    gdir = _git_dir(repo_dir)
    if gdir:
        try:
            with open(os.path.join(gdir, "config"), "r", encoding="utf-8") as f:
                text = f.read()
            m = re.search(r'\[remote "origin"\][^\[]*?url\s*=\s*(\S+)', text, re.S)
            if m:
                m2 = re.search(r"github\.com[:/]([^/\s]+)/([^/\s]+?)(?:\.git)?/?$", m.group(1))
                if m2:
                    return f"{m2.group(1)}/{m2.group(2)}"
        except OSError:
            pass
    return DEFAULT_REPO


# ── 봇 실행 정보 기록/읽기 ────────────────────────────────────────────────────
def write_runtime_info(path: str, commit: Optional[str], mode: str) -> None:
    try:
        directory = os.path.dirname(path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        tmp = f"{path}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"commit": commit, "mode": mode, "started_at": time.time(),
                       "pid": os.getpid()}, f)
        os.replace(tmp, path)
    except OSError:
        pass


def read_runtime_info(path: str) -> Optional[dict]:
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


# ── GitHub 비교 ──────────────────────────────────────────────────────────────
def is_data_only(files: Iterable[str]) -> bool:
    files = list(files)
    return bool(files) and all(any(f.startswith(p) for p in DATA_ONLY_PREFIXES) for f in files)


def classify_compare(compare: dict) -> dict:
    """GitHub compare API(running...main) 응답으로 최신 여부를 판정한다.

    반환: {'state': 'ok'|'outdated'|'diverged', 'detail': str, 'code_commits': int}
    """
    status = compare.get("status")
    if status == "identical":
        return {"state": "ok", "detail": "GitHub main 최신 커밋과 같습니다", "code_commits": 0}
    if status == "ahead":
        commits = compare.get("commits") or []
        files = [f.get("filename", "") for f in (compare.get("files") or [])]
        truncated = len(compare.get("files") or []) >= 300
        if files and not truncated and is_data_only(files):
            return {"state": "ok",
                    "detail": f"이후 커밋 {len(commits)}개는 데이터 자동 갱신뿐이라 코드는 최신입니다",
                    "code_commits": 0}
        return {"state": "outdated",
                "detail": f"GitHub main이 {compare.get('ahead_by', len(commits))}개 커밋 앞서 있습니다",
                "code_commits": int(compare.get("ahead_by") or len(commits))}
    # behind / diverged: 실행 커밋에 GitHub main에 없는 변경이 있다
    return {"state": "diverged", "detail": "실행 커밋이 GitHub main과 갈라져 있습니다",
            "code_commits": int(compare.get("ahead_by") or 0)}


def check_against_github(running: Optional[str], repo: str, branch: str = "main",
                         timeout: float = 4.0) -> dict:
    """실행 커밋을 GitHub main과 비교한다. 네트워크 오류에도 예외를 던지지 않는다.

    반환: {'state': 'ok'|'outdated'|'diverged'|'missing'|'unknown',
           'latest': str|None, 'detail': str}
    """
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "quant-dashboard"}
    try:
        r = requests.get(f"{GITHUB_API}/repos/{repo}/commits/{branch}",
                         headers=headers, timeout=timeout)
        if r.status_code != 200:
            return {"state": "unknown", "latest": None,
                    "detail": f"GitHub 최신 커밋 조회 실패 (HTTP {r.status_code})"}
        latest = (r.json() or {}).get("sha")
    except Exception as e:  # noqa: BLE001
        return {"state": "unknown", "latest": None, "detail": f"GitHub에 연결할 수 없습니다 ({type(e).__name__})"}

    if not running:
        return {"state": "unknown", "latest": latest, "detail": "실행 커밋을 알 수 없습니다"}
    if latest == running:
        return {"state": "ok", "latest": latest, "detail": "GitHub main 최신 커밋과 같습니다"}
    try:
        r = requests.get(f"{GITHUB_API}/repos/{repo}/compare/{running}...{branch}",
                         headers=headers, timeout=timeout)
        if r.status_code == 404:
            return {"state": "missing", "latest": latest,
                    "detail": "실행 커밋이 GitHub에 없습니다 (로컬에서만 만든 커밋)"}
        if r.status_code != 200:
            return {"state": "unknown", "latest": latest,
                    "detail": f"GitHub 비교 실패 (HTTP {r.status_code})"}
        result = classify_compare(r.json() or {})
    except Exception as e:  # noqa: BLE001
        return {"state": "unknown", "latest": latest, "detail": f"GitHub 비교 실패 ({type(e).__name__})"}
    return {"state": result["state"], "latest": latest, "detail": result["detail"]}
