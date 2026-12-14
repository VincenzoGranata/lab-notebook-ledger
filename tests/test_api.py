from conftest import login


def test_requires_auth(client):
    assert client.get("/api/projects").status_code == 401
    assert client.get("/").status_code == 302


def test_bad_login(client):
    resp = client.post("/api/auth/login", json={"username": "alice", "password": "x"})
    assert resp.status_code == 401


def test_project_and_experiment_flow(client):
    login(client, "alice")
    resp = client.post("/api/projects", json={"code": "P-9", "title": "Test project"})
    assert resp.status_code == 201
    pid = resp.get_json()["id"]
    resp = client.post(f"/api/projects/{pid}/experiments", json={"title": "Exp"})
    eid = resp.get_json()["id"]
    resp = client.post(
        f"/api/experiments/{eid}/entries",
        json={"kind": "observation", "title": "Colour", "body_md": "red"},
    )
    assert resp.status_code == 201
    entry = resp.get_json()
    resp = client.put(f"/api/entries/{entry['id']}", json={"body_md": "deep red"})
    assert resp.get_json()["version"] == 2
    assert client.get("/api/ledger/verify").get_json()["ok"] is True


def test_invalid_entry_kind(client):
    login(client, "alice")
    resp = client.post("/api/experiments/1/entries", json={"kind": "gossip", "title": "x"})
    assert resp.status_code == 400


def test_sign_off_rules(client):
    login(client, "alice")
    entry = client.post(
        "/api/experiments/1/entries", json={"kind": "result", "title": "pH", "body_md": "4.3"}
    ).get_json()
    assert client.post(f"/api/entries/{entry['id']}/sign").status_code == 403

    login(client, "carol")
    resp = client.post(f"/api/entries/{entry['id']}/sign", json={"statement": "ok"})
    assert resp.status_code == 200
    assert resp.get_json()["signed_by"] == "carol"
    assert client.post(f"/api/entries/{entry['id']}/sign").status_code == 409

    login(client, "alice")
    resp = client.put(f"/api/entries/{entry['id']}", json={"body_md": "changed"})
    assert resp.status_code == 409

    blocks = client.get("/api/ledger?limit=1000").get_json()
    sign_block = [b for b in blocks if b["event"] == "entry.signed"][-1]
    assert len(sign_block["payload"]["signature"]) == 64
    assert sign_block["payload"]["reviewer"] == "carol"


def test_only_author_can_edit(client):
    login(client, "bob")
    assert client.put("/api/entries/2", json={"title": "mine now"}).status_code == 403


def test_lots_api(client):
    login(client, "bob")
    resp = client.post(
        "/api/lots", json={"code": "DER-1", "name": "Derived", "parents": ["PKG-031-N2"]}
    )
    assert resp.status_code == 201
    assert client.post("/api/lots", json={"code": "DER-1", "name": "dup"}).status_code == 409
    lineage = client.get("/api/lots/DER-1/lineage").get_json()
    assert "RAW-TOM-0412" in lineage["ancestors"]
    resp = client.post("/api/lots/DER-1/events", json={"kind": "shipped", "note": "to lab B"})
    assert resp.status_code == 201
    assert client.get("/api/lots/DER-1").get_json()["events"][0]["kind"] == "shipped"
    assert client.get("/api/lots/NOPE").status_code == 404


def test_exports(client):
    login(client, "alice")
    resp = client.get("/api/experiments/1/export.jsonld")
    assert resp.mimetype == "application/ld+json"
    assert resp.get_json(force=True)["name"]
    resp = client.get("/api/experiments/1/export.zip")
    assert resp.mimetype == "application/zip" and resp.data[:2] == b"PK"


def test_verify_endpoint_reports_tampering(client, seeded):
    from sqlalchemy import text

    from lnl.models import db

    login(client, "alice")
    db.session.execute(text("UPDATE ledger_blocks SET actor = 'mallory' WHERE \"index\" = 4"))
    db.session.commit()
    resp = client.get("/api/ledger/verify")
    assert resp.status_code == 409
    assert resp.get_json()["broken_index"] == 4
    assert client.get("/api/ledger/merkle").status_code == 200


def test_web_pages_render(client):
    login(client, "carol")
    for url in [
        "/",
        "/projects/1",
        "/experiments/1",
        "/entries/1",
        "/entries/2",
        "/experiments/1/entries/new",
        "/lots",
        "/lots/PUR-2025-031",
        "/ledger",
    ]:
        assert client.get(url).status_code == 200, url


def test_cli_verify(seeded):
    runner = seeded.test_cli_runner()
    result = runner.invoke(args=["verify"])
    assert result.exit_code == 0 and "OK" in result.output
    result = runner.invoke(args=["merkle"])
    assert result.exit_code == 0 and len(result.output.split()[-1]) == 64
