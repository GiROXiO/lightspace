import pytest
from pydantic import ValidationError

from app.cursos import PublicacionCursoIn
from .conftest import UID

OTRO_CURSO = "curso-2"
IMG = "/api/archivos/9a8b7c6d5e4f40312a1b0c9d8e7f6a5b.webp"

AUTOR = {
  "id": UID,
  "nombre": "Juan",
  "apellido": "Cáceres",
  "semestre": 6,
  "foto_url": None,
  "programa": {"codigo": "SIS", "nombre": "Sistemas"},
}


def publicacion(**cambios):
  base = {
    "id": "pub-1",
    "tipo": "MATERIAL",
    "contenido": "",
    "fecha": "2026-11-29T12:00:00Z",
    "enlace": None,
    "actividad": None,
    "cupos": None,
    "estado": None,
    "imagenes": [IMG],
    "autor": AUTOR,
    "curso": {"id": "curso-1", "codigo": "SIS-1010", "nombre": "Algoritmos"},
    "total_likes": 0,
    "total_comentarios": 0,
    "me_gusta": False,
    "total_unidos": None,
    "unido": None,
  }
  return {**base, **cambios}


def preparar_publicacion(sesion, *, inscrito=True, curso_existe=True):
  sesion.cuando(
    "MATCH (c:Curso {id: $curso_id}) RETURN c.id AS id",
    [{"id": "curso-1"}] if curso_existe else [],
  )
  sesion.cuando(
    "RETURN\n      EXISTS { (u)-[:INSCRITO_EN]->(c) } AS inscrito",
    [{"inscrito": inscrito, "sigue": False}],
  )
  sesion.cuando(
    "CREATE (p:Publicacion",
    [{"publicacion": publicacion()}],
  )


def test_requiere_token(cliente):
  assert cliente.get("/api/cursos").status_code == 401
  assert cliente.post("/api/cursos/curso-1/inscripcion").status_code == 401


def test_catalogo_filtra_y_pagina(cliente, sesion, cabeceras):
  sesion.cuando("RETURN count(c) AS total", [{"total": 21}])
  sesion.cuando("RETURN c {", [{
    "curso": {
      "id": "curso-1", "codigo": "SIS-1010", "materia": "SIS", "numero": "1010",
      "nombre": "Algoritmos", "creditos": 3, "nivel": "Pregrado",
      "semestre_sugerido": 2, "departamento": "Sistemas", "portada_url": None,
    },
    "programas": ["SIS"], "intereses": ["Programación"],
    "matriculado": True, "relacion": "INSCRITO",
  }])

  respuesta = cliente.get(
    "/api/cursos?q=Algoritmos%20OR%20*%3F&programa=SIS&pagina=2&tamano=10",
    headers=cabeceras,
  )

  assert respuesta.status_code == 200
  cuerpo = respuesta.json()
  assert (cuerpo["total"], cuerpo["pagina"], cuerpo["tamano"]) == (21, 2, 10)
  assert cuerpo["items"][0]["relacion"] == "INSCRITO"
  params = sesion.con('queryNodes("curso_texto"')[-1]
  assert params["consulta"] == "algoritmos* AND OR*"
  assert params["salto"] == 10 and params["tamano"] == 10


@pytest.mark.parametrize("cuerpo", [
  {"tipo": "MATERIAL", "contenido": "", "imagenes": [IMG]},
  {"tipo": "MATERIAL", "contenido": "", "enlace": "https://ejemplo.edu/material"},
  {"tipo": "MATERIAL", "contenido": "Notas"},
])
def test_material_acepta_imagen_texto_o_enlace_sin_exigir_url(
  cliente, sesion, cabeceras, cuerpo
):
  preparar_publicacion(sesion)
  respuesta = cliente.post(
    "/api/cursos/curso-1/publicaciones", headers=cabeceras, json=cuerpo
  )
  assert respuesta.status_code == 201, respuesta.text
  assert respuesta.json()["tipo"] == "MATERIAL"
  (params,) = sesion.con("CREATE (p:Publicacion")
  assert params["enlace"] == cuerpo.get("enlace")


