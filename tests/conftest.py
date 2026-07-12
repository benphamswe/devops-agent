"""Shared test fixtures.

Settings() is instantiated at import time in src/core/config.py and several fields
are required, so we inject dummy values into the environment BEFORE any app module is
imported. conftest.py is loaded by pytest before the test modules in this directory,
so this runs first.
"""
import os

os.environ.setdefault("GITHUB_TOKEN", "test-token")
os.environ.setdefault("GITHUB_OWNER", "test-owner")
os.environ.setdefault("GITHUB_REPO", "test-repo")
os.environ.setdefault("SLACK_BOT_TOKEN", "xoxb-test")
os.environ.setdefault("SLACK_APP_TOKEN", "xapp-test")
os.environ.setdefault("SLACK_SIGNING_SECRET", "test-secret")
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://t:t@localhost:5432/t")


def make_finding(**kwargs):
    """Build a transient Finding entity for tests (no session, no DB).

    Unset mapped columns read back as None on a transient instance, which is exactly
    what the pure scoring/grouping helpers expect.
    """
    from app.domain.entities.finding import Finding

    return Finding(**kwargs)
