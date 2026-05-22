"""Tests for inline review comments feature."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from cicaddy_github.github_integration.agents import GitHubPRAgent
from cicaddy_github.github_integration.analyzer import GitHubAnalyzer

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def mock_github():
    """Create a mock GitHub API."""
    with patch("cicaddy_github.github_integration.analyzer.Github") as mock_gh_cls:
        mock_gh = MagicMock()
        mock_repo = MagicMock()
        mock_gh.get_repo.return_value = mock_repo
        mock_gh_cls.return_value = mock_gh
        yield mock_gh, mock_repo


@pytest.fixture
def analyzer(mock_github):
    """Create an analyzer with mocked GitHub API."""
    return GitHubAnalyzer(
        token="test-token",
        repository="owner/repo",
        working_dir="/tmp/test-repo",
    )


def _make_pr_agent(
    *,
    inline_review_comments=False,
    submit_review=False,
    post_pr_comment=False,
    pr_number="42",
):
    """Create a GitHubPRAgent with controlled settings."""
    agent = GitHubPRAgent.__new__(GitHubPRAgent)
    agent.pr_number = pr_number
    agent.leak_detector = MagicMock()
    agent.leak_detector.sanitize_text = lambda x: x

    settings = MagicMock()
    settings.inline_review_comments = inline_review_comments
    settings.submit_review = submit_review
    settings.post_pr_comment = post_pr_comment
    agent.settings = settings

    return agent


def _make_mock_file(filename, patch_text):
    """Create a mock PullRequestFile with filename and patch."""
    f = MagicMock()
    f.filename = filename
    f.patch = patch_text
    return f


# ---------------------------------------------------------------------------
# GitHubAnalyzer: get_pr_changed_files
# ---------------------------------------------------------------------------


class TestGetPRChangedFiles:
    """Test get_pr_changed_files method."""

    @pytest.mark.asyncio
    async def test_returns_file_list(self, analyzer, mock_github):
        """Returns list of PR files."""
        _, mock_repo = mock_github
        mock_pr = MagicMock()
        file1 = _make_mock_file("src/main.py", "@@ -1,3 +1,4 @@\n+new line")
        file2 = _make_mock_file("README.md", "@@ -1,2 +1,3 @@\n+doc update")
        mock_pr.get_files.return_value = [file1, file2]
        mock_repo.get_pull.return_value = mock_pr

        result = await analyzer.get_pr_changed_files(42)

        assert len(result) == 2
        assert result[0].filename == "src/main.py"
        assert result[1].filename == "README.md"

    @pytest.mark.asyncio
    async def test_empty_pr(self, analyzer, mock_github):
        """Returns empty list for PR with no files."""
        _, mock_repo = mock_github
        mock_pr = MagicMock()
        mock_pr.get_files.return_value = []
        mock_repo.get_pull.return_value = mock_pr

        result = await analyzer.get_pr_changed_files(42)

        assert result == []


# ---------------------------------------------------------------------------
# GitHubAnalyzer: _is_line_in_diff_range
# ---------------------------------------------------------------------------


class TestIsLineInDiffRange:
    """Test _is_line_in_diff_range static method."""

    def test_line_inside_single_hunk(self):
        """Line within a single hunk returns True."""
        patch = "@@ -10,5 +10,6 @@\n context\n+added\n context"
        assert GitHubAnalyzer._is_line_in_diff_range(patch, 10) is True
        assert GitHubAnalyzer._is_line_in_diff_range(patch, 15) is True

    def test_line_outside_hunk(self):
        """Line outside hunk range returns False."""
        patch = "@@ -10,5 +10,6 @@\n context\n+added"
        assert GitHubAnalyzer._is_line_in_diff_range(patch, 1) is False
        assert GitHubAnalyzer._is_line_in_diff_range(patch, 17) is False

    def test_multiple_hunks(self):
        """Line in second hunk returns True."""
        patch = "@@ -1,3 +1,4 @@\n context\n+added\n@@ -50,4 +51,5 @@\n context\n+added"
        # First hunk: lines 1-4
        assert GitHubAnalyzer._is_line_in_diff_range(patch, 2) is True
        # Second hunk: lines 51-55
        assert GitHubAnalyzer._is_line_in_diff_range(patch, 53) is True
        # Between hunks
        assert GitHubAnalyzer._is_line_in_diff_range(patch, 30) is False

    def test_single_line_hunk(self):
        """Single-line hunk (no count) works correctly."""
        # When count is omitted, it defaults to 1
        patch = "@@ -5 +5 @@\n-old\n+new"
        assert GitHubAnalyzer._is_line_in_diff_range(patch, 5) is True
        assert GitHubAnalyzer._is_line_in_diff_range(patch, 6) is False

    def test_none_patch_returns_false(self):
        """None patch returns False."""
        assert GitHubAnalyzer._is_line_in_diff_range(None, 10) is False

    def test_empty_patch_returns_false(self):
        """Empty patch string returns False."""
        assert GitHubAnalyzer._is_line_in_diff_range("", 10) is False

    def test_hunk_boundary_start(self):
        """Line at exact start of hunk is included."""
        patch = "@@ -20,3 +20,4 @@\n context"
        assert GitHubAnalyzer._is_line_in_diff_range(patch, 20) is True

    def test_hunk_boundary_end(self):
        """Line at exact end of hunk is included."""
        patch = "@@ -20,3 +20,4 @@\n context"
        # End = 20 + 4 - 1 = 23
        assert GitHubAnalyzer._is_line_in_diff_range(patch, 23) is True
        assert GitHubAnalyzer._is_line_in_diff_range(patch, 24) is False

    def test_zero_count_hunk(self):
        """Hunk with 0 new lines (pure deletion) returns False for any line."""
        patch = "@@ -10,3 +10,0 @@\n-deleted line 1\n-deleted line 2\n-deleted line 3"
        assert GitHubAnalyzer._is_line_in_diff_range(patch, 10) is False

    def test_string_line_number(self):
        """String line number is coerced to int."""
        patch = "@@ -1,3 +1,5 @@\n context"
        assert GitHubAnalyzer._is_line_in_diff_range(patch, "3") is True
        assert GitHubAnalyzer._is_line_in_diff_range(patch, "6") is False

    def test_invalid_line_type(self):
        """Non-numeric line type returns False."""
        patch = "@@ -1,3 +1,5 @@\n context"
        assert GitHubAnalyzer._is_line_in_diff_range(patch, "abc") is False
        assert GitHubAnalyzer._is_line_in_diff_range(patch, None) is False

    def test_hunk_with_extra_header_text(self):
        """Hunk header with function context text is parsed correctly."""
        patch = "@@ -10,5 +10,6 @@ def my_function():\n context\n+added"
        assert GitHubAnalyzer._is_line_in_diff_range(patch, 12) is True


# ---------------------------------------------------------------------------
# GitHubAnalyzer: submit_review_with_comments
# ---------------------------------------------------------------------------


class TestSubmitReviewWithComments:
    """Test submit_review_with_comments method."""

    @pytest.mark.asyncio
    async def test_submits_comment_review_with_inline_comments(self, analyzer, mock_github):
        """Submits a COMMENT review with inline comments."""
        _, mock_repo = mock_github
        mock_pr = MagicMock()
        mock_repo.get_pull.return_value = mock_pr

        comments = [
            {"path": "src/main.py", "body": "Issue here", "line": 10},
            {"path": "src/utils.py", "body": "Fix this", "line": 25},
        ]
        await analyzer.submit_review_with_comments(42, "Review summary", comments)

        mock_pr.create_review.assert_called_once_with(
            body="Review summary", event="COMMENT", comments=comments
        )

    @pytest.mark.asyncio
    async def test_submits_approve_review_with_comments(self, analyzer, mock_github):
        """Submits an APPROVE review with inline comments."""
        _, mock_repo = mock_github
        mock_pr = MagicMock()
        mock_repo.get_pull.return_value = mock_pr

        comments = [{"path": "src/main.py", "body": "Nice!", "line": 5}]
        await analyzer.submit_review_with_comments(42, "Looks good", comments, event="APPROVE")

        mock_pr.create_review.assert_called_once_with(
            body="Looks good", event="APPROVE", comments=comments
        )

    @pytest.mark.asyncio
    async def test_submits_request_changes_with_comments(self, analyzer, mock_github):
        """Submits a REQUEST_CHANGES review with inline comments."""
        _, mock_repo = mock_github
        mock_pr = MagicMock()
        mock_repo.get_pull.return_value = mock_pr

        comments = [{"path": "src/main.py", "body": "Bug", "line": 15}]
        await analyzer.submit_review_with_comments(
            42, "Please fix", comments, event="REQUEST_CHANGES"
        )

        mock_pr.create_review.assert_called_once_with(
            body="Please fix", event="REQUEST_CHANGES", comments=comments
        )

    @pytest.mark.asyncio
    async def test_rejects_invalid_event(self, analyzer):
        """Invalid review event raises ValueError."""
        with pytest.raises(ValueError, match="Invalid review event"):
            await analyzer.submit_review_with_comments(42, "body", [], event="INVALID")

    @pytest.mark.asyncio
    async def test_submits_with_multi_line_comment(self, analyzer, mock_github):
        """Comments with start_line for multi-line ranges."""
        _, mock_repo = mock_github
        mock_pr = MagicMock()
        mock_repo.get_pull.return_value = mock_pr

        comments = [
            {"path": "src/main.py", "body": "Refactor this block", "line": 20, "start_line": 15},
        ]
        await analyzer.submit_review_with_comments(42, "Review", comments)

        mock_pr.create_review.assert_called_once_with(
            body="Review", event="COMMENT", comments=comments
        )

    @pytest.mark.asyncio
    async def test_empty_comments_list(self, analyzer, mock_github):
        """Empty comments list still submits review."""
        _, mock_repo = mock_github
        mock_pr = MagicMock()
        mock_repo.get_pull.return_value = mock_pr

        await analyzer.submit_review_with_comments(42, "No inline findings", [])

        mock_pr.create_review.assert_called_once_with(
            body="No inline findings", event="COMMENT", comments=[]
        )


# ---------------------------------------------------------------------------
# GitHubPRAgent: _format_inline_comment
# ---------------------------------------------------------------------------


class TestFormatInlineComment:
    """Test _format_inline_comment static method."""

    def test_critical_severity(self):
        finding = {"severity": "critical", "message": "SQL injection risk"}
        result = GitHubPRAgent._format_inline_comment(finding)
        assert result.startswith("\U0001f534 **CRITICAL**:")
        assert "SQL injection risk" in result

    def test_major_severity(self):
        finding = {"severity": "major", "message": "Missing null check"}
        result = GitHubPRAgent._format_inline_comment(finding)
        assert result.startswith("\U0001f7e0 **MAJOR**:")
        assert "Missing null check" in result

    def test_minor_severity(self):
        finding = {"severity": "minor", "message": "Could simplify"}
        result = GitHubPRAgent._format_inline_comment(finding)
        assert result.startswith("\U0001f7e1 **MINOR**:")

    def test_nit_severity(self):
        finding = {"severity": "nit", "message": "Naming suggestion"}
        result = GitHubPRAgent._format_inline_comment(finding)
        assert result.startswith("\U0001f535 **NIT**:")

    def test_unknown_severity(self):
        finding = {"severity": "info", "message": "Note"}
        result = GitHubPRAgent._format_inline_comment(finding)
        assert "ℹ️ **INFO**:" in result

    def test_missing_severity(self):
        finding = {"message": "Generic finding"}
        result = GitHubPRAgent._format_inline_comment(finding)
        assert "ℹ️ **INFO**:" in result
        assert "Generic finding" in result

    def test_with_suggestion(self):
        finding = {
            "severity": "major",
            "message": "Bug here",
            "suggestion": "Use try-except",
        }
        result = GitHubPRAgent._format_inline_comment(finding)
        assert "**Suggestion**: Use try-except" in result

    def test_missing_message_key(self):
        """Finding with missing message uses fallback."""
        finding = {"severity": "major"}
        result = GitHubPRAgent._format_inline_comment(finding)
        assert "No description provided" in result

    def test_without_suggestion(self):
        finding = {"severity": "minor", "message": "Style issue"}
        result = GitHubPRAgent._format_inline_comment(finding)
        assert "Suggestion" not in result

    def test_with_agent_source(self):
        finding = {
            "severity": "minor",
            "message": "Note",
            "agent_source": "security-reviewer",
        }
        result = GitHubPRAgent._format_inline_comment(finding)
        assert "<sub>Source: security-reviewer</sub>" in result

    def test_without_agent_source(self):
        finding = {"severity": "nit", "message": "Style"}
        result = GitHubPRAgent._format_inline_comment(finding)
        assert "Source:" not in result

    def test_full_finding(self):
        """Full finding with all optional fields."""
        finding = {
            "severity": "critical",
            "message": "XSS vulnerability",
            "suggestion": "Sanitize user input",
            "agent_source": "security-reviewer",
        }
        result = GitHubPRAgent._format_inline_comment(finding)
        assert "\U0001f534 **CRITICAL**: XSS vulnerability" in result
        assert "**Suggestion**: Sanitize user input" in result
        assert "<sub>Source: security-reviewer</sub>" in result


# ---------------------------------------------------------------------------
# GitHubPRAgent: _post_inline_review
# ---------------------------------------------------------------------------


class TestPostInlineReview:
    """Test _post_inline_review method."""

    @pytest.mark.asyncio
    async def test_posts_inline_comments_for_valid_findings(self):
        """Findings with lines in diff range are posted as inline comments."""
        agent = _make_pr_agent(inline_review_comments=True)
        agent.platform_analyzer = MagicMock()

        # Mock get_pr_changed_files
        file1 = _make_mock_file("src/main.py", "@@ -1,5 +1,6 @@\n context\n+added")
        agent.platform_analyzer.get_pr_changed_files = AsyncMock(return_value=[file1])
        agent.platform_analyzer.submit_review_with_comments = AsyncMock()

        findings = [
            {"file": "src/main.py", "line": 3, "severity": "major", "message": "Bug here"},
        ]
        analysis_result = {"ai_analysis": "Review body text"}

        await agent._post_inline_review(analysis_result, findings)

        agent.platform_analyzer.submit_review_with_comments.assert_called_once()
        call_args = agent.platform_analyzer.submit_review_with_comments.call_args
        assert call_args[1]["pr_number"] == 42
        comments = call_args[1]["comments"]
        assert len(comments) == 1
        assert comments[0]["path"] == "src/main.py"
        assert comments[0]["line"] == 3

    @pytest.mark.asyncio
    async def test_skips_findings_outside_diff_range(self):
        """Findings with lines outside diff range are skipped."""
        agent = _make_pr_agent(inline_review_comments=True)
        agent.platform_analyzer = MagicMock()

        file1 = _make_mock_file("src/main.py", "@@ -1,3 +1,4 @@\n context")
        agent.platform_analyzer.get_pr_changed_files = AsyncMock(return_value=[file1])
        agent.platform_analyzer.submit_review_with_comments = AsyncMock()

        findings = [
            {"file": "src/main.py", "line": 100, "severity": "minor", "message": "Too far"},
        ]
        analysis_result = {"ai_analysis": "Review body"}

        await agent._post_inline_review(analysis_result, findings)

        # No findings survived diff validation — submission is skipped entirely
        agent.platform_analyzer.submit_review_with_comments.assert_not_called()

    @pytest.mark.asyncio
    async def test_skips_findings_for_unknown_files(self):
        """Findings for files not in the PR are skipped."""
        agent = _make_pr_agent(inline_review_comments=True)
        agent.platform_analyzer = MagicMock()

        file1 = _make_mock_file("src/main.py", "@@ -1,3 +1,4 @@\n context")
        agent.platform_analyzer.get_pr_changed_files = AsyncMock(return_value=[file1])
        agent.platform_analyzer.submit_review_with_comments = AsyncMock()

        findings = [
            {"file": "src/other.py", "line": 5, "severity": "minor", "message": "Not in PR"},
        ]
        analysis_result = {"ai_analysis": "Review"}

        await agent._post_inline_review(analysis_result, findings)

        # No findings survived diff validation — submission is skipped entirely
        agent.platform_analyzer.submit_review_with_comments.assert_not_called()

    @pytest.mark.asyncio
    async def test_batch_submission_single_api_call(self):
        """All inline comments are submitted in a single API call."""
        agent = _make_pr_agent(inline_review_comments=True)
        agent.platform_analyzer = MagicMock()

        file1 = _make_mock_file("src/main.py", "@@ -1,10 +1,12 @@\n context")
        file2 = _make_mock_file("src/utils.py", "@@ -1,10 +1,12 @@\n context")
        agent.platform_analyzer.get_pr_changed_files = AsyncMock(return_value=[file1, file2])
        agent.platform_analyzer.submit_review_with_comments = AsyncMock()

        findings = [
            {"file": "src/main.py", "line": 3, "severity": "major", "message": "Bug 1"},
            {"file": "src/main.py", "line": 8, "severity": "minor", "message": "Style"},
            {"file": "src/utils.py", "line": 5, "severity": "nit", "message": "Naming"},
        ]
        analysis_result = {"ai_analysis": "Review body"}

        await agent._post_inline_review(analysis_result, findings)

        # Only one API call with all comments
        assert agent.platform_analyzer.submit_review_with_comments.call_count == 1
        comments = agent.platform_analyzer.submit_review_with_comments.call_args[1]["comments"]
        assert len(comments) == 3

    @pytest.mark.asyncio
    async def test_multi_line_finding_includes_start_line(self):
        """Finding with start_line != line includes start_line in comment."""
        agent = _make_pr_agent(inline_review_comments=True)
        agent.platform_analyzer = MagicMock()

        file1 = _make_mock_file("src/main.py", "@@ -1,20 +1,22 @@\n context")
        agent.platform_analyzer.get_pr_changed_files = AsyncMock(return_value=[file1])
        agent.platform_analyzer.submit_review_with_comments = AsyncMock()

        findings = [
            {
                "file": "src/main.py",
                "line": 15,
                "start_line": 10,
                "severity": "major",
                "message": "Refactor this block",
            },
        ]
        analysis_result = {"ai_analysis": "Review body"}

        await agent._post_inline_review(analysis_result, findings)

        comments = agent.platform_analyzer.submit_review_with_comments.call_args[1]["comments"]
        assert len(comments) == 1
        assert comments[0]["start_line"] == 10
        assert comments[0]["line"] == 15

    @pytest.mark.asyncio
    async def test_same_start_and_end_line_no_start_line_key(self):
        """Finding where start_line == line does not include start_line."""
        agent = _make_pr_agent(inline_review_comments=True)
        agent.platform_analyzer = MagicMock()

        file1 = _make_mock_file("src/main.py", "@@ -1,20 +1,22 @@\n context")
        agent.platform_analyzer.get_pr_changed_files = AsyncMock(return_value=[file1])
        agent.platform_analyzer.submit_review_with_comments = AsyncMock()

        findings = [
            {
                "file": "src/main.py",
                "line": 10,
                "start_line": 10,
                "severity": "minor",
                "message": "Single line",
            },
        ]
        analysis_result = {"ai_analysis": "Review body"}

        await agent._post_inline_review(analysis_result, findings)

        comments = agent.platform_analyzer.submit_review_with_comments.call_args[1]["comments"]
        assert len(comments) == 1
        assert "start_line" not in comments[0]

    @pytest.mark.asyncio
    async def test_uses_verdict_when_submit_review_enabled(self):
        """When submit_review is enabled, verdict is used as event."""
        agent = _make_pr_agent(inline_review_comments=True, submit_review=True)
        agent.platform_analyzer = MagicMock()

        file1 = _make_mock_file("src/main.py", "@@ -1,10 +1,12 @@\n context")
        agent.platform_analyzer.get_pr_changed_files = AsyncMock(return_value=[file1])
        agent.platform_analyzer.submit_review_with_comments = AsyncMock()

        findings = [
            {"file": "src/main.py", "line": 3, "severity": "major", "message": "Bug"},
        ]
        analysis_result = {
            "ai_analysis": "Found issues.\n<!-- VERDICT: REQUEST_CHANGES -->",
        }

        await agent._post_inline_review(analysis_result, findings)

        call_args = agent.platform_analyzer.submit_review_with_comments.call_args
        assert call_args[1]["event"] == "REQUEST_CHANGES"

    @pytest.mark.asyncio
    async def test_uses_comment_when_submit_review_disabled(self):
        """When submit_review is disabled, event is COMMENT."""
        agent = _make_pr_agent(inline_review_comments=True, submit_review=False)
        agent.platform_analyzer = MagicMock()

        file1 = _make_mock_file("src/main.py", "@@ -1,10 +1,12 @@\n context")
        agent.platform_analyzer.get_pr_changed_files = AsyncMock(return_value=[file1])
        agent.platform_analyzer.submit_review_with_comments = AsyncMock()

        findings = [
            {"file": "src/main.py", "line": 3, "severity": "major", "message": "Bug"},
        ]
        analysis_result = {
            "ai_analysis": "Found issues.\n<!-- VERDICT: REQUEST_CHANGES -->",
        }

        await agent._post_inline_review(analysis_result, findings)

        call_args = agent.platform_analyzer.submit_review_with_comments.call_args
        assert call_args[1]["event"] == "COMMENT"


# ---------------------------------------------------------------------------
# GitHubPRAgent: send_notifications integration
# ---------------------------------------------------------------------------


class TestSendNotificationsInlineReview:
    """Test send_notifications with inline review comments."""

    @pytest.mark.asyncio
    async def test_inline_review_called_when_enabled_with_findings(self):
        """Inline review is posted when setting is on and findings exist."""
        agent = _make_pr_agent(inline_review_comments=True, post_pr_comment=True)
        agent.platform_analyzer = MagicMock()
        agent.platform_analyzer.post_pr_comment = AsyncMock()
        agent.platform_analyzer.get_pr_changed_files = AsyncMock(return_value=[])
        agent.platform_analyzer.submit_review_with_comments = AsyncMock()

        analysis_result = {
            "ai_analysis": "Review",
            "findings": [
                {"file": "src/main.py", "line": 5, "severity": "major", "message": "Bug"},
            ],
        }

        with (
            patch.object(GitHubPRAgent, "_post_inline_review", new_callable=AsyncMock) as mock_post,
            patch("cicaddy.agent.base.BaseAIAgent.send_notifications", new_callable=AsyncMock),
        ):
            await agent.send_notifications({}, analysis_result)

            mock_post.assert_called_once()

    @pytest.mark.asyncio
    async def test_inline_review_skipped_when_disabled(self):
        """Inline review is not posted when setting is off."""
        agent = _make_pr_agent(inline_review_comments=False, post_pr_comment=True)
        agent.platform_analyzer = MagicMock()
        agent.platform_analyzer.post_pr_comment = AsyncMock()

        analysis_result = {
            "ai_analysis": "Review",
            "findings": [
                {"file": "src/main.py", "line": 5, "severity": "major", "message": "Bug"},
            ],
        }

        with (
            patch.object(GitHubPRAgent, "_post_inline_review", new_callable=AsyncMock) as mock_post,
            patch("cicaddy.agent.base.BaseAIAgent.send_notifications", new_callable=AsyncMock),
        ):
            await agent.send_notifications({}, analysis_result)

            mock_post.assert_not_called()

    @pytest.mark.asyncio
    async def test_inline_review_skipped_without_findings(self):
        """Inline review is not posted when there are no findings with line info."""
        agent = _make_pr_agent(inline_review_comments=True)
        agent.platform_analyzer = MagicMock()
        agent.platform_analyzer.post_pr_comment = AsyncMock()

        analysis_result = {
            "ai_analysis": "Review",
            "findings": [
                {"severity": "major", "message": "Bug without location"},
            ],
        }

        with (
            patch.object(GitHubPRAgent, "_post_inline_review", new_callable=AsyncMock) as mock_post,
            patch("cicaddy.agent.base.BaseAIAgent.send_notifications", new_callable=AsyncMock),
        ):
            await agent.send_notifications({}, analysis_result)

            mock_post.assert_not_called()

    @pytest.mark.asyncio
    async def test_inline_review_skipped_without_empty_findings(self):
        """Inline review is not posted when findings list is empty."""
        agent = _make_pr_agent(inline_review_comments=True)
        agent.platform_analyzer = MagicMock()
        agent.platform_analyzer.post_pr_comment = AsyncMock()

        analysis_result = {
            "ai_analysis": "Review",
            "findings": [],
        }

        with (
            patch.object(GitHubPRAgent, "_post_inline_review", new_callable=AsyncMock) as mock_post,
            patch("cicaddy.agent.base.BaseAIAgent.send_notifications", new_callable=AsyncMock),
        ):
            await agent.send_notifications({}, analysis_result)

            mock_post.assert_not_called()

    @pytest.mark.asyncio
    async def test_inline_review_skipped_without_pr_number(self):
        """Inline review is not posted when pr_number is not set."""
        agent = _make_pr_agent(inline_review_comments=True, pr_number=None)
        agent.platform_analyzer = MagicMock()
        agent.platform_analyzer.post_pr_comment = AsyncMock()

        analysis_result = {
            "ai_analysis": "Review",
            "findings": [
                {"file": "src/main.py", "line": 5, "severity": "major", "message": "Bug"},
            ],
        }

        with (
            patch.object(GitHubPRAgent, "_post_inline_review", new_callable=AsyncMock) as mock_post,
            patch("cicaddy.agent.base.BaseAIAgent.send_notifications", new_callable=AsyncMock),
        ):
            await agent.send_notifications({}, analysis_result)

            mock_post.assert_not_called()

    @pytest.mark.asyncio
    async def test_inline_review_skipped_without_platform_analyzer(self):
        """Inline review is not posted when platform_analyzer is not set."""
        agent = _make_pr_agent(inline_review_comments=True)
        agent.platform_analyzer = None

        analysis_result = {
            "ai_analysis": "Review",
            "findings": [
                {"file": "src/main.py", "line": 5, "severity": "major", "message": "Bug"},
            ],
        }

        with (
            patch.object(GitHubPRAgent, "_post_inline_review", new_callable=AsyncMock) as mock_post,
            patch("cicaddy.agent.base.BaseAIAgent.send_notifications", new_callable=AsyncMock),
        ):
            await agent.send_notifications({}, analysis_result)

            mock_post.assert_not_called()

    @pytest.mark.asyncio
    async def test_both_submit_review_and_inline_skips_separate_review(self):
        """When both submit_review and inline_review_comments are enabled,
        the separate submit_pr_review is skipped (inline review handles it)."""
        agent = _make_pr_agent(
            inline_review_comments=True,
            submit_review=True,
            post_pr_comment=True,
        )
        agent.platform_analyzer = MagicMock()
        agent.platform_analyzer.post_pr_comment = AsyncMock()
        agent.platform_analyzer.submit_pr_review = AsyncMock()

        analysis_result = {
            "ai_analysis": "Review.\n<!-- VERDICT: APPROVE -->",
            "findings": [
                {"file": "src/main.py", "line": 5, "severity": "nit", "message": "Style"},
            ],
        }

        with (
            patch.object(GitHubPRAgent, "_post_inline_review", new_callable=AsyncMock),
            patch("cicaddy.agent.base.BaseAIAgent.send_notifications", new_callable=AsyncMock),
        ):
            await agent.send_notifications({}, analysis_result)

        # submit_pr_review should NOT be called (inline review handles it)
        agent.platform_analyzer.submit_pr_review.assert_not_called()

    @pytest.mark.asyncio
    async def test_submit_review_called_when_inline_disabled(self):
        """When only submit_review is enabled (no inline), submit_pr_review is called."""
        agent = _make_pr_agent(
            inline_review_comments=False,
            submit_review=True,
            post_pr_comment=True,
        )
        agent.platform_analyzer = MagicMock()
        agent.platform_analyzer.post_pr_comment = AsyncMock()
        agent.platform_analyzer.submit_pr_review = AsyncMock()

        analysis_result = {
            "ai_analysis": "Review.\n<!-- VERDICT: APPROVE -->",
            "findings": [],
        }

        with patch("cicaddy.agent.base.BaseAIAgent.send_notifications", new_callable=AsyncMock):
            await agent.send_notifications({}, analysis_result)

        # submit_pr_review SHOULD be called
        agent.platform_analyzer.submit_pr_review.assert_called_once()

    @pytest.mark.asyncio
    async def test_graceful_degradation_on_api_failure(self):
        """Inline review failure is logged but does not crash send_notifications."""
        agent = _make_pr_agent(inline_review_comments=True, post_pr_comment=True)
        agent.platform_analyzer = MagicMock()
        agent.platform_analyzer.post_pr_comment = AsyncMock()

        analysis_result = {
            "ai_analysis": "Review",
            "findings": [
                {"file": "src/main.py", "line": 5, "severity": "major", "message": "Bug"},
            ],
        }

        with (
            patch.object(GitHubPRAgent, "_post_inline_review", new_callable=AsyncMock) as mock_post,
            patch("cicaddy.agent.base.BaseAIAgent.send_notifications", new_callable=AsyncMock),
        ):
            mock_post.side_effect = Exception("GitHub API error")
            # Should not raise
            await agent.send_notifications({}, analysis_result)

        # The PR comment should still have been posted
        agent.platform_analyzer.post_pr_comment.assert_called_once()

    @pytest.mark.asyncio
    async def test_fallback_review_on_inline_failure(self):
        """When inline fails and submit_review is on, falls back to standalone."""
        agent = _make_pr_agent(
            inline_review_comments=True, submit_review=True, post_pr_comment=False
        )
        agent.platform_analyzer = MagicMock()
        agent.platform_analyzer.submit_pr_review = AsyncMock()

        analysis_result = {
            "ai_analysis": "VERDICT: APPROVE\nAll looks good.",
            "findings": [
                {"file": "src/main.py", "line": 5, "severity": "major", "message": "Bug"},
            ],
        }

        with (
            patch.object(GitHubPRAgent, "_post_inline_review", new_callable=AsyncMock) as mock_post,
            patch("cicaddy.agent.base.BaseAIAgent.send_notifications", new_callable=AsyncMock),
        ):
            mock_post.side_effect = Exception("GitHub API error")
            await agent.send_notifications({}, analysis_result)

        # Fallback standalone review should have been submitted
        agent.platform_analyzer.submit_pr_review.assert_called_once()


# ---------------------------------------------------------------------------
# Settings: inline_review_comments
# ---------------------------------------------------------------------------


class TestInlineReviewSettings:
    """Test inline_review_comments setting."""

    def test_default_is_false(self):
        from cicaddy_github.config.settings import Settings

        # Minimal construction with required fields
        settings = Settings(
            ai_provider="gemini",
            ai_model="gemini-2.5-flash",
        )
        assert settings.inline_review_comments is False

    def test_set_via_env(self, monkeypatch):
        monkeypatch.setenv("INLINE_REVIEW_COMMENTS", "true")
        from cicaddy_github.config.settings import load_settings

        settings = load_settings()
        assert settings.inline_review_comments is True

    def test_set_via_env_false(self, monkeypatch):
        monkeypatch.setenv("INLINE_REVIEW_COMMENTS", "false")
        from cicaddy_github.config.settings import load_settings

        settings = load_settings()
        assert settings.inline_review_comments is False


# ---------------------------------------------------------------------------
# _format_inline_comment: HTML escaping
# ---------------------------------------------------------------------------


class TestFormatInlineCommentEscaping:
    """Test content handling in inline comments.

    Message and suggestion are rendered as markdown by GitHub, so they
    are NOT HTML-escaped (escaping would corrupt markdown formatting).
    Only agent_source is escaped as defense-in-depth.
    """

    def test_message_preserves_markdown(self):
        finding = {
            "severity": "major",
            "message": "Use `foo < bar` for comparison",
        }
        result = GitHubPRAgent._format_inline_comment(finding)
        assert "`foo < bar`" in result

    def test_suggestion_preserves_markdown(self):
        finding = {
            "severity": "minor",
            "message": "Issue",
            "suggestion": "Use `x && y` instead",
        }
        result = GitHubPRAgent._format_inline_comment(finding)
        assert "`x && y`" in result

    def test_html_in_agent_source_is_escaped(self):
        finding = {
            "severity": "nit",
            "message": "Note",
            "agent_source": '<a href="http://evil.com">click</a>',
        }
        result = GitHubPRAgent._format_inline_comment(finding)
        assert "<a href" not in result
        assert "&lt;a href" in result

    def test_ampersand_in_message_is_preserved(self):
        finding = {"severity": "minor", "message": "Use A & B"}
        result = GitHubPRAgent._format_inline_comment(finding)
        assert "A & B" in result


# ---------------------------------------------------------------------------
# _post_inline_review: start_line validation
# ---------------------------------------------------------------------------


class TestPostInlineReviewStartLineValidation:
    """Test that start_line is validated against diff range."""

    @pytest.mark.asyncio
    async def test_start_line_outside_diff_dropped(self):
        """start_line outside diff range is silently dropped (single-line fallback)."""
        agent = _make_pr_agent(inline_review_comments=True)
        agent.platform_analyzer = MagicMock()

        # Diff covers lines 10-15
        file1 = _make_mock_file("src/main.py", "@@ -10,5 +10,6 @@\n context")
        agent.platform_analyzer.get_pr_changed_files = AsyncMock(return_value=[file1])
        agent.platform_analyzer.submit_review_with_comments = AsyncMock()

        findings = [
            {
                "file": "src/main.py",
                "line": 12,
                "start_line": 3,  # outside diff range
                "severity": "major",
                "message": "Bad range",
            },
        ]
        analysis_result = {"ai_analysis": "Review body"}

        await agent._post_inline_review(analysis_result, findings)

        comments = agent.platform_analyzer.submit_review_with_comments.call_args[1]["comments"]
        assert len(comments) == 1
        assert comments[0]["line"] == 12
        assert "start_line" not in comments[0]

    @pytest.mark.asyncio
    async def test_start_line_inside_diff_preserved(self):
        """start_line within diff range is preserved in comment."""
        agent = _make_pr_agent(inline_review_comments=True)
        agent.platform_analyzer = MagicMock()

        # Diff covers lines 1-22
        file1 = _make_mock_file("src/main.py", "@@ -1,20 +1,22 @@\n context")
        agent.platform_analyzer.get_pr_changed_files = AsyncMock(return_value=[file1])
        agent.platform_analyzer.submit_review_with_comments = AsyncMock()

        findings = [
            {
                "file": "src/main.py",
                "line": 15,
                "start_line": 10,  # inside diff range
                "severity": "major",
                "message": "Multi-line issue",
            },
        ]
        analysis_result = {"ai_analysis": "Review body"}

        await agent._post_inline_review(analysis_result, findings)

        comments = agent.platform_analyzer.submit_review_with_comments.call_args[1]["comments"]
        assert len(comments) == 1
        assert comments[0]["line"] == 15
        assert comments[0]["start_line"] == 10


# ---------------------------------------------------------------------------
# _post_inline_review: start_line > line (inverted range)
# ---------------------------------------------------------------------------


class TestPostInlineReviewStartLineInverted:
    """Test that start_line > line is dropped (inverted range)."""

    @pytest.mark.asyncio
    async def test_start_line_greater_than_line_dropped(self):
        agent = _make_pr_agent(inline_review_comments=True)
        agent.platform_analyzer = MagicMock()

        file1 = _make_mock_file("src/main.py", "@@ -1,20 +1,22 @@\n context")
        agent.platform_analyzer.get_pr_changed_files = AsyncMock(return_value=[file1])
        agent.platform_analyzer.submit_review_with_comments = AsyncMock()

        findings = [
            {
                "file": "src/main.py",
                "line": 10,
                "start_line": 15,
                "severity": "major",
                "message": "Inverted range",
            },
        ]
        analysis_result = {"ai_analysis": "Review body"}

        await agent._post_inline_review(analysis_result, findings)

        comments = agent.platform_analyzer.submit_review_with_comments.call_args[1]["comments"]
        assert len(comments) == 1
        assert comments[0]["line"] == 10
        assert "start_line" not in comments[0]


# ---------------------------------------------------------------------------
# _post_inline_review: MAX_INLINE_COMMENTS cap and severity sorting
# ---------------------------------------------------------------------------


class TestMaxInlineCommentsCap:
    """Test that inline comments are capped at MAX_INLINE_COMMENTS."""

    @pytest.mark.asyncio
    async def test_exactly_at_cap_posts_all(self):
        agent = _make_pr_agent(inline_review_comments=True)
        agent.platform_analyzer = MagicMock()

        file1 = _make_mock_file("src/main.py", "@@ -1,100 +1,100 @@\n context")
        agent.platform_analyzer.get_pr_changed_files = AsyncMock(return_value=[file1])
        agent.platform_analyzer.submit_review_with_comments = AsyncMock()

        findings = [
            {"file": "src/main.py", "line": i, "severity": "minor", "message": f"Issue {i}"}
            for i in range(1, 26)
        ]
        analysis_result = {"ai_analysis": "Review body"}

        await agent._post_inline_review(analysis_result, findings)

        comments = agent.platform_analyzer.submit_review_with_comments.call_args[1]["comments"]
        assert len(comments) == 25

    @pytest.mark.asyncio
    async def test_over_cap_truncates(self):
        agent = _make_pr_agent(inline_review_comments=True)
        agent.platform_analyzer = MagicMock()

        file1 = _make_mock_file("src/main.py", "@@ -1,100 +1,100 @@\n context")
        agent.platform_analyzer.get_pr_changed_files = AsyncMock(return_value=[file1])
        agent.platform_analyzer.submit_review_with_comments = AsyncMock()

        findings = [
            {"file": "src/main.py", "line": i, "severity": "nit", "message": f"Issue {i}"}
            for i in range(1, 36)
        ]
        analysis_result = {"ai_analysis": "Review body"}

        await agent._post_inline_review(analysis_result, findings)

        comments = agent.platform_analyzer.submit_review_with_comments.call_args[1]["comments"]
        assert len(comments) == 25

    @pytest.mark.asyncio
    async def test_severity_sort_keeps_critical_first(self):
        agent = _make_pr_agent(inline_review_comments=True)
        agent.platform_analyzer = MagicMock()

        file1 = _make_mock_file("src/main.py", "@@ -1,100 +1,100 @@\n context")
        agent.platform_analyzer.get_pr_changed_files = AsyncMock(return_value=[file1])
        agent.platform_analyzer.submit_review_with_comments = AsyncMock()

        findings = [
            {"file": "src/main.py", "line": i, "severity": "nit", "message": f"Nit {i}"}
            for i in range(1, 26)
        ] + [
            {"file": "src/main.py", "line": i, "severity": "critical", "message": f"Crit {i}"}
            for i in range(26, 36)
        ]
        analysis_result = {"ai_analysis": "Review body"}

        await agent._post_inline_review(analysis_result, findings)

        comments = agent.platform_analyzer.submit_review_with_comments.call_args[1]["comments"]
        assert len(comments) == 25
        critical_comments = [c for c in comments if "CRITICAL" in c["body"]]
        assert len(critical_comments) == 10

    @pytest.mark.asyncio
    async def test_unknown_severity_sorted_last(self):
        agent = _make_pr_agent(inline_review_comments=True)
        agent.platform_analyzer = MagicMock()

        file1 = _make_mock_file("src/main.py", "@@ -1,100 +1,100 @@\n context")
        agent.platform_analyzer.get_pr_changed_files = AsyncMock(return_value=[file1])
        agent.platform_analyzer.submit_review_with_comments = AsyncMock()

        findings = [
            {"file": "src/main.py", "line": 1, "severity": "critical", "message": "Crit"},
            {"file": "src/main.py", "line": 2, "severity": "unknown", "message": "Unknown"},
            {"file": "src/main.py", "line": 3, "severity": "nit", "message": "Nit"},
        ]
        analysis_result = {"ai_analysis": "Review body"}

        await agent._post_inline_review(analysis_result, findings)

        comments = agent.platform_analyzer.submit_review_with_comments.call_args[1]["comments"]
        assert "CRITICAL" in comments[0]["body"]
        assert "NIT" in comments[1]["body"]
        assert "UNKNOWN" in comments[2]["body"]


# ---------------------------------------------------------------------------
# _post_inline_review: empty comments skips submission
# ---------------------------------------------------------------------------


class TestPostInlineReviewEmptyComments:
    """Test that empty comments list skips API submission."""

    @pytest.mark.asyncio
    async def test_all_findings_outside_diff_skips_submission(self):
        agent = _make_pr_agent(inline_review_comments=True)
        agent.platform_analyzer = MagicMock()

        file1 = _make_mock_file("src/main.py", "@@ -10,3 +10,3 @@\n context")
        agent.platform_analyzer.get_pr_changed_files = AsyncMock(return_value=[file1])
        agent.platform_analyzer.submit_review_with_comments = AsyncMock()

        findings = [
            {"file": "src/main.py", "line": 99, "severity": "major", "message": "Outside"},
        ]
        analysis_result = {"ai_analysis": "Review body"}

        await agent._post_inline_review(analysis_result, findings)

        agent.platform_analyzer.submit_review_with_comments.assert_not_called()


# ---------------------------------------------------------------------------
# _post_inline_review: line type coercion
# ---------------------------------------------------------------------------


class TestPostInlineReviewLineCoercion:
    """Test that string line numbers are coerced to int."""

    @pytest.mark.asyncio
    async def test_string_line_coerced_to_int(self):
        agent = _make_pr_agent(inline_review_comments=True)
        agent.platform_analyzer = MagicMock()

        file1 = _make_mock_file("src/main.py", "@@ -1,20 +1,22 @@\n context")
        agent.platform_analyzer.get_pr_changed_files = AsyncMock(return_value=[file1])
        agent.platform_analyzer.submit_review_with_comments = AsyncMock()

        findings = [
            {"file": "src/main.py", "line": "12", "severity": "minor", "message": "String line"},
        ]
        analysis_result = {"ai_analysis": "Review body"}

        await agent._post_inline_review(analysis_result, findings)

        comments = agent.platform_analyzer.submit_review_with_comments.call_args[1]["comments"]
        assert len(comments) == 1
        assert comments[0]["line"] == 12
        assert isinstance(comments[0]["line"], int)

    @pytest.mark.asyncio
    async def test_invalid_line_skipped(self):
        agent = _make_pr_agent(inline_review_comments=True)
        agent.platform_analyzer = MagicMock()

        file1 = _make_mock_file("src/main.py", "@@ -1,20 +1,22 @@\n context")
        agent.platform_analyzer.get_pr_changed_files = AsyncMock(return_value=[file1])
        agent.platform_analyzer.submit_review_with_comments = AsyncMock()

        findings = [
            {"file": "src/main.py", "line": "abc", "severity": "minor", "message": "Bad line"},
        ]
        analysis_result = {"ai_analysis": "Review body"}

        await agent._post_inline_review(analysis_result, findings)

        agent.platform_analyzer.submit_review_with_comments.assert_not_called()


# ---------------------------------------------------------------------------
# _format_inline_comment: leak detector integration
# ---------------------------------------------------------------------------


class TestFormatInlineCommentLeakDetector:
    """Test that leak detector sanitizes finding content."""

    def test_leak_detector_sanitizes_message(self):
        leak_detector = MagicMock()
        leak_detector.sanitize_text = lambda x: x.replace("SECRET_KEY", "***")

        finding = {"severity": "critical", "message": "Found SECRET_KEY in config"}
        result = GitHubPRAgent._format_inline_comment(finding, leak_detector=leak_detector)
        assert "SECRET_KEY" not in result
        assert "***" in result

    def test_leak_detector_sanitizes_suggestion(self):
        leak_detector = MagicMock()
        leak_detector.sanitize_text = lambda x: x.replace("token123", "***")

        finding = {
            "severity": "major",
            "message": "Issue",
            "suggestion": "Remove token123 from code",
        }
        result = GitHubPRAgent._format_inline_comment(finding, leak_detector=leak_detector)
        assert "token123" not in result
        assert "***" in result

    def test_no_leak_detector_passes_through(self):
        finding = {"severity": "minor", "message": "Some SECRET_KEY here"}
        result = GitHubPRAgent._format_inline_comment(finding)
        assert "SECRET_KEY" in result


# ---------------------------------------------------------------------------
# send_notifications: findings=None guard
# ---------------------------------------------------------------------------


class TestSendNotificationsFindingsNone:
    """Test that findings=None doesn't crash send_notifications."""

    @pytest.mark.asyncio
    async def test_findings_none_does_not_crash(self):
        """analysis_result with findings=None should not raise."""
        agent = _make_pr_agent(inline_review_comments=True, post_pr_comment=False)
        agent.platform_analyzer = MagicMock()

        analysis_result = {
            "ai_analysis": "Review",
            "findings": None,
        }

        with (
            patch.object(GitHubPRAgent, "_post_inline_review", new_callable=AsyncMock) as mock_post,
            patch("cicaddy.agent.base.BaseAIAgent.send_notifications", new_callable=AsyncMock),
        ):
            await agent.send_notifications({}, analysis_result)

            # Should not call inline review (no valid findings)
            mock_post.assert_not_called()

    @pytest.mark.asyncio
    async def test_findings_missing_key_does_not_crash(self):
        """analysis_result without findings key should not raise."""
        agent = _make_pr_agent(inline_review_comments=True, post_pr_comment=False)
        agent.platform_analyzer = MagicMock()

        analysis_result = {
            "ai_analysis": "Review",
        }

        with (
            patch.object(GitHubPRAgent, "_post_inline_review", new_callable=AsyncMock) as mock_post,
            patch("cicaddy.agent.base.BaseAIAgent.send_notifications", new_callable=AsyncMock),
        ):
            await agent.send_notifications({}, analysis_result)

            mock_post.assert_not_called()


