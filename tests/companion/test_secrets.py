"""The companion refuses credentials even if an agent tries to store them (L5, defence in depth)."""

from __future__ import annotations

import pytest

from lallite.core.secrets import find_secret

SECRETS = [
    "my key is sk-live-EXAMPLE1234567890abcd",
    "sk-ant-api03-ABCDEFGHIJKLMNOPQRSTUV",
    "AKIAIOSFODNN7EXAMPLE",
    "ghp_" + "a" * 36,
    "xoxb-1234567890-abcdefghij",
    "-----BEGIN RSA PRIVATE KEY-----",
    "password: hunter2hunter2",
    "api_key=abcdef123456",
    "card 4111 1111 1111 1111",
    "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcdefghijklmnop",
]
SAFE = [
    "Prefers pytest over unittest.",
    "Thesis due 15 March 2027.",
    "Phone extension 1234, room 5678.",
    "Uses the sk-learn library.",
    "Order number 1234567890123 shipped.",   # not a card prefix
    "Item 7 0.4111111111111111 sampled.",     # decimal digits, not a card
    "Timestamp 1734600000000 ms.",
    "Talked about password managers and token budgets.",
]


@pytest.mark.parametrize("text", SECRETS)
def test_detects(text):
    assert find_secret(text)


@pytest.mark.parametrize("text", SAFE)
def test_no_false_positive(text):
    assert find_secret(text) is None


def test_create_edit_and_excerpt_refuse_secrets(app):
    r = app.call("create_memory", {"content": "My API key is sk-live-EXAMPLE1234567890", "kind": "fact",
                                   "origin": "user_stated"}, "t")
    assert r["error"]["code"] == "INVALID_INPUT" and r["error"]["details"]["reason"] == "looks_like_secret"
    assert "sk-live" not in r["error"]["message"]
    r = app.call("create_memory", {"content": "Has a token.", "kind": "fact", "origin": "user_stated",
                                   "evidence": [{"source_type": "conversation", "excerpt": "token=abcdef123456"}]}, "t")
    assert r["error"]["details"]["reason"] == "looks_like_secret"
    ok = app.call("create_memory", {"content": "Prefers tea.", "kind": "preference", "origin": "user_stated"}, "t")
    m = ok["data"]["memory"]
    r = app.call("update_memory", {"operation": "edit", "id": m["id"], "expected_version": 1,
                                   "changes": {"value": "password: hunter2hunter2"}, "origin": "user_stated",
                                   "reason": "r"}, "t")
    assert r["error"]["details"]["reason"] == "looks_like_secret"
    assert app.store.one("SELECT count(*) FROM memories")[0] == 1
