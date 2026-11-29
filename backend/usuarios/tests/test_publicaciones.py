from .conftest import UID

OTRO = "22222222-2222-2222-2222-222222222222"
IMG = "/api/archivos/9a8b7c6d5e4f40312a1b0c9d8e7f6a5b.webp"

AUTOR = {
  "id": UID, "nombre": "Demo", "apellido": "Sistemas", "semestre": 6, "foto_url": None,
  "programa": {"codigo": "SIS", "nombre": "Sistemas"},
}


def publicacion(**extra):
  base = {
    "id": "p-1", "tipo": "GENERAL", "contenido": "Hola", "imagenes": [], "fecha": "2026-11-20T15:00:00Z",
    "enlace": None, "actividad": None, "cupos": None, "estado": None, "autor": AUTOR, "curso": None,
    "total_likes": 0, "total_comentarios": 0, "me_gusta": False, "total_unidos": None, "unido": None,
  }
  return {"publicacion": {**base, **extra}}


# Publicación existente, escrita por el autor indicado
def con_publicacion(sesion, tipo="GENERAL", autor_id=UID, imagenes=0, enlace=None):
  sesion.cuando("RETURN autor.id AS autor_id, p.tipo AS tipo", [{
    "autor_id": autor_id,
    "tipo": tipo,
    "enlace": enlace,
    "total_imagenes": imagenes,
  }])
  sesion.cuando("MATCH (a:Usuario)-[:PUBLICO]->(:Publicacion {id: $pid}) RETURN a.id", [{"autor_id": autor_id}])
  sesion.cuando("RETURN p {", [publicacion(tipo=tipo, enlace=enlace)])


def test_requieren_sesion(cliente):
  for metodo, ruta in (
    ("get", "/api/publicaciones"), ("post", "/api/publicaciones"), ("get", "/api/publicaciones/p-1"),
    ("patch", "/api/publicaciones/p-1"), ("delete", "/api/publicaciones/p-1"),
    ("post", "/api/publicaciones/p-1/like"), ("delete", "/api/publicaciones/p-1/like"),
    ("get", "/api/publicaciones/p-1/comentarios"), ("post", "/api/publicaciones/p-1/comentarios"),
  ):
    assert getattr(cliente, metodo)(ruta).status_code == 401, (metodo, ruta)


# ------------------------------------------------------------------ feed y crear
def test_feed_usa_la_vista_y_cuenta_el_total(cliente, sesion, cabeceras):
  sesion.cuando("count(pub) AS total", [{"total": 25}])
  sesion.cuando("vista_feed", [publicacion()])
  r = cliente.get("/api/publicaciones?pagina=2&tamano=10", headers=cabeceras)
  assert r.status_code == 200
  assert (r.json()["total"], r.json()["pagina"], r.json()["tamano"]) == (25, 2, 10)
  assert r.json()["items"][0]["imagenes"] == []
  assert sesion.con("vista_feed") == [{"uid": UID, "pagina": 2, "tamano": 10}]


def test_crear_exige_texto_o_imagen(cliente, cabeceras):
  for cuerpo in ({}, {"contenido": ""}, {"contenido": "   ", "imagenes": []}):
    assert cliente.post("/api/publicaciones", headers=cabeceras, json=cuerpo).status_code == 422, cuerpo


def test_crear_valida_imagenes_y_largo(cliente, cabeceras):
  for cuerpo in (
    {"contenido": "x" * 2001},
    {"imagenes": [IMG] * 5},
    {"imagenes": ["https://otro.com/a.png"]},
    {"imagenes": ["/api/archivos/ABC.webp"]},
    {"imagenes": ["/api/archivos/9a8b7c6d5e4f40312a1b0c9d8e7f6a5b_mini.webp"]},
  ):
    assert cliente.post("/api/publicaciones", headers=cabeceras, json=cuerpo).status_code == 422, cuerpo


