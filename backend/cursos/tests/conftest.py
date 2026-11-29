"""Pruebas del servicio de cursos con una sesión Neo4j simulada."""
import os
from pathlib import Path

_raiz = Path(__file__).resolve().parents[3]
if not (_raiz / ".env").exists():
  os.environ.setdefault("NEO4J_PASSWORD", "contrasena-de-prueba")
  os.environ.setdefault("JWT_SECRET", "x" * 40)

import jwt
import pytest
from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient

from app import db
from app.config import settings
from app.main import app

UID = "11111111-1111-1111-1111-111111111111"


class Resultado:
  def __init__(self, filas):
    self.filas = filas

  def single(self, strict=False):
    return self.filas[0] if self.filas else None

  def __iter__(self):
    return iter(self.filas)

  def consume(self):
    return None


class SesionFalsa:
  def __init__(self):
    self.reglas = []
    self.consultas = []

  def cuando(self, fragmento, filas):
    self.reglas.append((fragmento, filas))
    return self

  def run(self, texto, parametros=None, /, **kwargs):
    params = {**(parametros or {}), **kwargs}
    self.consultas.append((texto, params))
    for fragmento, filas in self.reglas:
      if fragmento in texto:
        return Resultado(filas(params) if callable(filas) else filas)
    return Resultado([])

  def con(self, fragmento):
    return [params for consulta, params in self.consultas if fragmento in consulta]


@pytest.fixture
def sesion():
  falsa = SesionFalsa().cuando(
    "MATCH (u:Usuario {id: $uid}) RETURN u.id AS id", [{"id": UID}]
  )
  app.dependency_overrides[db.get_session] = lambda: falsa
  yield falsa
  app.dependency_overrides.clear()


@pytest.fixture
def cliente(sesion):
  return TestClient(app)


@pytest.fixture
def cabeceras():
  ahora = datetime.now(timezone.utc)
  token = jwt.encode(
    {"sub": UID, "iat": ahora, "exp": ahora + timedelta(hours=1)},
    settings.jwt_secret,
    algorithm=settings.jwt_algoritmo,
  )
  return {"Authorization": f"Bearer {token}"}
