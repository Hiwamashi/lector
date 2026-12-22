"""Tests für Korrespondenten zusammenführen (Change korrespondenten-zusammenfuehren, Teil 1 und 3):
Paperless-Client, Tabellen und Repository, Zusammenführen und Rückgängig. Paperless ist durch
``httpx.MockTransport`` ersetzt."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from app.config import Settings
from app.correspondent_candidates import CandidateGroup
from app.correspondent_merge import CorrespondentMergeService, MergeError, rule_text
from app.paperless import (
    PaperlessClient,
    PaperlessError,
    PaperlessFieldError,
    PaperlessPermissionError,
)
from app.paperless_sync import PaperlessSync
from app.repository import Repository

BASE = "http://paperless.invalid"


class FakePaperless:
    """Paperless-Ersatz mit Korrespondenten, Dokumentzuordnung, Sammeländerung und Aufträgen."""

    def __init__(self, page_size: int = 100) -> None:
        self.corr: dict[int, dict] = {}
        self.docs: dict[int, int | None] = {}  # Dokument-ID -> Korrespondent-ID
        self.page_size = page_size
        self.requests: list[tuple[str, str, object]] = []
        self.fail: dict[tuple[str, str], httpx.Response] = {}
        self.task_states: list[str] = ["SUCCESS"]  # Antworten von /api/tasks/ nacheinander
        self.apply_bulk = True  # False: Sammeländerung läuft, ändert aber nichts
        self.bulk_calls: list[list[int]] = []
        self.next_id = 100
        self.superuser = True  # Antwort von /api/ui_settings/
        self._task_polls = 0

    def add(self, cid: int, name: str, docs: int = 0, **extra) -> None:
        self.corr[cid] = {
            "id": cid, "name": name, "match": "", "matching_algorithm": 0,
            "is_insensitive": True, "owner": 1,
            "permissions": {"view": {"users": [], "groups": []}, "change": {"users": [], "groups": []}},  # noqa: E501
            **extra,
        }  # fmt: skip
        start = max(self.docs, default=0) + 1
        for n in range(docs):
            self.docs[start + n] = cid

    def docs_of(self, cid: int) -> list[int]:
        return sorted(d for d, c in self.docs.items() if c == cid)

    def _corr_json(self, c: dict) -> dict:
        return {**c, "document_count": len(self.docs_of(c["id"]))}

    def writes(self) -> list[tuple[str, str]]:
        return [(m, p) for m, p, _ in self.requests if m != "GET"]

    def _page(self, request: httpx.Request, items: list[dict]) -> httpx.Response:
        page = int(request.url.params.get("page", 1))
        size = self.page_size
        chunk = items[(page - 1) * size : page * size]
        nxt = None
        if page * size < len(items):
            params = {**dict(request.url.params), "page": page + 1}
            nxt = str(httpx.URL(f"{BASE}{request.url.path}", params=params))
        return httpx.Response(200, json={"count": len(items), "next": nxt, "results": chunk})

    def __call__(self, request: httpx.Request) -> httpx.Response:
        m, p = request.method, request.url.path
        body = json.loads(request.content) if request.content else None
        self.requests.append((m, p, body))
        if (m, p) in self.fail:
            return self.fail[(m, p)]
        q = request.url.params
        if p == "/api/ui_settings/" and m == "GET":
            return httpx.Response(200, json={"user": {"id": 1, "is_superuser": self.superuser}})
        if p == "/api/correspondents/" and m == "GET":
            return self._page(request, [self._corr_json(c) for c in self.corr.values()])
        if p == "/api/correspondents/" and m == "POST":
            if any(c["name"].casefold() == body["name"].casefold() for c in self.corr.values()):
                return httpx.Response(400, json={"name": ["Name ist bereits vergeben"]})
            self.next_id += 1
            self.corr[self.next_id] = {
                "id": self.next_id, "name": body["name"], "match": body["match"],
                "matching_algorithm": body["matching_algorithm"],
                "is_insensitive": body["is_insensitive"], "owner": body.get("owner"),
                "permissions": body.get("set_permissions"),
            }  # fmt: skip
            return httpx.Response(201, json={"id": self.next_id, "name": body["name"]})
        if p.startswith("/api/correspondents/") and m == "DELETE":
            cid = int(p.strip("/").split("/")[-1])
            self.corr.pop(cid, None)
            for d, c in self.docs.items():
                if c == cid:
                    self.docs[d] = None
            return httpx.Response(204)
        if p == "/api/documents/" and m == "GET":
            ids = sorted(self.docs)
            if "correspondent__id" in q:
                ids = [d for d in ids if self.docs[d] == int(q["correspondent__id"])]
            if "id__in" in q:
                wanted = {int(i) for i in q["id__in"].split(",")}
                ids = [d for d in ids if d in wanted]
            return self._page(request, [{"id": d} for d in ids])
        if p == "/api/documents/bulk_edit/" and m == "POST":
            self.bulk_calls.append(body["documents"])
            if self.apply_bulk:
                for d in body["documents"]:
                    self.docs[d] = body["parameters"]["correspondent"]
            return httpx.Response(200, json={"result": "OK", "task_id": "task-1"})
        if p == "/api/tasks/" and m == "GET":
            state = self.task_states[min(self._task_polls, len(self.task_states) - 1)]
            self._task_polls += 1
            if state == "NONE":
                return httpx.Response(200, json=[])
            return httpx.Response(
                200, json=[{"task_id": q["task_id"], "status": state, "result": "kaputt"}]
            )
        return httpx.Response(404)


def make_client(fake: FakePaperless) -> PaperlessClient:
    client = PaperlessClient(BASE, "token")
    client._client = httpx.AsyncClient(base_url=BASE, transport=httpx.MockTransport(fake))
    client.task_poll_interval = 0.0
    client.task_timeout = 0.05
    return client


def make_service(tmp_path, fake: FakePaperless):
    repo = Repository(tmp_path / "t.db")
    cleared: list[int] = []
    service = CorrespondentMergeService(
        repo, lambda: make_client(fake), on_names_changed=lambda: cleared.append(1)
    )
    return service, repo, cleared


def _invoice(repo: Repository, paperless_id: int, name: str) -> int:
    return repo.upsert_invoice(paperless_id=paperless_id, title="R", correspondent=name)


def _telekom() -> FakePaperless:
    fake = FakePaperless()
    fake.add(1, "Telekom", docs=2, matching_algorithm=3, match="Telekom")
    fake.add(2, "Telekom Deutschland GmbH", docs=3)
    return fake


# ---- Paperless-Client (Aufgabe 1.2) ---------------------------------------


async def test_list_correspondents_full_liest_alle_seiten_mit_zaehler():
    fake = FakePaperless(page_size=2)
    for i in range(1, 6):
        fake.add(i, f"K{i}", docs=i)
    async with make_client(fake) as client:
        items = await client.list_correspondents_full()
    assert [c["id"] for c in items] == [1, 2, 3, 4, 5]
    assert [c["document_count"] for c in items] == [1, 2, 3, 4, 5]
    assert all("permissions" in c and "matching_algorithm" in c for c in items)


async def test_document_ids_fuer_korrespondent_ueber_mehrere_seiten():
    fake = FakePaperless(page_size=2)
    fake.add(1, "A", docs=5)
    fake.add(2, "B", docs=2)
    async with make_client(fake) as client:
        assert await client.document_ids_for_correspondent(1) == [1, 2, 3, 4, 5]
        assert await client.document_ids_with_correspondent(1, [2, 3, 6, 7]) == [2, 3]


async def test_set_correspondent_in_bloecken_zu_500():
    fake = FakePaperless()
    fake.add(1, "A", docs=1200)
    fake.add(2, "B")
    async with make_client(fake) as client:
        await client.set_correspondent(list(range(1, 1201)), 2)
    assert [len(c) for c in fake.bulk_calls] == [500, 500, 200]
    assert len(fake.docs_of(2)) == 1200
    # Je Block wurde auf den Auftrag gewartet.
    assert [p for _, p, _ in fake.requests].count("/api/tasks/") == 3


async def test_set_correspondent_wartet_bis_auftrag_fertig():
    fake = FakePaperless()
    fake.add(1, "A", docs=1)
    fake.add(2, "B")
    fake.task_states = ["NONE", "PENDING", "STARTED", "SUCCESS"]
    async with make_client(fake) as client:
        client.task_timeout = 5.0
        await client.set_correspondent([1], 2)
    assert [p for _, p, _ in fake.requests].count("/api/tasks/") == 4


async def test_set_correspondent_ohne_dokumente_ruft_nichts_auf():
    fake = FakePaperless()
    async with make_client(fake) as client:
        await client.set_correspondent([], 2)
    assert fake.requests == []


async def test_set_correspondent_auftrag_scheitert_oder_laeuft_zu_lange():
    fake = FakePaperless()
    fake.add(1, "A", docs=1)
    fake.add(2, "B")
    fake.task_states = ["FAILURE"]
    async with make_client(fake) as client:
        with pytest.raises(PaperlessError, match="kaputt"):
            await client.set_correspondent([1], 2)
    fake.task_states = ["PENDING"]
    fake._task_polls = 0
    async with make_client(fake) as client:
        with pytest.raises(PaperlessError, match="nicht innerhalb"):
            await client.set_correspondent([1], 2)


async def test_403_und_400_werden_eigene_fehler():
    fake = FakePaperless()
    fake.fail[("POST", "/api/documents/bulk_edit/")] = httpx.Response(
        403, json={"detail": "Insufficient permissions"}
    )
    fake.fail[("DELETE", "/api/correspondents/1/")] = httpx.Response(403)
    fake.fail[("POST", "/api/correspondents/")] = httpx.Response(400, json={"name": ["Ungültig"]})
    async with make_client(fake) as client:
        with pytest.raises(PaperlessPermissionError):
            await client.set_correspondent([1], 2)
        with pytest.raises(PaperlessPermissionError):
            await client.delete_correspondent(1)
        with pytest.raises(PaperlessFieldError) as exc:
            await client.create_correspondent_full({"name": "X"})
    assert exc.value.errors == {"name": "Ungültig"}
    fake.fail[("POST", "/api/documents/bulk_edit/")] = httpx.Response(
        400, json={"parameters": ["Korrespondent fehlt"]}
    )
    async with make_client(fake) as client:
        with pytest.raises(PaperlessFieldError):
            await client.set_correspondent([1], 2)


async def test_create_und_delete_correspondent():
    fake = FakePaperless()
    fake.add(1, "Alt", docs=1, matching_algorithm=3, match="alt")
    async with make_client(fake) as client:
        snap = {
            "name": "Neu", "match": "neu", "matching_algorithm": 3, "is_insensitive": False,
            "owner": 7, "permissions": {"view": {"users": [7], "groups": []}},
        }  # fmt: skip
        new_id = await client.create_correspondent_full(snap)
        await client.delete_correspondent(1)
    post = next(b for m, p, b in fake.requests if m == "POST")
    assert post == {
        "name": "Neu", "match": "neu", "matching_algorithm": 3, "is_insensitive": False,
        "owner": 7, "set_permissions": {"view": {"users": [7], "groups": []}},
    }  # fmt: skip
    assert new_id in fake.corr and 1 not in fake.corr
    assert fake.docs[1] is None  # Dokument verliert beim Löschen die Zuordnung


# ---- Tabellen und Repository (Aufgabe 3.1) --------------------------------


def test_schema_legt_drei_tabellen_an(tmp_path):
    repo = Repository(tmp_path / "t.db")
    names = {
        r["name"] for r in repo._conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    assert {
        "correspondent_candidate_runs", "correspondent_merges", "correspondent_not_duplicates"
    } <= names  # fmt: skip


def test_repo_suchlauf_eine_zeile(tmp_path):
    repo = Repository(tmp_path / "t.db")
    assert repo.get_candidate_run() is None
    repo.store_candidate_run("[1]", "ok", None)
    repo.store_candidate_run("[2]", "fehler", "Zeitüberschreitung")
    row = repo.get_candidate_run()
    assert row["groups_json"] == "[2]" and row["ai_status"] == "fehler"
    assert row["ai_error"] == "Zeitüberschreitung"
    rows = repo._conn.execute("SELECT COUNT(*) FROM correspondent_candidate_runs").fetchone()
    assert rows[0] == 1


def test_repo_protokoll_anlegen_lesen_status(tmp_path):
    repo = Repository(tmp_path / "t.db")
    src = [{"id": 1, "name": "Telekom", "settings": {"name": "Telekom"}, "deleted": False}]
    mid = repo.create_correspondent_merge("sascha", 2, "Telekom Deutschland GmbH", src)
    rec = repo.get_correspondent_merge(mid)
    assert rec.status == "laeuft" and rec.user == "sascha" and rec.sources == src
    assert rec.moved == {} and rec.undone_at is None
    repo.update_correspondent_merge(mid, moved={"1": [5, 6]}, status="fertig")
    rec = repo.get_correspondent_merge(mid)
    assert rec.moved == {"1": [5, 6]} and rec.status == "fertig"
    with pytest.raises(ValueError):
        repo.update_correspondent_merge(mid, unsinn=1)
    # Rückgängig beanspruchen: nur einmal, und nur aus fertig/teilweise.
    assert repo.claim_correspondent_undo(mid) == "fertig"
    assert repo.claim_correspondent_undo(mid) is None
    repo.finish_correspondent_undo(mid, {"documents_back": 2})
    rec = repo.get_correspondent_merge(mid)
    assert rec.status == "rueckgaengig" and rec.undone_at
    assert rec.undo_result == {"documents_back": 2}
    assert repo.claim_correspondent_undo(mid) is None
    assert repo.claim_correspondent_undo(999) is None
    other = repo.create_correspondent_merge(None, 3, "X", [])
    assert [r.id for r in repo.list_correspondent_merges()] == [other, mid]
    assert len(repo.list_correspondent_merges(limit=1)) == 1


def test_repo_abgelehnte_gruppen(tmp_path):
    repo = Repository(tmp_path / "t.db")
    key = repo.add_not_duplicate([7, 3, 5], ["C", "A", "B"], "sascha")
    assert key == "3,5,7"
    repo.add_not_duplicate([3, 5, 7], ["C", "A", "B"], "sascha")  # idempotent
    rows = repo.list_not_duplicates()
    assert len(rows) == 1 and rows[0]["ids"] == [3, 5, 7] and rows[0]["names"] == ["C", "A", "B"]
    assert repo.remove_not_duplicate(key) is True
    assert repo.remove_not_duplicate(key) is False
    assert repo.list_not_duplicates() == []


def test_repo_rechnungsnamen_nachziehen(tmp_path):
    repo = Repository(tmp_path / "t.db")
    a = _invoice(repo, 10, "Telekom")
    b = _invoice(repo, 11, "Telekom Deutschland GmbH")
    c = _invoice(repo, 12, "Telekom")  # nicht umgehängt, aber alter Name (veralteter Sync)
    d = _invoice(repo, 13, "Allianz")
    e = _invoice(repo, 14, None)
    changed = repo.rename_invoice_correspondents(
        [10, 11, 14], "Telekom Deutschland GmbH", old_names=["Telekom"]
    )
    assert changed == 3  # a, c, e; b trägt den Namen schon
    names = {i: repo.get_invoice(i).correspondent for i in (a, b, c, d, e)}
    assert names == {
        a: "Telekom Deutschland GmbH", b: "Telekom Deutschland GmbH",
        c: "Telekom Deutschland GmbH", d: "Allianz", e: "Telekom Deutschland GmbH",
    }  # fmt: skip
    # Rückgängig: nur die genannten Dokumente.
    repo.rename_invoice_correspondents([10], "Telekom")
    assert repo.get_invoice(a).correspondent == "Telekom"
    assert repo.get_invoice(c).correspondent == "Telekom Deutschland GmbH"


# ---- Dienst: Vorschau, Merkliste, Suchlauf -------------------------------


def test_rule_text():
    assert rule_text({"matching_algorithm": 0}) == ("keine automatische Zuordnung", False)
    text, has = rule_text({"matching_algorithm": 3, "match": "Telekom"})
    assert has and "Telekom" in text and "Wortfolge" in text


async def test_preview_zeigt_frische_daten_und_summe(tmp_path):
    fake = _telekom()
    service, _, _ = make_service(tmp_path, fake)
    pv = await service.preview(2, [1])
    assert pv.target.name == "Telekom Deutschland GmbH" and pv.target.document_count == 3
    assert [s.name for s in pv.sources] == ["Telekom"]
    assert pv.sources[0].document_count == 2 and pv.sources[0].has_rule
    assert "Telekom" in pv.sources[0].rule_text
    assert pv.documents_to_move == 2 and pv.target_total_after == 5
    assert fake.writes() == []


async def test_preview_fehler(tmp_path):
    service, _, _ = make_service(tmp_path, _telekom())
    with pytest.raises(MergeError) as exc:
        await service.preview(2, [2, 1])
    assert exc.value.kind == "konflikt"
    with pytest.raises(MergeError) as exc:
        await service.preview(2, [])
    assert exc.value.kind == "konflikt"
    with pytest.raises(MergeError) as exc:
        await service.preview(2, [1, 99])
    assert exc.value.kind == "nicht_gefunden" and "#99" in exc.value.message


def test_suchlauf_blendet_abgelehnte_teilmengen_aus(tmp_path):
    service, _, _ = make_service(tmp_path, FakePaperless())
    assert service.last_run() is None
    groups = [
        CandidateGroup([1, 2], "name", verdict="gleich", confidence=0.9, reason="x", keep_id=2),
        CandidateGroup([3, 4], "llm"),
        CandidateGroup([3, 4, 5], "both"),
    ]
    service.store_run(groups, "ok", None)
    run = service.last_run()
    assert run is not None and run.ai_status == "ok" and run.ai_error is None
    assert [g.to_dict() for g in run.groups] == [g.to_dict() for g in groups]
    key = service.reject([3, 4, 5], ["C", "D", "E"], "sascha")
    run = service.last_run()
    assert [g.ids for g in run.groups] == [[1, 2]]  # beide Teilmengen von {3,4,5} weg
    assert [r["key"] for r in service.rejections()] == [key]
    # Kommt ein Eintrag hinzu, ist die Gruppe keine Teilmenge mehr und erscheint wieder.
    service.store_run([CandidateGroup([3, 4, 5, 6], "llm")], "fehler", "Zeitüberschreitung")
    run = service.last_run()
    assert [g.ids for g in run.groups] == [[3, 4, 5, 6]] and run.ai_error == "Zeitüberschreitung"
    assert service.unreject(key) is True
    service.store_run([CandidateGroup([3, 4], "name")], None, None)
    assert [g.ids for g in service.last_run().groups] == [[3, 4]]


# ---- Zusammenführen (Aufgabe 3.2) -----------------------------------------


async def test_merge_erfolg(tmp_path):
    fake = _telekom()
    service, repo, cleared = make_service(tmp_path, fake)
    a = _invoice(repo, 1, "Telekom")
    b = _invoice(repo, 99, "Telekom")  # Rechnung mit altem Namen, nicht umgehängt
    c = _invoice(repo, 4, "Telekom Deutschland GmbH")
    rec = await service.merge(2, [1], "sascha")
    assert rec.status == "fertig" and rec.error is None and rec.user == "sascha"
    assert rec.target_id == 2 and rec.target_name == "Telekom Deutschland GmbH"
    assert rec.moved == {"1": [1, 2]}
    assert rec.sources[0]["deleted"] is True and rec.sources[0]["settings"]["match"] == "Telekom"
    assert rec.sources[0]["settings"]["matching_algorithm"] == 3
    assert 1 not in fake.corr and len(fake.docs_of(2)) == 5
    assert repo.get_invoice(a).correspondent == "Telekom Deutschland GmbH"
    assert repo.get_invoice(b).correspondent == "Telekom Deutschland GmbH"
    assert repo.get_invoice(c).correspondent == "Telekom Deutschland GmbH"
    assert cleared  # Namenscache geleert
    # Reihenfolge: erst umhängen, dann löschen.
    order = [(m, p) for m, p in fake.writes()]
    assert order == [("POST", "/api/documents/bulk_edit/"), ("DELETE", "/api/correspondents/1/")]


async def test_merge_mehrere_quellen(tmp_path):
    fake = _telekom()
    fake.add(3, "Telekom AG", docs=1)
    service, _, _ = make_service(tmp_path, fake)
    rec = await service.merge(2, [1, 3], None)
    assert rec.status == "fertig" and set(rec.moved) == {"1", "3"}
    assert list(fake.corr) == [2] and len(fake.docs_of(2)) == 6


async def test_merge_sammelaenderung_scheitert_kein_loeschen(tmp_path):
    fake = _telekom()
    fake.fail[("POST", "/api/documents/bulk_edit/")] = httpx.Response(
        400, json={"parameters": ["abgelehnt"]}
    )
    service, repo, _ = make_service(tmp_path, fake)
    with pytest.raises(MergeError) as exc:
        await service.merge(2, [1], "sascha")
    assert exc.value.kind == "paperless" and exc.value.merge_id is not None
    assert 1 in fake.corr  # nicht gelöscht
    assert ("DELETE", "/api/correspondents/1/") not in fake.writes()
    rec = repo.get_correspondent_merge(exc.value.merge_id)
    assert rec.status == "teilweise" and rec.error and rec.moved == {"1": [1, 2]}
    assert rec.sources[0]["deleted"] is False


async def test_merge_zweite_quelle_scheitert_erste_bleibt_erledigt(tmp_path):
    fake = _telekom()
    fake.add(3, "Telekom AG", docs=1)
    service, repo, _ = make_service(tmp_path, fake)
    a = _invoice(repo, 1, "Telekom")
    original = fake.__call__

    def flaky(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/api/documents/bulk_edit/":
            if 6 in json.loads(request.content)["documents"]:
                return httpx.Response(500)
        return original(request)

    service._client_factory = lambda: make_client_with(flaky)
    with pytest.raises(MergeError):
        await service.merge(2, [1, 3], "sascha")
    rec = repo.list_correspondent_merges()[0]
    assert rec.status == "teilweise"
    assert [s["deleted"] for s in rec.sources] == [True, False]
    assert 1 not in fake.corr and 3 in fake.corr
    assert repo.get_invoice(a).correspondent == "Telekom Deutschland GmbH"  # nachgezogen


def make_client_with(handler) -> PaperlessClient:
    client = PaperlessClient(BASE, "token")
    client._client = httpx.AsyncClient(base_url=BASE, transport=httpx.MockTransport(handler))
    client.task_poll_interval = 0.0
    client.task_timeout = 0.05
    return client


async def test_merge_403_beim_loeschen(tmp_path):
    fake = _telekom()
    fake.fail[("DELETE", "/api/correspondents/1/")] = httpx.Response(403)
    service, repo, _ = make_service(tmp_path, fake)
    with pytest.raises(MergeError) as exc:
        await service.merge(2, [1], "sascha")
    assert exc.value.kind == "rechte" and "Berechtigung" in exc.value.message
    rec = repo.get_correspondent_merge(exc.value.merge_id)
    assert rec.status == "teilweise" and rec.moved == {"1": [1, 2]}
    assert len(fake.docs_of(2)) == 5  # Dokumente sind umgehängt und im Protokoll
    # Und lassen sich zurückhängen.
    res = await service.undo(rec.id, "sascha")
    assert res.documents_back == 2 and fake.docs_of(1) == [1, 2]
    assert res.restored[0]["created"] is False  # Eintrag existiert noch


async def test_merge_restdokumente_verhindern_loeschen(tmp_path):
    fake = _telekom()
    fake.apply_bulk = False  # Auftrag "erfolgreich", Dokumente bleiben aber beim Alten
    service, repo, _ = make_service(tmp_path, fake)
    with pytest.raises(MergeError) as exc:
        await service.merge(2, [1], "sascha")
    assert exc.value.kind == "paperless" and "2 Dokumente" in exc.value.message
    assert 1 in fake.corr
    assert repo.get_correspondent_merge(exc.value.merge_id).status == "teilweise"


async def test_merge_fehlender_eintrag_legt_kein_protokoll_an(tmp_path):
    service, repo, _ = make_service(tmp_path, _telekom())
    with pytest.raises(MergeError) as exc:
        await service.merge(2, [42], "sascha")
    assert exc.value.kind == "nicht_gefunden" and exc.value.merge_id is None
    assert repo.list_correspondent_merges() == []


async def test_merge_sperre_gegen_parallelen_lauf(tmp_path):
    fake = _telekom()
    service, _, _ = make_service(tmp_path, fake)
    gate = asyncio.Event()
    original = service._read_all

    async def slow(client):
        await gate.wait()
        return await original(client)

    service._read_all = slow  # type: ignore[method-assign]
    first = asyncio.create_task(service.merge(2, [1], "a"))
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    with pytest.raises(MergeError) as exc:
        await service.merge(2, [1], "b")
    assert exc.value.kind == "konflikt"
    gate.set()
    assert (await first).status == "fertig"


# ---- Rückgängig (Aufgabe 3.3) ---------------------------------------------


async def _merged(tmp_path, fake=None):
    fake = fake or _telekom()
    service, repo, cleared = make_service(tmp_path, fake)
    inv = _invoice(repo, 1, "Telekom")
    rec = await service.merge(2, [1], "sascha")
    return service, repo, fake, rec, inv, cleared


async def test_undo_vollstaendig(tmp_path):
    service, repo, fake, rec, inv, cleared = await _merged(tmp_path)
    assert repo.get_invoice(inv).correspondent == "Telekom Deutschland GmbH"
    cleared.clear()
    res = await service.undo(rec.id, "anna")
    assert res.documents_back == 2 and res.skipped == []
    (restored,) = res.restored
    assert restored["name"] == "Telekom" and restored["created"] is True
    new = fake.corr[restored["id"]]
    assert new["name"] == "Telekom" and new["match"] == "Telekom" and new["matching_algorithm"] == 3
    assert new["owner"] == 1 and new["permissions"] is not None
    assert fake.docs_of(restored["id"]) == [1, 2] and len(fake.docs_of(2)) == 3
    assert repo.get_invoice(inv).correspondent == "Telekom"
    assert any("neue ID" in n for n in res.notes)
    assert cleared
    after = repo.get_correspondent_merge(rec.id)
    assert after.status == "rueckgaengig" and after.undone_at
    assert after.undo_result["user"] == "anna" and after.undo_result["documents_back"] == 2


async def test_undo_dokument_inzwischen_anders_zugeordnet(tmp_path):
    fake = _telekom()
    fake.add(3, "Dritter")
    service, repo, fake, rec, _, _ = await _merged(tmp_path, fake)
    fake.docs[2] = 3  # eines der umgehängten Dokumente wanderte weiter
    res = await service.undo(rec.id, "sascha")
    assert res.documents_back == 1 and res.skipped == [2]
    assert fake.docs[2] == 3 and fake.docs[1] == res.restored[0]["id"]
    assert any("anders zugeordnet" in n for n in res.notes)


async def test_undo_name_existiert_schon(tmp_path):
    service, repo, fake, rec, _, _ = await _merged(tmp_path)
    fake.add(50, "telekom", match="x")  # gleicher Name, andere Groß-/Kleinschreibung
    res = await service.undo(rec.id, "sascha")
    assert res.restored[0]["id"] == 50 and res.restored[0]["created"] is False
    assert fake.docs_of(50) == [1, 2]
    assert fake.corr[50]["match"] == "x"  # vorhandener Eintrag bleibt unverändert
    assert any("gibt es in Paperless wieder" in n for n in res.notes)
    assert ("POST", "/api/correspondents/") not in fake.writes()


async def test_undo_bleibender_eintrag_geloescht(tmp_path):
    service, repo, fake, rec, _, _ = await _merged(tmp_path)
    del fake.corr[2]
    entries = await service.merges_overview()
    assert entries[0].undo_possible is False
    with pytest.raises(MergeError) as exc:
        await service.undo(rec.id, "sascha")
    assert exc.value.kind == "konflikt"
    assert repo.get_correspondent_merge(rec.id).status == "fertig"  # Status zurückgesetzt


async def test_undo_doppelt_und_unbekannt(tmp_path):
    service, repo, fake, rec, _, _ = await _merged(tmp_path)
    assert (await service.merges_overview())[0].undo_possible is True
    await service.undo(rec.id, "sascha")
    entry = (await service.merges_overview())[0]
    assert entry.undo_possible is False and entry.merge.status == "rueckgaengig"
    with pytest.raises(MergeError) as exc:
        await service.undo(rec.id, "sascha")
    assert exc.value.kind == "konflikt"
    with pytest.raises(MergeError) as exc:
        await service.undo(999, "sascha")
    assert exc.value.kind == "nicht_gefunden"


async def test_undo_fehler_stellt_status_wieder_her(tmp_path):
    service, repo, fake, rec, _, _ = await _merged(tmp_path)
    fake.fail[("POST", "/api/correspondents/")] = httpx.Response(403)
    with pytest.raises(MergeError) as exc:
        await service.undo(rec.id, "sascha")
    assert exc.value.kind == "rechte"
    assert repo.get_correspondent_merge(rec.id).status == "fertig"
    del fake.fail[("POST", "/api/correspondents/")]
    res = await service.undo(rec.id, "sascha")  # erneuter Versuch klappt
    assert res.documents_back == 2


async def test_merges_overview_zaehlt_dokumente_und_begrenzt(tmp_path):
    service, repo, fake, rec, _, _ = await _merged(tmp_path)
    entries = await service.merges_overview(limit=50)
    assert len(entries) == 1 and entries[0].document_count == 2
    assert entries[0].merge.id == rec.id and entries[0].undo_possible
    assert await service.merges_overview(limit=0) == []


# ---- Aufbau aus vorhandenen Objekten --------------------------------------


async def test_from_sync_nutzt_client_weg_und_cache(tmp_path):
    fake = _telekom()
    sync = PaperlessSync(
        Settings(PAPERLESS_URL=BASE, PAPERLESS_TOKEN="token"), Repository(tmp_path / "s.db")
    )
    sync._paperless = lambda: make_client(fake)  # type: ignore[method-assign]
    sync._name_cache["correspondent"] = (0.0, {1: "Telekom"})
    sync._name_cache["tag"] = (0.0, {1: "Auto"})
    sync._name_misses[("correspondent", 9)] = 0.0
    service = CorrespondentMergeService.from_sync(sync)
    rec = await service.merge(2, [1], "sascha")
    assert rec.status == "fertig"
    assert "correspondent" not in sync._name_cache and "tag" in sync._name_cache
    assert ("correspondent", 9) not in sync._name_misses


# ---- Review-Befunde: Superuser, Teilergebnis, Abbruch, Rückgängig ----------


async def test_merge_ohne_superuser_wird_vor_dem_ersten_schreiben_abgelehnt(tmp_path):
    fake = _telekom()
    fake.superuser = False
    service, repo, cleared = make_service(tmp_path, fake)
    with pytest.raises(MergeError) as exc:
        await service.merge(2, [1], "sascha")
    assert exc.value.kind == "rechte" and "Superuser" in exc.value.message
    assert exc.value.merge_id is None and repo.list_correspondent_merges() == []
    assert fake.writes() == [] and 1 in fake.corr and not cleared


async def test_preview_meldet_fehlenden_superuser_und_aendert_nichts(tmp_path):
    fake = _telekom()
    service, _, _ = make_service(tmp_path, fake)
    assert (await service.preview(2, [1])).superuser is True
    fake.superuser = False
    assert (await service.preview(2, [1])).superuser is False
    assert fake.writes() == []


async def test_client_is_superuser_liest_ui_settings():
    fake = FakePaperless()
    async with make_client(fake) as client:
        assert await client.is_superuser() is True
        fake.superuser = False
        assert await client.is_superuser() is False
    assert fake.requests[0][:2] == ("GET", "/api/ui_settings/")


def test_suchlauf_reduziert_auf_existierende_ids_vor_der_teilmengenpruefung(tmp_path):
    service, _, _ = make_service(tmp_path, FakePaperless())
    service.store_run(
        [CandidateGroup([3, 4, 5], "name"), CandidateGroup([6, 7], "name"),
         CandidateGroup([1, 2], "name")], "ok", None
    )  # fmt: skip
    service.reject([3, 4], ["C", "D"], "sascha")  # angezeigt wurde die Gruppe ohne die tote ID 5
    assert [g.ids for g in service.last_run().groups] == [[3, 4, 5], [6, 7], [1, 2]]
    run = service.last_run({1, 2, 3, 4, 6})
    assert [g.ids for g in run.groups] == [[1, 2]]  # {3,4} abgelehnt, {6} unter 2


async def _teilweise_umhaengen(tmp_path, count_fails: bool = False):
    """Quelle 1 (Dokumente 1, 2): Die Sammeländerung hängt nur Dokument 1 um und meldet 500."""
    fake = _telekom()
    service, repo, cleared = make_service(tmp_path, fake)
    a = _invoice(repo, 1, "Telekom")
    b = _invoice(repo, 2, "Telekom")
    original = fake.__call__
    counts = {"src": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        path, q = request.url.path, request.url.params
        if request.method == "POST" and path == "/api/documents/bulk_edit/":
            fake.docs[1] = 2
            return httpx.Response(500)
        if path == "/api/documents/" and q.get("correspondent__id") == "1":
            counts["src"] += 1
            if count_fails and counts["src"] >= 2:
                return httpx.Response(500)
        return original(request)

    service._client_factory = lambda: make_client_with(handler)
    return service, repo, fake, a, b, cleared


async def test_teilergebnis_benennt_rechnungen_der_umgehaengten_dokumente(tmp_path):
    service, repo, fake, a, b, cleared = await _teilweise_umhaengen(tmp_path)
    with pytest.raises(MergeError):
        await service.merge(2, [1], "sascha")
    assert 1 in fake.corr  # Quelle nicht gelöscht
    assert repo.get_invoice(a).correspondent == "Telekom Deutschland GmbH"  # umgehängt
    assert repo.get_invoice(b).correspondent == "Telekom"  # liegt noch bei der Quelle
    assert cleared


async def test_teilergebnis_ohne_nachzaehlen_aendert_keinen_namen(tmp_path):
    service, repo, fake, a, b, _ = await _teilweise_umhaengen(tmp_path, count_fails=True)
    with pytest.raises(MergeError):
        await service.merge(2, [1], "sascha")
    assert repo.get_invoice(a).correspondent == "Telekom"
    assert repo.get_invoice(b).correspondent == "Telekom"
    assert repo.list_correspondent_merges()[0].status == "teilweise"


async def test_unerwartete_ausnahme_zieht_nach_setzt_status_und_wird_weitergereicht(tmp_path):
    fake = _telekom()
    fake.add(3, "Telekom AG", docs=1)
    service, repo, cleared = make_service(tmp_path, fake)
    a = _invoice(repo, 1, "Telekom")
    original = fake.__call__

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/api/documents/bulk_edit/":
            if 6 in json.loads(request.content)["documents"]:
                raise RuntimeError("kaputt")
        return original(request)

    service._client_factory = lambda: make_client_with(handler)
    with pytest.raises(RuntimeError):
        await service.merge(2, [1, 3], "sascha")
    rec = repo.list_correspondent_merges()[0]
    assert rec.status == "teilweise" and "Unerwarteter Fehler" in rec.error
    assert "kaputt" in rec.error
    assert [s["deleted"] for s in rec.sources] == [True, False]
    assert repo.get_invoice(a).correspondent == "Telekom Deutschland GmbH"
    assert cleared
    assert not service._lock.locked()


async def test_abbruch_wird_nicht_geschluckt_und_status_gesetzt(tmp_path):
    fake = _telekom()
    service, repo, cleared = make_service(tmp_path, fake)
    original = fake.__call__

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/api/documents/bulk_edit/":
            raise asyncio.CancelledError
        return original(request)

    service._client_factory = lambda: make_client_with(handler)
    with pytest.raises(asyncio.CancelledError):
        await service.merge(2, [1], "sascha")
    rec = repo.list_correspondent_merges()[0]
    assert rec.status == "teilweise" and rec.error and cleared


async def test_undo_gleichnamige_eintraege_nicht_eindeutig_meldet_konflikt(tmp_path):
    service, repo, fake, rec, _, _ = await _merged(tmp_path)
    fake.corr[50] = {**fake.corr[2], "id": 50, "name": "Telekom"}
    fake.corr[51] = {**fake.corr[2], "id": 51, "name": "TELEKOM"}
    with pytest.raises(MergeError) as exc:
        await service.undo(rec.id, "sascha")
    assert exc.value.kind == "konflikt" and "Telekom" in exc.value.message
    assert repo.get_correspondent_merge(rec.id).status == "fertig"  # erneut versuchbar
    assert fake.docs_of(50) == [] and fake.docs_of(51) == []


async def test_undo_nutzt_nie_den_bleibenden_eintrag_als_gleichnamigen(tmp_path):
    service, repo, fake, rec, _, _ = await _merged(tmp_path)
    fake.corr[2]["name"] = "telekom"  # bleibender Eintrag heißt jetzt wie die Quelle
    with pytest.raises(MergeError) as exc:
        await service.undo(rec.id, "sascha")  # neu anlegen scheitert am Namenskonflikt (400)
    assert exc.value.kind == "konflikt"
    assert len(fake.docs_of(2)) == 5  # nichts auf den bleibenden Eintrag zurück verschoben
