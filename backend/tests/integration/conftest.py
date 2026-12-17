"""Integration fixtures shared across files: the messaging ``env`` (an organization with a
connected number on the fake Meta) is reused by the media tests."""

from tests.integration.test_messaging import env, fake, meta, test_settings

__all__ = ["env", "fake", "meta", "test_settings"]
