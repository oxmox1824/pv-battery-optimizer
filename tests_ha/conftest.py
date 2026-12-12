"""Integrationstests mit echtem Home Assistant.

Benoetigt: pip install pytest-homeassistant-custom-component
Ausfuehren aus dem Repo-Wurzelverzeichnis: pytest tests_ha/
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

pytest_plugins = "pytest_homeassistant_custom_component"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield
