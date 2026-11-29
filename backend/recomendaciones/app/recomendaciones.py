from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, Query
from neo4j import Session
from pydantic import BaseModel

from . import db
from .seguridad import get_usuario_actual

router = APIRouter(prefix="/api/recomendaciones", tags=["Recomendaciones"])


class PersonaRecomendada(BaseModel):
  id: str
  nombre: str
  apellido: str
  semestre: int
  foto_url: str | None = None
  programas: list[str]
  score: float
  intereses_comunes: list[str]
  cursos_comunes: list[str]
  conexiones_comunes: int


class CursoRecomendado(BaseModel):
  id: str
  codigo: str
  materia: str
  numero: str
  nombre: str
  creditos: int
  nivel: str
  semestre_sugerido: int
  departamento: str
  portada_url: str | None = None
  score: float
  intereses_comunes: list[str]
  seguidores_parecidos: int
  estrellas: int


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


@router.get("/personas", response_model=list[PersonaRecomendada])
def recomendar_personas(
  limite: int = Query(default=10, ge=1, le=50),
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  filas = session.run(
    """
    CALL custom.lightspace.recomendar_personas($uid, $limite)
    YIELD id, nombre, apellido, semestre, foto_url, programas, score,
      intereses_comunes, cursos_comunes, conexiones_comunes
    RETURN id, nombre, apellido, semestre, foto_url, programas, score,
      intereses_comunes, cursos_comunes, conexiones_comunes
    """,
    uid=usuario["id"],
    limite=limite,
  )
  return [limpiar(dict(fila)) for fila in filas]


@router.get("/cursos", response_model=list[CursoRecomendado])
def recomendar_cursos(
  limite: int = Query(default=10, ge=1, le=50),
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  filas = session.run(
    """
    CALL custom.lightspace.recomendar_cursos($uid, $limite)
    YIELD id, codigo, materia, numero, nombre, creditos, nivel,
      semestre_sugerido, departamento, portada_url, score,
      intereses_comunes, seguidores_parecidos, estrellas
    RETURN id, codigo, materia, numero, nombre, creditos, nivel,
      semestre_sugerido, departamento, portada_url, score,
      intereses_comunes, seguidores_parecidos, estrellas
    """,
    uid=usuario["id"],
    limite=limite,
  )
  return [limpiar(dict(fila)) for fila in filas]
