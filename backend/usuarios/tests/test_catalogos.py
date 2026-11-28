def test_programas_sin_sesion(cliente, sesion):
  sesion.cuando("MATCH (p:Programa)", [{"programa": {"id": "p-1", "codigo": "SIS", "nombre": "Sistemas", "facultad": "Ingenierías"}}])
  r = cliente.get("/api/programas")
  assert r.status_code == 200
  assert r.json() == [{"id": "p-1", "codigo": "SIS", "nombre": "Sistemas", "facultad": "Ingenierías"}]


def test_intereses_sin_sesion(cliente, sesion):
  sesion.cuando("MATCH (i:Interes)", [{"nombre": "Cine"}, {"nombre": "Música"}])
  r = cliente.get("/api/intereses")
  assert r.status_code == 200
  assert r.json() == ["Cine", "Música"]
