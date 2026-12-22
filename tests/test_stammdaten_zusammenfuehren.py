"""Tests für Stammdaten zusammenführen, Teil Paperless-Zugriff und Dienst (Change
stammdaten-zusammenfuehren, Aufgaben 1.2, 2.1, 2.2, 2.3): Dokumenttypen und Tags im Client, Art
in Tabellen und Repository, Dienst mit Art, geschützte Einträge. Paperless ist durch
httpx.MockTransport ersetzt."""

from __future__ import annotations

import json
import sqlite3

import httpx
import pytest

from app.config import Settings
from app.masterdata_candidates import CandidateGroup
from app.masterdata_kinds import CORRESPONDENT, DOCUMENT_TYPE, TAG, get_kind
from app.masterdata_merge import MasterdataMergeService, MergeError
from app.paperless import PaperlessClient, PaperlessError
from app.paperless_sync import PaperlessSync
from app.repository import Repository

BASE = "http://paperless.invalid"

PATHS = {
    "/api/correspondents/": "correspondent",
    "/api/document_types/": "document_type",
    "/api/tags/": "tag",
}


class FakeStammdaten:
    """Paperless-Ersatz für alle drei Arten.

    Dokumente tragen einen Korrespondenten, einen Dokumenttyp und eine Menge Tags. Tags haben
    optional einen Ober-Tag (parent); modify_tags hängt die Ober-Tags mit an und nimmt beim
    Entfernen die Unter-Tags mit ab (wie Paperless-ngx).
    """

    def __init__(self, page_size: int = 100) -> None:
        self.items: dict[str, dict[int, dict]] = {
            "correspondent": {}, "document_type": {}, "tag": {}
        }  # fmt: skip
        self.docs: dict[int, dict] = {}
        self.page_size = page_size
        self.requests: list[tuple[str, str, object, dict]] = []
        self.task_states: list[str] = ["SUCCESS"]
        self._polls = 0
        self.superuser = True
        self.next_id = 100

    def add(self, kind: str, eid: int, name: str, **extra) -> None:
        self.items[kind][eid] = {
            "id": eid, "name": name, "match": "", "matching_algorithm": 0,
            "is_insensitive": True, "owner": 1,
            "permissions": {"view": {"users": [], "groups": []}, "change": {"users": [], "groups": []}},  # noqa: E501
            **extra,
        }  # fmt: skip

    def doc(self, did: int, *, correspondent=None, document_type=None, tags=()) -> None:
        self.docs[did] = {
            "correspondent": correspondent, "document_type": document_type, "tags": set(tags)
        }  # fmt: skip

    def writes(self) -> list[tuple[str, str]]:
        return [(m, p) for m, p, _, _ in self.requests if m != "GET"]

    def _matches(self, kind: str, eid: int, d: dict) -> bool:
        if kind == "correspondent":
            return d["correspondent"] == eid
        if kind == "document_type":
            return d["document_type"] == eid
        return eid in d["tags"]

    def _count(self, kind: str, eid: int) -> int:
        return sum(1 for d in self.docs.values() if self._matches(kind, eid, d))

    def _page(self, request: httpx.Request, items: list[dict]) -> httpx.Response:
        page = int(request.url.params.get("page", 1))
        size = self.page_size
        nxt = None
        if page * size < len(items):
            params = {**dict(request.url.params), "page": page + 1}
            nxt = str(httpx.URL(f"{BASE}{request.url.path}", params=params))
        chunk = items[(page - 1) * size : page * size]
        return httpx.Response(200, json={"count": len(items), "next": nxt, "results": chunk})

    def _children(self, tag_id: int) -> list[int]:
        return [i for i, t in self.items["tag"].items() if t.get("parent") == tag_id]

    def _ancestors(self, tag_id: int) -> list[int]:
        out: list[int] = []
        parent = self.items["tag"].get(tag_id, {}).get("parent")
        while parent is not None:
            out.append(parent)
            parent = self.items["tag"].get(parent, {}).get("parent")
        return out

    def _descendants(self, tag_id: int) -> list[int]:
        out: list[int] = []
        for c in self._children(tag_id):
            out += [c, *self._descendants(c)]
        return out

    def __call__(self, request: httpx.Request) -> httpx.Response:
        m, p = request.method, request.url.path
        body = json.loads(request.content) if request.content else None
        q = request.url.params
        self.requests.append((m, p, body, dict(q)))
        if p == "/api/ui_settings/" and m == "GET":
            return httpx.Response(200, json={"user": {"id": 1, "is_superuser": self.superuser}})
        if p in PATHS and m == "GET":
            kind = PATHS[p]
            rows = [
                {**e, "document_count": self._count(kind, e["id"])}
                for e in self.items[kind].values()
            ]
            if kind == "tag":
                for r in rows:
                    r["children"] = [self.items["tag"][c] for c in self._children(r["id"])]
            return self._page(request, rows)
        if p in PATHS and m == "POST":
            kind = PATHS[p]
            taken = {e["name"].casefold() for e in self.items[kind].values()}
            if body["name"].casefold() in taken:
                return httpx.Response(400, json={"name": ["Name ist bereits vergeben"]})
            self.next_id += 1
            extra = {k: body[k] for k in ("color", "is_inbox_tag", "parent") if k in body}
            self.add(kind, self.next_id, body["name"], match=body["match"],
                     matching_algorithm=body["matching_algorithm"],
                     is_insensitive=body["is_insensitive"], owner=body.get("owner"),
                     permissions=body.get("set_permissions"), **extra)  # fmt: skip
            return httpx.Response(201, json={"id": self.next_id, "name": body["name"]})
        if m == "DELETE":
            for path, kind in PATHS.items():
                if p.startswith(path):
                    eid = int(p.strip("/").split("/")[-1])
                    doomed = [eid, *(self._descendants(eid) if kind == "tag" else [])]
                    for gone in doomed:
                        self.items[kind].pop(gone, None)
                        for d in self.docs.values():
                            if kind == "tag":
                                d["tags"].discard(gone)
                            elif d[kind] == gone:
                                d[kind] = None
                    return httpx.Response(204)
        if p == "/api/documents/" and m == "GET":
            ids = sorted(self.docs)
            for key, kind in (("correspondent__id", "correspondent"),
                              ("document_type__id", "document_type"),
                              ("tags__id__all", "tag")):  # fmt: skip
                if key in q:
                    wanted = int(q[key])
                    ids = [i for i in ids if self._matches(kind, wanted, self.docs[i])]
            if "id__in" in q:
                keep = {int(i) for i in q["id__in"].split(",")}
                ids = [i for i in ids if i in keep]
            return self._page(request, [{"id": i} for i in ids])
        if p == "/api/documents/bulk_edit/" and m == "POST":
            method, params = body["method"], body["parameters"]
            for did in body["documents"]:
                d = self.docs[did]
                if method == "set_correspondent":
                    d["correspondent"] = params["correspondent"]
                elif method == "set_document_type":
                    d["document_type"] = params["document_type"]
                elif method == "modify_tags":
                    assert set(params) == {"add_tags", "remove_tags"}
                    for t in params["add_tags"]:
                        d["tags"] |= {t, *self._ancestors(t)}
                    for t in params["remove_tags"]:
                        d["tags"] -= {t, *self._descendants(t)}
            return httpx.Response(200, json={"result": "OK", "task_id": "task-1"})
        if p == "/api/tasks/" and m == "GET":
            state = self.task_states[min(self._polls, len(self.task_states) - 1)]
            self._polls += 1
            return httpx.Response(
                200, json=[{"task_id": q["task_id"], "status": state, "result": "kaputt"}]
            )
        return httpx.Response(404)


