from .conftest import UID

NOTIFICACION = {
  "id": "notif-1", "tipo": "LIKE", "mensaje": "A alguien le gustó tu publicación",
  "leida": False, "fecha": "2026-11-29T12:00:00Z",
  "origen": {"id": "usuario-2", "nombre": "Ana", "apellido": "Pérez", "foto_url": None},
  "publicacion_id": "pub-1",
}


def test_listar_notificaciones_filtra_y_pagina(
  cliente, sesion, cabeceras
):
  sesion.cuando("RETURN CASE WHEN $solo_no_leidas", [{
    "total": 12, "no_leidas": 8, "items": [NOTIFICACION],
  }])
  respuesta = cliente.get(
    "/api/notificaciones?solo_no_leidas=true&pagina=2&tamano=5",
    headers=cabeceras,
  )
  assert respuesta.status_code == 200
  cuerpo = respuesta.json()
  assert (cuerpo["total"], cuerpo["no_leidas"]) == (12, 8)
  assert cuerpo["items"][0]["origen"]["nombre"] == "Ana"
  params = sesion.con("RETURN CASE WHEN $solo_no_leidas")
  assert params == [{"uid": UID, "solo_no_leidas": True, "salto": 5, "tamano": 5}]


def test_listar_notificaciones_valida_paginacion(cliente, cabeceras):
  for query in ("pagina=0", "tamano=0", "tamano=101"):
    assert cliente.get(f"/api/notificaciones?{query}", headers=cabeceras).status_code == 422


def test_marcar_notificacion_leida_y_rechazar_ajena_o_inexistente(
  cliente, sesion, cabeceras
):
  sesion.cuando("RETURN n.id AS id, n.leida AS leida", [{"id": "notif-1", "leida": True}])
  respuesta = cliente.patch("/api/notificaciones/notif-1/leida", headers=cabeceras)
  assert respuesta.status_code == 200
  assert respuesta.json() == {"id": "notif-1", "leida": True}
  assert sesion.con("RETURN n.id AS id, n.leida AS leida") == [
    {"uid": UID, "id": "notif-1"}
  ]

  sesion.reglas.clear()
  sesion.cuando(
    "MATCH (u:Usuario {id: $uid}) RETURN u.id AS id", [{"id": UID}]
  )
  sesion.cuando("RETURN n.id AS id, n.leida AS leida", [])
  respuesta = cliente.patch("/api/notificaciones/ajena/leida", headers=cabeceras)
  assert (respuesta.status_code, respuesta.json()["detail"]) == (
    404, "La notificación no existe"
  )


def test_marcar_todas_leidas_devuelve_total(cliente, sesion, cabeceras):
  sesion.cuando("RETURN count(n) AS total_marcadas", [{"total_marcadas": 4}])
  respuesta = cliente.post("/api/notificaciones/leidas", headers=cabeceras)
  assert respuesta.status_code == 200
  assert respuesta.json() == {"total_marcadas": 4}
  assert sesion.con("RETURN count(n) AS total_marcadas") == [{"uid": UID}]
