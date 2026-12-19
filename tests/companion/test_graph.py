"""Memory-anchored graph, merge and cascade (§6.9)."""

from __future__ import annotations

import pytest

from lallite.core.errors import LalLiteError

from .conftest import mem


def person(app, name):
    eid = app.graph.add("person", name)
    d = mem(app, f"{name} is a collaborator.", kind="fact", subject_id=eid)
    return eid, d["memory"]["id"]


def test_entity_matching_and_ambiguity(app):
    sam = mem(app, "Sam is a collaborator.", kind="fact", entities=[{"new": {"type": "person", "name": "Sam"},
                                                                    "role": "about"}])["entity_results"][0]["entity_id"]
    d = mem(app, "Sam reviews PRs.", kind="fact", entities=[{"new": {"type": "person", "name": "sam",
                                                                     "aliases": ["Sammy"]}}])
    assert d["entity_results"][0] == {"index": 0, "entity_id": sam, "action": "matched"}
    app.graph.add("person", "Sam")
    r = app.call("create_memory", {"content": "Sam again.", "kind": "fact", "origin": "user_stated",
                                   "entities": [{"new": {"type": "person", "name": "Sam"}}]}, "t")
    assert r["error"]["code"] == "INVALID_INPUT" and len(r["error"]["details"]["candidates"]) == 2


def test_relationship_mirrors_memory(app):
    d = mem(app, "The user knows Sam.", kind="fact", entities=[{"new": {"type": "person", "name": "Sam"}}],
            relationship={"type": "knows", "source": "user", "target": {"entity_index": 0}})
    rid, mid = d["relationship_id"], d["memory"]["id"]
    status = lambda: app.store.one("SELECT status FROM relationships WHERE id=?", (rid,))[0]  # noqa: E731
    app.call("delete_memory", {"id": mid}, "t")
    assert status() == "deleted"
    app.memories.restore(mid)
    assert status() == "active"
    m = app.memories.get(mid)
    r = app.call("update_memory", {"operation": "edit", "id": mid, "expected_version": m["version"],
                                   "changes": {"content": "The user knows Sam well."}, "origin": "user_stated",
                                   "reason": "detail"}, "t")["data"]
    assert status() == "superseded" and r["current"]["relationship_id"] not in (None, rid)
    bad = app.call("create_memory", {"content": "Self.", "kind": "fact", "origin": "user_stated",
                                     "relationship": {"type": "knows", "source": "user", "target": "user"}}, "t")
    assert bad["error"]["code"] == "INVALID_INPUT"


def test_merge_moves_everything_and_shares_evidence(app):
    a, ma = person(app, "Alex")
    b, mb = person(app, "Alexander")
    app.graph.merge(a, b)
    assert app.store.one("SELECT status, merged_into_id FROM entities WHERE id=?", (a,))[:] == ("merged", b)
    assert not app.store.q("SELECT 1 FROM memory_entities WHERE entity_id=?", (a,))
    assert "Alex" in app.graph.show(b)["aliases"]
    assert {e["id"] for e in app.graph.show(a)["evidence"]} <= {e["id"] for e in app.graph.show(b)["evidence"]}
    r = mem(app, "Alex likes chess.", kind="fact", entities=[{"id": a}])
    assert r["memory"]["entities"][0]["id"] == b                  # redirected
    with pytest.raises(LalLiteError):
        app.graph.merge("ent_user", b)


def test_cascade_covers_other_subjects_and_restores_batch(app):
    sam, m1 = person(app, "Sam")
    m2 = mem(app, "The user knows Sam.", kind="fact", relationship={"type": "knows", "source": "user",
                                                                    "target": sam})["memory"]["id"]
    alex, _ = person(app, "Alex")
    m3 = mem(app, "Alex works with Sam.", kind="fact", subject_id=alex,
             relationship={"type": "knows", "source": alex, "target": sam})["memory"]["id"]
    m4 = mem(app, "Lunch with Sam was fun.", kind="event", entities=[{"id": sam, "role": "mentions"}])["memory"]["id"]
    pre = app.graph.delete_preview(sam)
    assert set(pre["R-SUBJ"]) == {m1} and set(pre["R-REL"]) == {m2, m3}
    with pytest.raises(LalLiteError):
        app.graph.delete(sam)
    out = app.graph.delete(sam, cascade=True, expected={"R-SUBJ": pre["R-SUBJ"], "R-REL": pre["R-REL"]})
    assert set(out["deleted_memories"]) == {m1, m2, m3}
    assert app.memories.get(m4)["status"] == "active"
    assert app.store.one("SELECT status FROM entities WHERE id=?", (alex,))[0] == "active"
    app.memories.restore(m2)                                       # restored individually in between
    res = app.graph.restore(sam, with_cascade=True)
    assert set(res["restored_memories"]) == {m1, m3}


def test_purge_entity_rules(app):
    sam, m1 = person(app, "Sam")
    app.graph.delete(sam, cascade=True)
    with pytest.raises(LalLiteError):
        app.graph.purge(sam)                                       # deleted memories still reference it
    out = app.graph.purge(sam, cascade=True)
    assert out["purged_memories"] == [m1]
    row = app.store.one("SELECT * FROM entities WHERE id=?", (sam,))
    assert row["status"] == "purged" and row["name"] is None


def test_purge_merged_entity_keeps_shared_evidence(app):
    a, _ = person(app, "Alex")
    b, _ = person(app, "Alexander")
    app.graph.merge(a, b)
    shared = {e["id"] for e in app.graph.show(a)["evidence"]}
    with pytest.raises(LalLiteError):
        app.graph.purge(b)                                         # active, and merged entity points at it
    app.graph.purge(a, strip_aliases=True)
    assert shared <= {e["id"] for e in app.graph.show(b)["evidence"]}
    assert "Alex" not in app.graph.show(b)["aliases"]