def test_crear_solo_con_imagenes(cliente, sesion, cabeceras):
  sesion.cuando("RETURN p {", [publicacion(contenido="", imagenes=[IMG])])
  r = cliente.post("/api/publicaciones", headers=cabeceras, json={"imagenes": [IMG]})
  assert r.status_code == 201
  (params,) = sesion.con('tipo: "GENERAL", contenido: $contenido')
  assert params["contenido"] == "" and params["imagenes"] == [IMG]


def test_crear_solo_con_texto_guarda_lista_vacia(cliente, sesion, cabeceras):
  sesion.cuando("RETURN p {", [publicacion()])
  r = cliente.post("/api/publicaciones", headers=cabeceras, json={"contenido": "  Hola  "})
  assert r.status_code == 201 and r.json()["tipo"] == "GENERAL"
  (params,) = sesion.con('tipo: "GENERAL", contenido: $contenido')
  assert params["contenido"] == "Hola" and params["imagenes"] == []


def test_ver_publicacion(cliente, sesion, cabeceras):
  sesion.cuando("RETURN p {", [publicacion(tipo="BUSCA_GRUPO", cupos=3, estado="ABIERTA", total_unidos=1, unido=False,
                                           actividad="el proyecto", curso={"id": "c", "codigo": "IST 3010", "nombre": "BD"})])
  r = cliente.get("/api/publicaciones/p-1", headers=cabeceras)
  assert r.status_code == 200
  assert r.json()["curso"]["codigo"] == "IST 3010" and r.json()["total_unidos"] == 1


def test_ver_publicacion_no_existe(cliente, cabeceras):
  r = cliente.get("/api/publicaciones/nada", headers=cabeceras)
  assert (r.status_code, r.json()["detail"]) == (404, "La publicación no existe")


# ------------------------------------------------------------------ editar y borrar
def test_editar_ok(cliente, sesion, cabeceras):
  con_publicacion(sesion)
  r = cliente.patch("/api/publicaciones/p-1", headers=cabeceras, json={"contenido": " Nuevo "})
  assert r.status_code == 200
  assert sesion.con("SET p += $cambios")[0]["cambios"] == {"contenido": "Nuevo"}


def test_editar_no_toca_imagenes(cliente, sesion, cabeceras):
  con_publicacion(sesion)
  cliente.patch("/api/publicaciones/p-1", headers=cabeceras, json={"contenido": "x", "imagenes": [IMG]})
  assert "imagenes" not in sesion.con("SET p += $cambios")[0]["cambios"]


def test_editar_si_no_soy_el_autor(cliente, sesion, cabeceras):
  con_publicacion(sesion, autor_id=OTRO)
  r = cliente.patch("/api/publicaciones/p-1", headers=cabeceras, json={"contenido": "x"})
  assert r.status_code == 403
  assert not sesion.con("SET p += $cambios")


def test_editar_no_existe(cliente, cabeceras):
  assert cliente.patch("/api/publicaciones/nada", headers=cabeceras, json={"contenido": "x"}).status_code == 404


def test_editar_no_puede_quedar_vacia(cliente, sesion, cabeceras):
  con_publicacion(sesion, imagenes=0)
  r = cliente.patch("/api/publicaciones/p-1", headers=cabeceras, json={"contenido": "  "})
  assert (r.status_code, r.json()["detail"]) == (400, "La publicación no puede quedar vacía")
  assert not sesion.con("SET p += $cambios")


def test_editar_puede_quitar_texto_si_tiene_imagenes(cliente, sesion, cabeceras):
  con_publicacion(sesion, imagenes=2)
  r = cliente.patch("/api/publicaciones/p-1", headers=cabeceras, json={"contenido": ""})
  assert r.status_code == 200
  assert sesion.con("SET p += $cambios")[0]["cambios"] == {"contenido": ""}


def test_editar_publicacion_de_curso_exige_texto(cliente, sesion, cabeceras):
  con_publicacion(sesion, tipo="PREGUNTA", imagenes=2)
  assert cliente.patch("/api/publicaciones/p-1", headers=cabeceras, json={"contenido": ""}).status_code == 400


