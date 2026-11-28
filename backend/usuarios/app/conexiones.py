from fastapi import APIRouter, Depends, HTTPException, Response, status
from neo4j import Session
from pydantic import BaseModel

from . import db
from .auth import get_usuario_actual
from .comunes import Pagina, Paginacion, UsuarioResumen, limpiar, no_existe, pagina_de, resumen

router = APIRouter(prefix="/api/conexiones", tags=["Conexiones"])


class ConexionResumen(UsuarioResumen):
  desde: str


class Solicitud(BaseModel):
  usuario: UsuarioResumen
  desde: str


class Solicitudes(BaseModel):
  recibidas: list[Solicitud]
  enviadas: list[Solicitud]


class NuevaSolicitud(BaseModel):
  usuario_id: str


class RelacionOut(BaseModel):
  relacion_conexion: str


def _solicitudes(session: Session, uid: str, direccion: str) -> list[dict]:
  # recibidas: otro -> yo; enviadas: yo -> otro (la dirección de la relación es quien envió)
  patron = "(o:Usuario)-[r:CONECTA_CON {estado: 'PENDIENTE'}]->(yo)" if direccion == "recibidas" else (
    "(yo)-[r:CONECTA_CON {estado: 'PENDIENTE'}]->(o:Usuario)"
  )
  filas = session.run(
    f"""
    MATCH (yo:Usuario {{id: $uid}})
    MATCH {patron}
    WITH o, r ORDER BY r.desde DESC, o.id
    RETURN {resumen("o")} AS usuario, r.desde AS desde
    """,
    uid=uid,
  )
  return [limpiar({"usuario": f["usuario"], "desde": f["desde"]}) for f in filas]


@router.get("", response_model=Pagina[ConexionResumen])
def mis_conexiones(
  p: Paginacion = Depends(),
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  total = session.run(
    "MATCH (:Usuario {id: $uid})-[r:CONECTA_CON {estado: 'ACEPTADA'}]-(:Usuario) RETURN count(r) AS total",
    uid=usuario["id"],
  ).single()["total"]
  filas = session.run(
    f"""
    MATCH (:Usuario {{id: $uid}})-[r:CONECTA_CON {{estado: 'ACEPTADA'}}]-(o:Usuario)
    WITH o, r ORDER BY r.desde DESC, o.id
    SKIP $salto LIMIT $tamano
    RETURN {resumen("o")} AS usuario, r.desde AS desde
    """,
    uid=usuario["id"],
    salto=p.salto,
    tamano=p.tamano,
  )
  items = [limpiar({**f["usuario"], "desde": f["desde"]}) for f in filas]
  return pagina_de(items, total, p)


# /solicitudes es una ruta fija: va antes de las que llevan {usuario_id}
@router.get("/solicitudes", response_model=Solicitudes)
def mis_solicitudes(usuario: dict = Depends(get_usuario_actual), session: Session = Depends(db.get_session)):
  return {
    "recibidas": _solicitudes(session, usuario["id"], "recibidas"),
    "enviadas": _solicitudes(session, usuario["id"], "enviadas"),
  }


def _enviar(tx, uid: str, otro: str) -> None:
  if uid == otro:
    raise HTTPException(status.HTTP_400_BAD_REQUEST, "No puedes conectarte contigo")
  if tx.run("MATCH (u:Usuario {id: $otro}) RETURN u.id AS id", otro=otro).single() is None:
    raise no_existe("El usuario no existe")
  if tx.run(
    "MATCH (:Usuario {id: $uid})-[r:CONECTA_CON]-(:Usuario {id: $otro}) RETURN r.estado AS estado",
    uid=uid,
    otro=otro,
  ).single():
    raise HTTPException(status.HTTP_409_CONFLICT, "Ya hay una conexión o solicitud")
  # MERGE sin dirección para no duplicar la relación en sentido contrario. La relación
  # nace de quien envía a quien recibe y estado nace con PENDIENTE (así salta el trigger).
  tx.run(
    """
    MATCH (yo:Usuario {id: $uid}), (otro:Usuario {id: $otro})
    MERGE (yo)-[r:CONECTA_CON]-(otro)
    ON CREATE SET r.estado = 'PENDIENTE', r.desde = datetime()
    """,
    uid=uid,
    otro=otro,
  ).consume()


@router.post("", response_model=RelacionOut, status_code=status.HTTP_201_CREATED)
def enviar_solicitud(
  datos: NuevaSolicitud,
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  session.execute_write(_enviar, usuario["id"], datos.usuario_id)
  return {"relacion_conexion": "ENVIADA"}


@router.post("/{usuario_id}/aceptar", response_model=RelacionOut)
def aceptar_solicitud(
  usuario_id: str,
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  fila = session.run(
    """
    MATCH (:Usuario {id: $otro})-[r:CONECTA_CON {estado: 'PENDIENTE'}]->(:Usuario {id: $uid})
    SET r.estado = 'ACEPTADA'
    RETURN r.estado AS estado
    """,
    uid=usuario["id"],
    otro=usuario_id,
  ).single()
  if fila is None:
    raise no_existe("No hay una solicitud recibida")
  return {"relacion_conexion": "CONECTADOS"}


@router.delete("/{usuario_id}", status_code=status.HTTP_204_NO_CONTENT)
def quitar_conexion(
  usuario_id: str,
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  """Rechaza una solicitud recibida, cancela una enviada o elimina una conexión."""
  fila = session.run(
    """
    MATCH (:Usuario {id: $uid})-[r:CONECTA_CON]-(:Usuario {id: $otro})
    DELETE r
    RETURN count(r) AS borradas
    """,
    uid=usuario["id"],
    otro=usuario_id,
  ).single()
  if not fila or fila["borradas"] == 0:
    raise no_existe("No hay relación con esa persona")
  return Response(status_code=status.HTTP_204_NO_CONTENT)