def make_client(fake: FakeStammdaten) -> PaperlessClient:
    client = PaperlessClient(BASE, "token")
    client._client = httpx.AsyncClient(base_url=BASE, transport=httpx.MockTransport(fake))
    client.task_poll_interval = 0.0
    client.task_timeout = 0.05
    return client


def settings(**env) -> Settings:
    return Settings(PAPERLESS_URL=BASE, PAPERLESS_TOKEN="token", **env)


def make_service(tmp_path, fake, **kw):
    repo = Repository(tmp_path / "t.db")
    cleared: list[str] = []
    service = MasterdataMergeService(
        repo,
        lambda: make_client(fake),
        on_names_cleared=cleared.append,
        settings=kw.pop("settings", settings()),
        **kw,
    )
    return service, repo, cleared


def _vertraege() -> FakeStammdaten:
    fake = FakeStammdaten()
    fake.add("document_type", 1, "Vertrag")
    fake.add("document_type", 2, "Verträge")
    for did in range(1, 5):
        fake.doc(did, document_type=1)
    for did in range(5, 25):
        fake.doc(did, document_type=2)
    return fake


def _tags() -> FakeStammdaten:
    fake = FakeStammdaten()
    fake.add("tag", 1, "rewe", color="#ff0000")
    fake.add("tag", 2, "rewe\n\nWait", color="#00ff00", is_inbox_tag=False)
    fake.doc(1, tags=[2])  # nur das wegfallende Tag
    fake.doc(2, tags=[1, 2])  # beide
    fake.doc(3, tags=[1])
    return fake


# ---- MasterKind ------------------------------------------------------------


def test_kinds_aufloesen():
    assert get_kind("tag") is TAG and get_kind("dokumenttypen") is DOCUMENT_TYPE
    assert get_kind(CORRESPONDENT) is CORRESPONDENT
    with pytest.raises(ValueError):
        get_kind("unsinn")
    assert TAG.bulk_parameters(5, 7) == {"add_tags": [5], "remove_tags": [7]}
    assert DOCUMENT_TYPE.bulk_parameters(5, 7) == {"document_type": 5}
    assert (TAG.doc_filter, TAG.path, DOCUMENT_TYPE.doc_filter) == (
        "tags__id__all", "tags", "document_type__id"
    )  # fmt: skip


# ---- Paperless-Client (Aufgabe 1.2) -----------------------------------------


