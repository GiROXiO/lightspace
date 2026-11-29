from .conftest import UID


def test_rutas_exigen_token(cliente):
  assert cliente.get("/api/recomendaciones/personas").status_code == 401
  assert cliente.get("/api/recomendaciones/cursos").status_code == 401


def test_recomendar_personas_aplica_limite_y_forma_de_respuesta(
  cliente, sesion, cabeceras
):
  sesion.cuando("CALL custom.lightspace.recomendar_personas", [{
    "id": "usuario-2", "nombre": "Ana", "apellido": "Pérez", "semestre": 4,
    "foto_url": None, "programas": ["SIS"], "score": 0.85,
    "intereses_comunes": ["Programación"], "cursos_comunes": ["SIS-1010"],
    "conexiones_comunes": 2,
  }])
  respuesta = cliente.get("/api/recomendaciones/personas?limite=7", headers=cabeceras)
  assert respuesta.status_code == 200
  assert respuesta.json()[0]["score"] == 0.85
  assert sesion.con("CALL custom.lightspace.recomendar_personas") == [
    {"uid": UID, "limite": 7}
  ]


def test_recomendar_cursos_valida_rango_y_mapea_campos(
  cliente, sesion, cabeceras
):
  respuesta_invalida = cliente.get(
    "/api/recomendaciones/cursos?limite=51", headers=cabeceras
  )
  assert respuesta_invalida.status_code == 422
  assert not sesion.con("CALL custom.lightspace.recomendar_cursos")

  sesion.cuando("CALL custom.lightspace.recomendar_cursos", [{
    "id": "curso-1", "codigo": "SIS-1010", "materia": "SIS", "numero": "1010",
    "nombre": "Algoritmos", "creditos": 3, "nivel": "Pregrado",
    "semestre_sugerido": 2, "departamento": "Sistemas", "portada_url": None,
    "score": 0.7, "intereses_comunes": ["Programación"],
    "seguidores_parecidos": 5, "estrellas": 2,
  }])
  respuesta = cliente.get("/api/recomendaciones/cursos?limite=3", headers=cabeceras)
  assert respuesta.status_code == 200
  assert respuesta.json()[0]["id"] == "curso-1"
  assert sesion.con("CALL custom.lightspace.recomendar_cursos") == [
    {"uid": UID, "limite": 3}
  ]
