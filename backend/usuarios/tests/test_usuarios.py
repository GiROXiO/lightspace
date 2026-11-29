from .conftest import UID

PERFIL = {
  "usuario": {
    "id": UID, "nombre": "Demo", "apellido": "Sistemas", "email": "demo.sistemas@lightspace.example.com",
    "codigo": "200100000", "semestre": 6, "bio": None, "fecha_registro": "2026-01-15T10:00:00Z", "foto_url": None,
  },
  "programa": {"id": "p-1", "codigo": "SIS", "nombre": "Ingeniería de Sistemas y Computación", "facultad": "Ingenierías"},
  "intereses": ["Programación"],
}

FOTO = "/api/archivos/3f2b8c1d9a4e4f6b8c0d1e2f3a4b5c6d.webp"


def con_perfil(sesion):
  sesion.cuando("vista_perfil", [PERFIL])


def test_me_sin_token(cliente):
  assert cliente.get("/api/usuarios/me").status_code == 401


def test_me_devuelve_perfil_sin_password(cliente, sesion, cabeceras):
  con_perfil(sesion)
  r = cliente.get("/api/usuarios/me", headers=cabeceras)
  assert r.status_code == 200
  cuerpo = r.json()
  assert cuerpo["programa"]["codigo"] == "SIS"
  assert cuerpo["intereses"] == ["Programación"]
  assert cuerpo["foto_url"] is None
  assert cuerpo["bio"] == ""  # una bio ausente se responde como texto vacío
  assert "password_hash" not in cuerpo


def test_me_se_declara_antes_que_id(cliente, sesion, cabeceras):
  con_perfil(sesion)
  cliente.get("/api/usuarios/me", headers=cabeceras)
  assert sesion.con("vista_perfil")  # no cayó en /{id}


def test_patch_solo_cambia_lo_que_llega(cliente, sesion, cabeceras):
  con_perfil(sesion)
  r = cliente.patch("/api/usuarios/me", headers=cabeceras, json={"bio": "Hola"})
  assert r.status_code == 200
  (params,) = sesion.con("SET u += $cambios")
  assert params["cambios"] == {"bio": "Hola"}  # foto_url no llegó: no se toca
  assert not sesion.con("DELETE r")  # los intereses tampoco


def test_patch_foto_null_quita_la_foto(cliente, sesion, cabeceras):
  con_perfil(sesion)
  cliente.patch("/api/usuarios/me", headers=cabeceras, json={"foto_url": None})
  (params,) = sesion.con("SET u += $cambios")
  assert params["cambios"] == {"foto_url": None}


def test_patch_foto_con_direccion_valida(cliente, sesion, cabeceras):
  con_perfil(sesion)
  cliente.patch("/api/usuarios/me", headers=cabeceras, json={"foto_url": FOTO})
  assert sesion.con("SET u += $cambios")[0]["cambios"] == {"foto_url": FOTO}


def test_patch_validaciones(cliente, sesion, cabeceras):
  con_perfil(sesion)
  for cuerpo in (
    {"foto_url": "https://otro-sitio.com/foto.png"},
    {"foto_url": "/api/archivos/XYZ.webp"},
    {"nombre": None},
    {"bio": None},
    {"bio": "x" * 501},
    {"semestre": 11},
    {"nombre": ""},
  ):
    r = cliente.patch("/api/usuarios/me", headers=cabeceras, json=cuerpo)
    assert r.status_code == 422, cuerpo


def test_patch_intereses_reemplaza_y_vacia(cliente, sesion, cabeceras):
  con_perfil(sesion)
  sesion.cuando("count(i) AS total", [{"total": 2}])
  r = cliente.patch("/api/usuarios/me", headers=cabeceras, json={"intereses": ["Música", "Programación", "Música"]})
  assert r.status_code == 200
  assert sesion.con("UNWIND $intereses AS nombre\n      MATCH (i:Interes {nombre: nombre})\n      MERGE")[0]["intereses"] == ["Música", "Programación"]
  assert not sesion.con("SET u += $cambios")  # sin cambios de propiedades no se escribe

  sesion.consultas.clear()
  cliente.patch("/api/usuarios/me", headers=cabeceras, json={"intereses": []})
  assert sesion.con("DELETE r")  # [] deja sin intereses


def test_patch_interes_inexistente(cliente, sesion, cabeceras):
  con_perfil(sesion)
  sesion.cuando("count(i) AS total", [{"total": 0}])
  r = cliente.patch("/api/usuarios/me", headers=cabeceras, json={"intereses": ["Inventado"]})
  assert (r.status_code, r.json()["detail"]) == (400, "Algún interés no existe")
  assert not sesion.con("SET u += $cambios")


def test_delete_me_borra_todo_lo_relacionado(cliente, sesion, cabeceras):
  r = cliente.delete("/api/usuarios/me", headers=cabeceras)
  assert r.status_code == 204 and r.content == b""
  texto = "\n".join(c for c, _ in sesion.consultas)
  for esperado in ("RECIBIO", "ORIGEN", "SOBRE", "COMENTA_EN", "ESCRIBIO", "PUBLICO", "DETACH DELETE u"):
    assert esperado in texto
  assert sesion.consultas[-1][0].strip().endswith("DETACH DELETE u")  # el usuario va al final


def test_perfil_publico(cliente, sesion, cabeceras):
  sesion.cuando("AS perfil", [{"perfil": {
    "id": "o-1", "nombre": "Ana", "apellido": "Pérez", "semestre": 4, "foto_url": None, "bio": "",
    "programa": {"codigo": "SIS", "nombre": "Sistemas"}, "intereses": [], "total_conexiones": 12,
    "relacion_conexion": "NINGUNA",
  }}])
  r = cliente.get("/api/usuarios/o-1", headers=cabeceras)
  assert r.status_code == 200
  assert r.json()["total_conexiones"] == 12
  assert not {"email", "codigo", "password_hash"} & set(r.json())


def test_perfil_publico_no_existe(cliente, cabeceras):
  r = cliente.get("/api/usuarios/nadie", headers=cabeceras)
  assert (r.status_code, r.json()["detail"]) == (404, "El usuario no existe")


def test_publicaciones_de_usuario_no_existe(cliente, cabeceras):
  assert cliente.get("/api/usuarios/nadie/publicaciones", headers=cabeceras).status_code == 404


def test_publicaciones_de_usuario_pagina(cliente, sesion, cabeceras):
  sesion.cuando("MATCH (u:Usuario {id: $id}) RETURN u.id", [{"id": "o-1"}])
  sesion.cuando("count(p) AS total", [{"total": 45}])
  r = cliente.get("/api/usuarios/o-1/publicaciones?pagina=3&tamano=20", headers=cabeceras)
  assert r.status_code == 200
  assert (r.json()["total"], r.json()["pagina"], r.json()["tamano"], r.json()["items"]) == (45, 3, 20, [])
  assert sesion.con("SKIP $salto")[0]["salto"] == 40
  assert cliente.get("/api/usuarios/o-1/publicaciones?tamano=101", headers=cabeceras).status_code == 422
  assert cliente.get("/api/usuarios/o-1/publicaciones?pagina=0", headers=cabeceras).status_code == 422
