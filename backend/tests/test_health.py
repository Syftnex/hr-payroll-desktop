from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import app

client = TestClient(app)


def test_health_ok() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "syftnex-hr-payroll-desktop",
        "version": "0.1.3",
    }


def test_host_must_be_loopback() -> None:
    try:
        Settings(host="0.0.0.0")  # noqa: S104 - asserting rejection
    except ValueError:
        return
    raise AssertionError("non-loopback host must be rejected")
