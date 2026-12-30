import os
import tempfile
import unittest
from unittest import mock

from src.core import build_info
from src.core.build_info import (
    check_against_github, classify_compare, read_git_commit, read_github_repo,
    read_runtime_info, write_runtime_info)

SHA_A = "a" * 40
SHA_B = "b" * 40


def _make_git(d, head="ref: refs/heads/main\n", ref_sha=None, packed=None, remote=None):
    g = os.path.join(d, ".git")
    os.makedirs(os.path.join(g, "refs", "heads"))
    with open(os.path.join(g, "HEAD"), "w") as f:
        f.write(head)
    if ref_sha:
        with open(os.path.join(g, "refs", "heads", "main"), "w") as f:
            f.write(ref_sha + "\n")
    if packed:
        with open(os.path.join(g, "packed-refs"), "w") as f:
            f.write("# pack-refs with: peeled\n" + packed)
    if remote:
        with open(os.path.join(g, "config"), "w") as f:
            f.write(f'[core]\n\tbare = false\n[remote "origin"]\n\turl = {remote}\n')


class ReadCommitTest(unittest.TestCase):
    def test_loose_ref(self):
        with tempfile.TemporaryDirectory() as d:
            _make_git(d, ref_sha=SHA_A)
            self.assertEqual(read_git_commit(d), SHA_A)

    def test_packed_ref(self):
        with tempfile.TemporaryDirectory() as d:
            _make_git(d, packed=f"{SHA_B} refs/heads/main\n")
            self.assertEqual(read_git_commit(d), SHA_B)

    def test_detached_head(self):
        with tempfile.TemporaryDirectory() as d:
            _make_git(d, head=SHA_A + "\n")
            self.assertEqual(read_git_commit(d), SHA_A)

    def test_no_git_uses_env(self):
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.dict(os.environ, {"APP_GIT_COMMIT": SHA_B}):
                self.assertEqual(read_git_commit(d), SHA_B)
            with mock.patch.dict(os.environ, {"APP_GIT_COMMIT": ""}):
                self.assertIsNone(read_git_commit(d))

    def test_repo_from_remote(self):
        with tempfile.TemporaryDirectory() as d:
            _make_git(d, ref_sha=SHA_A, remote="https://github.com/someone/some-repo.git")
            with mock.patch.dict(os.environ, {"GITHUB_REPO": ""}):
                self.assertEqual(read_github_repo(d), "someone/some-repo")

    def test_runtime_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "data", "bot_runtime.json")
            write_runtime_info(p, SHA_A, "real")
            self.assertEqual(read_runtime_info(p)["commit"], SHA_A)
            self.assertIsNone(read_runtime_info(os.path.join(d, "missing.json")))


class ClassifyTest(unittest.TestCase):
    def test_identical(self):
        self.assertEqual(classify_compare({"status": "identical"})["state"], "ok")

    def test_only_data_commits_ahead_is_ok(self):
        cmp = {"status": "ahead", "ahead_by": 3, "commits": [{}, {}, {}],
               "files": [{"filename": "docs/data/market_regime.json"}]}
        self.assertEqual(classify_compare(cmp)["state"], "ok")

    def test_code_commit_ahead_is_outdated(self):
        cmp = {"status": "ahead", "ahead_by": 2, "commits": [{}, {}],
               "files": [{"filename": "docs/data/market_regime.json"},
                         {"filename": "src/monitor/dashboard.py"}]}
        self.assertEqual(classify_compare(cmp)["state"], "outdated")

    def test_diverged(self):
        self.assertEqual(classify_compare({"status": "diverged"})["state"], "diverged")


def _resp(code, payload=None):
    r = mock.Mock()
    r.status_code = code
    r.json.return_value = payload or {}
    return r


class GithubCheckTest(unittest.TestCase):
    def test_same_as_latest(self):
        with mock.patch.object(build_info.requests, "get", return_value=_resp(200, {"sha": SHA_A})):
            self.assertEqual(check_against_github(SHA_A, "o/r")["state"], "ok")

    def test_network_error_is_unknown_not_exception(self):
        with mock.patch.object(build_info.requests, "get", side_effect=OSError("down")):
            res = check_against_github(SHA_A, "o/r")
        self.assertEqual(res["state"], "unknown")

    def test_commit_missing_on_github(self):
        with mock.patch.object(build_info.requests, "get",
                               side_effect=[_resp(200, {"sha": SHA_B}), _resp(404)]):
            res = check_against_github(SHA_A, "o/r")
        self.assertEqual(res["state"], "missing")
        self.assertEqual(res["latest"], SHA_B)

    def test_rate_limited_is_unknown(self):
        with mock.patch.object(build_info.requests, "get", return_value=_resp(403)):
            self.assertEqual(check_against_github(SHA_A, "o/r")["state"], "unknown")


if __name__ == "__main__":
    unittest.main()
