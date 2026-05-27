"""Wires the exoclaw stack and runs one GitHub Actions turn."""

from __future__ import annotations

import os
import warnings
from pathlib import Path
from typing import Any

from loguru import logger

from exoclaw.agent.loop import AgentLoop
from exoclaw.bus.queue import MessageBus
from exoclaw_conversation.conversation import DefaultConversation
from exoclaw_provider_litellm.provider import LiteLLMProvider
from exoclaw_tools_workspace.filesystem import (
    EditFileTool,
    ListDirTool,
    ReadFileTool,
    WriteFileTool,
)
from exoclaw_tools_workspace.shell import ExecTool
from exoclaw_tools_web import WebFetchTool, WebSearchTool
from exoclaw_turn_budget import (
    BudgetWrapper,
    TurnBudgetConfig,
    TurnBudgetPolicy,
    TurnBudgetTracker,
)

from exoclaw_github.channel import GitHubChannel
from exoclaw_github.tools import (
    GitHubChecksTool,
    GitHubFileTool,
    GitHubIssueTool,
    GitHubLabelTool,
    GitHubPRDiffTool,
    GitHubReactionTool,
    GitHubReviewTool,
    GitHubSearchTool,
)


def _env(key: str, default: str = "") -> str:
    return os.environ.get(key, default)


# Default per-turn token ceiling (matches exoclaw-turn-budget's own default).
_DEFAULT_TOKEN_BUDGET = 1_500_000


