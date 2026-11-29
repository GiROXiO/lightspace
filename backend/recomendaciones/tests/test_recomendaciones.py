def test_sin_token_responde_401(cliente):
    assert cliente.get("/api/recomendaciones/personas").status_code == 401


def test_personas_respeta_limite_y_orden(cliente, cabeceras):
    r = cliente.get("/api/recomendaciones/personas", params={"limite": 3}, headers=cabeceras)
    assert r.status_code == 200
    datos = r.json()
    assert 0 < len(datos) <= 3
    assert datos == sorted(datos, key=lambda p: p["score"], reverse=True)
    assert {"id", "nombre", "score", "foto_url"} <= datos[0].keys()


def test_limite_fuera_de_rango_responde_422(cliente, cabeceras):
    r = cliente.get("/api/recomendaciones/cursos", params={"limite": 500}, headers=cabeceras)
    assert r.status_code == 422