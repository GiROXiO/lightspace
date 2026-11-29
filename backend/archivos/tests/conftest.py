"""Sesión Neo4j y autenticación falsas para probar el servicio sin red."""
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

_raiz = Path(__file__).resolve().parents[3]
if not (_raiz / ".env").exists():
  os.environ.setdefault("NEO4J_PASSWORD", "contrasena-de-prueba")
  os.environ.setdefault("JWT_SECRET", "x" * 40)

import jwt
import pytest
from fastapi.testclient import TestClient

from app import db
from app.config import settings
from app.main import app

UID = "11111111-1111-1111-1111-111111111111"


class Resultado:
  def single(self, strict=False):
    return {"id": UID}


class SesionFalsa:
  def run(self, *_args, **_kwargs):
    return Resultado()


@pytest.fixture
def cliente():
  app.dependency_overrides[db.get_session] = SesionFalsa
  yield TestClient(app)
  app.dependency_overrides.clear()


@pytest.fixture
def cabeceras():
  ahora = datetime.now(timezone.utc)
  token = jwt.encode(
    {"sub": UID, "iat": ahora, "exp": ahora + timedelta(hours=1)},
    settings.jwt_secret,
    algorithm=settings.jwt_algoritmo,
  )
  return {"Authorization": f"Bearer {token}"}
