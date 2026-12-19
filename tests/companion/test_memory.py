"""Memory lifecycle, consolidation R1-R6, validation and evidence lifecycle (§8.3, §11, §12)."""

from __future__ import annotations

from .conftest import mem


def ok(r):
    assert r["ok"], r
    return r["data"]


def err(r):
    assert not r["ok"], r
    return r["error"]["code"]


def test_create_and_get(app):
    d = mem(app, key="diet.caffeine", value="tea", evidence=[{"source_type": "conversation", "excerpt": "tea please"}])
    m = d["memory"]
    assert m["origin"] == "user_stated" and m["confidence"] == 1.0 and m["status"] == "active"
    assert m["evidence"][0]["trust"] == "user" and m["evidence"][0]["excerpt"] == "tea please"
    assert m["agent_id"] == "test" and m["provenance_state"] == "intact"


def test_user_stated_gets_conversation_evidence_automatically(app):
    m = mem(app)["memory"]
    assert m["evidence_count"] == 1 and m["evidence"][0]["source_type"] == "conversation"


def test_inferred_requires_confidence_and_is_clamped(app):
    assert err(app.call("create_memory", {"content": "x y", "kind": "fact", "origin": "agent_inferred"}, "t")) == \
        "INVALID_INPUT"
    r = app.call("create_memory", {"content": "Likes Go.", "kind": "fact", "origin": "agent_inferred",
                                   "confidence": 0.99}, "t")
    assert ok(r)["memory"]["confidence"] == 0.9 and r["warnings"]


def test_agents_cannot_claim_other_origins(app):
    for origin in ("observed", "imported", "legacy_import"):
        r = app.call("create_memory", {"content": "x", "kind": "fact", "origin": origin}, "t")
        assert err(r) == "PERMISSION_DENIED"


def test_invalid_inputs_write_nothing(app):
    before = app.store.one("SELECT count(*) FROM memories")[0]
    bad = [{"content": "", "kind": "fact", "origin": "user_stated"},
           {"content": "x", "kind": "nope", "origin": "user_stated"},
           {"content": "x" * 2001, "kind": "fact", "origin": "user_stated"},
           {"content": "x", "kind": "fact", "origin": "user_stated", "key": "Bad Key"},
           {"content": "x", "kind": "fact", "origin": "user_stated", "unknown": 1},
           {"content": "x", "kind": "fact", "origin": "user_stated", "evidence": [{"source_type": "web",
                                                                                   "url": "ftp://x"}]},
           {"content": "x", "kind": "fact", "origin": "user_stated", "subject_id": "ent_nope"},
           {"content": "x", "kind": "fact", "origin": "user_stated", "valid_from": "yesterday"},
           {"content": "x", "kind": "fact", "origin": "user_stated", "sensitivity": "secret"},
           {"content": "x", "kind": "fact", "origin": "user_stated", "evidence": [{"source_type": "file",
                                                                                   "project_id": "prj_x"}]}]
    for args in bad:
        assert err(app.call("create_memory", args, "t")) == "INVALID_INPUT", args
    assert app.store.one("SELECT count(*) FROM memories")[0] == before


def test_r2_exact_duplicate(app):
    a = mem(app, "Prefers tea over coffee.")
    b = mem(app, "prefers tea over coffee")
    assert b["consolidation"]["action"] == "deduplicated" and b["consolidation"]["duplicate_of"] == a["memory"]["id"]
    assert app.memories.get(a["memory"]["id"])["evidence_count"] == 2


def test_r3_user_statement_supersedes_inference(app):
    inf = mem(app, "Drinks coffee.", origin="agent_inferred", confidence=0.4, key="diet.caffeine", value="coffee")
    st = mem(app, "Drinks tea.", key="diet.caffeine", value="tea")
    assert st["consolidation"]["action"] == "superseded_previous"
    assert app.memories.get(inf["memory"]["id"])["status"] == "superseded"


def test_r4_newer_user_statement_supersedes(app):
    old = mem(app, "Uses Python for the API.", kind="fact", key="project.api.language", value="python")
    new = mem(app, "Uses Go for the API.", kind="fact", key="project.api.language", value="go")
    o = app.memories.get(old["memory"]["id"])
    assert o["status"] == "superseded" and o["superseded_by_id"] == new["memory"]["id"] and o["valid_to"]


def test_r5_inference_contradiction_opens_conflict_and_supersede_resolves_it(app):
    st = mem(app, "Deadline 15 March.", kind="goal", key="goal.thesis.deadline", value="03-15")
    inf = mem(app, "Deadline 31 March.", kind="goal", origin="agent_inferred", confidence=0.4,
              key="goal.thesis.deadline", value="03-31")
    assert inf["consolidation"]["conflicts"]
    assert app.memories.get(st["memory"]["id"])["open_conflicts"]
    mem(app, "Deadline 20 March.", kind="goal", key="goal.thesis.deadline", value="03-20")
    assert app.memories.conflicts("open") == []


