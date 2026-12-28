"""Agenten-Tokens: Migration, Repository und app/mcp/tokens.py (Change agenten-mcp-zugang)."""

import logging
import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from app.db import connect, init_db
from app.mcp import tokens
from app.repository import AgentTokenNameTakenError, Repository

T0 = datetime(2026, 12, 1, 12, 0, 0, tzinfo=UTC)


@pytest.fixture
def repo(tmp_path):
    return Repository(tmp_path / "lector.db")


def _neu(repo, name="Frieda", tier=1, valid_days=90, now=T0):
    return tokens.create_token(
        repo, name=name, tier=tier, created_by="sascha", valid_days=valid_days, now=now
    )


# ---- Migration / Schema ----------------------------------------------------


def test_init_db_zweimal_legt_tabellen_einmal_an_und_laesst_daten_stehen(tmp_path):
    conn = connect(tmp_path / "lector.db")
    init_db(conn)
    conn.execute(
        "INSERT INTO agent_tokens (name, tier, token_hash, token_prefix, created_at) "
        "VALUES ('a', 0, 'h', 'p', '2026-12-01 00:00:00')"
    )
    conn.commit()
    init_db(conn)
    assert conn.execute("SELECT COUNT(*) FROM agent_tokens").fetchone()[0] == 1
    tabellen = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master")}
    assert {"agent_tokens", "agent_calls"} <= tabellen
    conn.close()


def test_agent_tabellen_entstehen_in_datenbank_ohne_sie(tmp_path):
    """Bestehende Datenbank (ältere Tabellen vorhanden, Agenten-Tabellen fehlen)."""
    pfad = tmp_path / "lector.db"
    erste = Repository(pfad)
    erste._conn.execute("DROP TABLE agent_calls")
    erste._conn.execute("DROP TABLE agent_tokens")
    erste._conn.commit()
    erste.close()
    zweite = Repository(pfad)
    assert zweite.list_agent_tokens() == []
    zweite.close()


@pytest.mark.parametrize("tier", [-1, 3])
def test_check_auf_tier_greift(repo, tier):
    with pytest.raises(sqlite3.IntegrityError):
        repo._conn.execute(
            "INSERT INTO agent_tokens (name, tier, token_hash, token_prefix, created_at) "
            "VALUES ('x', ?, 'h', 'p', '2026-12-01 00:00:00')",
            (tier,),
        )


def test_token_hash_ist_eindeutig(repo):
    sql = (
        "INSERT INTO agent_tokens (name, tier, token_hash, token_prefix, created_at) "
        "VALUES (?, 0, 'gleich', 'p', '2026-12-01 00:00:00')"
    )
    repo._conn.execute(sql, ("a",))
    with pytest.raises(sqlite3.IntegrityError):
        repo._conn.execute(sql, ("b",))


def test_check_auf_outcome_greift(repo):
    record, _ = _neu(repo)
    with pytest.raises(sqlite3.IntegrityError):
        repo._conn.execute(
            "INSERT INTO agent_calls (token_id, actor, tool, outcome, created_at) "
            "VALUES (?, 'agent:x', 't', 'vielleicht', '2026-12-01 00:00:00')",
            (record.id,),
        )


# ---- Repository ------------------------------------------------------------


def test_anlegen_und_laden_per_hash(repo):
    record, klartext = _neu(repo)
    assert record.name == "Frieda" and record.tier == 1 and record.created_by == "sascha"
    assert record.status(T0) == "aktiv"
    geladen = repo.get_agent_token_by_hash(tokens.hash_token(klartext))
    assert geladen is not None and geladen.id == record.id
    assert repo.get_agent_token_by_hash("unbekannt") is None
    assert repo.get_agent_token(record.id).name == "Frieda"


def test_name_unter_aktiven_tokens_eindeutig(repo):
    erstes, _ = _neu(repo)
    with pytest.raises(AgentTokenNameTakenError):
        _neu(repo)
    # nach Widerruf ist der Name wieder frei
    assert repo.revoke_agent_token(erstes.id, "sascha", now=T0)
    _neu(repo)
    # abgelaufene Tokens blockieren den Namen ebenfalls nicht
    _neu(repo, name="Bernd", valid_days=30)
    _neu(repo, name="Bernd", now=T0 + timedelta(days=31))


