from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from neo4j import Session
from pydantic import BaseModel

from . import db
from .seguridad import get_usuario_actual

router = APIRouter(prefix="/api/notificaciones", tags=["Notificaciones"])


class OrigenNotificacion(BaseModel):
  id: str
  nombre: str
  apellido: str
  foto_url: str | None = None


class Notificacion(BaseModel):
  id: str
  tipo: str
  mensaje: str
  leida: bool
  fecha: str
  origen: OrigenNotificacion
  publicacion_id: str | None = None


class PaginaNotificaciones(BaseModel):
  total: int
  no_leidas: int
  pagina: int
  tamano: int
  items: list[Notificacion]


def limpiar(valor):
  if valor is None:
    return None
  if hasattr(valor, "to_native"):
    return limpiar(valor.to_native())
  if isinstance(valor, datetime):
    if valor.tzinfo is not None:
      valor = valor.astimezone(timezone.utc)
    return valor.isoformat().replace("+00:00", "Z")
  if isinstance(valor, date):
    return valor.isoformat()
  if isinstance(valor, dict):
    return {clave: limpiar(dato) for clave, dato in valor.items()}
  if isinstance(valor, (list, tuple)):
    return [limpiar(dato) for dato in valor]
  return valor


@router.get("", response_model=PaginaNotificaciones)
def listar_notificaciones(
  solo_no_leidas: bool = Query(default=False),
  pagina: int = Query(default=1, ge=1),
  tamano: int = Query(default=20, ge=1, le=100),
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  fila = session.run(
    """
    MATCH (u:Usuario {id: $uid})
    OPTIONAL MATCH (u)-[:RECIBIO]->(todas:Notificacion)
    WITH u,
      count(todas) AS total_todas,
      count(CASE WHEN todas.leida = false THEN 1 END) AS no_leidas
    CALL {
      WITH u
      MATCH (u)-[:RECIBIO]->(n:Notificacion)
      WHERE $solo_no_leidas = false OR n.leida = false
      RETURN count(n) AS total_filtrado
    }
    CALL {
      WITH u
      MATCH (u)-[:RECIBIO]->(n:Notificacion)
      WHERE $solo_no_leidas = false OR n.leida = false
      OPTIONAL MATCH (n)-[:ORIGEN]->(o:Usuario)
      OPTIONAL MATCH (n)-[:SOBRE]->(p:Publicacion)
      WITH n, o, p
      ORDER BY n.fecha DESC, n.id
      SKIP $salto
      LIMIT $tamano
      RETURN collect(n {
        .id, .tipo, .mensaje, .leida, .fecha,
        origen: o {.id, .nombre, .apellido, .foto_url},
        publicacion_id: p.id
      }) AS items
    }
    RETURN CASE WHEN $solo_no_leidas THEN total_filtrado ELSE total_todas END AS total,
      no_leidas, items
    """,
    uid=usuario["id"],
    solo_no_leidas=solo_no_leidas,
    salto=(pagina - 1) * tamano,
    tamano=tamano,
  ).single()
  return {
    "total": fila["total"],
    "no_leidas": fila["no_leidas"],
    "pagina": pagina,
    "tamano": tamano,
    "items": limpiar(fila["items"]),
  }


@router.patch("/{id}/leida")
def marcar_leida(
  id: str,
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  fila = session.run(
    """
    MATCH (:Usuario {id: $uid})-[:RECIBIO]->(n:Notificacion {id: $id})
    SET n.leida = true
    RETURN n.id AS id, n.leida AS leida
    """,
    uid=usuario["id"],
    id=id,
  ).single()
  if fila is None:
    raise HTTPException(
      status_code=status.HTTP_404_NOT_FOUND,
      detail="La notificación no existe",
    )
  return {"id": fila["id"], "leida": fila["leida"]}


@router.post("/leidas")
def marcar_todas_leidas(
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  fila = session.run(
    """
    MATCH (u:Usuario {id: $uid})
    OPTIONAL MATCH (u)-[:RECIBIO]->(n:Notificacion)
    WITH n WHERE n IS NOT NULL AND n.leida = false
    SET n.leida = true
    RETURN count(n) AS total_marcadas
    """,
    uid=usuario["id"],
  ).single()
  return {"total_marcadas": fila["total_marcadas"] if fila else 0}