# ---------------------------------------------------------------------------
# _post_inline_review: empty comments falls back to standalone review
# ---------------------------------------------------------------------------


class TestPostInlineReviewEmptyFallback:
    """When all findings are filtered and submit_review=true, fall back."""

    @pytest.mark.asyncio
    async def test_empty_comments_submits_standalone_review(self):
        agent = _make_pr_agent(inline_review_comments=True)
        agent.settings.submit_review = True
        agent.platform_analyzer = MagicMock()

        file1 = _make_mock_file("src/main.py", "@@ -10,3 +10,3 @@\n context")
        agent.platform_analyzer.get_pr_changed_files = AsyncMock(return_value=[file1])
        agent.platform_analyzer.submit_review_with_comments = AsyncMock()
        agent.platform_analyzer.submit_pr_review = AsyncMock()

        findings = [
            {"file": "src/main.py", "line": 99, "severity": "major", "message": "Outside"},
        ]
        analysis_result = {"ai_analysis": "VERDICT: COMMENT\n\nReview body"}

        await agent._post_inline_review(analysis_result, findings)

        agent.platform_analyzer.submit_review_with_comments.assert_not_called()
        agent.platform_analyzer.submit_pr_review.assert_called_once()

    @pytest.mark.asyncio
    async def test_empty_comments_no_fallback_when_submit_review_off(self):
        agent = _make_pr_agent(inline_review_comments=True)
        agent.settings.submit_review = False
        agent.platform_analyzer = MagicMock()

        file1 = _make_mock_file("src/main.py", "@@ -10,3 +10,3 @@\n context")
        agent.platform_analyzer.get_pr_changed_files = AsyncMock(return_value=[file1])
        agent.platform_analyzer.submit_review_with_comments = AsyncMock()
        agent.platform_analyzer.submit_pr_review = AsyncMock()

        findings = [
            {"file": "src/main.py", "line": 99, "severity": "major", "message": "Outside"},
        ]
        analysis_result = {"ai_analysis": "Review body"}

        await agent._post_inline_review(analysis_result, findings)

        agent.platform_analyzer.submit_review_with_comments.assert_not_called()
        agent.platform_analyzer.submit_pr_review.assert_not_called()


