import httpx
import pytest
from bugpilot_evals.apps.services import Directory, Shop, Workspace


@pytest.mark.parametrize("broken", [False, True])
def test_service_oracles_detect_planted_defects(broken):
    with Shop(["oversell"] if broken else []) as shop, httpx.Client(trust_env=False) as client:
        result = client.post(shop.url+"/orders", json={"quantity": 6})
        assert result.status_code == (201 if broken else 409)
        assert (shop.data == shop.original) is not broken
        assert bool(shop.changes) is broken
    with Directory(["duplicate"] if broken else []) as api, httpx.Client(trust_env=False) as client:
        result = client.post(api.url+"/entries", json={"id": "original"})
        assert result.status_code == (201 if broken else 409)
        assert (api.data == api.original) is not broken
    with Workspace(["expired"] if broken else []) as app, httpx.Client(trust_env=False) as client:
        assert client.get(app.url+"/projects").status_code == 401
        assert client.post(app.url+"/join", json={"invite": app.invitation}).status_code == 200
        assert client.post(app.url+"/projects", json={"name": "製品"}).status_code == 201
        assert client.post(app.url+"/logout").status_code == 204
        assert client.get(app.url+"/projects").status_code == (200 if broken else 401)
        assert app.data["projects"] == ["製品"]