async def test_list_full_fuer_dokumenttypen_und_tags_mit_zaehler_und_kindern():
    fake = _tags()
    fake.add("tag", 3, "kfz", parent=1)
    fake.doc(9, tags=[3, 1])
    fake.add("document_type", 1, "Vertrag")
    fake.page_size = 2
    async with make_client(fake) as client:
        tags = await client.list_tags_full()
        types = await client.list_document_types_full()
    by_id = {t["id"]: t for t in tags}
    assert len(tags) == 3 and by_id[1]["document_count"] == 3  # Dok. 2, 3, 9
    assert by_id[1]["children"][0]["id"] == 3 and by_id[3]["parent"] == 1
    assert [t["name"] for t in types] == ["Vertrag"]
    gets = [(p, q) for m, p, _, q in fake.requests if m == "GET" and p in PATHS]
    assert all(q.get("full_perms") == "true" for _, q in gets)


async def test_dokument_ids_je_art_ueber_mehrere_seiten():
    fake = _tags()
    fake.add("document_type", 1, "Vertrag")
    for did in range(10, 15):
        fake.doc(did, document_type=1)
    fake.page_size = 2
    async with make_client(fake) as client:
        assert await client.document_ids_for("tag", 1) == [2, 3]
        assert await client.document_ids_for(DOCUMENT_TYPE, 1) == [10, 11, 12, 13, 14]
        assert await client.document_ids_with("tag", 2, [1, 2, 3]) == [1, 2]
        assert await client.document_ids_with("document_type", 1, [10, 99]) == [10]
    filters = [q for m, p, _, q in fake.requests if p == "/api/documents/"]
    assert any("tags__id__all" in q for q in filters)
    assert any("document_type__id" in q for q in filters)


async def test_set_document_type_wartet_auf_auftrag():
    fake = _vertraege()
    fake.task_states = ["PENDING", "SUCCESS"]
    async with make_client(fake) as client:
        client.task_timeout = 5
        await client.set_document_type([1, 2], 2)
    assert fake.docs[1]["document_type"] == 2 and fake._polls == 2
    bulk = [b for m, p, b, _ in fake.requests if p == "/api/documents/bulk_edit/"]
    assert bulk == [
        {"documents": [1, 2], "method": "set_document_type", "parameters": {"document_type": 2}}
    ]


async def test_modify_tags_haengt_ober_tags_mit_an_und_wartet():
    fake = FakeStammdaten()
    fake.add("tag", 1, "versicherung")
    fake.add("tag", 2, "kfz", parent=1)
    fake.add("tag", 3, "alt")
    fake.doc(1, tags=[3])
    fake.task_states = ["SUCCESS"]
    async with make_client(fake) as client:
        await client.modify_tags([1], [2], [3])
    assert fake.docs[1]["tags"] == {1, 2}  # Ober-Tag 1 kam mit
    bulk = [b for m, p, b, _ in fake.requests if p == "/api/documents/bulk_edit/"]
    assert bulk[0]["parameters"] == {"add_tags": [2], "remove_tags": [3]}


async def test_modify_tags_auftrag_scheitert():
    fake = _tags()
    fake.task_states = ["FAILURE"]
    async with make_client(fake) as client:
        with pytest.raises(PaperlessError, match="fehlgeschlagen"):
            await client.modify_tags([1], [1], [2])


async def test_bulk_edit_in_bloecken_zu_500():
    fake = FakeStammdaten()
    fake.add("tag", 1, "a")
    fake.add("tag", 2, "b")
    for did in range(1, 1202):
        fake.doc(did, tags=[2])
    async with make_client(fake) as client:
        await client.reassign_documents("tag", list(range(1, 1202)), 1, 2)
    sizes = [
        len(b["documents"]) for m, p, b, _ in fake.requests if p == "/api/documents/bulk_edit/"
    ]
    assert sizes == [500, 500, 201]


async def test_create_full_und_delete_entry_fuer_tag_und_dokumenttyp():
    fake = FakeStammdaten()
    fake.add("tag", 1, "versicherung")
    snap = TAG.snapshot(
        {"name": "kfz", "match": "kfz", "matching_algorithm": 6, "is_insensitive": False,
         "owner": 1, "permissions": {"view": {"users": [1], "groups": []}},
         "color": "#112233", "is_inbox_tag": True, "parent": 1}
    )  # fmt: skip
    async with make_client(fake) as client:
        new_id = await client.create_full("tag", snap)
        type_id = await client.create_full(DOCUMENT_TYPE, DOCUMENT_TYPE.snapshot({"name": "Brief"}))
        await client.delete_entry("tag", new_id)
    posts = {p: b for m, p, b, _ in fake.requests if m == "POST"}
    assert posts["/api/tags/"]["color"] == "#112233" and posts["/api/tags/"]["parent"] == 1
    assert posts["/api/tags/"]["is_inbox_tag"] is True
    assert posts["/api/tags/"]["set_permissions"] == {"view": {"users": [1], "groups": []}}
    assert "color" not in posts["/api/document_types/"]
    assert new_id not in fake.items["tag"] and type_id in fake.items["document_type"]


# ---- Tabellen und Repository (Aufgabe 2.1) -----------------------------------