# ---------------------------------------------------------------------------
# start_side included for multi-line comments
# ---------------------------------------------------------------------------


class TestStartSideField:
    """Verify start_side: RIGHT is set when start_line is present."""

    @pytest.mark.asyncio
    async def test_multi_line_comment_includes_start_side(self):
        agent = _make_pr_agent(inline_review_comments=True)
        agent.platform_analyzer = MagicMock()

        file1 = _make_mock_file("src/main.py", "@@ -1,20 +1,22 @@\n context")
        agent.platform_analyzer.get_pr_changed_files = AsyncMock(return_value=[file1])
        agent.platform_analyzer.submit_review_with_comments = AsyncMock()

        findings = [
            {
                "file": "src/main.py",
                "line": 15,
                "start_line": 10,
                "severity": "major",
                "message": "Multi-line",
            },
        ]
        analysis_result = {"ai_analysis": "Review body"}

        await agent._post_inline_review(analysis_result, findings)

        comments = agent.platform_analyzer.submit_review_with_comments.call_args[1]["comments"]
        assert comments[0]["side"] == "RIGHT"
        assert comments[0]["start_line"] == 10
        assert comments[0]["start_side"] == "RIGHT"

    @pytest.mark.asyncio
    async def test_single_line_comment_no_start_side(self):
        agent = _make_pr_agent(inline_review_comments=True)
        agent.platform_analyzer = MagicMock()

        file1 = _make_mock_file("src/main.py", "@@ -1,20 +1,22 @@\n context")
        agent.platform_analyzer.get_pr_changed_files = AsyncMock(return_value=[file1])
        agent.platform_analyzer.submit_review_with_comments = AsyncMock()

        findings = [
            {"file": "src/main.py", "line": 10, "severity": "minor", "message": "Single"},
        ]
        analysis_result = {"ai_analysis": "Review body"}

        await agent._post_inline_review(analysis_result, findings)

        comments = agent.platform_analyzer.submit_review_with_comments.call_args[1]["comments"]
        assert comments[0]["side"] == "RIGHT"
        assert "start_line" not in comments[0]
        assert "start_side" not in comments[0]


# ---------------------------------------------------------------------------
# Leak detector applied to agent_source
# ---------------------------------------------------------------------------


class TestLeakDetectorAgentSource:
    """Verify leak detector sanitizes agent_source field."""

    def test_agent_source_sanitized(self):
        mock_ld = MagicMock()
        mock_ld.sanitize_text = lambda t: t.replace("secret-key", "***REDACTED***")

        finding = {
            "severity": "major",
            "message": "Issue found",
            "agent_source": "agent-secret-key-scanner",
        }
        result = GitHubPRAgent._format_inline_comment(finding, leak_detector=mock_ld)
        assert "***REDACTED***" in result
        assert "secret-key" not in result
