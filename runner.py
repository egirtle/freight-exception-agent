"""Runs the Claude agent on one invoice."""
import os


def run_invoice(filename: str):
    from .claude_agent import run_invoice as r
    return r(filename)


def provider_ready() -> tuple[str, bool]:
    return "claude", bool(os.getenv("ANTHROPIC_API_KEY"))
