"""Flujo completo contra un Neo4j real (con los datos de prueba cargados).

Se salta solo si no hay Neo4j. Desde la raíz del proyecto, con `docker compose up -d`:

    cd backend/usuarios && python -m pytest tests/test_integracion.py -v

Usa el .env de la raíz y el puerto 7687 publicado. Crea sus propios usuarios y los borra
al terminar (junto con todo lo que hayan creado), así que no toca los datos del seed.
"""
import uuid

import pytest
from fastapi.testclient import TestClient
from neo4j import GraphDatabase

from app import db
from app.config import settings
from app.main import app


def _hay_neo4j() -> bool:
  try:
    with GraphDatabase.driver(
      settings.neo4j_uri, auth=(settings.neo4j_user, settings.neo4j_password), connection_timeout=3
    ) as driver:
      driver.verify_connectivity()
    return True
  except Exception:
    return False


pytestmark = pytest.mark.skipif(not _hay_neo4j(), reason="Neo4j no está disponible")


@pytest.fixture(scope="module")
def api():
  with TestClient(app) as cliente:  # el lifespan abre el driver y aplica esquema y lógica
    yield cliente


def cypher(consulta: str, **params):
  with db._driver.session() as session:
    return session.run(consulta, **params).data()


def crear_usuario(api, programa: str, intereses: list[str]) -> dict:
  sufijo = uuid.uuid4().hex[:8]
  r = api.post("/api/auth/registro", json={
    "nombre": f"Prueba{sufijo}", "apellido": "Integracion",
    "email": f"prueba.{sufijo}@lightspace.example.com", "password": "Lightspace123!",
    "codigo": str(int(sufijo, 16) % 10**9).zfill(9), "semestre": 3, "programa": programa, "intereses": intereses,
  })
  assert r.status_code == 201, r.text
  usuario = r.json()["usuario"]
  return {**usuario, "h": {"Authorization": f"Bearer {r.json()['access_token']}"}}


