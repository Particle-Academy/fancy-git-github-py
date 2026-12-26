"""GitHub and GitHub Enterprise adapter for fancy-git."""

from __future__ import annotations

from .provider import DEFAULT_BASE_URL, GitHubProvider, TokenSource, next_link

__all__ = ["DEFAULT_BASE_URL", "GitHubProvider", "TokenSource", "next_link"]

__version__ = "0.1.0"
