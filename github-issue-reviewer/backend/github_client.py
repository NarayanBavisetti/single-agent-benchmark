"""GitHub access: parse an issue URL and fetch the issue + repo via the API.

Uses PyGithub. Authentication comes from the ``GITHUB_ACCESS_TOKEN`` env var if
present (recommended — raises rate limits and is required for private repos);
otherwise it falls back to anonymous access, which works for public repos at a
low rate limit.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass

from github import Auth, Github

_ISSUE_URL_RE = re.compile(
    r"github\.com/(?P<owner>[^/\s]+)/(?P<repo>[^/\s]+)/issues/(?P<number>\d+)",
    re.IGNORECASE,
)


@dataclass
class IssueRef:
    owner: str
    repo: str
    number: int

    @property
    def slug(self) -> str:
        return f"{self.owner}/{self.repo}"


@dataclass
class FetchedIssue:
    ref: IssueRef
    title: str
    body: str
    state: str
    url: str

    @property
    def issue_text(self) -> str:
        """Title + body, the text handed to the agents."""
        return f"{self.title}\n\n{self.body}".strip()


def parse_issue_url(url: str) -> IssueRef:
    """Parse a GitHub issue URL into owner/repo/number.

    Accepts full URLs like
    ``https://github.com/owner/repo/issues/42`` (with or without scheme).
    """
    m = _ISSUE_URL_RE.search(url.strip())
    if not m:
        raise ValueError(
            f"Not a valid GitHub issue URL: {url!r}. "
            f"Expected something like https://github.com/owner/repo/issues/123"
        )
    return IssueRef(
        owner=m.group("owner"),
        repo=m.group("repo"),
        number=int(m.group("number")),
    )


def make_client() -> Github:
    """Build a PyGithub client, authenticated if a token is available."""
    token = os.environ.get("GITHUB_ACCESS_TOKEN")
    if token:
        return Github(auth=Auth.Token(token))
    return Github()  # anonymous; fine for public repos, low rate limit


def fetch_issue(url: str, client: Github | None = None) -> FetchedIssue:
    """Fetch the issue body + repo name for a given issue URL."""
    ref = parse_issue_url(url)
    gh = client or make_client()
    repo = gh.get_repo(ref.slug)
    issue = repo.get_issue(ref.number)
    return FetchedIssue(
        ref=ref,
        title=issue.title or "",
        body=issue.body or "",
        state=issue.state or "open",
        url=issue.html_url,
    )
