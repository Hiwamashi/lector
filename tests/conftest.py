"""Gemeinsame Test-Einstellungen."""

from __future__ import annotations

import pytest

from app import dateiauslieferung


@pytest.fixture(autouse=True)
def _leere_original_suche():
    """Der Negativcache der Original-Suche lebt im Modul `dateiauslieferung` und überdauert
    anders als früher in `main` das Neuladen der App; Vorgangs-IDs wiederholen sich je Test."""
    dateiauslieferung._ORIGINAL_MISS.clear()
    yield
    dateiauslieferung._ORIGINAL_MISS.clear()
