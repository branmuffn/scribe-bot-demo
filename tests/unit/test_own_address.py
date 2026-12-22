"""Scribe Bot has no login, so it answers only to its own addresses. A web page open on the same computer
could otherwise point its own name at 127.0.0.1 and read or delete talks (DNS rebinding)."""

import pytest

from test_web_pages import env, one  # noqa: F401

OWN = ["127.0.0.1:8000", "localhost:8000", "localhost", "[::1]:8000", "100.64.0.7", "server", "server:443", "server.tail1234.ts.net", "SERVER.Tail1234.TS.NET:443",
       "server.tail1234.ts.net.", "host.docker.internal:8000"]
FOREIGN = ["evil.example", "evil.example:8000", "127.0.0.1.evil.example", "ts.net.evil.example", "evilts.net", "localhost.evil.example", "a@evil.example",
           "[::1", "8.8.8.8.nip.io"]


@pytest.mark.parametrize("host", OWN)
def test_its_own_addresses_are_answered(env, host):  # noqa: F811
    client = env[0]
    for path in ("/conversations", "/health", "/static/app.js", "/offline/pack.json"):
        assert client.get(path, headers={"host": host}).status_code == 200, (host, path)


@pytest.mark.parametrize("host", FOREIGN)
def test_a_website_cannot_pass_itself_off_as_scribe_bot(env, host):  # noqa: F811
    client = env[0]
    for path in ("/conversations", "/offline/pack.json", "/static/app.js"):
        r = client.get(path, headers={"host": host})
        assert r.status_code == 400 and len(r.text) < 80, (host, path)


def test_a_website_cannot_change_anything(env):  # noqa: F811
    client, conn, _ = env
    cid = one(conn, "SELECT id FROM conversation WHERE deleted_at IS NULL LIMIT 1")
    r = client.post(f"/conversations/{cid}/delete", headers={"host": "evil.example", "origin": "http://evil.example"}, follow_redirects=False)
    assert r.status_code == 400
    assert conn.execute("SELECT deleted_at FROM conversation WHERE id = ?", (cid,)).fetchone()[0] is None


def test_the_public_demo_answers_to_its_own_name(env, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SCRIBE_BOT_PUBLIC_DEMO", "1")
    assert env[0].get("/conversations", headers={"host": "a-demo.example"}).status_code == 200
