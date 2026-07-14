"""Claude Agent SDK wrapper (Task 3).

Exposes a single sync function ``generate_summary_text`` that performs a one-shot,
tool-less text generation via the Claude Agent SDK. The SDK authenticates through
the locally installed & logged-in Claude Code CLI (no API key required); if a
credential is needed it may be supplied via CLAUDE_CODE_OAUTH_TOKEN or
ANTHROPIC_API_KEY.

Any failure (SDK missing, CLI missing, auth/network error) returns ``None`` so the
caller can fall back to the deterministic summarizer — the pipeline never breaks.
"""

from __future__ import annotations

import logging
from typing import Optional

from app import config

logger = logging.getLogger(__name__)


def sdk_available() -> bool:
    try:
        import claude_agent_sdk  # noqa: F401

        return True
    except Exception:  # pragma: no cover - import guard
        return False


def generate_summary_text(
    system_prompt: str, user_prompt: str, model: Optional[str] = None
) -> Optional[str]:
    """Return the model's text, or ``None`` on any failure."""
    if not config.USE_LLM:
        return None
    if not sdk_available():
        logger.warning("claude-agent-sdk not importable; using fallback summarizer.")
        return None

    model = model or config.LLM_MODEL
    try:
        import anyio
        from claude_agent_sdk import (
            AssistantMessage,
            ClaudeAgentOptions,
            TextBlock,
            query,
        )

        async def _run() -> str:
            options = ClaudeAgentOptions(
                model=model,
                system_prompt=system_prompt,
                max_turns=1,
                allowed_tools=[],  # pure text generation, no tools
            )
            chunks: list[str] = []
            async for message in query(prompt=user_prompt, options=options):
                if isinstance(message, AssistantMessage):
                    for block in message.content:
                        if isinstance(block, TextBlock):
                            chunks.append(block.text)
            return "".join(chunks).strip()

        text = anyio.run(_run)
        return text or None
    except Exception as exc:  # broad by design: fall back on ANY runtime issue
        logger.warning("LLM summary generation failed (%s); using fallback.", exc)
        return None
