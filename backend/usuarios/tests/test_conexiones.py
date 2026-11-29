from .conftest import UID

OTRO = "22222222-2222-2222-2222-222222222222"
RESUMEN = {
  "id": OTRO, "nombre": "Ana", "apellido": "Pérez", "semestre": 4, "foto_url": None,
  "programa": {"codigo": "SIS", "nombre": "Sistemas"},
}


def test_requieren_sesion(cliente):
  assert cliente.get("/api/conexiones").status_code == 401
  assert cliente.get("/api/conexiones/solicitudes").status_code == 401
  assert cliente.post("/api/conexiones", json={"usuario_id": OTRO}).status_code == 401
  assert cliente.post(f"/api/conexiones/{OTRO}/aceptar").status_code == 401
  assert cliente.delete(f"/api/conexiones/{OTRO}").status_code == 401


def test_mis_conexiones_pagina_y_desde(cliente, sesion, cabeceras):
  sesion.cuando("count(r) AS total", [{"total": 3}])
  sesion.cuando("SKIP $salto", [{"usuario": RESUMEN, "desde": None}])
  # desde viene de Neo4j como datetime; aquí basta con un texto ya listo
  sesion.reglas[-1] = ("SKIP $salto", [{"usuario": RESUMEN, "desde": "2026-11-01T10:00:00Z"}])
  r = cliente.get("/api/conexiones?tamano=2", headers=cabeceras)
  assert r.status_code == 200
  cuerpo = r.json()
  assert (cuerpo["total"], cuerpo["pagina"], cuerpo["tamano"]) == (3, 1, 2)
  assert cuerpo["items"][0]["desde"] == "2026-11-01T10:00:00Z"
  assert cuerpo["items"][0]["programa"]["codigo"] == "SIS"


def test_solicitudes_recibidas_y_enviadas(cliente, sesion, cabeceras):
  sesion.cuando("(o:Usuario)-[r:CONECTA_CON {estado: 'PENDIENTE'}]->(yo)", [{"usuario": RESUMEN, "desde": "2026-11-02T10:00:00Z"}])
  r = cliente.get("/api/conexiones/solicitudes", headers=cabeceras)
  assert r.status_code == 200
  assert len(r.json()["recibidas"]) == 1 and r.json()["enviadas"] == []


def test_solicitudes_no_se_confunde_con_usuario_id(cliente, sesion, cabeceras):
  # GET /solicitudes existe aparte de DELETE /{usuario_id}; no debe responder 405 ni 404
  assert cliente.get("/api/conexiones/solicitudes", headers=cabeceras).status_code == 200


def test_enviar_a_uno_mismo(cliente, cabeceras):
  r = cliente.post("/api/conexiones", headers=cabeceras, json={"usuario_id": UID})
  assert r.status_code == 400


def test_enviar_a_usuario_inexistente(cliente, cabeceras):
  r = cliente.post("/api/conexiones", headers=cabeceras, json={"usuario_id": OTRO})
  assert (r.status_code, r.json()["detail"]) == (404, "El usuario no existe")


def test_enviar_si_ya_hay_relacion(cliente, sesion, cabeceras):
  sesion.cuando("MATCH (u:Usuario {id: $otro}) RETURN u.id", [{"id": OTRO}])
  sesion.cuando("RETURN r.estado AS estado", [{"estado": "PENDIENTE"}])
  r = cliente.post("/api/conexiones", headers=cabeceras, json={"usuario_id": OTRO})
  assert r.status_code == 409
  assert not sesion.con("MERGE (yo)-[r:CONECTA_CON]-(otro)")


def test_enviar_ok_usa_merge_sin_direccion(cliente, sesion, cabeceras):
  sesion.cuando("MATCH (u:Usuario {id: $otro}) RETURN u.id", [{"id": OTRO}])
  r = cliente.post("/api/conexiones", headers=cabeceras, json={"usuario_id": OTRO})
  assert (r.status_code, r.json()) == (201, {"relacion_conexion": "ENVIADA"})
  consulta = next(c for c, _ in sesion.consultas if "MERGE" in c)
  assert "MERGE (yo)-[r:CONECTA_CON]-(otro)" in consulta  # sin flecha
  assert "ON CREATE SET r.estado = 'PENDIENTE'" in consulta


def test_aceptar(cliente, sesion, cabeceras):
  sesion.cuando("SET r.estado = 'ACEPTADA'", [{"estado": "ACEPTADA"}])
  r = cliente.post(f"/api/conexiones/{OTRO}/aceptar", headers=cabeceras)
  assert (r.status_code, r.json()) == (200, {"relacion_conexion": "CONECTADOS"})
  params = sesion.con("SET r.estado = 'ACEPTADA'")[0]
  assert params == {"uid": UID, "otro": OTRO}  # solo quien recibe puede aceptar


def test_aceptar_sin_solicitud(cliente, cabeceras):
  r = cliente.post(f"/api/conexiones/{OTRO}/aceptar", headers=cabeceras)
  assert (r.status_code, r.json()["detail"]) == (404, "No hay una solicitud recibida")


def test_eliminar(cliente, sesion, cabeceras):
  sesion.cuando("DELETE r", [{"borradas": 1}])
  r = cliente.delete(f"/api/conexiones/{OTRO}", headers=cabeceras)
  assert r.status_code == 204 and r.content == b""


def test_eliminar_sin_relacion(cliente, sesion, cabeceras):
  sesion.cuando("DELETE r", [{"borradas": 0}])
  assert cliente.delete(f"/api/conexiones/{OTRO}", headers=cabeceras).status_code == 404