def test_flujo_completo(api):
  programa = api.get("/api/programas").json()[0]["codigo"]
  intereses = api.get("/api/intereses").json()[:2]
  a = crear_usuario(api, programa, intereses)
  b = crear_usuario(api, programa, [])
  try:
    # --- login y perfil
    login = api.post("/api/auth/login", json={"email": a["email"], "password": "Lightspace123!"})
    assert login.status_code == 200 and "password_hash" not in login.text
    assert api.post("/api/auth/login", json={"email": a["email"], "password": "incorrecta1"}).status_code == 401
    assert api.post("/api/auth/registro", json={**{"nombre": "X", "apellido": "Y", "password": "Lightspace123!",
                    "codigo": "999999999", "semestre": 1, "programa": programa}, "email": a["email"]}).status_code == 409

    perfil = api.get("/api/usuarios/me", headers=a["h"]).json()
    assert perfil["programa"]["codigo"] == programa and sorted(perfil["intereses"]) == sorted(intereses)
    foto = "/api/archivos/" + "a" * 32 + ".webp"
    assert api.patch("/api/usuarios/me", headers=a["h"], json={"bio": "Hola", "foto_url": foto, "intereses": []}).json()["foto_url"] == foto
    despues = api.patch("/api/usuarios/me", headers=a["h"], json={"semestre": 4}).json()
    assert despues["foto_url"] == foto and despues["intereses"] == [] and despues["semestre"] == 4  # lo que no llegó no cambia
    assert api.patch("/api/usuarios/me", headers=a["h"], json={"foto_url": None}).json()["foto_url"] is None

    # --- búsqueda
    encontrados = api.get("/api/busqueda/usuarios", headers=b["h"], params={"q": a["nombre"]}).json()
    assert [u["id"] for u in encontrados["items"]] == [a["id"]]
    assert encontrados["items"][0]["relacion_conexion"] == "NINGUNA"
    assert api.get(f"/api/usuarios/{a['id']}", headers=b["h"]).json()["total_conexiones"] == 0

    # --- publicación de A: B no la ve en el feed hasta conectarse
    pub = api.post("/api/publicaciones", headers=a["h"], json={"contenido": "Hola mundo"}).json()
    assert pub["tipo"] == "GENERAL" and pub["imagenes"] == [] and pub["curso"] is None
    assert pub["id"] not in [p["id"] for p in api.get("/api/publicaciones", headers=b["h"]).json()["items"]]
    assert pub["id"] in [p["id"] for p in api.get("/api/publicaciones", headers=a["h"]).json()["items"]]

    # --- conexiones (y sus notificaciones, que crean los triggers)
    assert api.post("/api/conexiones", headers=b["h"], json={"usuario_id": b["id"]}).status_code == 400
    assert api.post("/api/conexiones", headers=b["h"], json={"usuario_id": a["id"]}).status_code == 201
    assert api.post("/api/conexiones", headers=a["h"], json={"usuario_id": b["id"]}).status_code == 409
    assert api.get("/api/busqueda/usuarios", headers=b["h"], params={"q": a["nombre"]}).json()["items"][0]["relacion_conexion"] == "ENVIADA"
    assert [s["usuario"]["id"] for s in api.get("/api/conexiones/solicitudes", headers=a["h"]).json()["recibidas"]] == [b["id"]]
    assert api.post(f"/api/conexiones/{b['id']}/aceptar", headers=b["h"]).status_code == 404  # solo acepta quien recibe
    assert api.post(f"/api/conexiones/{b['id']}/aceptar", headers=a["h"]).json() == {"relacion_conexion": "CONECTADOS"}
    assert cypher("MATCH (:Usuario {id: $a})-[:RECIBIO]->(n:Notificacion {tipo: 'SOLICITUD_CONEXION'}) RETURN count(n) AS n", a=a["id"])[0]["n"] == 1
    assert cypher("MATCH (:Usuario {id: $b})-[:RECIBIO]->(n:Notificacion {tipo: 'CONEXION_ACEPTADA'}) RETURN count(n) AS n", b=b["id"])[0]["n"] == 1
    assert [u["id"] for u in api.get("/api/conexiones", headers=a["h"]).json()["items"]] == [b["id"]]
    assert pub["id"] in [p["id"] for p in api.get("/api/publicaciones", headers=b["h"]).json()["items"]]  # ya conectados

    # --- me gusta
    assert api.post(f"/api/publicaciones/{pub['id']}/like", headers=b["h"]).json() == {"total_likes": 1, "me_gusta": True}
    assert api.post(f"/api/publicaciones/{pub['id']}/like", headers=b["h"]).json() == {"total_likes": 1, "me_gusta": True}
    assert cypher("MATCH (:Usuario {id: $a})-[:RECIBIO]->(n:Notificacion {tipo: 'LIKE'}) RETURN count(n) AS n", a=a["id"])[0]["n"] == 1
    assert api.delete(f"/api/publicaciones/{pub['id']}/like", headers=b["h"]).json() == {"total_likes": 0, "me_gusta": False}

    # --- comentarios
    com = api.post(f"/api/publicaciones/{pub['id']}/comentarios", headers=b["h"], json={"contenido": "Buena"})
    assert com.status_code == 201
    cid = com.json()["id"]
    assert cypher("MATCH (:Usuario {id: $a})-[:RECIBIO]->(n:Notificacion {tipo: 'COMENTARIO'}) RETURN count(n) AS n", a=a["id"])[0]["n"] == 1
    assert api.get(f"/api/publicaciones/{pub['id']}/comentarios", headers=a["h"]).json()["total"] == 1
    assert api.patch(f"/api/publicaciones/{pub['id']}/comentarios/{cid}", headers=a["h"], json={"contenido": "x"}).status_code == 403
    assert api.patch(f"/api/publicaciones/{pub['id']}/comentarios/{cid}", headers=b["h"], json={"contenido": "Mejor"}).json()["contenido"] == "Mejor"
    assert api.get(f"/api/publicaciones/{pub['id']}", headers=a["h"]).json()["total_comentarios"] == 1

    # --- editar y borrar la publicación
    assert api.patch(f"/api/publicaciones/{pub['id']}", headers=b["h"], json={"contenido": "x"}).status_code == 403
    assert api.patch(f"/api/publicaciones/{pub['id']}", headers=a["h"], json={"contenido": "Editada"}).json()["contenido"] == "Editada"
    assert api.delete(f"/api/publicaciones/{pub['id']}", headers=b["h"]).status_code == 403
    assert api.delete(f"/api/publicaciones/{pub['id']}", headers=a["h"]).status_code == 204
    assert api.get(f"/api/publicaciones/{pub['id']}", headers=a["h"]).status_code == 404
    assert cypher("MATCH (n:Notificacion)-[:SOBRE]->(:Publicacion {id: $p}) RETURN count(n) AS n", p=pub["id"])[0]["n"] == 0
    assert cypher("MATCH (c:Comentario {id: $c}) RETURN count(c) AS n", c=cid)[0]["n"] == 0

    # --- eliminar la conexión
    assert api.delete(f"/api/conexiones/{b['id']}", headers=a["h"]).status_code == 204
    assert api.delete(f"/api/conexiones/{b['id']}", headers=a["h"]).status_code == 404
  finally:
    # Borrar la cuenta también limpia todo lo que cuelga de ella
    for u in (a, b):
      assert api.delete("/api/usuarios/me", headers=u["h"]).status_code == 204
  assert api.get("/api/usuarios/me", headers=a["h"]).status_code == 401  # el token ya no sirve
  assert cypher("MATCH (u:Usuario) WHERE u.id IN $ids RETURN count(u) AS n", ids=[a["id"], b["id"]])[0]["n"] == 0
  assert cypher("MATCH (n:Notificacion)-[:ORIGEN]->(u:Usuario) WHERE u.id IN $ids RETURN count(n) AS n", ids=[a["id"], b["id"]])[0]["n"] == 0