async def create(
    model: str | None = None,
    state_dir: Path | None = None,
    repo_dir: Path | None = None,
    trigger: str | None = ...,  # type: ignore[assignment]
    respond_to_issues_opened: bool = True,
    respond_to_prs_opened: bool = False,
    max_tokens: int = 8192,
    max_iterations: int = 40,
    tools: list[str] | None = None,
) -> tuple[AgentLoop, GitHubChannel, list[Any]]:
    """
    Create a fully wired exoclaw stack for GitHub Actions.

    Args:
        model: LLM model string (default: EXOCLAW_MODEL env var or claude-sonnet-4-6).
        state_dir: Where sessions and memory are persisted (default: ~/.nanobot/workspace).
            In a GitHub Actions workflow, check out the bot-state branch here before
            running and commit it back afterwards.
        repo_dir: Root of the checked-out repository for file/shell tools
            (default: GITHUB_WORKSPACE env var or current directory).
        trigger: Word that must appear in comments to trigger the bot.
            Defaults to EXOCLAW_TRIGGER env var, then "@exoclaw". Pass None to respond
            to all comments.
        respond_to_issues_opened: Whether to respond when an issue is opened.
        respond_to_prs_opened: Whether to respond when a PR is opened.
        max_tokens: Maximum tokens per LLM response.
        max_iterations: Maximum tool-call iterations per turn (per-turn iteration budget).
        tools: Optional tool names to enable, e.g. ["github_pr_diff", "web_fetch"].
            Defaults to EXOCLAW_TOOLS env var (comma-separated). Empty = none.
            GitHub tools: github_review, github_label, github_pr_diff, github_issue,
            github_reaction, github_file, github_checks, github_search.
            Web tools: web_fetch (URL -> Markdown), web_search (needs a web-search
            capable model/provider). Workspace tools (read/write/exec) are always on.

    A per-turn token budget (EXOCLAW_TOKEN_BUDGET, default 1,500,000) and the
    iteration budget are enforced via exoclaw-turn-budget with a graceful cutoff.

    Returns:
        ``(agent_loop, channel, tools)`` — the wired agent loop, the GitHub event
        adapter, and the list of enabled tool instances.
    """
    model = model or _env("EXOCLAW_MODEL", "claude-sonnet-4-6")

    state_dir = state_dir or Path(_env("EXOCLAW_STATE_DIR", "~/.nanobot/workspace")).expanduser()
    state_dir.mkdir(parents=True, exist_ok=True)

    repo_dir = repo_dir or Path(_env("GITHUB_WORKSPACE") or os.getcwd())

    # trigger: sentinel ... means "read from env"
    if trigger is ...:  # type: ignore[comparison-overlap]
        env_val = _env("EXOCLAW_TRIGGER", "@exoclaw")
        trigger = env_val if env_val else None

    provider = LiteLLMProvider(default_model=model)

    # Per-turn cost safety: cap iterations + tokens with progressive warnings
    # and a graceful cutoff instead of a bare iteration limit. The tracker is
    # shared between the provider wrapper (counts tokens from each response)
    # and the iteration policy (counts loop iterations, resets each turn).
    raw_budget = _env("EXOCLAW_TOKEN_BUDGET")
    try:
        token_budget = int(raw_budget) if raw_budget else _DEFAULT_TOKEN_BUDGET
    except ValueError:
        warnings.warn(
            f"Invalid EXOCLAW_TOKEN_BUDGET {raw_budget!r} — "
            f"using default {_DEFAULT_TOKEN_BUDGET}"
        )
        token_budget = _DEFAULT_TOKEN_BUDGET
    budget_tracker = TurnBudgetTracker(
        TurnBudgetConfig(
            iteration_budget=max_iterations,
            token_budget=token_budget,
            enforcement="cutoff",
        )
    )
    iteration_policy = TurnBudgetPolicy(budget_tracker)
    provider = BudgetWrapper(inner=provider, tracker=budget_tracker)

    conversation = DefaultConversation.create(
        workspace=state_dir,
        provider=provider,
        model=model,
    )

    # Resolve which optional tools to enable
    if tools is None:
        env_tools = _env("EXOCLAW_TOOLS")
        tools = [t.strip() for t in env_tools.split(",") if t.strip()] if env_tools else []

    enabled_tools: list[Any] = [
        ReadFileTool(workspace=repo_dir),
        WriteFileTool(workspace=repo_dir),
        EditFileTool(workspace=repo_dir),
        ListDirTool(workspace=repo_dir),
        ExecTool(working_dir=str(repo_dir)),
    ]
    tool_factories: dict[str, Any] = {
        "github_review": GitHubReviewTool,
        "github_label": GitHubLabelTool,
        "github_pr_diff": GitHubPRDiffTool,
        "github_issue": GitHubIssueTool,
        "github_reaction": GitHubReactionTool,
        "github_file": GitHubFileTool,
        "github_checks": GitHubChecksTool,
        "github_search": GitHubSearchTool,
        "web_fetch": lambda: WebFetchTool(workspace=repo_dir),
        "web_search": lambda: WebSearchTool(provider=provider, model=model),
    }
    for tool_name in tools:
        factory = tool_factories.get(tool_name)
        if factory:
            enabled_tools.append(factory())
        else:
            warnings.warn(f"Unknown tool: {tool_name!r}. Available: {list(tool_factories)}")

    agent_loop = AgentLoop(
        bus=MessageBus(),
        provider=provider,
        conversation=conversation,
        model=model,
        max_iterations=max_iterations,
        max_tokens=max_tokens,
        iteration_policy=iteration_policy,
        tools=enabled_tools,
    )

    channel = GitHubChannel(
        trigger=trigger,
        respond_to_issues_opened=respond_to_issues_opened,
        respond_to_prs_opened=respond_to_prs_opened,
    )

    return agent_loop, channel, enabled_tools


async def run() -> None:
    """Parse the GitHub event, run one agent turn, and post the reply."""
    agent_loop, channel, tools = await create()

    event = channel.parse_event()
    if event is None:
        logger.info("No actionable GitHub event — exiting")
        return

    # Let tools capture context from the triggering event (PR number, comment id,
    # head SHA) so the LLM doesn't have to restate it, and surface any
    # system_context() hints as plugin context for this turn.
    inbound = event.to_inbound()
    for tool in tools:
        if hasattr(tool, "on_inbound"):
            tool.on_inbound(inbound)
    plugin_context = [
        ctx
        for tool in tools
        if hasattr(tool, "system_context") and (ctx := tool.system_context())
    ]

    logger.info("Processing {} #{}", event.kind, event.number)
    reply, _ = await agent_loop.process_turn(
        session_id=event.session_key,
        message=event.body,
        channel=channel.name,
        chat_id=str(event.number),
        plugin_context=plugin_context or None,
    )

    await channel.post_comment(event, reply or "")