def test_r6_near_duplicate_flagged(app):
    mem(app, "The user prefers short direct answers without preamble at all", kind="preference")
    d = mem(app, "The user prefers short direct answers without any preamble at all", kind="preference")
    assert d["consolidation"]["conflicts"]


def test_edit_content_supersedes_and_inherits_evidence(app):
    m = mem(app, "Prefers tea.", key="diet.caffeine", value="tea",
            evidence=[{"source_type": "conversation", "excerpt": "tea"}])["memory"]
    r = ok(app.call("update_memory", {"operation": "edit", "id": m["id"], "expected_version": m["version"],
                                      "changes": {"content": "Prefers green tea.", "value": "green tea"},
                                      "origin": "user_stated", "reason": "user corrected"}, "t"))
    assert r["mode"] == "superseded" and r["previous"]["status"] == "superseded"
    assert r["current"]["supersedes_id"] == m["id"] and r["current"]["evidence_count"] >= 2


def test_edit_metadata_in_place_and_origin_rules(app):
    m = mem(app)["memory"]
    assert err(app.call("update_memory", {"operation": "edit", "id": m["id"], "expected_version": 1,
                                          "changes": {"confidence": 0.7}, "origin": "user_stated",
                                          "reason": "r"}, "t")) == "INVALID_INPUT"
    r = ok(app.call("update_memory", {"operation": "edit", "id": m["id"], "expected_version": 1,
                                      "changes": {"confidence": 0.7}, "reason": "less sure"}, "t"))
    assert r["mode"] == "in_place" and r["current"]["version"] == 2 and r["current"]["confidence"] == 0.7
    assert err(app.call("update_memory", {"operation": "edit", "id": m["id"], "expected_version": 2,
                                          "changes": {"content": "x"}, "reason": "r"}, "t")) == "INVALID_INPUT"


def test_version_conflict(app):
    m = mem(app)["memory"]
    assert err(app.call("update_memory", {"operation": "retract", "id": m["id"], "expected_version": 9,
                                          "reason": "r"}, "t")) == "VERSION_CONFLICT"


def test_retract_semantics_and_reinstate(app):
    m = mem(app)["memory"]
    r = ok(app.call("update_memory", {"operation": "retract", "id": m["id"], "expected_version": 1,
                                      "reason": "never true"}, "t"))
    assert r["memory"]["status"] == "retracted" and r["memory"]["valid_to"] is None
    assert r["memory"]["retraction"]["reason"] == "never true"
    assert ok(app.call("search_memories", {"query": "tea"}, "t"))["items"] == []
    assert ok(app.call("search_memories", {"query": "tea", "statuses": ["retracted"]}, "t"))["items"]
    assert err(app.call("update_memory", {"operation": "retract", "id": m["id"], "expected_version": 2,
                                          "reason": "again"}, "t")) == "INVALID_STATE"
    assert app.memories.reinstate(m["id"])["status"] == "active"


def test_delete_hidden_from_agents_restore_by_cli(app):
    m = mem(app)["memory"]
    assert ok(app.call("delete_memory", {"id": m["id"]}, "t"))["status"] == "deleted"
    assert ok(app.call("search_memories", {"query": "tea"}, "t"))["items"] == []
    assert err(app.call("search_memories", {"statuses": ["deleted"]}, "t")) == "INVALID_INPUT"
    assert err(app.call("delete_memory", {"id": m["id"]}, "t")) == "INVALID_STATE"
    assert app.memories.restore(m["id"])["status"] == "active"
    assert ok(app.call("search_memories", {"query": "tea"}, "t"))["items"]


def test_search_filters_and_pagination(app):
    for i in range(12):
        mem(app, f"Note number {i} about gardening.", kind="note")
    page1 = ok(app.call("search_memories", {"kinds": ["note"], "limit": 5}, "t"))
    page2 = ok(app.call("search_memories", {"kinds": ["note"], "limit": 5, "cursor": page1["next_cursor"]}, "t"))
    assert len(page1["items"]) == 5 and len(page2["items"]) == 5
    assert not {i["id"] for i in page1["items"]} & {i["id"] for i in page2["items"]}


