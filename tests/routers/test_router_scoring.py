"""Scoring audit endpoint (#432)."""

from fastapi import status
from fastapi.testclient import TestClient

from tests.league_fixture import League


def test_audit(league: League, client_admin: TestClient):
    response = client_admin.get("/scoring/audit", params={"year": 2024})

    assert response.status_code == status.HTTP_200_OK
    report = response.json()
    assert report["year"] == 2024
    assert report["rounds_checked"] == 3
    assert report["hole_results_checked"] == 9
    assert len(report["hole_result_mismatches"]) == 9
    assert report["matches_checked"] == 1
    (mismatch,) = report["match_points_mismatches"]
    assert mismatch["match_id"] == league.match_id
    assert mismatch["expected_home_score"] == 0.5
    assert mismatch["expected_away_score"] == 4.5


def test_audit_requires_admin(league: League, client_non_admin: TestClient):
    response = client_non_admin.get("/scoring/audit", params={"year": 2024})
    assert response.status_code == status.HTTP_403_FORBIDDEN


def test_audit_requires_login(league: League, client_unauthorized: TestClient):
    response = client_unauthorized.get("/scoring/audit", params={"year": 2024})
    assert response.status_code == status.HTTP_401_UNAUTHORIZED


def test_audit_requires_year(client_admin: TestClient):
    response = client_admin.get("/scoring/audit")
    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