def test_fehlgeschlagenes_anlegen_hinterlaesst_keine_offene_transaktion(repo):
    _neu(repo)
    with pytest.raises(AgentTokenNameTakenError):
        _neu(repo)
    assert not repo._conn.in_transaction
    _neu(repo, name="Anderer")


def test_liste_widerruf_und_status(repo):
    a, _ = _neu(repo, name="A", valid_days=30)
    b, _ = _neu(repo, name="B", valid_days=None, now=T0 + timedelta(seconds=1))
    c, _ = _neu(repo, name="C", now=T0 + timedelta(seconds=2))
    assert repo.revoke_agent_token(c.id, "sascha", now=T0 + timedelta(hours=1))
    assert not repo.revoke_agent_token(c.id, "anderer")  # zweiter Widerruf ändert nichts
    assert not repo.revoke_agent_token(9999, "sascha")
    spaeter = T0 + timedelta(days=40)
    status = {t.name: t.status(spaeter) for t in repo.list_agent_tokens()}
    assert status == {"A": "abgelaufen", "B": "aktiv", "C": "widerrufen"}
    assert [t.name for t in repo.list_agent_tokens()] == ["C", "B", "A"]
    assert repo.get_agent_token(c.id).revoked_by == "sascha"
    assert b.expires_at is None


def test_last_used_hoechstens_je_minute(repo):
    record, _ = _neu(repo)
    assert repo.touch_agent_token(record.id, T0)
    assert not repo.touch_agent_token(record.id, T0 + timedelta(seconds=30))
    assert repo.get_agent_token(record.id).last_used_at == "2026-12-01 12:00:00"
    assert repo.touch_agent_token(record.id, T0 + timedelta(seconds=61))
    assert repo.get_agent_token(record.id).last_used_at == "2026-12-01 12:01:01"


def test_agent_calls_schreiben_und_letzte_n_lesen(repo):
    record, _ = _neu(repo)
    for i in range(5):
        repo.add_agent_call(
            token_id=record.id,
            actor="agent:Frieda",
            tool="set_paid",
            outcome="ok" if i % 2 == 0 else "abgelehnt",
            target=f"inv:{i}",
            message=None if i else "Hinweis",
            now=T0 + timedelta(minutes=i),
        )
    letzte = repo.list_agent_calls(limit=3)
    assert [c.target for c in letzte] == ["inv:4", "inv:3", "inv:2"]
    assert letzte[0].actor == "agent:Frieda" and letzte[0].outcome == "ok"
    assert len(repo.list_agent_calls()) == 5
    assert repo.list_agent_calls()[-1].message == "Hinweis"


# ---- app/mcp/tokens.py -----------------------------------------------------


def test_erzeugen_format_hash_praefix():
    wert, hash_, prefix = tokens.generate_token()
    assert wert.startswith("lec_mcp_")
    geheimnis = wert[len("lec_mcp_"):]
    assert len(geheimnis) >= 43  # token_urlsafe(32)
    assert prefix == geheimnis[:8]
    assert hash_ == tokens.hash_token(wert) and len(hash_) == 64
    assert tokens.generate_token()[0] != wert


def test_create_token_speichert_nur_hash(repo):
    record, klartext = _neu(repo)
    assert klartext not in repr(record)
    zeilen = repo._conn.execute("SELECT * FROM agent_tokens").fetchall()
    assert all(klartext not in str(tuple(z)) for z in zeilen)
    assert record.token_prefix == klartext[len("lec_mcp_"):][:8]


@pytest.mark.parametrize(
    ("tage", "erwartet"),
    [(30, "2026-12-31 12:00:00"), (90, "2027-03-01 12:00:00"), (365, "2027-12-01 12:00:00"),
     (None, None)],
)
def test_gueltigkeit(repo, tage, erwartet):
    record, _ = _neu(repo, valid_days=tage)
    assert record.expires_at == erwartet


