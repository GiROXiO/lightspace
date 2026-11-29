import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from neo4j import Session
from pydantic import BaseModel, Field, StringConstraints, field_validator, model_validator

from . import db
from .auth import get_usuario_actual
from .comunes import (
  Pagina, Paginacion, Publicacion, UrlImagen, UsuarioResumen,
  leer_publicacion, limpiar, no_existe, pagina_de, publicaciones_limpias, resumen,
)

router = APIRouter(prefix="/api/publicaciones", tags=["Publicaciones"])

SIN_PUBLICACION = "La publicación no existe"
SIN_COMENTARIO = "El comentario no existe"

# Solo http o https (la misma regla que el enlace de las publicaciones de curso)
Enlace = Annotated[str, Field(pattern=r"(?i)^https?://\S+$", max_length=2048)]
Actividad = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class NuevaPublicacion(BaseModel):
  contenido: str = Field(default="", max_length=2000)
  imagenes: list[UrlImagen] = Field(default_factory=list, max_length=4)

  @model_validator(mode="after")
  def _algo_que_publicar(self):
    if not self.contenido.strip() and not self.imagenes:
      raise ValueError("Escribe un texto o añade al menos una imagen")
    return self


class CambiosPublicacion(BaseModel):
  contenido: str | None = Field(default=None, max_length=2000)
  enlace: Enlace | None = None
  actividad: Actividad | None = None

  # Borrar el texto es contenido = "", no null
  @field_validator("contenido", "enlace", "actividad", mode="before")
  @classmethod
  def _sin_null(cls, valor):
    if valor is None:
      raise ValueError("No puede ser null")
    return valor


class LikeOut(BaseModel):
  total_likes: int
  me_gusta: bool


class Comentario(BaseModel):
  id: str
  contenido: str
  imagen_url: str | None = None
  fecha: str
  autor: UsuarioResumen


class NuevoComentario(BaseModel):
  contenido: str = Field(default="", max_length=500)
  imagen_url: UrlImagen | None = None

  @model_validator(mode="after")
  def _algo_que_decir(self):
    if not self.contenido.strip() and not self.imagen_url:
      raise ValueError("Escribe un texto o añade una imagen")
    return self


class CambioComentario(BaseModel):
  contenido: str = Field(max_length=500)


# ---------------------------------------------------------------- consultas auxiliares
def _publicacion_o_404(sesion, pid: str, uid: str) -> dict:
  publicacion = leer_publicacion(sesion, pid, uid)
  if publicacion is None:
    raise no_existe(SIN_PUBLICACION)
  return publicacion


def _leer_comentario(sesion, cid: str) -> dict:
  fila = sesion.run(
    f"""
    MATCH (a:Usuario)-[:ESCRIBIO]->(c:Comentario {{id: $cid}})
    RETURN c {{.id, contenido: coalesce(c.contenido, ""), .imagen_url, .fecha, autor: {resumen("a")}}} AS comentario
    """,
    cid=cid,
  ).single()
  return limpiar(fila["comentario"])


def _autor_de_publicacion(tx, pid: str) -> str:
  fila = tx.run(
    "MATCH (a:Usuario)-[:PUBLICO]->(:Publicacion {id: $pid}) RETURN a.id AS autor_id", pid=pid
  ).single()
  if fila is None:
    raise no_existe(SIN_PUBLICACION)
  return fila["autor_id"]