def test_editar_material_puede_quitar_texto_si_conserva_imagen_o_enlace(cliente, sesion, cabeceras):
  for imagenes, enlace in ((1, None), (0, "https://ejemplo.edu/material")):
    sesion.reiniciar()
    con_publicacion(sesion, tipo="MATERIAL", imagenes=imagenes, enlace=enlace)
    r = cliente.patch("/api/publicaciones/p-1", headers=cabeceras, json={"contenido": "  "})
    assert r.status_code == 200
    assert sesion.con("SET p += $cambios")[0]["cambios"] == {"contenido": ""}


def test_editar_material_no_puede_quedar_vacio_sin_imagen_ni_enlace(cliente, sesion, cabeceras):
  con_publicacion(sesion, tipo="MATERIAL", imagenes=0)
  r = cliente.patch("/api/publicaciones/p-1", headers=cabeceras, json={"contenido": "  "})
  assert (r.status_code, r.json()["detail"]) == (400, "El material no puede quedar vacío")
  assert not sesion.con("SET p += $cambios")


def test_editar_campos_de_otro_tipo(cliente, sesion, cabeceras):
  con_publicacion(sesion, tipo="GENERAL")
  assert cliente.patch("/api/publicaciones/p-1", headers=cabeceras, json={"enlace": "https://a.co"}).status_code == 400
  assert cliente.patch("/api/publicaciones/p-1", headers=cabeceras, json={"actividad": "x"}).status_code == 400


def test_editar_enlace_y_actividad_en_su_tipo(cliente, sesion, cabeceras):
  con_publicacion(sesion, tipo="MATERIAL")
  assert cliente.patch("/api/publicaciones/p-1", headers=cabeceras, json={"enlace": "https://a.co/x"}).status_code == 200
  sesion.reiniciar()
  con_publicacion(sesion, tipo="BUSCA_GRUPO")
  assert cliente.patch("/api/publicaciones/p-1", headers=cabeceras, json={"actividad": "el taller 2"}).status_code == 200


def test_editar_validaciones(cliente, sesion, cabeceras):
  con_publicacion(sesion, tipo="MATERIAL")
  for cuerpo in ({"enlace": "javascript:alert(1)"}, {"enlace": "ftp://a.co"}, {"enlace": "a.com"}, {"contenido": None},
                 {"enlace": None}, {"actividad": None}, {"contenido": "x" * 2001}):
    assert cliente.patch("/api/publicaciones/p-1", headers=cabeceras, json=cuerpo).status_code == 422, cuerpo


def test_borrar_ok_quita_notificaciones_y_comentarios(cliente, sesion, cabeceras):
  con_publicacion(sesion)
  r = cliente.delete("/api/publicaciones/p-1", headers=cabeceras)
  assert r.status_code == 204 and r.content == b""
  texto = [c for c, _ in sesion.consultas]
  assert any("Notificacion" in c and "SOBRE" in c and "DETACH DELETE" in c for c in texto)
  assert any("Comentario" in c and "COMENTA_EN" in c and "DETACH DELETE" in c for c in texto)
  assert texto[-1].strip().endswith("DETACH DELETE p")


def test_borrar_si_no_soy_el_autor(cliente, sesion, cabeceras):
  con_publicacion(sesion, autor_id=OTRO)
  assert cliente.delete("/api/publicaciones/p-1", headers=cabeceras).status_code == 403
  assert not any("DETACH DELETE" in c for c, _ in sesion.consultas)


def test_borrar_no_existe(cliente, cabeceras):
  assert cliente.delete("/api/publicaciones/nada", headers=cabeceras).status_code == 404


# ------------------------------------------------------------------ me gusta
def test_like_idempotente_con_merge(cliente, sesion, cabeceras):
  sesion.cuando("MATCH (p:Publicacion {id: $pid}) RETURN p.id", [{"id": "p-1"}])
  sesion.cuando("AS total_likes", [{"total_likes": 3, "me_gusta": True}])
  for _ in range(2):
    r = cliente.post("/api/publicaciones/p-1/like", headers=cabeceras)
    assert (r.status_code, r.json()) == (200, {"total_likes": 3, "me_gusta": True})
  consulta = next(c for c, _ in sesion.consultas if "LE_GUSTA" in c and "MERGE" in c)
  assert "MERGE (yo)-[l:LE_GUSTA]->(p)" in consulta