@pytest.mark.parametrize(
    "kwargs",
    [
        {"name": "  "},
        {"name": "x" * 65},
        {"name": "zwei\nZeilen"},
        {"name": "tab\tulator"},
        {"tier": 3},
        {"tier": -1},
        {"valid_days": 7},
    ],
)
def test_create_token_validiert(repo, kwargs):
    with pytest.raises(ValueError):
        _neu(repo, **kwargs)


def test_create_token_name_getrimmt_und_64_zeichen_ok(repo):
    record, _ = _neu(repo, name="  " + "x" * 64 + " ")
    assert record.name == "x" * 64


@pytest.mark.parametrize("praefix", ["", "Bearer ", "bearer ", "BEARER  "])
def test_pruefen_mit_und_ohne_bearer(repo, praefix):
    record, klartext = _neu(repo)
    gefunden = tokens.verify_header(repo, praefix + klartext, now=T0)
    assert gefunden is not None and gefunden.id == record.id


def test_pruefen_unbekannt_leer_und_falsches_format(repo):
    _neu(repo)
    assert tokens.verify_header(repo, None) is None
    assert tokens.verify_header(repo, "") is None
    assert tokens.verify_header(repo, "Bearer ") is None
    assert tokens.verify_header(repo, "Bearer lec_mcp_unbekannt") is None
    assert tokens.verify_header(repo, "Bearer anderer-schluessel") is None
    assert tokens.verify_header(repo, "Basic abc") is None


def test_pruefen_widerrufen_und_abgelaufen(repo):
    record, klartext = _neu(repo, valid_days=30)
    assert tokens.verify_header(repo, klartext, now=T0 + timedelta(days=29)) is not None
    assert tokens.verify_header(repo, klartext, now=T0 + timedelta(days=30)) is None
    repo.revoke_agent_token(record.id, "sascha", now=T0)
    assert tokens.verify_header(repo, klartext, now=T0) is None


def test_pruefen_unbegrenzt_bleibt_gueltig(repo):
    _, klartext = _neu(repo, valid_days=None)
    assert tokens.verify_header(repo, klartext, now=T0 + timedelta(days=5000)) is not None


def test_pruefen_fail_closed_bei_datenbankfehler(repo, caplog):
    _, klartext = _neu(repo)

    def kaputt(_hash):
        raise sqlite3.OperationalError("database is locked")

    repo.get_agent_token_by_hash = kaputt
    with caplog.at_level(logging.DEBUG):
        assert tokens.verify_header(repo, "Bearer " + klartext) is None
    assert klartext not in caplog.text
    assert "OperationalError" in caplog.text


def test_touch_schreibt_hoechstens_je_minute_und_schluckt_fehler(repo, caplog):
    record, _ = _neu(repo)
    tokens.touch(repo, record, T0)
    tokens.touch(repo, record, T0 + timedelta(seconds=10))
    assert repo.get_agent_token(record.id).last_used_at == "2026-12-01 12:00:00"

    def kaputt(*_a, **_k):
        raise sqlite3.OperationalError("locked")

    repo.touch_agent_token = kaputt
    tokens.touch(repo, record, T0)  # wirft nicht


def test_kein_token_wert_in_logs_oder_exceptions(repo, caplog):
    record, klartext = _neu(repo)
    with caplog.at_level(logging.DEBUG):
        tokens.verify_header(repo, "Bearer " + klartext, now=T0)
        tokens.verify_header(repo, "Bearer " + klartext + "x", now=T0)
        tokens.touch(repo, record, T0)
        repo.revoke_agent_token(record.id, "sascha", now=T0)
        tokens.verify_header(repo, "Bearer " + klartext, now=T0)
    assert klartext not in caplog.text
    # Fehlertexte: Namenskonflikt und Validierung nennen den Wert nicht
    _, zweiter = _neu(repo, name="Zweiter")
    for kwargs in ({"name": "Zweiter"}, {"tier": 9}, {"valid_days": 1}):
        with pytest.raises(Exception) as info:
            _neu(repo, **kwargs)
        assert klartext not in str(info.value) and zweiter not in str(info.value)
        assert zweiter not in repr(info.value)
