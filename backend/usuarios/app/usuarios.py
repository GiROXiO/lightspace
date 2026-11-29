from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from neo4j import Session
from pydantic import BaseModel, StringConstraints, Field, field_validator

from . import db
from .auth import get_usuario_actual
from .comunes import (
  Pagina, Paginacion, Publicacion, UsuarioResumen, UrlImagen, ProgramaResumen,
  PUBLICACION, limpiar, no_existe, pagina_de, publicaciones_limpias, relacion_conexion, resumen,
)

router = APIRouter(prefix="/api/usuarios", tags=["Usuarios"])

Nombre = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]


class ProgramaOut(BaseModel):
  id: str
  codigo: str
  nombre: str
  facultad: str


class MiPerfil(BaseModel):
  id: str
  nombre: str
  apellido: str
  email: str
  codigo: str
  semestre: int
  bio: str
  fecha_registro: str
  foto_url: str | None = None
  programa: ProgramaOut
  intereses: list[str]


class PerfilPublico(UsuarioResumen):
  bio: str
  intereses: list[str]
  total_conexiones: int
  relacion_conexion: str


class CambiosPerfil(BaseModel):
  nombre: Nombre | None = None
  apellido: Nombre | None = None
  bio: str | None = Field(default=None, max_length=500)
  semestre: int | None = Field(default=None, ge=1, le=10)
  intereses: list[str] | None = None
  foto_url: UrlImagen | None = None

  # Solo foto_url admite null (quitar la foto); en el resto null no tiene sentido
  @field_validator("nombre", "apellido", "bio", "semestre", "intereses", mode="before")
  @classmethod
  def _sin_null(cls, valor):
    if valor is None:
      raise ValueError("No puede ser null")
    return valor


def leer_perfil(session: Session, uid: str) -> dict:
  fila = session.run(
    "CALL custom.lightspace.vista_perfil($uid) YIELD usuario, programa, intereses "
    "RETURN usuario, programa, intereses",
    uid=uid,
  ).single()
  if fila is None:
    raise no_existe("El usuario no existe")
  perfil = limpiar({**fila["usuario"], "programa": fila["programa"], "intereses": fila["intereses"]})
  perfil["bio"] = perfil.get("bio") or ""
  return perfil


def _aplicar_cambios(tx, uid: str, cambios: dict, intereses: list[str] | None) -> None:
  if intereses:
    existentes = tx.run(
      "UNWIND $intereses AS nombre MATCH (i:Interes {nombre: nombre}) RETURN count(i) AS total",
      intereses=intereses,
    ).single()["total"]
    if existentes != len(intereses):
      raise HTTPException(status.HTTP_400_BAD_REQUEST, "Algún interés no existe")

  if cambios:
    # Con foto_url = null, SET += quita la propiedad
    tx.run("MATCH (u:Usuario {id: $uid}) SET u += $cambios", uid=uid, cambios=cambios).consume()

  if intereses is not None:
    tx.run(
      "MATCH (u:Usuario {id: $uid})-[r:INTERESADO_EN]->() DELETE r", uid=uid
    ).consume()
    tx.run(
      """
      MATCH (u:Usuario {id: $uid})
      UNWIND $intereses AS nombre
      MATCH (i:Interes {nombre: nombre})
      MERGE (u)-[:INTERESADO_EN]->(i)
      """,
      uid=uid,
      intereses=intereses,
    ).consume()