def test_quitar_like(cliente, sesion, cabeceras):
  sesion.cuando("MATCH (p:Publicacion {id: $pid}) RETURN p.id", [{"id": "p-1"}])
  sesion.cuando("AS total_likes", [{"total_likes": 2, "me_gusta": False}])
  r = cliente.delete("/api/publicaciones/p-1/like", headers=cabeceras)
  assert (r.status_code, r.json()) == (200, {"total_likes": 2, "me_gusta": False})
  assert sesion.con("DELETE l")


def test_like_en_publicacion_inexistente(cliente, cabeceras):
  assert cliente.post("/api/publicaciones/nada/like", headers=cabeceras).status_code == 404
  assert cliente.delete("/api/publicaciones/nada/like", headers=cabeceras).status_code == 404


# ------------------------------------------------------------------ comentarios
COMENTARIO = {"comentario": {"id": "c-1", "contenido": "Me apunto", "imagen_url": None,
                             "fecha": "2026-11-20T16:00:00Z", "autor": AUTOR}}


def test_listar_comentarios(cliente, sesion, cabeceras):
  sesion.cuando("MATCH (p:Publicacion {id: $pid}) RETURN p.id", [{"id": "p-1"}])
  sesion.cuando("count(c) AS total", [{"total": 1}])
  sesion.cuando("SKIP $salto", [COMENTARIO])
  r = cliente.get("/api/publicaciones/p-1/comentarios", headers=cabeceras)
  assert r.status_code == 200 and r.json()["items"][0]["autor"]["id"] == UID
  assert "ORDER BY c.fecha, c.id" in next(c for c, _ in sesion.consultas if "SKIP" in c)  # del más antiguo al más reciente


def test_listar_comentarios_publicacion_inexistente(cliente, cabeceras):
  assert cliente.get("/api/publicaciones/nada/comentarios", headers=cabeceras).status_code == 404


def test_comentar_validaciones(cliente, cabeceras):
  for cuerpo in ({}, {"contenido": ""}, {"contenido": " ", "imagen_url": None}, {"contenido": "x" * 501},
                 {"imagen_url": "https://otro.com/a.png"}):
    assert cliente.post("/api/publicaciones/p-1/comentarios", headers=cabeceras, json=cuerpo).status_code == 422, cuerpo


def preparar_comentar(sesion, tipo="GENERAL", es_autor=False, inscrito=False):
  sesion.cuando("AS es_autor", [{"tipo": tipo, "es_autor": es_autor, "inscrito": inscrito}])
  sesion.cuando("RETURN c {", [COMENTARIO])


def test_comentar_ok_crea_las_dos_relaciones_en_una_consulta(cliente, sesion, cabeceras):
  preparar_comentar(sesion)
  r = cliente.post("/api/publicaciones/p-1/comentarios", headers=cabeceras, json={"contenido": "Me apunto"})
  assert r.status_code == 201 and r.json()["id"] == "c-1"
  creacion = next(c for c, _ in sesion.consultas if "CREATE (c:Comentario" in c)
  assert "MERGE (yo)-[:ESCRIBIO]->(c)" in creacion and "MERGE (c)-[:COMENTA_EN]->(p)" in creacion


def test_comentar_solo_con_imagen(cliente, sesion, cabeceras):
  preparar_comentar(sesion)
  r = cliente.post("/api/publicaciones/p-1/comentarios", headers=cabeceras, json={"imagen_url": IMG})
  assert r.status_code == 201
  (params,) = sesion.con("CREATE (c:Comentario")
  assert params["contenido"] == "" and params["imagen_url"] == IMG


def test_comentar_publicacion_inexistente(cliente, cabeceras):
  assert cliente.post("/api/publicaciones/nada/comentarios", headers=cabeceras, json={"contenido": "x"}).status_code == 404


def test_comentar_busca_grupo_sin_estar_inscrito(cliente, sesion, cabeceras):
  preparar_comentar(sesion, tipo="BUSCA_GRUPO")
  r = cliente.post("/api/publicaciones/p-1/comentarios", headers=cabeceras, json={"contenido": "x"})
  assert r.status_code == 403
  assert not sesion.con("CREATE (c:Comentario")


