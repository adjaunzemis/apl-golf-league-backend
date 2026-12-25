"""Endpoints removed from the rounds and matches routers."""

import pytest
from fastapi import status
from fastapi.testclient import TestClient


@pytest.mark.parametrize(
    "url", ["/rounds/validate/", "/rounds/submit/", "/matches/validate/"]
)
def test_stateless_scoring_endpoints_are_gone(client_admin: TestClient, url: str):
    # Replaced by the match and tournament previews and posting (#434, #436);
    # /rounds/submit/ took a course handicap from the client (#438)
    response = client_admin.post(url, json={})
    assert response.status_code in (
        status.HTTP_404_NOT_FOUND,
        status.HTTP_405_METHOD_NOT_ALLOWED,
    )
