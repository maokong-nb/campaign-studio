import os
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.schema import CreateSchema, DropSchema

from . import agent_engine
from .main import create_app


@pytest.fixture(params=["sqlite"] + (["postgres"] if os.getenv("API_TEST_POSTGRES_URL") else []))
def client(request, tmp_path):
    if request.param == "sqlite":
        with TestClient(create_app(f"sqlite:///{tmp_path / 'studio.db'}")) as client:
            yield client
        return
    url = make_url(os.environ["API_TEST_POSTGRES_URL"])
    admin = create_engine(url)
    schema = "campaign_test_" + uuid4().hex
    with admin.begin() as connection:
        connection.execute(CreateSchema(schema))
    try:
        test_url = url.update_query_dict({"options": "-csearch_path=" + schema})
        with TestClient(create_app(test_url.render_as_string(hide_password=False))) as client:
            yield client
    finally:
        with admin.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True))
        admin.dispose()


def draft(client, **changes):
    current = client.get("/api/state").json()
    response = client.put("/api/draft", json={
        "revision": current["revision"], "config": {**current["config"], **changes}, "note": "更新活动",
    })
    response.raise_for_status()
    return response.json()


def publish(client, revision):
    return client.post("/api/publish", json={"revision": revision})


def test_version_history_and_published_snapshot(client):
    assert client.get("/api/health").json() == {"status": "ok"}
    assert client.get("/api/live").status_code == 404
    first = client.get("/api/state").json()
    assert first["config"]["stock"] == 1000
    revision = draft(client, title="生活好物节")["revision"]
    publish(client, revision).raise_for_status()
    edited = draft(client, title="秋日好物节")
    assert client.get("/api/live").json()["config"]["title"] == "生活好物节"
    assert publish(client, revision).status_code == 409
    assert client.post("/api/restore", json={"revision": edited["revision"], "target": 77}).status_code == 404
    restored = client.post("/api/restore", json={"revision": edited["revision"], "target": 1}).json()
    assert restored["config"] == first["config"]
    assert restored["published"] == revision
    assert [v["revision"] for v in restored["versions"]] == [4, 3, 2, 1]


def test_claim_isolation_and_identity(client):
    member = {"identity": "member", "session": "my-browser"}
    assert client.post("/api/preview/claim", json=member).json() == {"claimed": True, "remaining": 999}
    assert client.post("/api/claim", json=member).status_code == 404
    published = draft(client, stock=1)
    assert client.get("/api/preview/claim", params=member).json() == {"claimed": False, "remaining": 1}
    publish(client, published["revision"]).raise_for_status()
    assert client.post("/api/claim", json={**member, "identity": "guest"}).status_code == 401
    assert client.post("/api/claim", json={**member, "identity": "regular"}).status_code == 403
    for _ in range(2):
        assert client.post("/api/claim", json=member).json() == {"claimed": True, "remaining": 0}
    assert client.get("/api/claim", params=member).json() == {"claimed": True, "remaining": 0}
    assert client.post("/api/claim", json={**member, "session": "another"}).status_code == 409
    assert client.get("/api/preview/claim", params=member).json() == {"claimed": False, "remaining": 1}
    zero = draft(client, stock=0)
    assert publish(client, zero["revision"]).status_code == 409
    upcoming = draft(client, stock=4, membersOnly=False,
                     startsAt=(datetime.now(timezone.utc) + timedelta(days=2)).isoformat())
    publish(client, upcoming["revision"]).raise_for_status()
    assert client.post("/api/claim", json={**member, "identity": "regular"}).status_code == 409
    assert client.get("/api/claim", params=member).json() == {"claimed": True, "remaining": 3}
    current = draft(client, startsAt="")
    publish(client, current["revision"]).raise_for_status()
    assert client.post("/api/claim", json={**member, "identity": "regular"}).json()["remaining"] == 2