def test_comentar_busca_grupo_inscrito_o_autor(cliente, sesion, cabeceras):
  for datos in ({"inscrito": True}, {"es_autor": True}):
    sesion.reiniciar()
    preparar_comentar(sesion, tipo="BUSCA_GRUPO", **datos)
    assert cliente.post("/api/publicaciones/p-1/comentarios", headers=cabeceras, json={"contenido": "x"}).status_code == 201


def test_comentar_en_otros_tipos_no_exige_inscripcion(cliente, sesion, cabeceras):
  for tipo in ("GENERAL", "MATERIAL", "PREGUNTA"):
    sesion.reiniciar()
    preparar_comentar(sesion, tipo=tipo)
    assert cliente.post("/api/publicaciones/p-1/comentarios", headers=cabeceras, json={"contenido": "x"}).status_code == 201


def con_comentario(sesion, autor_id=UID, autor_pub=OTRO, tiene_imagen=False):
  sesion.cuando("AS tiene_imagen", [{"autor_id": autor_id, "tiene_imagen": tiene_imagen}])
  sesion.cuando("AS autor_publicacion_id", [{"autor_id": autor_id, "autor_publicacion_id": autor_pub}])
  sesion.cuando("RETURN c {", [COMENTARIO])


def test_editar_comentario(cliente, sesion, cabeceras):
  con_comentario(sesion)
  r = cliente.patch("/api/publicaciones/p-1/comentarios/c-1", headers=cabeceras, json={"contenido": " Editado "})
  assert r.status_code == 200
  assert sesion.con("SET c.contenido")[0]["contenido"] == "Editado"


def test_editar_comentario_ajeno(cliente, sesion, cabeceras):
  con_comentario(sesion, autor_id=OTRO)
  r = cliente.patch("/api/publicaciones/p-1/comentarios/c-1", headers=cabeceras, json={"contenido": "x"})
  assert r.status_code == 403 and not sesion.con("SET c.contenido")


def test_editar_comentario_no_existe(cliente, cabeceras):
  r = cliente.patch("/api/publicaciones/p-1/comentarios/nada", headers=cabeceras, json={"contenido": "x"})
  assert (r.status_code, r.json()["detail"]) == (404, "El comentario no existe")


def test_editar_comentario_vacio(cliente, sesion, cabeceras):
  con_comentario(sesion, tiene_imagen=False)
  assert cliente.patch("/api/publicaciones/p-1/comentarios/c-1", headers=cabeceras, json={"contenido": ""}).status_code == 400
  sesion.reiniciar()
  con_comentario(sesion, tiene_imagen=True)  # con imagen sí puede quedar sin texto
  assert cliente.patch("/api/publicaciones/p-1/comentarios/c-1", headers=cabeceras, json={"contenido": ""}).status_code == 200


def test_borrar_comentario_lo_borra_su_autor_o_el_de_la_publicacion(cliente, sesion, cabeceras):
  con_comentario(sesion, autor_id=UID, autor_pub=OTRO)
  assert cliente.delete("/api/publicaciones/p-1/comentarios/c-1", headers=cabeceras).status_code == 204
  sesion.reiniciar()
  con_comentario(sesion, autor_id=OTRO, autor_pub=UID)
  assert cliente.delete("/api/publicaciones/p-1/comentarios/c-1", headers=cabeceras).status_code == 204


def test_borrar_comentario_de_un_tercero(cliente, sesion, cabeceras):
  con_comentario(sesion, autor_id=OTRO, autor_pub=OTRO)
  r = cliente.delete("/api/publicaciones/p-1/comentarios/c-1", headers=cabeceras)
  assert r.status_code == 403
  assert not any("DETACH DELETE" in c for c, _ in sesion.consultas)


def test_borrar_comentario_no_existe(cliente, cabeceras):
  assert cliente.delete("/api/publicaciones/p-1/comentarios/nada", headers=cabeceras).status_code == 404
