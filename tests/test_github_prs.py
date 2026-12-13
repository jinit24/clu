import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from clu.github_prs import GitHubClient, discover_authored_prs, fetch_pr_record, write_records


PULL_URL = "https://api.github.com/repos/example/project/pulls/7"
ISSUE_URL = "https://api.github.com/repos/example/project/issues/7"


class SearchClient:
    def get(self, path, params=None):
        query = params["q"]
        if "created:2025-01-01..2025-01-02" in query:
            return {"total_count": 1001, "incomplete_results": False, "items": []}
        day = "2025-01-01" if "created:2025-01-01..2025-01-01" in query else "2025-01-02"
        page = params["page"]
        return {
            "total_count": 1,
            "incomplete_results": False,
            "items": [{"id": day, "pull_request": {"url": PULL_URL}}] if page == 1 else [],
        }


class RecordClient:
    def __init__(self):
        self.calls = []

    def get(self, path, params=None):
        self.calls.append(path)
        if path == PULL_URL:
            return {"number": 7, "title": "Improve cache", "body": "Why this change", "user": {"login": "jinit24"}}
        if path.endswith("/commits/abc"):
            return {"sha": "abc", "files": [{"filename": "cache.py", "patch": "@@ -1 +1 @@"}]}
        raise AssertionError(path)

    def get_all(self, path):
        self.calls.append(path)
        values = {
            PULL_URL + "/reviews": [{"body": "Please add invalidation", "state": "CHANGES_REQUESTED"}],
            PULL_URL + "/comments": [{"body": "This can go stale", "diff_hunk": "@@ -1 +1 @@"}],
            ISSUE_URL + "/comments": [{"body": "I'll update it"}],
            ISSUE_URL + "/timeline": [{"event": "reviewed"}],
            PULL_URL + "/commits": [{"sha": "abc", "url": "https://api.github.com/repos/example/project/commits/abc"}],
            PULL_URL + "/files": [{"filename": "cache.py", "patch": "@@ -1 +1 @@"}],
        }
        if path not in values:
            raise AssertionError(path)
        return values[path]


class GitHubPRFetcherTest(unittest.TestCase):
    def test_client_rejects_plain_http_before_sending_a_token(self):
        with self.assertRaises(ValueError):
            GitHubClient("http://github.example/api/v3", token="secret")

    def test_discovery_splits_date_window_when_search_exceeds_github_limit(self):
        items = discover_authored_prs(SearchClient(), "jinit24", date(2025, 1, 1), date(2025, 1, 2))
        self.assertEqual([item["id"] for item in items], ["2025-01-01", "2025-01-02"])

    def test_record_keeps_pr_context_discussion_and_commit_diffs(self):
        item = {"repository_url": "https://api.github.com/repos/example/project", "number": 7, "pull_request": {"url": PULL_URL}}
        record = fetch_pr_record(RecordClient(), item, "2026-10-15T00:00:00Z")
        self.assertEqual(record["pull"]["body"], "Why this change")
        self.assertEqual(record["reviews"][0]["state"], "CHANGES_REQUESTED")
        self.assertEqual(record["review_comments"][0]["diff_hunk"], "@@ -1 +1 @@")
        self.assertEqual(record["issue_comments"][0]["body"], "I'll update it")
        self.assertEqual(record["timeline"][0]["event"], "reviewed")
        self.assertEqual(record["commit_details"][0]["files"][0]["filename"], "cache.py")
        self.assertEqual(record["files"][0]["filename"], "cache.py")

    def test_export_resumes_without_refetching_complete_records(self):
        item = {"repository_url": "https://api.github.com/repos/example/project", "number": 7, "pull_request": {"url": PULL_URL}}
        client = RecordClient()
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            first = write_records(client, [item], out)
            calls_after_first = list(client.calls)
            second = write_records(client, [item], out)
            saved = json.loads((out / "example" / "project" / "7.json").read_text())
            self.assertEqual(first, {"written": 1, "skipped": 0})
            self.assertEqual(second, {"written": 0, "skipped": 1})
            self.assertEqual(client.calls, calls_after_first)
            self.assertEqual(saved["pull"]["number"], 7)


if __name__ == "__main__":
    unittest.main()