def _borrar_cuenta(tx, uid: str) -> None:
  """Borra al usuario y todo lo suyo. Los triggers solo miran creaciones, no borrados."""
  pasos = [
    # Notificaciones que recibió, que originó o que hablan de sus publicaciones
    "MATCH (:Usuario {id: $uid})-[:RECIBIO]->(n:Notificacion) DETACH DELETE n",
    "MATCH (n:Notificacion)-[:ORIGEN]->(:Usuario {id: $uid}) DETACH DELETE n",
    "MATCH (:Usuario {id: $uid})-[:PUBLICO]->(p:Publicacion)<-[:SOBRE]-(n:Notificacion) DETACH DELETE n",
    # Comentarios en sus publicaciones y los que escribió en otras
    "MATCH (:Usuario {id: $uid})-[:PUBLICO]->(:Publicacion)<-[:COMENTA_EN]-(c:Comentario) DETACH DELETE c",
    "MATCH (:Usuario {id: $uid})-[:ESCRIBIO]->(c:Comentario) DETACH DELETE c",
    # Publicaciones (DETACH quita también likes y uniones) y, al final, el usuario
    "MATCH (:Usuario {id: $uid})-[:PUBLICO]->(p:Publicacion) DETACH DELETE p",
    "MATCH (u:Usuario {id: $uid}) DETACH DELETE u",
  ]
  for paso in pasos:
    tx.run(paso, uid=uid).consume()


# Las rutas fijas (/me) van antes que las de parámetro (/{id})
@router.get("/me", response_model=MiPerfil)
def ver_mi_perfil(usuario: dict = Depends(get_usuario_actual), session: Session = Depends(db.get_session)):
  return leer_perfil(session, usuario["id"])


@router.patch("/me", response_model=MiPerfil)
def editar_mi_perfil(
  datos: CambiosPerfil,
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  # exclude_unset distingue "no llegó" (no se toca) de null (quitar la foto)
  cambios = datos.model_dump(exclude_unset=True)
  intereses = cambios.pop("intereses", None)
  if intereses is not None:
    intereses = list(dict.fromkeys(intereses))
  session.execute_write(_aplicar_cambios, usuario["id"], cambios, intereses)
  return leer_perfil(session, usuario["id"])


@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT)
def borrar_mi_cuenta(usuario: dict = Depends(get_usuario_actual), session: Session = Depends(db.get_session)):
  session.execute_write(_borrar_cuenta, usuario["id"])
  return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{id}", response_model=PerfilPublico)
def ver_perfil_publico(
  id: str,
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  fila = session.run(
    f"""
    MATCH (yo:Usuario {{id: $uid}})
    MATCH (u:Usuario {{id: $id}})
    RETURN u {{
      .id, .nombre, .apellido, .semestre, .foto_url, bio: coalesce(u.bio, ""),
      programa: head([(u)-[:ESTUDIA]->(pr:Programa) | pr {{.codigo, .nombre}}]),
      intereses: [(u)-[:INTERESADO_EN]->(i:Interes) | i.nombre],
      total_conexiones: COUNT {{ (u)-[:CONECTA_CON {{estado: "ACEPTADA"}}]-(:Usuario) }},
      relacion_conexion: {relacion_conexion("yo", "u")}
    }} AS perfil
    """,
    uid=usuario["id"],
    id=id,
  ).single()
  if fila is None:
    raise no_existe("El usuario no existe")
  return fila["perfil"]


@router.get("/{id}/publicaciones", response_model=Pagina[Publicacion])
def publicaciones_de_usuario(
  id: str,
  p: Paginacion = Depends(),
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  existe = session.run("MATCH (u:Usuario {id: $id}) RETURN u.id AS id", id=id).single()
  if existe is None:
    raise no_existe("El usuario no existe")

  total = session.run(
    "MATCH (:Usuario {id: $id})-[:PUBLICO]->(p:Publicacion {tipo: 'GENERAL'}) RETURN count(p) AS total",
    id=id,
  ).single()["total"]
  filas = session.run(
    f"""
    MATCH (yo:Usuario {{id: $uid}})
    MATCH (autor:Usuario {{id: $id}})-[:PUBLICO]->(p:Publicacion {{tipo: 'GENERAL'}})
    WITH yo, autor, p
    ORDER BY p.fecha DESC, p.id
    SKIP $salto LIMIT $tamano
    RETURN {PUBLICACION} AS publicacion
    """,
    uid=usuario["id"],
    id=id,
    salto=p.salto,
    tamano=p.tamano,
  )
  return pagina_de(publicaciones_limpias(filas), total, p)
