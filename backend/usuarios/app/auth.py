import uuid
from datetime import datetime, timedelta, timezone
from typing import Annotated

import jwt
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from neo4j import Session
from neo4j.exceptions import ConstraintError
from pwdlib import PasswordHash
from pydantic import BaseModel, EmailStr, Field, StringConstraints

from . import db
from .comunes import limpiar
from .config import settings

router = APIRouter(prefix="/api/auth", tags=["Autenticación"])

hasher = PasswordHash.recommended()
# Si el correo no existe se verifica contra este hash, para que responder tarde lo mismo
_HASH_FALSO = hasher.hash("contraseña-que-nadie-usa")

_esquema = HTTPBearer(auto_error=False)

Nombre = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]

CAMPOS_USUARIO = ".id, .nombre, .apellido, .email, .codigo, .semestre, .bio, .fecha_registro, .foto_url"


class Registro(BaseModel):
  nombre: Nombre
  apellido: Nombre
  email: EmailStr
  password: str = Field(min_length=8)
  codigo: str = Field(pattern=r"^\d{9}$")
  semestre: int = Field(ge=1, le=10)
  programa: str
  intereses: list[str] = []


class Login(BaseModel):
  email: EmailStr
  password: str


class UsuarioAuth(BaseModel):
  id: str
  nombre: str
  apellido: str
  email: str
  codigo: str
  semestre: int
  bio: str
  fecha_registro: str
  foto_url: str | None = None


class RespuestaAuth(BaseModel):
  access_token: str
  token_type: str = "bearer"
  usuario: UsuarioAuth


def crear_token(uid: str) -> str:
  ahora = datetime.now(timezone.utc)
  return jwt.encode(
    {
      "sub": uid,
      "iat": int(ahora.timestamp()),
      "exp": int((ahora + timedelta(hours=settings.jwt_horas)).timestamp()),
    },
    settings.jwt_secret,
    algorithm=settings.jwt_algoritmo,
  )


def _no_autorizado(detalle: str) -> HTTPException:
  return HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail=detalle,
    headers={"WWW-Authenticate": "Bearer"},
  )


def get_usuario_actual(
  credenciales: HTTPAuthorizationCredentials | None = Depends(_esquema),
  session: Session = Depends(db.get_session),
) -> dict:
  if credenciales is None:
    raise _no_autorizado("Falta el token")
  try:
    claims = jwt.decode(
      credenciales.credentials,
      settings.jwt_secret,
      algorithms=[settings.jwt_algoritmo],
      options={"require": ["sub", "exp"]},
    )
  except jwt.ExpiredSignatureError:
    raise _no_autorizado("El token venció")
  except jwt.InvalidTokenError:
    raise _no_autorizado("Token inválido")

  uid = claims["sub"]
  existe = session.run("MATCH (u:Usuario {id: $uid}) RETURN u.id AS id", uid=uid).single()
  if existe is None:
    raise _no_autorizado("El usuario no existe")
  return {"id": uid}


def _respuesta(usuario: dict) -> dict:
  usuario = limpiar(usuario)
  usuario["bio"] = usuario.get("bio") or ""
  return {
    "access_token": crear_token(usuario["id"]),
    "token_type": "bearer",
    "usuario": usuario,
  }


def _crear_usuario(tx, uid: str, datos: dict, password_hash: str, intereses: list[str]) -> dict:
  if tx.run("MATCH (u:Usuario {email: $email}) RETURN u.id AS id", email=datos["email"]).single():
    raise HTTPException(status.HTTP_409_CONFLICT, "El correo ya está registrado")
  if tx.run("MATCH (u:Usuario {codigo: $codigo}) RETURN u.id AS id", codigo=datos["codigo"]).single():
    raise HTTPException(status.HTTP_409_CONFLICT, "El código ya está registrado")
  if tx.run("MATCH (p:Programa {codigo: $programa}) RETURN p.id AS id", programa=datos["programa"]).single() is None:
    raise HTTPException(status.HTTP_404_NOT_FOUND, "El programa no existe")
  if intereses:
    encontrados = tx.run(
      "UNWIND $intereses AS nombre MATCH (i:Interes {nombre: nombre}) RETURN count(i) AS total",
      intereses=intereses,
    ).single()["total"]
    if encontrados != len(intereses):
      raise HTTPException(status.HTTP_400_BAD_REQUEST, "Algún interés no existe")

  fila = tx.run(
    f"""
    MATCH (p:Programa {{codigo: $programa}})
    CREATE (u:Usuario {{
      id: $id, nombre: $nombre, apellido: $apellido, email: $email, codigo: $codigo,
      semestre: $semestre, bio: "", password_hash: $password_hash, fecha_registro: datetime()
    }})
    MERGE (u)-[:ESTUDIA]->(p)
    RETURN u {{{CAMPOS_USUARIO}}} AS usuario
    """,
    id=uid,
    password_hash=password_hash,
    **{k: datos[k] for k in ("nombre", "apellido", "email", "codigo", "semestre", "programa")},
  ).single()

  # Segunda consulta: con la lista vacía el UNWIND no devuelve filas
  tx.run(
    """
    MATCH (u:Usuario {id: $id})
    UNWIND $intereses AS nombre
    MATCH (i:Interes {nombre: nombre})
    MERGE (u)-[:INTERESADO_EN]->(i)
    """,
    id=uid,
    intereses=intereses,
  ).consume()
  return fila["usuario"]


def _mensaje_duplicado(session: Session, email: str, codigo: str) -> str:
  if session.run("MATCH (u:Usuario {email: $email}) RETURN u.id AS id", email=email).single():
    return "El correo ya está registrado"
  return "El código ya está registrado"


@router.post("/registro", response_model=RespuestaAuth, status_code=status.HTTP_201_CREATED)
def registro(datos: Registro, session: Session = Depends(db.get_session)):
  email = datos.email.lower()
  intereses = list(dict.fromkeys(datos.intereses))
  entrada = {**datos.model_dump(exclude={"password", "intereses"}), "email": email}
  try:
    usuario = session.execute_write(
      _crear_usuario, str(uuid.uuid4()), entrada, hasher.hash(datos.password), intereses
    )
  except ConstraintError:
    raise HTTPException(status.HTTP_409_CONFLICT, _mensaje_duplicado(session, email, datos.codigo))
  return _respuesta(usuario)


@router.post("/login", response_model=RespuestaAuth)
def login(datos: Login, session: Session = Depends(db.get_session)):
  fila = session.run(
    f"MATCH (u:Usuario {{email: $email}}) RETURN u {{{CAMPOS_USUARIO}, .password_hash}} AS usuario",
    email=datos.email.lower(),
  ).single()

  if fila is None:
    hasher.verify(datos.password, _HASH_FALSO)
    raise _no_autorizado("Credenciales inválidas")
  usuario = dict(fila["usuario"])
  if not hasher.verify(datos.password, usuario.pop("password_hash")):
    raise _no_autorizado("Credenciales inválidas")
  return _respuesta(usuario)
