"""Shared fixtures for the enisyst tests.

Author: Sascha Speidel
Created: 2026-12-28
"""

import pytest


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Let Home Assistant load the integration from custom_components."""
