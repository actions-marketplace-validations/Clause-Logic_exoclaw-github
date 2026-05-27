"""Tests for exoclaw-github channel."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest

from exoclaw.bus.events import InboundMessage
from exoclaw_github.channel import GitHubChannel, GitHubEvent


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _write_event(tmp_path: Path, data: Any) -> str:
    p = tmp_path / "event.json"
    p.write_text(json.dumps(data))
    return str(p)


def _make_channel(
    trigger: str | None = "@exoclaw",
    respond_to_issues_opened: bool = True,
    respond_to_prs_opened: bool = False,
) -> GitHubChannel:
    return GitHubChannel(
        token="test-token",
        trigger=trigger,
        respond_to_issues_opened=respond_to_issues_opened,
        respond_to_prs_opened=respond_to_prs_opened,
    )


# ---------------------------------------------------------------------------
# parse_event: issues
# ---------------------------------------------------------------------------

def test_parse_issues_opened(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data = {
        "action": "opened",
        "issue": {"number": 42, "title": "Bug report", "body": "It crashes", "user": {"login": "alice"}},
    }
    path = _write_event(tmp_path, data)
    monkeypatch.setenv("GITHUB_EVENT_NAME", "issues")
    monkeypatch.setenv("GITHUB_EVENT_PATH", path)
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")

    ch = _make_channel()
    event = ch.parse_event()
    assert event is not None
    assert event.kind == "issue"
    assert event.number == 42
    assert event.sender == "alice"
    assert event.body == "It crashes"


def test_parse_issues_opened_skipped_when_disabled(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data = {
        "action": "opened",
        "issue": {"number": 1, "title": "T", "body": "B", "user": {"login": "alice"}},
    }
    path = _write_event(tmp_path, data)
    monkeypatch.setenv("GITHUB_EVENT_NAME", "issues")
    monkeypatch.setenv("GITHUB_EVENT_PATH", path)
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")

    ch = _make_channel(respond_to_issues_opened=False)
    assert ch.parse_event() is None


def test_parse_issues_non_opened_ignored(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data = {
        "action": "closed",
        "issue": {"number": 1, "title": "T", "body": "B", "user": {"login": "alice"}},
    }
    path = _write_event(tmp_path, data)
    monkeypatch.setenv("GITHUB_EVENT_NAME", "issues")
    monkeypatch.setenv("GITHUB_EVENT_PATH", path)
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")

    assert _make_channel().parse_event() is None


# ---------------------------------------------------------------------------
# parse_event: issue_comment
# ---------------------------------------------------------------------------

def test_parse_issue_comment_with_trigger(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data = {
        "action": "created",
        "issue": {"number": 7, "title": "Some issue"},
        "comment": {"body": "Hey @exoclaw fix this", "user": {"login": "bob"}},
    }
    path = _write_event(tmp_path, data)
    monkeypatch.setenv("GITHUB_EVENT_NAME", "issue_comment")
    monkeypatch.setenv("GITHUB_EVENT_PATH", path)
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")

    event = _make_channel(trigger="@exoclaw").parse_event()
    assert event is not None
    assert event.number == 7
    assert event.sender == "bob"


def test_parse_issue_comment_without_trigger_skipped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data = {
        "action": "created",
        "issue": {"number": 7, "title": "T"},
        "comment": {"body": "Just a regular comment", "user": {"login": "bob"}},
    }
    path = _write_event(tmp_path, data)
    monkeypatch.setenv("GITHUB_EVENT_NAME", "issue_comment")
    monkeypatch.setenv("GITHUB_EVENT_PATH", path)
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")

    assert _make_channel(trigger="@exoclaw").parse_event() is None


def test_parse_issue_comment_no_trigger_required(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data = {
        "action": "created",
        "issue": {"number": 3, "title": "T"},
        "comment": {"body": "Any comment", "user": {"login": "carol"}},
    }
    path = _write_event(tmp_path, data)
    monkeypatch.setenv("GITHUB_EVENT_NAME", "issue_comment")
    monkeypatch.setenv("GITHUB_EVENT_PATH", path)
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")

    event = _make_channel(trigger=None).parse_event()
    assert event is not None
    assert event.sender == "carol"


# ---------------------------------------------------------------------------
# parse_event: pull_request
# ---------------------------------------------------------------------------

def test_parse_pr_opened_when_enabled(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data = {
        "action": "opened",
        "pull_request": {"number": 99, "title": "Add feature", "body": "Details", "user": {"login": "dave"}},
    }
    path = _write_event(tmp_path, data)
    monkeypatch.setenv("GITHUB_EVENT_NAME", "pull_request")
    monkeypatch.setenv("GITHUB_EVENT_PATH", path)
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")

    event = _make_channel(respond_to_prs_opened=True).parse_event()
    assert event is not None
    assert event.kind == "pr"
    assert event.number == 99


def test_parse_pr_opened_disabled_by_default(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data = {
        "action": "opened",
        "pull_request": {"number": 99, "title": "T", "body": "B", "user": {"login": "dave"}},
    }
    path = _write_event(tmp_path, data)
    monkeypatch.setenv("GITHUB_EVENT_NAME", "pull_request")
    monkeypatch.setenv("GITHUB_EVENT_PATH", path)
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")

    assert _make_channel().parse_event() is None


# ---------------------------------------------------------------------------
# parse_event: workflow_dispatch
# ---------------------------------------------------------------------------

def test_parse_dispatch_with_message(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data = {"inputs": {"message": "Run the daily summary"}}
    path = _write_event(tmp_path, data)
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    monkeypatch.setenv("GITHUB_EVENT_PATH", path)
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")

    event = _make_channel().parse_event()
    assert event is not None
    assert event.kind == "dispatch"
    assert event.body == "Run the daily summary"
    assert event.number == 0


def test_parse_dispatch_default_message(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data: dict[str, object] = {"inputs": {}}
    path = _write_event(tmp_path, data)
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    monkeypatch.setenv("GITHUB_EVENT_PATH", path)
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")

    event = _make_channel().parse_event()
    assert event is not None
    assert event.body == "Workflow dispatched"


# ---------------------------------------------------------------------------
# parse_event: unsupported / missing
# ---------------------------------------------------------------------------

def test_unsupported_event_returns_none(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = _write_event(tmp_path, {})
    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    monkeypatch.setenv("GITHUB_EVENT_PATH", path)
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")

    assert _make_channel().parse_event() is None


def test_missing_event_path_returns_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_EVENT_NAME", "issues")
    monkeypatch.delenv("GITHUB_EVENT_PATH", raising=False)

    assert _make_channel().parse_event() is None


# ---------------------------------------------------------------------------
# parse_event: pull_request_review_comment
# ---------------------------------------------------------------------------

def test_parse_review_comment_with_trigger(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data = {
        "action": "created",
        "pull_request": {"number": 12, "title": "My PR"},
        "comment": {
            "id": 999,
            "body": "@exoclaw what does this do?",
            "user": {"login": "reviewer"},
            "path": "src/foo.py",
            "line": 42,
        },
    }
    path = _write_event(tmp_path, data)
    monkeypatch.setenv("GITHUB_EVENT_NAME", "pull_request_review_comment")
    monkeypatch.setenv("GITHUB_EVENT_PATH", path)
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")

    event = _make_channel(trigger="@exoclaw").parse_event()
    assert event is not None
    assert event.kind == "pr"
    assert event.number == 12
    assert event.sender == "reviewer"
    assert event.reply_to_comment_id == 999
    assert "src/foo.py" in event.body
    assert "42" in event.body


def test_parse_review_comment_without_trigger_skipped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data = {
        "action": "created",
        "pull_request": {"number": 12, "title": "My PR"},
        "comment": {
            "id": 999,
            "body": "LGTM",
            "user": {"login": "reviewer"},
            "path": "src/foo.py",
            "line": 1,
        },
    }
    path = _write_event(tmp_path, data)
    monkeypatch.setenv("GITHUB_EVENT_NAME", "pull_request_review_comment")
    monkeypatch.setenv("GITHUB_EVENT_PATH", path)
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")

    assert _make_channel(trigger="@exoclaw").parse_event() is None


# ---------------------------------------------------------------------------
# GitHubEvent: session_key + to_inbound
# ---------------------------------------------------------------------------

def test_event_session_key() -> None:
    assert GitHubEvent(kind="pr", number=12, sender="u", body="b", repo="r").session_key == "github:pr:12"
    assert GitHubEvent(kind="issue", number=3, sender="u", body="b", repo="r").session_key == "github:issue:3"


def test_dispatch_session_key_uses_run_id(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_RUN_ID", "987654")
    ev = GitHubEvent(kind="dispatch", number=0, sender="wf", body="b", repo="r")
    assert ev.session_key == "github:dispatch:987654"


def test_dispatch_session_key_without_run_id(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GITHUB_RUN_ID", raising=False)
    ev = GitHubEvent(kind="dispatch", number=0, sender="wf", body="b", repo="r")
    assert ev.session_key == "github:dispatch:0"


def test_event_to_inbound_carries_metadata() -> None:
    event = GitHubEvent(
        kind="pr", number=12, sender="reviewer", body="please review", repo="owner/repo",
        title="My PR", comment_id=999, comment_kind="pr_review", head_sha="abc123",
    )
    inbound = event.to_inbound()
    assert inbound.channel == "github"
    assert inbound.sender_id == "reviewer"
    assert inbound.chat_id == "12"
    assert inbound.session_key_override == "github:pr:12"
    assert inbound.metadata["kind"] == "pr"
    assert inbound.metadata["number"] == 12
    assert inbound.metadata["comment_id"] == 999
    assert inbound.metadata["comment_kind"] == "pr_review"
    assert inbound.metadata["head_sha"] == "abc123"


# ---------------------------------------------------------------------------
# post_comment
# ---------------------------------------------------------------------------

async def test_post_comment_reply_uses_review_endpoint() -> None:
    ch = _make_channel()
    event = GitHubEvent(
        kind="pr", number=5, sender="u", body="b", repo="owner/repo",
        reply_to_comment_id=999,
    )
    captured_url: list[str] = []

    class FakeResponse:
        def raise_for_status(self) -> None:
            pass

    class FakeClient:
        async def __aenter__(self) -> "FakeClient":
            return self
        async def __aexit__(self, *_: object) -> None:
            pass
        async def post(self, url: str, **kwargs: object) -> FakeResponse:
            captured_url.append(url)
            return FakeResponse()

    with patch("httpx.AsyncClient", return_value=FakeClient()):
        await ch.post_comment(event, "Nice code")

    assert "pulls/comments/999/replies" in captured_url[0]


async def test_post_comment_issue_uses_issues_endpoint() -> None:
    ch = _make_channel()
    event = GitHubEvent(kind="issue", number=7, sender="u", body="b", repo="owner/repo")
    captured_url: list[str] = []

    class FakeResponse:
        def raise_for_status(self) -> None:
            pass

    class FakeClient:
        async def __aenter__(self) -> "FakeClient":
            return self
        async def __aexit__(self, *_: object) -> None:
            pass
        async def post(self, url: str, **kwargs: object) -> FakeResponse:
            captured_url.append(url)
            return FakeResponse()

    with patch("httpx.AsyncClient", return_value=FakeClient()):
        await ch.post_comment(event, "Here is my answer")

    assert "issues/7/comments" in captured_url[0]


async def test_post_comment_dispatch_does_not_call_api() -> None:
    ch = _make_channel()
    event = GitHubEvent(kind="dispatch", number=0, sender="u", body="b", repo="r")

    with patch("httpx.AsyncClient") as mock_client:
        await ch.post_comment(event, "Done")
        mock_client.assert_not_called()


async def test_post_comment_empty_does_not_call_api() -> None:
    ch = _make_channel()
    event = GitHubEvent(kind="issue", number=7, sender="u", body="b", repo="owner/repo")

    with patch("httpx.AsyncClient") as mock_client:
        await ch.post_comment(event, "")
        mock_client.assert_not_called()


async def test_post_comment_missing_token_skips(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_API_KEY", raising=False)
    ch = GitHubChannel(token="", trigger=None)
    event = GitHubEvent(kind="issue", number=7, sender="u", body="b", repo="owner/repo")

    with patch("httpx.AsyncClient") as mock_client:
        await ch.post_comment(event, "hello")
        mock_client.assert_not_called()


# ---------------------------------------------------------------------------
# run(): full one-shot turn via process_turn
# ---------------------------------------------------------------------------

class _FakeProvider:
    """Minimal LLMProvider that returns a canned reply with no tool calls."""

    last_system: str = ""

    def __init__(self, default_model: str = "fake/model", **_: object) -> None:
        self._model = default_model

    def get_default_model(self) -> str:
        return self._model

    async def chat(
        self,
        messages: list[dict[str, object]],
        tools: list[dict[str, object]] | None = None,
        model: str | None = None,
        max_tokens: int = 4096,
        temperature: float = 0.7,
        reasoning_effort: str | None = None,
        response_format: object | None = None,
    ) -> object:
        from exoclaw.providers.types import LLMResponse

        _FakeProvider.last_system = next(
            (str(m.get("content", "")) for m in messages if m.get("role") == "system"), ""
        )
        return LLMResponse(content="Here is my answer.", tool_calls=[], finish_reason="stop")


async def test_run_processes_event_and_posts_reply(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data = {
        "action": "opened",
        "issue": {"number": 5, "title": "Help", "body": "Please help", "user": {"login": "user1"}},
    }
    path = _write_event(tmp_path, data)
    monkeypatch.setenv("GITHUB_EVENT_NAME", "issues")
    monkeypatch.setenv("GITHUB_EVENT_PATH", path)
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    monkeypatch.setenv("GITHUB_TOKEN", "tok")
    monkeypatch.setenv("EXOCLAW_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("GITHUB_WORKSPACE", str(tmp_path))
    monkeypatch.setenv("EXOCLAW_MODEL", "fake/model")
    monkeypatch.setenv("EXOCLAW_TOOLS", "github_review")

    monkeypatch.setattr("exoclaw_github.app.LiteLLMProvider", _FakeProvider)

    posted: list[tuple[GitHubEvent, str]] = []

    async def fake_post(self: GitHubChannel, event: GitHubEvent, content: str) -> None:
        posted.append((event, content))

    monkeypatch.setattr(GitHubChannel, "post_comment", fake_post)

    from exoclaw_github.app import run

    await run()

    assert len(posted) == 1
    event, content = posted[0]
    assert content == "Here is my answer."
    assert event.number == 5


async def test_create_wires_web_tools_and_budget(tmp_path: Path) -> None:
    from exoclaw_turn_budget import BudgetWrapper, TurnBudgetPolicy

    from exoclaw_github.app import create

    agent, _channel, tools = await create(
        model="fake/model",
        state_dir=tmp_path / "state",
        repo_dir=tmp_path,
        tools=["web_fetch", "web_search"],
    )
    names = [getattr(t, "name", "") for t in tools]
    assert "web_fetch" in names
    assert "web_search" in names
    # Cost-safety wiring: provider is budget-wrapped and the loop uses the
    # per-turn budget policy instead of the bare iteration cap.
    assert isinstance(agent.provider, BudgetWrapper)
    assert isinstance(agent._iteration_policy, TurnBudgetPolicy)


async def test_create_unknown_tool_warns(tmp_path: Path) -> None:
    from exoclaw_github.app import create

    with pytest.warns(UserWarning, match="Unknown tool"):
        await create(
            model="fake/model",
            state_dir=tmp_path / "state",
            repo_dir=tmp_path,
            tools=["not_a_real_tool"],
        )


async def test_create_invalid_token_budget_warns_and_defaults(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("EXOCLAW_TOKEN_BUDGET", "1.5M")
    from exoclaw_github.app import create

    # Should not raise — falls back to the default budget with a warning.
    with pytest.warns(UserWarning, match="Invalid EXOCLAW_TOKEN_BUDGET"):
        agent, _channel, _tools = await create(
            model="fake/model",
            state_dir=tmp_path / "state",
            repo_dir=tmp_path,
        )
    assert agent is not None


async def test_run_no_event_posts_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    monkeypatch.setenv("GITHUB_EVENT_PATH", _write_event(tmp_path, {}))
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    monkeypatch.setenv("EXOCLAW_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("GITHUB_WORKSPACE", str(tmp_path))
    monkeypatch.setenv("EXOCLAW_MODEL", "fake/model")

    monkeypatch.setattr("exoclaw_github.app.LiteLLMProvider", _FakeProvider)

    with patch.object(GitHubChannel, "post_comment", new_callable=AsyncMock) as mock_post:
        from exoclaw_github.app import run

        await run()
        mock_post.assert_not_called()


# ---------------------------------------------------------------------------
# GitHubReviewTool
# ---------------------------------------------------------------------------

async def test_review_tool_submits_approve() -> None:
    from exoclaw_github.tools import GitHubReviewTool

    tool = GitHubReviewTool(token="tok", repo="owner/repo")
    tool._pr_number = 5
    captured: list[dict[str, Any]] = []

    class FakeResponse:
        def raise_for_status(self) -> None:
            pass

    class FakeClient:
        async def __aenter__(self) -> "FakeClient":
            return self
        async def __aexit__(self, *_: object) -> None:
            pass
        async def post(self, url: str, json: dict[str, Any], **kwargs: object) -> FakeResponse:
            captured.append({"url": url, "json": json})
            return FakeResponse()

    with patch("httpx.AsyncClient", return_value=FakeClient()):
        result = await tool.execute(event="APPROVE", body="Looks great!")

    assert "APPROVE" in result
    assert "#5" in result
    assert captured[0]["json"]["event"] == "APPROVE"
    assert "pulls/5/reviews" in captured[0]["url"]


async def test_review_tool_no_pr_number_returns_error() -> None:
    from exoclaw_github.tools import GitHubReviewTool

    tool = GitHubReviewTool(token="tok", repo="owner/repo")
    result = await tool.execute(event="APPROVE", body="LGTM")
    assert "Error" in result


async def test_review_tool_on_inbound_captures_pr_number() -> None:
    from exoclaw_github.tools import GitHubReviewTool

    tool = GitHubReviewTool(token="tok", repo="owner/repo")
    assert tool._pr_number is None
    msg = InboundMessage(
        channel="github", sender_id="u", chat_id="42", content="hi",
        metadata={"kind": "pr", "number": 42},
    )
    tool.on_inbound(msg)
    assert tool._pr_number == 42


async def test_review_tool_system_context() -> None:
    from exoclaw_github.tools import GitHubReviewTool

    tool = GitHubReviewTool(token="tok", repo="owner/repo")
    tool._pr_number = 7
    ctx = tool.system_context()
    assert ctx is not None
    assert "#7" in ctx
