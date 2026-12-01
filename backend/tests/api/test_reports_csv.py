import pytest
from fastapi.testclient import TestClient


def test_reports_summary(client: TestClient, admin_token_headers: dict):
    res = client.get("/api/v1/reports/summary", headers=admin_token_headers)
    assert res.status_code == 200
    data = res.json()
    assert "total_facilities" in data
    assert "total_inventory_items" in data
    assert "critical_stockouts" in data
    assert "average_dqi_score" in data


def test_export_inventory_csv(client: TestClient, admin_token_headers: dict):
    res = client.get("/api/v1/reports/export/inventory", headers=admin_token_headers)
    assert res.status_code == 200
    assert "text/csv" in res.headers["content-type"]
    assert "Facility Code,Facility Name" in res.text


def test_export_stockouts_csv(client: TestClient, admin_token_headers: dict):
    res = client.get("/api/v1/reports/export/stockouts", headers=admin_token_headers)
    assert res.status_code == 200
    assert "text/csv" in res.headers["content-type"]
    assert "Facility Code,Facility Name" in res.text
    assert "Stock Status" in res.text


def test_export_expiries_csv(client: TestClient, admin_token_headers: dict):
    res = client.get("/api/v1/reports/export/expiries", headers=admin_token_headers)
    assert res.status_code == 200
    assert "text/csv" in res.headers["content-type"]
    assert "Batch Number,Expiry Date" in res.text


def test_export_transfers_csv(client: TestClient, admin_token_headers: dict):
    res = client.get("/api/v1/reports/export/transfers", headers=admin_token_headers)
    assert res.status_code == 200
    assert "text/csv" in res.headers["content-type"]
    assert "Recommendation ID,Source Facility" in res.text


def test_export_audit_logs_csv(client: TestClient, admin_token_headers: dict):
    res = client.get("/api/v1/audit-logs/export", headers=admin_token_headers)
    assert res.status_code == 200
    assert "text/csv" in res.headers["content-type"]
    assert "Log ID,Timestamp,User ID,Action" in res.text
