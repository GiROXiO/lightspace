import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest

from app import db
from app.config import settings


def _cabeceras(uid: str) -> dict:
  ahora = datetime.now(timezone.utc)
  token = jwt.encode(
    {"sub": uid, "iat": ahora, "exp": ahora + timedelta(hours=1)},
    settings.jwt_secret,
    algorithm=settings.jwt_algoritmo,
  )
  return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def escenario(cliente):
  """Un usuario temporal con 3 notificaciones sin leer (ids[0] es la más reciente).

  Se crea y se borra en cada prueba, así que no toca los datos del seed y los
  conteos son exactos.
  """
  uid, origen_id = str(uuid.uuid4()), str(uuid.uuid4())
  ids = [str(uuid.uuid4()) for _ in range(3)]
  with db._driver.session() as s:
    s.run(
      """
      CREATE (u:Usuario {id: $uid, nombre: 'Prueba', apellido: 'Pytest'})
      CREATE (o:Usuario {id: $origen_id, nombre: 'Origen', apellido: 'Pytest'})
      WITH u, o
      UNWIND range(0, 2) AS i
      CREATE (n:Notificacion {
        id: $ids[i], tipo: 'LIKE', mensaje: 'prueba pytest',
        leida: false, fecha: datetime() - duration({minutes: i})
      })
      CREATE (u)-[:RECIBIO]->(n)
      CREATE (n)-[:ORIGEN]->(o)
      """,
      uid=uid, origen_id=origen_id, ids=ids,
    )
  yield {
    "ids": ids,
    "cabeceras": _cabeceras(uid),
    "cabeceras_otra_persona": _cabeceras(origen_id),
  }
  with db._driver.session() as s:
    s.run("MATCH (n:Notificacion) WHERE n.id IN $ids DETACH DELETE n", ids=ids)
    s.run("MATCH (u:Usuario) WHERE u.id IN [$uid, $origen_id] DETACH DELETE u", uid=uid, origen_id=origen_id)


def _no_leidas(cliente, cabeceras) -> int:
  return cliente.get("/api/notificaciones", params={"tamano": 1}, headers=cabeceras).json()["no_leidas"]


def test_listar_sin_token_responde_401(cliente):
  assert cliente.get("/api/notificaciones").status_code == 401


def test_listar_devuelve_contadores_y_orden(cliente, escenario):
  r = cliente.get("/api/notificaciones", headers=escenario["cabeceras"])
  assert r.status_code == 200
  datos = r.json()
  assert (datos["total"], datos["no_leidas"]) == (3, 3)
  assert (datos["pagina"], datos["tamano"]) == (1, 20)
  # De la más reciente a la más antigua
  assert [n["id"] for n in datos["items"]] == escenario["ids"]
  assert {"id", "nombre", "apellido", "foto_url"} <= datos["items"][0]["origen"].keys()


def test_listar_pagina(cliente, escenario):
  r = cliente.get("/api/notificaciones", params={"pagina": 2, "tamano": 2}, headers=escenario["cabeceras"])
  datos = r.json()
  assert datos["total"] == 3
  assert [n["id"] for n in datos["items"]] == escenario["ids"][2:]


def test_listar_parametros_invalidos_responde_422(cliente, escenario):
  h = escenario["cabeceras"]
  assert cliente.get("/api/notificaciones", params={"tamano": 500}, headers=h).status_code == 422
  assert cliente.get("/api/notificaciones", params={"pagina": 0}, headers=h).status_code == 422


def test_solo_no_leidas_excluye_las_leidas(cliente, escenario):
  h = escenario["cabeceras"]
  cliente.patch(f"/api/notificaciones/{escenario['ids'][0]}/leida", headers=h)

  filtradas = cliente.get("/api/notificaciones", params={"solo_no_leidas": True}, headers=h).json()
  assert (filtradas["total"], filtradas["no_leidas"]) == (2, 2)
  assert all(n["leida"] is False for n in filtradas["items"])

  todas = cliente.get("/api/notificaciones", headers=h).json()
  assert (todas["total"], todas["no_leidas"]) == (3, 2)


def test_marcar_leida_baja_el_contador(cliente, escenario):
  h, nid = escenario["cabeceras"], escenario["ids"][0]
  r = cliente.patch(f"/api/notificaciones/{nid}/leida", headers=h)
  assert r.status_code == 200
  assert r.json() == {"id": nid, "leida": True}
  assert _no_leidas(cliente, h) == 2


def test_marcar_leida_inexistente_responde_404(cliente, escenario):
  r = cliente.patch("/api/notificaciones/no-existe/leida", headers=escenario["cabeceras"])
  assert r.status_code == 404


def test_marcar_leida_de_otra_persona_responde_404(cliente, escenario):
  nid = escenario["ids"][0]
  r = cliente.patch(f"/api/notificaciones/{nid}/leida", headers=escenario["cabeceras_otra_persona"])
  assert r.status_code == 404
  assert _no_leidas(cliente, escenario["cabeceras"]) == 3  # sigue sin leer


def test_marcar_todas_leidas(cliente, escenario):
  h = escenario["cabeceras"]
  r = cliente.post("/api/notificaciones/leidas", headers=h)
  assert r.status_code == 200
  assert r.json() == {"total_marcadas": 3}
  assert _no_leidas(cliente, h) == 0
  assert cliente.post("/api/notificaciones/leidas", headers=h).json() == {"total_marcadas": 0}


def test_borrar_notificacion_no_esta_implementado(cliente, escenario):
  r = cliente.delete(f"/api/notificaciones/{escenario['ids'][0]}", headers=escenario["cabeceras"])
  assert r.status_code in (404, 405)
