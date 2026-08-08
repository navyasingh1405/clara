from fastapi.testclient import TestClient

from clara.main import app

client = TestClient(app)


def test_health_reports_ok() -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_health_reports_the_active_llm_provider() -> None:
    """A misconfigured provider is the most common local-setup failure, so the
    health endpoint has to name which one is live."""
    body = client.get("/api/health").json()
    assert body["llm_provider"] in {"mock", "anthropic", "litellm"}