# ---------------------------------------------------------------- feed y publicaciones
@router.get("", response_model=Pagina[Publicacion])
def feed(
  p: Paginacion = Depends(),
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  total = session.run(
    """
    MATCH (yo:Usuario {id: $uid})
    MATCH (autor:Usuario)-[:PUBLICO]->(pub:Publicacion {tipo: "GENERAL"})
    WHERE autor = yo OR EXISTS { (yo)-[:CONECTA_CON {estado: "ACEPTADA"}]-(autor) }
    RETURN count(pub) AS total
    """,
    uid=usuario["id"],
  ).single()["total"]
  filas = session.run(
    "CALL custom.lightspace.vista_feed($uid, $pagina, $tamano) YIELD publicacion RETURN publicacion",
    uid=usuario["id"],
    pagina=p.pagina,
    tamano=p.tamano,
  )
  return pagina_de(publicaciones_limpias(filas), total, p)


def _crear(tx, uid: str, pid: str, datos: NuevaPublicacion) -> None:
  tx.run(
    """
    MATCH (u:Usuario {id: $uid})
    CREATE (p:Publicacion {
      id: $pid, tipo: "GENERAL", contenido: $contenido, imagenes: $imagenes, fecha: datetime()
    })
    MERGE (u)-[:PUBLICO]->(p)
    """,
    uid=uid,
    pid=pid,
    contenido=datos.contenido.strip(),
    imagenes=datos.imagenes,
  ).consume()


@router.post("", response_model=Publicacion, status_code=status.HTTP_201_CREATED)
def crear_publicacion(
  datos: NuevaPublicacion,
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  pid = str(uuid.uuid4())
  session.execute_write(_crear, usuario["id"], pid, datos)
  return _publicacion_o_404(session, pid, usuario["id"])


@router.get("/{id}", response_model=Publicacion)
def ver_publicacion(
  id: str,
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  return _publicacion_o_404(session, id, usuario["id"])


def _editar(tx, uid: str, pid: str, cambios: dict) -> None:
  fila = tx.run(
    """
    MATCH (autor:Usuario)-[:PUBLICO]->(p:Publicacion {id: $pid})
    RETURN autor.id AS autor_id, p.tipo AS tipo, p.enlace AS enlace,
      size(coalesce(p.imagenes, [])) AS total_imagenes
    """,
    pid=pid,
  ).single()
  if fila is None:
    raise no_existe(SIN_PUBLICACION)
  if fila["autor_id"] != uid:
    raise HTTPException(status.HTTP_403_FORBIDDEN, "No eres el autor")

  tipo = fila["tipo"]
  if "enlace" in cambios and tipo != "MATERIAL":
    raise HTTPException(status.HTTP_400_BAD_REQUEST, "Esta publicación no admite enlace")
  if "actividad" in cambios and tipo != "BUSCA_GRUPO":
    raise HTTPException(status.HTTP_400_BAD_REQUEST, "Esta publicación no admite actividad")

  if "contenido" in cambios:
    cambios["contenido"] = cambios["contenido"].strip()
    if not cambios["contenido"]:
      if tipo == "GENERAL":
        if fila["total_imagenes"] == 0:
          raise HTTPException(status.HTTP_400_BAD_REQUEST, "La publicación no puede quedar vacía")
      elif tipo == "MATERIAL":
        if not (fila["total_imagenes"] > 0 or fila["enlace"] or cambios.get("enlace")):
          raise HTTPException(status.HTTP_400_BAD_REQUEST, "El material no puede quedar vacío")
      else:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "El contenido de esta publicación es obligatorio")

  if cambios:
    tx.run("MATCH (p:Publicacion {id: $pid}) SET p += $cambios", pid=pid, cambios=cambios).consume()


@router.patch("/{id}", response_model=Publicacion)
def editar_publicacion(
  id: str,
  datos: CambiosPublicacion,
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  """Sirve también para las publicaciones de curso. Las imágenes no se pueden cambiar."""
  session.execute_write(_editar, usuario["id"], id, datos.model_dump(exclude_unset=True))
  return _publicacion_o_404(session, id, usuario["id"])


def _borrar(tx, uid: str, pid: str) -> None:
  if _autor_de_publicacion(tx, pid) != uid:
    raise HTTPException(status.HTTP_403_FORBIDDEN, "No eres el autor")
  # Las notificaciones y los comentarios cuelgan de la publicación; likes y uniones caen con DETACH
  tx.run("MATCH (n:Notificacion)-[:SOBRE]->(:Publicacion {id: $pid}) DETACH DELETE n", pid=pid).consume()
  tx.run("MATCH (c:Comentario)-[:COMENTA_EN]->(:Publicacion {id: $pid}) DETACH DELETE c", pid=pid).consume()
  tx.run("MATCH (p:Publicacion {id: $pid}) DETACH DELETE p", pid=pid).consume()


@router.delete("/{id}", status_code=status.HTTP_204_NO_CONTENT)
def borrar_publicacion(
  id: str,
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  session.execute_write(_borrar, usuario["id"], id)
  return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------- me gusta
def _cambiar_like(tx, uid: str, pid: str, poner: bool) -> dict:
  if tx.run("MATCH (p:Publicacion {id: $pid}) RETURN p.id AS id", pid=pid).single() is None:
    raise no_existe(SIN_PUBLICACION)
  if poner:
    # MERGE: si ya le había dado "me gusta" no se crea otra y el trigger no vuelve a saltar
    tx.run(
      """
      MATCH (yo:Usuario {id: $uid}), (p:Publicacion {id: $pid})
      MERGE (yo)-[l:LE_GUSTA]->(p)
      ON CREATE SET l.fecha = datetime()
      """,
      uid=uid,
      pid=pid,
    ).consume()
  else:
    tx.run(
      "MATCH (:Usuario {id: $uid})-[l:LE_GUSTA]->(:Publicacion {id: $pid}) DELETE l", uid=uid, pid=pid
    ).consume()
  fila = tx.run(
    """
    MATCH (p:Publicacion {id: $pid})
    RETURN COUNT { (:Usuario)-[:LE_GUSTA]->(p) } AS total_likes,
           EXISTS { (:Usuario {id: $uid})-[:LE_GUSTA]->(p) } AS me_gusta
    """,
    uid=uid,
    pid=pid,
  ).single()
  return {"total_likes": fila["total_likes"], "me_gusta": fila["me_gusta"]}


@router.post("/{id}/like", response_model=LikeOut)
def dar_like(
  id: str,
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  return session.execute_write(_cambiar_like, usuario["id"], id, True)


@router.delete("/{id}/like", response_model=LikeOut)
def quitar_like(
  id: str,
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  return session.execute_write(_cambiar_like, usuario["id"], id, False)


# ---------------------------------------------------------------- comentarios
@router.get("/{id}/comentarios", response_model=Pagina[Comentario])
def listar_comentarios(
  id: str,
  p: Paginacion = Depends(),
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  if session.run("MATCH (p:Publicacion {id: $pid}) RETURN p.id AS id", pid=id).single() is None:
    raise no_existe(SIN_PUBLICACION)
  total = session.run(
    "MATCH (c:Comentario)-[:COMENTA_EN]->(:Publicacion {id: $pid}) RETURN count(c) AS total", pid=id
  ).single()["total"]
  filas = session.run(
    f"""
    MATCH (a:Usuario)-[:ESCRIBIO]->(c:Comentario)-[:COMENTA_EN]->(:Publicacion {{id: $pid}})
    WITH a, c
    ORDER BY c.fecha, c.id
    SKIP $salto LIMIT $tamano
    RETURN c {{.id, contenido: coalesce(c.contenido, ""), .imagen_url, .fecha, autor: {resumen("a")}}} AS comentario
    """,
    pid=id,
    salto=p.salto,
    tamano=p.tamano,
  )
  return pagina_de([limpiar(f["comentario"]) for f in filas], total, p)


def _comentar(tx, uid: str, pid: str, cid: str, datos: NuevoComentario) -> None:
  fila = tx.run(
    """
    MATCH (yo:Usuario {id: $uid})
    MATCH (autor:Usuario)-[:PUBLICO]->(p:Publicacion {id: $pid})
    RETURN p.tipo AS tipo,
           autor = yo AS es_autor,
           EXISTS { (p)-[:EN_CURSO]->(:Curso)<-[:INSCRITO_EN]-(yo) } AS inscrito
    """,
    uid=uid,
    pid=pid,
  ).single()
  if fila is None:
    raise no_existe(SIN_PUBLICACION)
  if fila["tipo"] == "BUSCA_GRUPO" and not (fila["es_autor"] or fila["inscrito"]):
    raise HTTPException(status.HTTP_403_FORBIDDEN, "Solo los inscritos en el curso pueden comentar")

  # ESCRIBIO y COMENTA_EN en la misma consulta: así el trigger notificar_comentario ve ambos
  tx.run(
    """
    MATCH (yo:Usuario {id: $uid}), (p:Publicacion {id: $pid})
    CREATE (c:Comentario {id: $cid, contenido: $contenido, imagen_url: $imagen_url, fecha: datetime()})
    MERGE (yo)-[:ESCRIBIO]->(c)
    MERGE (c)-[:COMENTA_EN]->(p)
    """,
    uid=uid,
    pid=pid,
    cid=cid,
    contenido=datos.contenido.strip(),
    imagen_url=datos.imagen_url,
  ).consume()


@router.post("/{id}/comentarios", response_model=Comentario, status_code=status.HTTP_201_CREATED)
def comentar(
  id: str,
  datos: NuevoComentario,
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  cid = str(uuid.uuid4())
  session.execute_write(_comentar, usuario["id"], id, cid, datos)
  return _leer_comentario(session, cid)


def _editar_comentario(tx, uid: str, pid: str, cid: str, contenido: str) -> None:
  fila = tx.run(
    """
    MATCH (a:Usuario)-[:ESCRIBIO]->(c:Comentario {id: $cid})-[:COMENTA_EN]->(:Publicacion {id: $pid})
    RETURN a.id AS autor_id, c.imagen_url IS NOT NULL AS tiene_imagen
    """,
    cid=cid,
    pid=pid,
  ).single()
  if fila is None:
    raise no_existe(SIN_COMENTARIO)
  if fila["autor_id"] != uid:
    raise HTTPException(status.HTTP_403_FORBIDDEN, "No eres el autor")
  if not contenido and not fila["tiene_imagen"]:
    raise HTTPException(status.HTTP_400_BAD_REQUEST, "El comentario no puede quedar vacío")
  tx.run("MATCH (c:Comentario {id: $cid}) SET c.contenido = $contenido", cid=cid, contenido=contenido).consume()


@router.patch("/{id}/comentarios/{cid}", response_model=Comentario)
def editar_comentario(
  id: str,
  cid: str,
  datos: CambioComentario,
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  """Solo el autor del comentario. La imagen no cambia."""
  session.execute_write(_editar_comentario, usuario["id"], id, cid, datos.contenido.strip())
  return _leer_comentario(session, cid)


def _borrar_comentario(tx, uid: str, pid: str, cid: str) -> None:
  fila = tx.run(
    """
    MATCH (a:Usuario)-[:ESCRIBIO]->(c:Comentario {id: $cid})-[:COMENTA_EN]->(p:Publicacion {id: $pid})
    MATCH (autor_pub:Usuario)-[:PUBLICO]->(p)
    RETURN a.id AS autor_id, autor_pub.id AS autor_publicacion_id
    """,
    cid=cid,
    pid=pid,
  ).single()
  if fila is None:
    raise no_existe(SIN_COMENTARIO)
  if uid not in (fila["autor_id"], fila["autor_publicacion_id"]):
    raise HTTPException(status.HTTP_403_FORBIDDEN, "No puedes borrar este comentario")
  tx.run("MATCH (c:Comentario {id: $cid}) DETACH DELETE c", cid=cid).consume()


@router.delete("/{id}/comentarios/{cid}", status_code=status.HTTP_204_NO_CONTENT)
def borrar_comentario(
  id: str,
  cid: str,
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  """Lo borra el autor del comentario o el de la publicación."""
  session.execute_write(_borrar_comentario, usuario["id"], id, cid)
  return Response(status_code=status.HTTP_204_NO_CONTENT)
