from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from neo4j import Session
from pydantic import BaseModel

from . import db
from .consultas import leer_consulta
from .seguridad import get_usuario_actual

router = APIRouter(prefix="/api/notificaciones", tags=["Notificaciones"])

_LISTAR = leer_consulta("listar_notificaciones")
_PENDIENTES = leer_consulta("notificaciones_pendientes")
_MARCAR_UNA = leer_consulta("marcar_notificacion_leida")
_MARCAR_TODAS = leer_consulta("marcar_todas_leidas")


class Origen(BaseModel):
  id: str
  nombre: str
  apellido: str
  foto_url: str | None = None


class Notificacion(BaseModel):
  id: str
  tipo: str
  mensaje: str
  leida: bool
  fecha: datetime
  origen: Origen | None = None
  publicacion_id: str | None = None


class PaginaNotificaciones(BaseModel):
  total: int
  no_leidas: int
  pagina: int
  tamano: int
  items: list[Notificacion]


class NotificacionLeida(BaseModel):
  id: str
  leida: bool


class TotalMarcadas(BaseModel):
  total_marcadas: int


def _a_python(notificacion: dict) -> dict:
  # Los triggers guardan la fecha con datetime(); el driver la devuelve como
  # neo4j.time.DateTime y hay que pasarla a datetime nativo para serializarla
  fecha = notificacion["fecha"]
  if hasattr(fecha, "to_native"):
    notificacion["fecha"] = fecha.to_native()
  return notificacion


@router.get("", response_model=PaginaNotificaciones, summary="Mis notificaciones")
def listar_notificaciones(
  solo_no_leidas: bool = Query(False, description="Devuelve únicamente las pendientes"),
  pagina: int = Query(1, ge=1),
  tamano: int = Query(20, ge=1, le=100),
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  uid = usuario["id"]
  if solo_no_leidas:
    # La vista de pendientes no pagina, así que se corta aquí. En este modo
    # total y no_leidas coinciden: la lista filtrada son justo las no leídas
    pendientes = [fila["notificacion"] for fila in session.run(_PENDIENTES, uid=uid).data()]
    desde = (pagina - 1) * tamano
    items = pendientes[desde : desde + tamano]
    total = no_leidas = len(pendientes)
  else:
    fila = session.run(_LISTAR, uid=uid, pagina=pagina, tamano=tamano).single()
    total, no_leidas, items = fila["total"], fila["no_leidas"], fila["notificaciones"]

  return {
    "total": total,
    "no_leidas": no_leidas,
    "pagina": pagina,
    "tamano": tamano,
    "items": [_a_python(n) for n in items],
  }


@router.patch(
  "/{notificacion_id}/leida",
  response_model=NotificacionLeida,
  summary="Marca una notificación como leída",
)
def marcar_leida(
  notificacion_id: str,
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  fila = session.run(_MARCAR_UNA, uid=usuario["id"], notificacion_id=notificacion_id).single()
  if fila is None:
    # No existe o es de otra persona: se responde igual para no revelar cuál
    raise HTTPException(status_code=404, detail="Notificación no encontrada")
  return {"id": fila["id"], "leida": fila["leida"]}


@router.post(
  "/leidas",
  response_model=TotalMarcadas,
  summary="Marca todas mis notificaciones como leídas",
)
def marcar_todas_leidas(
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  fila = session.run(_MARCAR_TODAS, uid=usuario["id"]).single()
  return {"total_marcadas": fila["total_marcadas"]}
