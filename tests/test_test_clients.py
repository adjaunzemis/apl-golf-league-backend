"""The shared test clients reuse one event loop for every request (#357)."""

from fastapi.testclient import TestClient


def test_clients_keep_one_running_portal(
    client_admin: TestClient, server_error_client: TestClient
):
    # An entered TestClient keeps its portal; one that isn't entered starts a
    # new event loop per request, which exhausts sockets on Windows
    for client in (client_admin, server_error_client):
        portal = client.portal
        assert portal is not None
        for _ in range(3):
            assert client.get("/heartbeat/").status_code == 200
        assert client.portal is portal


def test_app_lifespan_is_skipped(client_unauthorized: TestClient):
    # The app's lifespan would create tables on the configured database
    from app.api import app, lifespan

    assert app.router.lifespan_context is not lifespan