# ---------------------------------------------------------------- evidence lifecycle (§12.5)
def _invariants(app):
    s = app.store
    for table, tt in (("memories", "memory"), ("entities", "entity"), ("relationships", "relationship")):
        missing = s.q(f"SELECT id FROM {table} WHERE status NOT IN ('purged') AND id<>'ent_user' AND id NOT IN "
                      f"(SELECT target_id FROM evidence_links WHERE target_type=?)", (tt,))
        assert not missing, (table, [r[0] for r in missing])                         # I-EVD-1
    assert not s.q("SELECT id FROM evidence WHERE status='active' AND id NOT IN (SELECT evidence_id FROM "
                   "evidence_links)")                                                  # I-EVD-2
    assert not s.q("SELECT id FROM evidence WHERE status='purged' AND (excerpt IS NOT NULL OR url IS NOT NULL)")
    assert s.integrity_ok()


def test_shared_evidence_survives_purge_of_one_version(app):
    m = mem(app, "Prefers tea.", key="d.c", value="tea", evidence=[{"source_type": "conversation",
                                                                     "excerpt": "tea"}])["memory"]
    r = ok(app.call("update_memory", {"operation": "edit", "id": m["id"], "expected_version": 1,
                                      "changes": {"content": "Prefers green tea.", "value": "g"},
                                      "origin": "user_stated", "reason": "r"}, "t"))
    shared = {e["id"] for e in r["current"]["evidence"]} & {e["id"] for e in r["previous"]["evidence"]}
    assert shared
    app.memories.delete({"id": m["id"]}, actor="cli")
    report = app.memories.purge([m["id"]])
    assert report["evidence_kept_shared"] >= 1
    cur = app.memories.get(r["current"]["id"])
    assert cur["provenance_state"] == "intact" and any(e["excerpt"] == "tea" for e in cur["evidence"])
    _invariants(app)


def test_purge_all_versions_removes_orphan_evidence(app):
    m = mem(app, "Prefers tea.", evidence=[{"source_type": "conversation", "excerpt": "tea"}])["memory"]
    app.memories.delete({"id": m["id"]}, actor="cli")
    app.memories.purge([m["id"]])
    assert app.store.one("SELECT count(*) FROM evidence WHERE excerpt='tea'")[0] == 0
    row = app.store.one("SELECT * FROM memories WHERE id=?", (m["id"],))
    assert row["status"] == "purged" and row["content"] is None
    _invariants(app)


def test_purge_with_shared_evidence_leaves_tombstones(app):
    a = mem(app, "Fact one about the garden.", kind="fact", evidence=[{"source_type": "conversation",
                                                                       "excerpt": "shared"}])["memory"]
    eid = a["evidence"][0]["id"]
    b = mem(app, "Fact two about the shed.", kind="fact", evidence=[{"source_type": "existing",
                                                                     "evidence_id": eid}])["memory"]
    app.memories.delete({"id": a["id"]}, actor="cli")
    app.memories.purge([a["id"]], with_shared=True)
    assert app.memories.get(b["id"])["provenance_state"] in ("partially_purged", "purged")
    _invariants(app)


def test_purge_requires_deleted(app):
    m = mem(app)["memory"]
    import pytest
    from lallite.core.errors import LalLiteError
    with pytest.raises(LalLiteError) as e:
        app.memories.purge([m["id"]])
    assert e.value.code == "INVALID_STATE"


def test_randomised_lifecycle_keeps_invariants(app):
    import random
    rng = random.Random(7)
    ids = []
    for i in range(60):
        op = rng.choice(["create", "create", "edit", "delete", "restore", "purge", "retract"])
        live = [r["id"] for r in app.store.q("SELECT id FROM memories WHERE status='active'")]
        deleted = [r["id"] for r in app.store.q("SELECT id FROM memories WHERE status='deleted'")]
        if op == "create" or not live:
            ids.append(mem(app, f"Item {i} {rng.random()}", kind="note",
                           key=rng.choice([None, "k.a", "k.b"]) or None)["memory"]["id"])
        elif op == "edit":
            m = app.memories.get(rng.choice(live))
            app.call("update_memory", {"operation": "edit", "id": m["id"], "expected_version": m["version"],
                                       "changes": {"content": f"Edited {i}"}, "origin": "user_stated",
                                       "reason": "r"}, "t")
        elif op == "delete":
            app.call("delete_memory", {"id": rng.choice(live)}, "t")
        elif op == "retract":
            m = app.memories.get(rng.choice(live))
            app.call("update_memory", {"operation": "retract", "id": m["id"], "expected_version": m["version"],
                                       "reason": "r"}, "t")
        elif op == "restore" and deleted:
            app.memories.restore(rng.choice(deleted))
        elif op == "purge" and deleted:
            app.memories.purge([rng.choice(deleted)])
        _invariants(app)
