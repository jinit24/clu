"""Download authored GitHub pull requests and their decision context.

Run with ``PYTHONPATH=src python3 -m clu.github_prs --help``.
"""

import argparse
import json
import os
import re
import sys
import tempfile
import time
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen


class GitHubClient:
    def __init__(self, api_url, token=None):
        parsed = urlsplit(api_url)
        if parsed.scheme != "https" or not parsed.netloc or parsed.query or parsed.fragment:
            raise ValueError("--api-url must be an HTTPS API root")
        self.api_url = api_url.rstrip("/")
        self.token = token

    def _url(self, path, params=None):
        if path.startswith("https://"):
            url = path
            base = urlsplit(self.api_url)
            target = urlsplit(url)
            if target.netloc != base.netloc or not target.path.startswith(base.path.rstrip("/") + "/"):
                raise ValueError("GitHub API returned a URL outside the configured API host")
        else:
            url = self.api_url + "/" + path.lstrip("/")
        if params:
            url += ("&" if "?" in url else "?") + urlencode(params)
        return url

    def _request(self, path, params=None):
        url = self._url(path, params)
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "clu-github-pr-fetcher",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        request = Request(url, headers=headers)
        for attempt in range(4):
            try:
                with urlopen(request, timeout=30) as response:
                    return json.load(response), response.headers
            except HTTPError as error:
                retry_after = error.headers.get("Retry-After")
                if error.code in (429, 502, 503, 504) and attempt < 3:
                    time.sleep(min(int(retry_after) if retry_after and retry_after.isdigit() else 2 ** attempt, 30))
                    continue
                if error.code == 403 and error.headers.get("X-RateLimit-Remaining") == "0":
                    raise RuntimeError("GitHub API rate limit reached; rerun later or set GITHUB_TOKEN") from error
                raise RuntimeError("GitHub API returned HTTP {} for {}".format(error.code, url)) from error
            except URLError as error:
                raise RuntimeError("Could not reach GitHub API: {}".format(error.reason)) from error
        raise RuntimeError("GitHub API request failed after retries")

    def get(self, path, params=None):
        return self._request(path, params)[0]

    def get_all(self, path):
        results = []
        next_url = self._url(path, {"per_page": 100})
        while next_url:
            page, headers = self._request(next_url)
            if not isinstance(page, list):
                raise RuntimeError("Expected a list from {}".format(next_url))
            results.extend(page)
            next_url = None
            for link in headers.get("Link", "").split(","):
                match = re.match(r'\s*<([^>]+)>;\s*rel="next"', link)
                if match:
                    next_url = match.group(1)
                    break
        return results


def discover_authored_prs(client, login, start, end):
    """Search authored PRs, splitting date windows to avoid GitHub's 1,000 result cap."""
    if start > end:
        raise ValueError("start date must be on or before end date")
    query = "is:pr author:{} created:{}..{}".format(login, start.isoformat(), end.isoformat())
    params = {"q": query, "per_page": 100, "page": 1, "sort": "created", "order": "asc"}
    first = client.get("search/issues", params)
    if first.get("incomplete_results"):
        raise RuntimeError("GitHub returned incomplete search results for " + query)
    count = first["total_count"]
    if count > 1000:
        if start == end:
            raise RuntimeError("More than 1,000 PRs on {}; narrow the search".format(start))
        middle = start + (end - start) // 2
        return discover_authored_prs(client, login, start, middle) + discover_authored_prs(
            client, login, middle.fromordinal(middle.toordinal() + 1), end
        )
    items = list(first["items"])
    for page in range(2, (count + 99) // 100 + 1):
        params["page"] = page
        result = client.get("search/issues", params)
        if result.get("incomplete_results"):
            raise RuntimeError("GitHub returned incomplete search results for " + query)
        items.extend(result["items"])
    if len(items) != count:
        raise RuntimeError("Expected {} PRs for {}, received {}".format(count, query, len(items)))
    return items


def fetch_pr_record(client, item, fetched_at=None):
    pull_url = item["pull_request"]["url"]
    issue_url = item["repository_url"] + "/issues/" + str(item["number"])
    commits = client.get_all(pull_url + "/commits")
    return {
        "fetched_at": fetched_at or datetime.now(timezone.utc).isoformat(),
        "search_item": item,
        "pull": client.get(pull_url),
        "reviews": client.get_all(pull_url + "/reviews"),
        "review_comments": client.get_all(pull_url + "/comments"),
        "issue_comments": client.get_all(issue_url + "/comments"),
        "timeline": client.get_all(issue_url + "/timeline"),
        "commits": commits,
        "commit_details": [client.get(commit["url"]) for commit in commits],
        "files": client.get_all(pull_url + "/files"),
    }


def _destination(out_dir, item):
    parts = urlsplit(item["repository_url"]).path.split("/")
    index = parts.index("repos")
    owner, repo = parts[index + 1:index + 3]
    if not all(re.fullmatch(r"[A-Za-z0-9_.-]+", part) for part in (owner, repo)):
        raise ValueError("Unexpected repository name in search result")
    return out_dir / owner / repo / (str(int(item["number"])) + ".json")


def write_records(client, items, out_dir, refresh=False):
    out_dir = Path(out_dir)
    summary = {"written": 0, "skipped": 0}
    for item in items:
        destination = _destination(out_dir, item)
        if destination.exists() and not refresh:
            summary["skipped"] += 1
            continue
        destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        record = fetch_pr_record(client, item)
        temp_path = None
        try:
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=destination.parent, delete=False) as temp:
                temp_path = Path(temp.name)
                json.dump(record, temp, ensure_ascii=False, indent=2)
                temp.write("\n")
            os.replace(temp_path, destination)
        finally:
            if temp_path and temp_path.exists():
                temp_path.unlink()
        summary["written"] += 1
        print(destination)
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--login", required=True, help="GitHub login whose authored PRs to fetch")
    parser.add_argument("--out", required=True, type=Path, help="Directory for one JSON file per PR")
    parser.add_argument("--api-url", default="https://api.github.com", help="GitHub REST API root")
    parser.add_argument("--token-env", default="GITHUB_TOKEN", help="Environment variable containing the API token")
    parser.add_argument("--start", type=date.fromisoformat, default=date(2008, 1, 1))
    parser.add_argument("--end", type=date.fromisoformat, default=date.today())
    parser.add_argument("--max-prs", type=int, help="Fetch only the first N PRs")
    parser.add_argument("--refresh", action="store_true", help="Refetch PRs already saved")
    args = parser.parse_args(argv)
    if args.max_prs is not None and args.max_prs < 1:
        parser.error("--max-prs must be positive")
    try:
        client = GitHubClient(args.api_url, os.environ.get(args.token_env))
        items = discover_authored_prs(client, args.login, args.start, args.end)
        if args.max_prs:
            items = items[:args.max_prs]
        summary = write_records(client, items, args.out, refresh=args.refresh)
    except (ValueError, RuntimeError, KeyError) as error:
        print("error: {}".format(error), file=sys.stderr)
        return 1
    print("Found {} PRs; wrote {}, skipped {}".format(len(items), summary["written"], summary["skipped"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