@pytest.mark.parametrize("cuerpo", [
  {"tipo": "MATERIAL", "contenido": "", "imagenes": []},
  {"tipo": "MATERIAL", "contenido": "   ", "enlace": None},
  {"tipo": "PREGUNTA", "contenido": ""},
  {"tipo": "MATERIAL", "contenido": "", "enlace": "javascript:alert(1)"},
  {"tipo": "PREGUNTA", "contenido": "Ayuda", "enlace": "https://ejemplo.edu"},
  {"tipo": "MATERIAL", "contenido": "", "imagenes": ["https://otro.com/a.png"]},
  {"tipo": "MATERIAL", "contenido": "", "imagenes": [IMG] * 5},
])
def test_publicacion_rechaza_datos_invalidos(cliente, cabeceras, cuerpo):
  assert cliente.post(
    "/api/cursos/curso-1/publicaciones", headers=cabeceras, json=cuerpo
  ).status_code == 422


def test_pregunta_puede_publicarla_un_seguidor(cliente, sesion, cabeceras):
  sesion.cuando(
    "MATCH (c:Curso {id: $curso_id}) RETURN c.id AS id", [{"id": "curso-1"}]
  )
  sesion.cuando(
    "RETURN\n      EXISTS { (u)-[:INSCRITO_EN]->(c) } AS inscrito",
    [{"inscrito": False, "sigue": True}],
  )
  sesion.cuando(
    "CREATE (p:Publicacion",
    [{"publicacion": publicacion(tipo="PREGUNTA", contenido="¿Alguien explica esto?", imagenes=[])}],
  )
  respuesta = cliente.post(
    "/api/cursos/curso-1/publicaciones",
    headers=cabeceras,
    json={"tipo": "PREGUNTA", "contenido": "¿Alguien explica esto?"},
  )
  assert respuesta.status_code == 201


def test_publicar_exige_inscripcion_y_curso_existente(cliente, sesion, cabeceras):
  preparar_publicacion(sesion, inscrito=False)
  cuerpo = {"tipo": "MATERIAL", "contenido": "Material", "imagenes": []}
  r = cliente.post("/api/cursos/curso-1/publicaciones", headers=cabeceras, json=cuerpo)
  assert (r.status_code, r.json()["detail"]) == (403, "No tienes permiso para publicar en este curso")
  assert not sesion.con("CREATE (p:Publicacion")

  sesion.consultas.clear()
  sesion.reglas.clear()
  sesion.cuando(
    "MATCH (u:Usuario {id: $uid}) RETURN u.id AS id", [{"id": UID}]
  )
  preparar_publicacion(sesion, curso_existe=False)
  r = cliente.post("/api/cursos/curso-1/publicaciones", headers=cabeceras, json=cuerpo)
  assert (r.status_code, r.json()["detail"]) == (404, "El curso no existe")


def test_inscripcion_usa_periodo_vigente_y_devuelve_nrc(cliente, sesion, cabeceras):
  from app.config import settings

  sesion.cuando(
    "MATCH (c:Curso {id: $curso_id}) RETURN c.id AS id", [{"id": "curso-1"}]
  )
  sesion.cuando("CALL custom.lightspace.inscribir", [{
    "relacion": "INSCRITO", "periodo": settings.periodo_actual, "nrc": "12345",
  }])
  respuesta = cliente.post(
    "/api/cursos/curso-1/inscripcion", headers=cabeceras
  )
  assert respuesta.status_code == 200
  assert respuesta.json() == {
    "relacion": "INSCRITO",
    "matricula": {"periodo": settings.periodo_actual, "nrc": "12345"},
  }
  assert sesion.con("CALL custom.lightspace.inscribir") == [{
    "uid": UID, "curso_id": "curso-1", "periodo": settings.periodo_actual,
  }]


def test_inscripcion_rechaza_si_no_esta_matriculado_en_periodo(cliente, sesion, cabeceras):
  sesion.cuando(
    "MATCH (c:Curso {id: $curso_id}) RETURN c.id AS id", [{"id": "curso-1"}]
  )
  sesion.cuando("CALL custom.lightspace.inscribir", [])
  respuesta = cliente.post(
    "/api/cursos/curso-1/inscripcion", headers=cabeceras
  )
  assert (respuesta.status_code, respuesta.json()["detail"]) == (
    403, "No estás matriculado en este curso en el periodo vigente"
  )


def test_modelo_exige_campos_de_busca_grupo():
  with pytest.raises(ValidationError):
    PublicacionCursoIn(tipo="BUSCA_GRUPO", contenido="Busco equipo")
  datos = PublicacionCursoIn(
    tipo="BUSCA_GRUPO", contenido="Busco equipo", actividad="Proyecto", cupos=3
  )
  assert datos.actividad == "Proyecto" and datos.cupos == 3
