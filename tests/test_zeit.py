"""Ortszeit unabhängig von der Systemzeit des Containers (Change fork-rueckfluss)."""

from datetime import UTC, datetime

import pytest

from app import zeit
from app.main import _fmt_date, _fmt_dt


@pytest.fixture(autouse=True)
def _zone_neu_laden():
    zeit.zone.cache_clear()
    yield
    zeit.zone.cache_clear()


def test_standard_ist_europe_berlin_auch_ohne_tz(monkeypatch):
    monkeypatch.delenv("TZ", raising=False)
    assert zeit.zone().key == "Europe/Berlin"


def test_unbekannte_zone_faellt_auf_berlin_zurueck(monkeypatch):
    monkeypatch.setenv("TZ", "Mars/Olympus")
    assert zeit.zone().key == "Europe/Berlin"


def test_zone_stammt_aus_tz(monkeypatch):
    monkeypatch.setenv("TZ", "America/New_York")
    assert zeit.zone().key == "America/New_York"


def test_anzeige_in_mez_und_mesz(monkeypatch):
    monkeypatch.delenv("TZ", raising=False)
    assert _fmt_dt(datetime(2026, 12, 2, 13, 19, tzinfo=UTC)) == "02.12.2026 14:19"
    assert _fmt_dt(datetime(2026, 7, 1, 10, 0, tzinfo=UTC)) == "01.07.2026 12:00"
    assert _fmt_date(datetime(2026, 12, 1, 23, 30, tzinfo=UTC)) == "02.12.2026"


def test_naive_werte_gelten_als_utc(monkeypatch):
    monkeypatch.delenv("TZ", raising=False)
    assert zeit.ortszeit(datetime(2026, 12, 1, 23, 5)).strftime("%d.%m. %H:%M") == "02.12. 00:05"


def test_zonendaten_kommen_aus_tzdata_nicht_vom_system(monkeypatch):
    """ZoneInfo darf auch ohne System-Zonendaten finden: Suchpfad leeren, tzdata bleibt."""
    import zoneinfo

    monkeypatch.setattr(zoneinfo, "TZPATH", ())
    zoneinfo.ZoneInfo.clear_cache()
    try:
        assert zeit.zone().key == "Europe/Berlin"
        assert zeit.ortszeit(datetime(2026, 7, 1, 10, 0, tzinfo=UTC)).hour == 12
    finally:
        zoneinfo.ZoneInfo.clear_cache()
