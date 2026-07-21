"""Repo-investigation tools, backed by the GitHub API (PyGithub).

These are the capabilities every agent gets. They are framework-neutral: each
adapter wraps these plain methods as its framework's tool type. Crucially, the
last two — commit history and commit diff — are NOT part of any framework's
built-in GitHub toolkit; they are custom tools implemented here. The agent must
DECIDE to reach for them based on what the issue says (e.g. "was fast last
week" → go look at commit history).

Every method returns a plain string so it drops straight into an LLM tool
result. Outputs are truncated to keep token usage (and cost) low — the git
layer does the heavy lifting; the model only reasons over small slices.
"""
from __future__ import annotations

from functools import cached_property

from github import Github, GithubException

# Keep tool outputs small — this is the main lever on LLM cost.
MAX_FILE_CHARS = 6_000
MAX_SEARCH_FILES = 80
MAX_SEARCH_MATCHES = 40
MAX_DIFF_CHARS = 8_000

_TEXT_EXTENSIONS = (
    ".py", ".js", ".ts", ".tsx", ".jsx", ".go", ".rb", ".java", ".rs",
    ".c", ".h", ".cpp", ".cs", ".php", ".md", ".txt", ".cfg", ".ini",
    ".toml", ".yaml", ".yml", ".json", ".html", ".css", ".sh",
)


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n... [truncated, {len(text) - limit} more chars]"


class RepoTools:
    """Bound to a single repo (``owner/name``); exposes the agent's toolset."""

    def __init__(self, repo_slug: str, client: Github):
        self.repo_slug = repo_slug
        self._gh = client

    @cached_property
    def _repo(self):
        return self._gh.get_repo(self.repo_slug)

    @cached_property
    def _default_branch(self) -> str:
        return self._repo.default_branch

    # -- tool 1: search code ------------------------------------------------
    def search_code(self, query: str) -> str:
        """Search the repo's source for a string and return matching lines.

        Walks the default branch tree and greps text files (case-insensitive).
        This is done client-side rather than via GitHub's code-search index so
        it works reliably even on a freshly pushed repo.
        """
        try:
            tree = self._repo.get_git_tree(self._default_branch, recursive=True)
        except GithubException as e:
            return f"ERROR searching code: {e.data if hasattr(e, 'data') else e}"

        needle = query.lower()
        matches: list[str] = []
        scanned = 0
        for element in tree.tree:
            if element.type != "blob":
                continue
            if not element.path.lower().endswith(_TEXT_EXTENSIONS):
                continue
            if scanned >= MAX_SEARCH_FILES:
                break
            scanned += 1
            try:
                content = self._repo.get_contents(
                    element.path, ref=self._default_branch
                )
                text = content.decoded_content.decode("utf-8", errors="replace")
            except (GithubException, AssertionError, UnicodeError):
                continue
            for lineno, line in enumerate(text.splitlines(), start=1):
                if needle in line.lower():
                    matches.append(f"{element.path}:{lineno}: {line.strip()}")
                    if len(matches) >= MAX_SEARCH_MATCHES:
                        break
            if len(matches) >= MAX_SEARCH_MATCHES:
                break

        if not matches:
            return f"No matches for {query!r} in {scanned} files."
        header = f"{len(matches)} match(es) for {query!r} (scanned {scanned} files):\n"
        return header + "\n".join(matches)

    # -- tool 2: read a file ------------------------------------------------
    def read_file(self, path: str) -> str:
        """Return the contents of a file at the repo's default branch."""
        try:
            content = self._repo.get_contents(path, ref=self._default_branch)
        except GithubException as e:
            return f"ERROR reading {path!r}: {e.data if hasattr(e, 'data') else e}"
        if isinstance(content, list):
            names = ", ".join(c.path for c in content)
            return f"{path!r} is a directory containing: {names}"
        text = content.decoded_content.decode("utf-8", errors="replace")
        return f"# {path}\n" + _truncate(text, MAX_FILE_CHARS)

    # -- tool 3a: list issues ----------------------------------------------
    def list_issues(self, state: str = "all") -> str:
        """List issues (number, state, title). Pull requests are excluded."""
        if state not in ("open", "closed", "all"):
            state = "all"
        try:
            issues = self._repo.get_issues(state=state)
            rows = []
            for issue in issues[:40]:
                if issue.pull_request is not None:
                    continue  # skip PRs, which the API also returns as issues
                rows.append(f"#{issue.number} [{issue.state}] {issue.title}")
        except GithubException as e:
            return f"ERROR listing issues: {e.data if hasattr(e, 'data') else e}"
        if not rows:
            return f"No {state} issues found."
        return "\n".join(rows)

    # -- tool 3b: read a specific issue ------------------------------------
    def read_issue(self, number: int) -> str:
        """Return the title and body of a specific issue by number."""
        try:
            issue = self._repo.get_issue(int(number))
        except GithubException as e:
            return f"ERROR reading issue #{number}: {e.data if hasattr(e, 'data') else e}"
        body = _truncate(issue.body or "(no body)", MAX_FILE_CHARS)
        return f"#{issue.number} [{issue.state}] {issue.title}\n\n{body}"

    # -- tool 4: file commit history (custom tool) -------------------------
    def get_file_commit_history(self, path: str) -> str:
        """List the commits that changed a file: SHA, date, author, message.

        NOT part of the stock GitHub toolkit — a custom tool. This is the one an
        agent should reach for to answer "when did this change / who introduced
        it", e.g. when the issue says the endpoint used to be fast.
        """
        try:
            commits = self._repo.get_commits(path=path)
            rows = []
            for c in commits[:30]:
                sha = c.sha[:10]
                date = c.commit.author.date.date().isoformat()
                author = c.commit.author.name
                msg = c.commit.message.splitlines()[0]
                rows.append(f"{sha}  {date}  {author}: {msg}")
        except GithubException as e:
            return f"ERROR getting history for {path!r}: {e.data if hasattr(e, 'data') else e}"
        if not rows:
            return f"No commit history found for {path!r}."
        return f"Commit history for {path} (newest first):\n" + "\n".join(rows)

    # -- tool 5: commit diff (custom tool) ---------------------------------
    def get_commit_diff(self, sha: str) -> str:
        """Return the diff (changed files + patch) for a specific commit.

        NOT part of the stock GitHub toolkit — a custom tool. Pairs with
        get_file_commit_history: once an agent suspects a commit, it reads the
        diff to confirm what actually changed.
        """
        try:
            commit = self._repo.get_commit(sha.strip())
        except GithubException as e:
            return f"ERROR getting commit {sha!r}: {e.data if hasattr(e, 'data') else e}"
        header = (
            f"commit {commit.sha[:10]}\n"
            f"author: {commit.commit.author.name} "
            f"({commit.commit.author.date.date().isoformat()})\n"
            f"message: {commit.commit.message.splitlines()[0]}\n"
        )
        parts = [header]
        for f in commit.files:
            parts.append(
                f"\n--- {f.filename}  (+{f.additions} -{f.deletions}) ---\n"
                + (f.patch or "(no textual patch)")
            )
        return _truncate("\n".join(parts), MAX_DIFF_CHARS)