def test_migration_bestehender_datenbank_uebernimmt_lauf_und_kind(tmp_path):
    path = tmp_path / "alt.db"
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE correspondent_candidate_runs (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            groups_json TEXT NOT NULL, ai_status TEXT, ai_error TEXT);
        CREATE TABLE correspondent_merges (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL DEFAULT (datetime('now')), user TEXT,
            target_id INTEGER NOT NULL, target_name TEXT NOT NULL, sources_json TEXT NOT NULL,
            moved_json TEXT NOT NULL DEFAULT '{}', status TEXT NOT NULL, error TEXT,
            undone_at TEXT, undo_result_json TEXT);
        CREATE TABLE correspondent_not_duplicates (
            key TEXT PRIMARY KEY, names_json TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT (datetime('now')), user TEXT);
        INSERT INTO correspondent_candidate_runs (id, created_at, groups_json, ai_status)
            VALUES (1, '2026-01-01T10:00:00', '[{"ids": [1, 2], "source": "name"}]', 'ok');
        INSERT INTO correspondent_merges (user, target_id, target_name, sources_json, status)
            VALUES ('a', 2, 'B', '[]', 'fertig');
        INSERT INTO correspondent_not_duplicates (key, names_json) VALUES ('3,4', '["C","D"]');
        """
    )
    conn.commit()
    conn.close()
    repo = Repository(path)
    run = repo.get_candidate_run()
    assert run["created_at"] == "2026-01-01T10:00:00" and run["ai_status"] == "ok"
    assert repo.get_candidate_run(kind="tag") is None
    [rec] = repo.list_correspondent_merges()
    assert rec.kind == "correspondent" and rec.status == "fertig"
    assert [r["ids"] for r in repo.list_not_duplicates()] == [[3, 4]]
    assert repo.list_not_duplicates(kind="tag") == []
    # Zweiter Start verändert nichts, auch nicht nach neuem Lauf.
    repo.store_candidate_run("[]", "aus", None)
    repo2 = Repository(path)
    assert repo2.get_candidate_run()["groups_json"] == "[]"


def test_repo_trennt_die_arten(tmp_path):
    repo = Repository(tmp_path / "t.db")
    # Suchläufe
    repo.store_candidate_run("[1]", "ok", None, kind="tag")
    repo.store_candidate_run("[2]", "aus", None, kind="document_type")
    assert repo.get_candidate_run() is None
    assert repo.get_candidate_run(kind="tag")["groups_json"] == "[1]"
    assert repo.get_candidate_run(kind="document_type")["groups_json"] == "[2]"
    repo.store_candidate_run("[3]", "ok", None)
    assert repo.get_candidate_run()["groups_json"] == "[3]"
    # Protokoll
    a = repo.create_correspondent_merge("u", 2, "B", [], kind="tag")
    b = repo.create_correspondent_merge("u", 2, "B", [])
    assert repo.get_correspondent_merge(a).kind == "tag"
    assert repo.get_correspondent_merge(b).kind == "correspondent"
    assert [r.id for r in repo.list_correspondent_merges(kind="tag")] == [a]
    assert [r.id for r in repo.list_correspondent_merges(kind="correspondent")] == [b]
    assert [r.id for r in repo.list_correspondent_merges()] == [b, a]
    # Merkliste: gleiche IDs je Art stoßen sich nicht
    assert repo.add_not_duplicate([1, 2], ["x", "y"], "u") == "1,2"
    assert repo.add_not_duplicate([2, 1], ["x", "y"], "u", kind="tag") == "1,2"
    assert repo.add_not_duplicate([1, 2], ["x", "y"], "u", kind="document_type") == "1,2"
    for kind in ("correspondent", "tag", "document_type"):
        assert [r["ids"] for r in repo.list_not_duplicates(kind=kind)] == [[1, 2]]
    assert repo.remove_not_duplicate("1,2", kind="tag") is True
    assert repo.remove_not_duplicate("1,2", kind="tag") is False
    assert len(repo.list_not_duplicates()) == 1
    assert len(repo.list_not_duplicates(kind="document_type")) == 1
    assert repo.list_not_duplicates(kind="tag") == []


# ---- Dienst mit Art (Aufgabe 2.2) -------------------------------------------


async def test_dokumenttypen_zusammenfuehren_und_rueckgaengig(tmp_path):
    fake = _vertraege()
    service, repo, cleared = make_service(tmp_path, fake)
    prev = await service.preview(2, [1], kind="document_type")
    assert prev.kind == "document_type" and prev.documents_to_move == 4
    assert prev.target_total_after == 24
    rec = await service.merge(2, [1], "sascha", kind="document_type")
    assert rec.status == "fertig" and rec.kind == "document_type"
    assert sorted(d for d, x in fake.docs.items() if x["document_type"] == 2) == list(range(1, 25))
    assert 1 not in fake.items["document_type"] and cleared == ["document_type"]
    assert rec.moved == {"1": [1, 2, 3, 4]} and "had_target" not in rec.sources[0]
    entries = await service.merges_overview(kind="document_type")
    assert len(entries) == 1 and entries[0].undo_possible
    assert await service.merges_overview() == []  # Korrespondenten: leer
    result = await service.undo(rec.id, "sascha")
    assert result.documents_back == 4 and result.restored[0]["created"] is True
    new_id = result.restored[0]["id"]
    assert [d for d, x in fake.docs.items() if x["document_type"] == new_id] == [1, 2, 3, 4]
    assert repo.get_correspondent_merge(rec.id).status == "rueckgaengig"
    assert cleared == ["document_type", "document_type"]


async def test_korrespondenten_bleiben_ohne_art_unveraendert(tmp_path):
    fake = FakeStammdaten()
    fake.add("correspondent", 1, "Telekom")
    fake.add("correspondent", 2, "Telekom Deutschland GmbH")
    fake.doc(1, correspondent=1)
    service, _, cleared = make_service(tmp_path, fake)
    rec = await service.merge(2, [1], "u")
    assert rec.kind == "correspondent" and fake.docs[1]["correspondent"] == 2
    assert cleared == ["correspondent"]


async def test_tags_zusammenfuehren_geruest_dokument_mit_beiden_tags(tmp_path):
    fake = _tags()
    service, repo, cleared = make_service(tmp_path, fake)
    rec = await service.merge(1, [2], "sascha", kind="tag")
    assert rec.status == "fertig" and rec.kind == "tag"
    assert fake.docs[1]["tags"] == {1} and fake.docs[2]["tags"] == {1}
    assert fake.docs[3]["tags"] == {1} and 2 not in fake.items["tag"]
    assert rec.moved == {"2": [1, 2]}
    # Platz im Protokoll: Dokumente, die den bleibenden Tag schon trugen.
    assert rec.sources[0]["had_target"] == [2]
    assert rec.sources[0]["settings"]["color"] == "#00ff00"
    assert cleared == ["tag"]
    bulk = [b for m, p, b, _ in fake.requests if p == "/api/documents/bulk_edit/"]
    assert bulk[0]["method"] == "modify_tags"
    assert bulk[0]["parameters"] == {"add_tags": [1], "remove_tags": [2]}


async def test_tag_rueckgaengig_ist_moeglich_und_in_der_uebersicht_markiert(tmp_path):
    fake = _tags()
    service, repo, _ = make_service(tmp_path, fake)
    await service.merge(1, [2], "sascha", kind="tag")
    [entry] = await service.merges_overview(kind="tag")
    assert entry.undo_possible is True


async def test_suche_je_art_nutzt_eigenen_lauf_eigene_ki_und_merkliste(tmp_path):
    fake = _tags()
    fake.add("document_type", 1, "Vertrag")
    fake.add("document_type", 2, "Verträge")
    fake.add("correspondent", 1, "Telekom")
    asked: list[str] = []

    class Rater:
        def __init__(self, kind: str) -> None:
            self.kind = kind

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return None

        async def rate(self, entries, name_groups):
            asked.append(self.kind)
            return [CandidateGroup([e.id for e in entries][:2], "llm", "gleich", 0.9, "k", 1)]

    service, _, _ = make_service(tmp_path, fake, rater_factory_for_kind=Rater)
    run = await service.search("u", kind="tag")
    assert run.ai_status == "ok" and asked == ["tag"]
    assert any(g.ids == [1, 2] for g in run.groups)  # rewe und rewe\n\nWait
    # Korrespondenten haben keinen eigenen Bewerter (rater_factory fehlt): KI aus, anderer Lauf.
    corr = await service.search("u")
    assert corr.ai_status == "aus" and asked == ["tag"]
    assert service.last_run(kind="document_type") is None
    types = await service.search(kind=DOCUMENT_TYPE)
    assert types.ai_status == "ok" and asked == ["tag", "document_type"]
    # Merkliste je Art.
    service.reject([1, 2], ["a", "b"], "u", kind="tag")
    assert service.last_run(kind="tag").groups == []
    assert [g.ids for g in service.last_run(kind="document_type").groups] == [[1, 2]]
    assert len(service.rejections(kind="tag")) == 1 and service.rejections() == []
    assert service.unreject("1,2", kind="tag") is True
    assert [g.ids for g in service.last_run(kind="tag").groups] == [[1, 2]]


async def test_from_sync_leert_nur_den_cache_der_art(tmp_path):
    fake = _vertraege()
    sync = PaperlessSync(settings(), Repository(tmp_path / "s.db"))
    sync._paperless = lambda: make_client(fake)  # type: ignore[method-assign]
    sync._name_cache["document_type"] = (0.0, {1: "Vertrag"})
    sync._name_cache["correspondent"] = (0.0, {1: "Telekom"})
    sync._name_misses[("document_type", 9)] = 0.0
    sync._name_misses[("tag", 9)] = 0.0
    service = MasterdataMergeService.from_sync(sync)
    rec = await service.merge(2, [1], "u", kind="document_type")
    assert rec.status == "fertig"
    assert "document_type" not in sync._name_cache and "correspondent" in sync._name_cache
    assert ("document_type", 9) not in sync._name_misses and ("tag", 9) in sync._name_misses


async def test_merge_nicht_gefunden_und_superuser_je_art(tmp_path):
    fake = _tags()
    service, repo, _ = make_service(tmp_path, fake)
    with pytest.raises(MergeError) as exc:
        await service.merge(1, [99], "u", kind="tag")
    assert exc.value.kind == "nicht_gefunden" and fake.writes() == []
    fake.superuser = False
    with pytest.raises(MergeError) as exc:
        await service.merge(1, [2], "u", kind="tag")
    assert exc.value.kind == "rechte" and "Superuser" in exc.value.message
    assert repo.list_correspondent_merges() == [] and fake.writes() == []


# ---- Geschützte Einträge (Aufgabe 2.3) ---------------------------------------


def _tags_von_lector() -> FakeStammdaten:
    fake = FakeStammdaten()
    fake.add("tag", 1, "überwiesen")
    fake.add("tag", 2, "bezahlt")
    fake.add("tag", 3, "sevdesk")
    fake.add("tag", 4, "sevdesk-exportiert")
    fake.add("tag", 5, "sonstiges")
    fake.doc(1, tags=[1])
    fake.doc(2, tags=[2])
    fake.doc(3, tags=[3, 4])
    return fake


async def test_geschuetztes_tag_als_quelle_wird_abgelehnt(tmp_path):
    fake = _tags_von_lector()
    service, repo, cleared = make_service(tmp_path, fake)
    for protected in (1, 3, 4):
        with pytest.raises(MergeError) as exc:
            await service.preview(2, [protected], kind="tag")
        assert exc.value.kind == "geschuetzt" and "Lector" in exc.value.message
        with pytest.raises(MergeError) as exc:
            await service.merge(2, [5, protected], "u", kind="tag")
        assert exc.value.kind == "geschuetzt" and exc.value.merge_id is None
    assert fake.writes() == [] and repo.list_correspondent_merges() == [] and not cleared
    assert 5 in fake.items["tag"]  # auch die erlaubte Quelle blieb unangetastet


async def test_geschuetztes_tag_als_ziel_ist_erlaubt_und_markiert(tmp_path):
    fake = _tags_von_lector()
    service, _, _ = make_service(tmp_path, fake)
    prev = await service.preview(1, [2], kind="tag")
    assert prev.target.protected and "überwiesen" in prev.target.protected_reason
    assert prev.sources[0].protected is False and prev.sources[0].protected_reason is None
    rec = await service.merge(1, [2], "u", kind="tag")
    assert rec.status == "fertig" and 1 in fake.items["tag"] and 2 not in fake.items["tag"]
    assert fake.docs[2]["tags"] == {1}


async def test_schutz_ignoriert_gross_und_kleinschreibung_und_leerraum(tmp_path):
    fake = FakeStammdaten()
    fake.add("tag", 1, " ÜberWiesen ")
    fake.add("tag", 2, "bezahlt")
    service, _, _ = make_service(tmp_path, fake)
    with pytest.raises(MergeError) as exc:
        await service.preview(2, [1], kind="tag")
    assert exc.value.kind == "geschuetzt"
    assert service.protection_reason("tag", "SEVDESK") is not None


async def test_geschuetzter_dokumenttyp_rechnung(tmp_path):
    fake = FakeStammdaten()
    fake.add("document_type", 1, "Rechnung")
    fake.add("document_type", 2, "Rechnungen")
    fake.doc(1, document_type=1)
    service, _, _ = make_service(tmp_path, fake)
    with pytest.raises(MergeError) as exc:
        await service.merge(2, [1], "u", kind="document_type")
    assert exc.value.kind == "geschuetzt" and fake.writes() == []
    rec = await service.merge(1, [2], "u", kind="document_type")  # als Ziel erlaubt
    assert rec.status == "fertig" and 1 in fake.items["document_type"]


async def test_abweichend_konfigurierte_namen(tmp_path):
    fake = FakeStammdaten()
    fake.add("document_type", 1, "Rechnung")
    fake.add("document_type", 2, "Beleg")
    fake.add("tag", 1, "überwiesen")
    fake.add("tag", 2, "bezahlt")
    fake.add("tag", 3, "fertig")
    cfg = settings(
        PAPERLESS_INVOICE_DOCTYPE="Beleg", TAG_PAID="bezahlt", SEVDESK_TAG="sd",
        TAG_SEVDESK_DONE="fertig",
    )  # fmt: skip
    service, _, _ = make_service(tmp_path, fake, settings=cfg)
    with pytest.raises(MergeError):
        await service.preview(1, [2], kind="document_type")
    assert (await service.preview(2, [1], kind="document_type")).documents_to_move == 0
    with pytest.raises(MergeError):
        await service.preview(1, [2], kind="tag")
    with pytest.raises(MergeError):
        await service.preview(1, [3], kind="tag")
    # „überwiesen“ ist hier nicht mehr geschützt.
    assert (await service.preview(2, [1], kind="tag")).sources[0].protected is False


async def test_korrespondenten_und_ohne_settings_ohne_schutz(tmp_path):
    fake = FakeStammdaten()
    fake.add("correspondent", 1, "Rechnung")
    fake.add("correspondent", 2, "überwiesen")
    fake.add("tag", 1, "überwiesen")
    fake.add("tag", 2, "x")
    service, _, _ = make_service(tmp_path, fake)
    assert (await service.preview(2, [1])).sources[0].protected is False
    bare = MasterdataMergeService(Repository(tmp_path / "b.db"), lambda: make_client(fake))
    assert (await bare.preview(2, [1], kind="tag")).sources[0].protected is False


# ---- Tag-Regeln (Aufgabe 2.4) und Rückgängig für Tags (Aufgabe 2.5) ------------


def _hierarchie() -> FakeStammdaten:
    fake = FakeStammdaten()
    fake.add("tag", 1, "Versicherung")
    fake.add("tag", 2, "KFZ", parent=1, color="#112233")
    fake.add("tag", 3, "Haftpflicht", parent=1)
    fake.add("tag", 4, "Auto")
    fake.add("tag", 5, "Kfz-Papiere", parent=1)
    fake.add("tag", 6, "Enkel", parent=2)
    fake.doc(1, tags=[1, 2])
    fake.doc(2, tags=[4])
    fake.doc(3, tags=[1, 5])
    return fake


async def test_quelle_mit_unter_tags_wird_abgelehnt_auch_in_der_vorschau(tmp_path):
    fake = _hierarchie()
    service, repo, cleared = make_service(tmp_path, fake)
    for call in (service.preview, lambda t, s, kind: service.merge(t, s, "u", kind=kind)):
        with pytest.raises(MergeError) as exc:
            await call(4, [1], kind="tag")
        assert exc.value.kind == "konflikt" and "Unter-Tags" in exc.value.message
        assert "KFZ" in exc.value.message and "mitlöschen" in exc.value.message
        assert exc.value.merge_id is None
    # Auch ein Tag mit nur einem Enkel (children statt Nachbarn) zählt.
    with pytest.raises(MergeError):
        await service.preview(4, [2], kind="tag")
    assert fake.writes() == [] and repo.list_correspondent_merges() == [] and not cleared


async def test_posteingangs_tag_nur_in_posteingangs_tag(tmp_path):
    fake = FakeStammdaten()
    fake.add("tag", 1, "Eingang", is_inbox_tag=True)
    fake.add("tag", 2, "neu", is_inbox_tag=False)
    fake.add("tag", 3, "Eingang2", is_inbox_tag=True)
    fake.doc(1, tags=[1])
    service, repo, _ = make_service(tmp_path, fake)
    for call in (service.preview, lambda t, s, kind: service.merge(t, s, "u", kind=kind)):
        with pytest.raises(MergeError) as exc:
            await call(2, [1], kind="tag")
        assert exc.value.kind == "konflikt" and "Posteingangs-Tag" in exc.value.message
    assert fake.writes() == [] and repo.list_correspondent_merges() == []
    # Posteingang in Posteingang und normaler Tag in Posteingang sind erlaubt.
    assert (await service.preview(3, [1], kind="tag")).target.details["inbox"] is True
    rec = await service.merge(3, [1], "u", kind="tag")
    assert rec.status == "fertig" and fake.docs[1]["tags"] == {3}
    rec = await service.merge(3, [2], "u", kind="tag")
    assert rec.status == "fertig"


async def test_vorschau_nennt_ober_tags_kette_und_details(tmp_path):
    fake = _hierarchie()
    fake.add("tag", 7, "Zweig", parent=2, is_inbox_tag=True)  # Kette 7 -> 2 -> 1
    fake.items["tag"][4]["color"] = "#abcdef"
    fake.items["tag"][4]["is_inbox_tag"] = True
    service, _, _ = make_service(tmp_path, fake)
    prev = await service.preview(7, [4], kind="tag")
    [note] = prev.notes
    assert "„KFZ“" in note and "„Versicherung“" in note and "mit an" in note
    assert prev.target.details == {"color": None, "parent": "KFZ", "inbox": True}
    assert prev.sources[0].details == {"color": "#abcdef", "parent": None, "inbox": True}
    # Ohne Ober-Tag am Ziel gibt es keinen Hinweis.
    assert (await service.preview(4, [5], kind="tag")).notes == []
    assert fake.writes() == []


async def test_dokument_mit_beiden_tags_traegt_ziel_genau_einmal_und_ober_tags_kommen_mit(
    tmp_path,
):
    fake = _hierarchie()
    service, _, _ = make_service(tmp_path, fake)
    # Ziel KFZ (Ober-Tag Versicherung); Quelle Auto; Dokument 2 trägt nur Auto.
    fake.doc(4, tags=[1, 2, 4])  # beide
    rec = await service.merge(2, [4], "u", kind="tag")
    assert fake.docs[2]["tags"] == {1, 2}  # Ober-Tag mit angehängt
    assert fake.docs[4]["tags"] == {1, 2}
    assert rec.sources[0]["had_target"] == [4] and rec.moved == {"4": [2, 4]}


async def test_rueckgaengig_tag_haengt_wieder_an_und_nimmt_ziel_nur_ausserhalb_had_target(
    tmp_path,
):
    fake = _tags()
    service, repo, cleared = make_service(tmp_path, fake)
    rec = await service.merge(1, [2], "u", kind="tag")
    cleared.clear()
    res = await service.undo(rec.id, "u")
    [new] = [i for i, t in fake.items["tag"].items() if t["name"] == "rewe\n\nWait"]
    assert new != 2 and res.restored == [
        {"name": "rewe\n\nWait", "id": new, "created": True, "documents_back": 2}
    ]
    assert fake.docs[1]["tags"] == {new}  # nur das neu angelegte Tag
    assert fake.docs[2]["tags"] == {1, new}  # trug beide
    assert fake.docs[3]["tags"] == {1}  # unberührt
    assert res.documents_back == 2 and res.skipped == [] and res.not_removed == []
    assert any("Ober-Tags" in n and "bleiben" in n for n in res.notes)
    assert fake.items["tag"][new]["color"] == "#00ff00"
    assert cleared == ["tag"]
    assert repo.get_correspondent_merge(rec.id).status == "rueckgaengig"


async def test_rueckgaengig_tag_stellt_ober_tag_inbox_und_rechte_wieder_her(tmp_path):
    fake = _hierarchie()
    fake.add("tag", 8, "Posteingang", parent=1, is_inbox_tag=True, color="#010101",
             match="x", matching_algorithm=3, is_insensitive=False)  # fmt: skip
    fake.items["tag"][8]["owner"] = 7
    fake.doc(5, tags=[1, 8])
    service, _, _ = make_service(tmp_path, fake)
    fake.add("tag", 9, "Ziel", parent=1, is_inbox_tag=True)
    rec = await service.merge(9, [8], "u", kind="tag")
    res = await service.undo(rec.id, "u")
    new = res.restored[0]["id"]
    t = fake.items["tag"][new]
    assert t["parent"] == 1 and t["is_inbox_tag"] is True and t["color"] == "#010101"
    assert (t["match"], t["matching_algorithm"], t["is_insensitive"]) == ("x", 3, False)
    assert t["owner"] == 7 and t["permissions"] is not None
    assert fake.docs[5]["tags"] == {1, new}


async def test_rueckgaengig_tag_ober_tag_inzwischen_geloescht(tmp_path):
    fake = _hierarchie()
    fake.add("tag", 8, "Quelle", parent=3)
    fake.doc(6, tags=[1, 3, 8])
    service, _, _ = make_service(tmp_path, fake)
    rec = await service.merge(4, [8], "u", kind="tag")
    del fake.items["tag"][3]  # Ober-Tag weg (Paperless-seitig gelöscht)
    res = await service.undo(rec.id, "u")
    new = res.restored[0]["id"]
    assert fake.items["tag"][new].get("parent") is None
    assert any("Ober-Tag" in n and "Quelle" in n for n in res.notes)
    assert 4 in fake.items["tag"] and new in fake.docs[6]["tags"]


async def test_rueckgaengig_tag_ziel_mit_neuen_unter_tags_wird_nicht_abgenommen(tmp_path):
    fake = _tags()
    service, _, _ = make_service(tmp_path, fake)
    rec = await service.merge(1, [2], "u", kind="tag")
    fake.add("tag", 50, "neuer Unter-Tag", parent=1)
    fake.docs[1]["tags"].add(50)
    res = await service.undo(rec.id, "u")
    [new] = [i for i, t in fake.items["tag"].items() if t["name"] == "rewe\n\nWait"]
    # Dokument 1 trug vorher nur das wegfallende Tag: Ziel bleibt dran, Unter-Tag unberührt.
    assert fake.docs[1]["tags"] == {1, 50, new}
    assert fake.docs[2]["tags"] == {1, new}
    assert res.not_removed == [1] and res.documents_back == 2
    assert any("Unter-Tags" in n and "nicht abgenommen" in n for n in res.notes)
    undo_bulk = [b for m, p, b, _ in fake.requests if p.endswith("bulk_edit/")][1:]
    assert [b["parameters"]["remove_tags"] for b in undo_bulk] == [[]]  # nur anhängen
    assert undo_bulk[0]["documents"] == [1, 2]


async def test_rueckgaengig_tag_verwendet_gleichnamigen_vorhandenen_tag(tmp_path):
    fake = _tags()
    service, _, _ = make_service(tmp_path, fake)
    rec = await service.merge(1, [2], "u", kind="tag")
    fake.add("tag", 60, "Rewe\n\nWAIT", color="#777777")
    res = await service.undo(rec.id, "u")
    assert res.restored[0]["id"] == 60 and res.restored[0]["created"] is False
    assert fake.docs[1]["tags"] == {60} and fake.docs[2]["tags"] == {1, 60}
    assert not [r for r in fake.requests if r[0] == "POST" and r[1] == "/api/tags/"][1:]
    assert any("gibt es in Paperless wieder" in n for n in res.notes)


async def test_rueckgaengig_tag_geloeschte_dokumente_werden_uebersprungen(tmp_path):
    fake = _tags()
    service, _, _ = make_service(tmp_path, fake)
    rec = await service.merge(1, [2], "u", kind="tag")
    del fake.docs[1]
    res = await service.undo(rec.id, "u")
    assert res.skipped == [1] and res.documents_back == 1
    assert any("nicht mehr" in n for n in res.notes)
