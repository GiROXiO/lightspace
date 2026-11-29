from datetime import datetime, timedelta, timezone

import jwt
import pytest
from fastapi.testclient import TestClient

from app import db
from app.config import settings
from app.main import app


@pytest.fixture(scope="session")
def cliente():
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="session")
def cabeceras(cliente):
    with db._driver.session() as s:
        uid = s.run(
            "MATCH (u:Usuario {email: $e}) RETURN u.id AS id",
            e="demo.sistemas@lightspace.example.com",
        ).single()["id"]
    ahora = datetime.now(timezone.utc)
    token = jwt.encode(
        {"sub": uid, "iat": ahora, "exp": ahora + timedelta(hours=1)},
        settings.jwt_secret,
        algorithm=settings.jwt_algoritmo,
    )
    return {"Authorization": f"Bearer {token}"}