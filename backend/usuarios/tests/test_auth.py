import jwt

from app import auth
from app.config import settings

REGISTRO = {
  "nombre": " Ana ",
  "apellido": "Pérez Gómez",
  "email": "Ana.Perez@lightspace.example.com",
  "password": "Lightspace123!",
  "codigo": "200100500",
  "semestre": 3,
  "programa": "SIS",
  "intereses": ["Programación", "Música"],
}

USUARIO_BD = {
  "id": "u-1", "nombre": "Ana", "apellido": "Pérez Gómez",
  "email": "ana.perez@lightspace.example.com", "codigo": "200100500",
  "semestre": 3, "bio": "", "fecha_registro": "2026-11-16T14:05:00Z", "foto_url": None,
}


def preparar_registro(sesion):
  sesion.cuando("{email: $email}) RETURN u.id", [])
  sesion.cuando("{codigo: $codigo}) RETURN u.id", [])
  sesion.cuando("RETURN p.id AS id", [{"id": "p-1"}])
  sesion.cuando("count(i) AS total", [{"total": 2}])
  sesion.cuando("CREATE (u:Usuario", [{"usuario": dict(USUARIO_BD)}])


def test_registro_ok(cliente, sesion):
  preparar_registro(sesion)
  r = cliente.post("/api/auth/registro", json=REGISTRO)
  assert r.status_code == 201
  cuerpo = r.json()
  assert cuerpo["token_type"] == "bearer"
  assert cuerpo["usuario"]["foto_url"] is None
  assert "password_hash" not in cuerpo["usuario"]
  claims = jwt.decode(cuerpo["access_token"], settings.jwt_secret, algorithms=["HS256"])
  assert claims["sub"] == "u-1"
  assert claims["exp"] - claims["iat"] == 24 * 3600


def test_registro_guarda_correo_en_minusculas_y_hash(cliente, sesion):
  preparar_registro(sesion)
  cliente.post("/api/auth/registro", json=REGISTRO)
  (params,) = sesion.con("CREATE (u:Usuario")
  assert params["email"] == "ana.perez@lightspace.example.com"
  assert params["nombre"] == "Ana"  # sin espacios al inicio
  assert params["password_hash"].startswith("$argon2")
  assert "password" not in params


def test_registro_correo_repetido(cliente, sesion):
  preparar_registro(sesion)
  sesion.reglas.insert(0, ("{email: $email}) RETURN u.id", [{"id": "x"}]))
  r = cliente.post("/api/auth/registro", json=REGISTRO)
  assert (r.status_code, r.json()["detail"]) == (409, "El correo ya está registrado")


def test_registro_codigo_repetido(cliente, sesion):
  preparar_registro(sesion)
  sesion.reglas.insert(0, ("{codigo: $codigo}) RETURN u.id", [{"id": "x"}]))
  r = cliente.post("/api/auth/registro", json=REGISTRO)
  assert (r.status_code, r.json()["detail"]) == (409, "El código ya está registrado")


def test_registro_programa_inexistente(cliente, sesion):
  preparar_registro(sesion)
  sesion.reglas.insert(0, ("RETURN p.id AS id", []))
  r = cliente.post("/api/auth/registro", json=REGISTRO)
  assert (r.status_code, r.json()["detail"]) == (404, "El programa no existe")


def test_registro_interes_inexistente(cliente, sesion):
  preparar_registro(sesion)
  sesion.reglas.insert(0, ("count(i) AS total", [{"total": 1}]))
  r = cliente.post("/api/auth/registro", json=REGISTRO)
  assert (r.status_code, r.json()["detail"]) == (400, "Algún interés no existe")


def test_registro_validaciones(cliente, sesion):
  for cambio in (
    {"password": "corta"},
    {"codigo": "12345678"},
    {"codigo": "20010050a"},
    {"semestre": 11},
    {"semestre": 0},
    {"email": "no-es-correo"},
    {"nombre": "   "},
    {"apellido": "x" * 61},
  ):
    r = cliente.post("/api/auth/registro", json={**REGISTRO, **cambio})
    assert r.status_code == 422, cambio


def test_login_ok(cliente, sesion):
  fila = {**USUARIO_BD, "password_hash": auth.hasher.hash("Lightspace123!")}
  sesion.cuando("password_hash", [{"usuario": fila}])
  r = cliente.post("/api/auth/login", json={"email": "ANA@lightspace.example.com", "password": "Lightspace123!"})
  assert r.status_code == 200
  assert "password_hash" not in r.json()["usuario"]
  assert sesion.con("password_hash")[0]["email"] == "ana@lightspace.example.com"


def test_login_mismo_mensaje_si_falla_correo_o_clave(cliente, sesion):
  fila = {**USUARIO_BD, "password_hash": auth.hasher.hash("Lightspace123!")}
  sesion.cuando("password_hash", [{"usuario": fila}])
  mala_clave = cliente.post("/api/auth/login", json={"email": "ana@lightspace.example.com", "password": "otra-clave-1"})
  sesion.reglas.clear()
  sin_correo = cliente.post("/api/auth/login", json={"email": "nadie@lightspace.example.com", "password": "otra-clave-1"})
  assert mala_clave.status_code == sin_correo.status_code == 401
  assert mala_clave.json() == sin_correo.json() == {"detail": "Credenciales inválidas"}
  assert sin_correo.headers["www-authenticate"] == "Bearer"


def test_get_usuario_actual(cliente, sesion, cabeceras):
  from fastapi import Depends
  from app.main import app

  @app.get("/api/_prueba")
  def _ruta(usuario: dict = Depends(auth.get_usuario_actual)):
    return usuario

  assert cliente.get("/api/_prueba").status_code == 401
  assert cliente.get("/api/_prueba", headers={"Authorization": "Bearer basura"}).status_code == 401
  vencido = jwt.encode({"sub": "u", "exp": 1}, settings.jwt_secret, algorithm="HS256")
  r = cliente.get("/api/_prueba", headers={"Authorization": f"Bearer {vencido}"})
  assert (r.status_code, r.json()["detail"]) == (401, "El token venció")
  assert cliente.get("/api/_prueba", headers=cabeceras).json() == {"id": "11111111-1111-1111-1111-111111111111"}
  sesion.reglas.clear()  # el usuario ya no existe
  assert cliente.get("/api/_prueba", headers=cabeceras).status_code == 401
