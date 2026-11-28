"""Pruebas sin Neo4j: una sesión falsa responde lo que cada prueba le indique.

Sirven para validar entradas, permisos, códigos de error y forma de las respuestas.
Lo que hacen las consultas Cypher se verifica en Neo4j Browser y con test_integracion.py.
"""
import os
from pathlib import Path

# Sin .env se usan valores de mentira (las pruebas con sesión falsa no los necesitan).
# Con .env se respeta, para que test_integracion.py pueda conectarse a tu Neo4j local.
_carpetas = Path(__file__).resolve().parents
if not (_carpetas[min(3, len(_carpetas) - 1)] / ".env").exists():
  os.environ.setdefault("NEO4J_PASSWORD", "contrasena-de-prueba")
  os.environ.setdefault("JWT_SECRET", "x" * 40)

import pytest
from fastapi.testclient import TestClient

from app import auth, db
from app.main import app

UID = "11111111-1111-1111-1111-111111111111"


class Resultado:
  def __init__(self, filas):
    self._filas = filas

  def single(self, strict=False):
    return self._filas[0] if self._filas else None

  def data(self):
    return self._filas

  def __iter__(self):
    return iter(self._filas)

  def consume(self):
    return None


class SesionFalsa:
  """reglas: lista de (texto que debe aparecer en la consulta, filas o función(params))."""

  def __init__(self):
    self.reglas = []
    self.base = []
    self.consultas = []

  def cuando(self, fragmento, filas):
    self.reglas.append((fragmento, filas))
    return self

  def run(self, _texto, _parametros=None, /, **params):
    params = {**(_parametros or {}), **params}
    self.consultas.append((_texto, params))
    for fragmento, filas in self.reglas:
      if fragmento in _texto:
        return Resultado(filas(params) if callable(filas) else filas)
    return Resultado([])

  def execute_write(self, funcion, *args, **kwargs):
    return funcion(self, *args, **kwargs)

  execute_read = execute_write

  def reiniciar(self):
    """Descarta las reglas de la prueba y deja solo la base (el usuario autenticado existe)."""
    self.reglas = list(self.base)

  def con(self, fragmento):
    """Parámetros de las consultas ejecutadas que contienen el fragmento."""
    return [p for c, p in self.consultas if fragmento in c]


@pytest.fixture
def sesion():
  falsa = SesionFalsa()
  # Todas las rutas protegidas comprueban que el usuario exista
  falsa.cuando("MATCH (u:Usuario {id: $uid}) RETURN u.id AS id", [{"id": UID}])
  falsa.base = list(falsa.reglas)
  app.dependency_overrides[db.get_session] = lambda: falsa
  yield falsa
  app.dependency_overrides.clear()


@pytest.fixture
def cliente(sesion):
  return TestClient(app)


@pytest.fixture
def cabeceras():
  return {"Authorization": f"Bearer {auth.crear_token(UID)}"}
