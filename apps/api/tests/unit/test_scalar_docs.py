from fastapi.testclient import TestClient

def test_scalar_api_reference_page_is_available(client: TestClient) -> None:

    response = client.get("/scalar")

    assert response.status_code == 200
    assert "Scalar API Reference" in response.text
    assert "/openapi.json" in response.text


def test_scalar_route_is_hidden_from_openapi_schema(client: TestClient) -> None:

    schema = client.get("/openapi.json").json()

    assert "/scalar" not in schema["paths"]
