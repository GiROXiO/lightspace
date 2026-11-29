import httpx
import pytest

GATEWAY = "http://localhost:8000"


@pytest.fixture(scope="module")
def gateway():
  with httpx.Client(base_url=GATEWAY, timeout=10) as c:
    try:
      c.get("/api/health")
    except httpx.ConnectError:
      pytest.skip("El gateway no está levantado (docker compose up -d)")
    yield c


def test_gateway_reenvia_recomendaciones(gateway, cabeceras):
  r = gateway.get("/api/recomendaciones/personas", params={"limite": 3}, headers=cabeceras)
  assert r.status_code == 200
  assert 0 < len(r.json()) <= 3


def test_gateway_reenvia_notificaciones(gateway, cabeceras):
  r = gateway.get("/api/notificaciones", params={"tamano": 2}, headers=cabeceras)
  assert r.status_code == 200
  assert {"total", "no_leidas", "pagina", "tamano", "items"} <= r.json().keys()