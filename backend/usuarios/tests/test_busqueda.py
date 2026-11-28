from app.busqueda import armar_consulta

from .conftest import UID

FILA = {
  "usuario": {
    "id": "o-1", "nombre": "Ana", "apellido": "Pérez", "semestre": 4, "foto_url": None,
    "programa": {"codigo": "SIS", "nombre": "Sistemas"},
  },
  "relacion_conexion": "ENVIADA",
}


def test_armar_consulta():
  assert armar_consulta("Ana") == "ana*"
  assert armar_consulta("Ana  Pérez") == "ana* AND pérez*"
  assert armar_consulta('a+b "c" (d)') == "a* AND b* AND c* AND d*"  # sin caracteres de Lucene
  assert armar_consulta("++") == ""


def test_q_obligatorio_y_minimo_2(cliente, cabeceras):
  assert cliente.get("/api/busqueda/usuarios", headers=cabeceras).status_code == 422
  assert cliente.get("/api/busqueda/usuarios?q=a", headers=cabeceras).status_code == 422


def test_requiere_sesion(cliente):
  assert cliente.get("/api/busqueda/usuarios?q=ana").status_code == 401


def test_resultados_con_relacion(cliente, sesion, cabeceras):
  sesion.cuando("count(u) AS total", [{"total": 1}])
  sesion.cuando("SKIP $salto", [FILA])
  r = cliente.get("/api/busqueda/usuarios?q=Ana", headers=cabeceras)
  assert r.status_code == 200
  assert r.json()["items"][0]["relacion_conexion"] == "ENVIADA"
  assert sesion.con("SKIP $salto")[0]["consulta"] == "ana*"
  assert sesion.con("SKIP $salto")[0]["uid"] == UID  # el usuario autenticado se excluye en la consulta


def test_q_solo_simbolos_responde_vacio_sin_consultar(cliente, sesion, cabeceras):
  r = cliente.get("/api/busqueda/usuarios?q=%2B%2B", headers=cabeceras)
  assert r.status_code == 200
  assert r.json() == {"total": 0, "pagina": 1, "tamano": 20, "items": []}
  assert not sesion.con("queryNodes")