def test_bad_config_and_stale_writes(client):
    first = client.get("/api/state").json()
    for updates in ({"blocks": ["hero", "hero"]}, {"stock": -1}, {"startsAt": "2026-11-18T20:00:00"}):
        response = client.put("/api/draft", json={"revision": 1, "config": {**first["config"], **updates}})
        assert response.status_code == 422
        assert isinstance(response.json()["detail"], str)
    assert client.get("/api/state").json()["revision"] == 1
    draft(client, subtitle="新文案")
    assert client.put("/api/draft", json={"revision": 1, "config": first["config"]}).status_code == 409


def test_races_cannot_oversell_or_overwrite(client):
    current = draft(client, stock=2)
    publish(client, current["revision"]).raise_for_status()

    def send_claim(i):
        return client.post("/api/claim", json={"session": str(i), "identity": "member"}).status_code

    with ThreadPoolExecutor(max_workers=8) as pool:
        codes = list(pool.map(send_claim, range(8)))
    assert codes.count(200) == 2
    assert codes.count(409) == 6

    def send_draft(i):
        config = {**current["config"], "title": f"候选版本{i}"}
        return client.put("/api/draft", json={"revision": current["revision"], "config": config}).status_code

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sorted(pool.map(send_draft, range(4))) == [200, 409, 409, 409]


def test_agent_adapter_persists_across_restarts(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'restart.db'}"

    def plan(config, prompt, selected, strategy):
        assert selected == "hero"
        return {**config, "title": prompt}, "更新标题"

    monkeypatch.setattr(agent_engine, "plan", plan)
    monkeypatch.setattr(agent_engine, "evolve", lambda strategy: (
        {**strategy, "recoverTimeout": True}, {"before": 2, "after": 3, "total": 3, "steps": ["复核"]}))
    with TestClient(create_app(url)) as client:
        generated = client.post("/api/generate", json={"revision": 1, "prompt": "测试标题", "selected": "hero"})
        assert generated.json()["config"]["title"] == "测试标题"
        revision = generated.json()["revision"]
        evolved = client.post("/api/agent/evolve", json={"revision": revision}).json()
        assert evolved["config"]["recoverTimeout"]
        assert evolved["strategy"]["recoverTimeout"]
        assert evolved["revision"] == revision + 1
    with TestClient(create_app(url)) as client:
        assert client.get("/api/agent/report").json() == evolved["report"]
        assert client.get("/api/state").json()["strategy"] == evolved["strategy"]


def test_spa_routes_and_catalog(tmp_path):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html>活动工作台</html>", encoding="utf-8")
    with TestClient(create_app(f"sqlite:///{tmp_path / 'spa.db'}", dist)) as client:
        assert "活动工作台" in client.get("/live").text
        assert client.get("/assets/missing.js").status_code == 404
        assert client.get("/api/missing").status_code == 404
        products = client.get("/api/products").json()
        assert all(p["id"] and p["price"] > 0 and p["name"] for p in products)


def test_browser_replays_have_separate_stock(client):
    current = draft(client, stock=1)
    member = {"identity": "member", "session": "audit-witness"}
    for token in ("a" * 32, "b" * 32):
        client.cookies.set("studio_audit", token)
        assert client.get("/api/preview/claim", params=member).json() == {"claimed": False, "remaining": 1}
        assert client.post("/api/preview/claim", json=member).json() == {"claimed": True, "remaining": 0}
        assert client.get("/api/preview/claim", params=member).json()["claimed"]
    client.cookies.clear()
    assert client.get("/api/preview/claim", params=member).json() == {"claimed": False, "remaining": 1}
    publish(client, current["revision"]).raise_for_status()
    assert client.get("/api/claim", params=member).json() == {"claimed": False, "remaining": 1}


def test_evolution_cites_only_same_revision_failed_browser_run(client):
    from .database import studio_row

    with client.app.state.store.transaction(write=True) as db:
        studio = studio_row(db, lock=True)
        studio.browser_report = {"revision": 1, "status": "failed", "finding": "unreconciled_commit"}
    result = client.post("/api/agent/evolve", json={"revision": 1}).json()
    assert result["report"]["browserEvidence"]["revision"] == 1
    assert result["report"]["steps"][0]["title"] == "浏览器复现领券超时"
    rerun = client.post("/api/agent/evolve", json={"revision": result["revision"]}).json()
    assert "browserEvidence" not in rerun["report"]
