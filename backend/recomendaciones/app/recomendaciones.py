from fastapi import APIRouter, Depends, Query
from neo4j import Session
from pydantic import BaseModel

from . import db
from .consultas import leer_consulta
from .seguridad import get_usuario_actual

router = APIRouter(prefix="/api/recomendaciones", tags=["Recomendaciones"])

_RECOMENDAR_PERSONAS = leer_consulta("recomendar_personas")
_RECOMENDAR_CURSOS = leer_consulta("recomendar_cursos")


class PersonaRecomendada(BaseModel):
  id: str
  nombre: str
  apellido: str
  semestre: int | None = None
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
  creditos: int | None = None
  nivel: str | None = None
  semestre_sugerido: int | None = None
  departamento: str | None = None
  portada_url: str | None = None
  score: float
  intereses_comunes: list[str]
  seguidores_parecidos: int
  estrellas: int


@router.get(
  "/personas",
  response_model=list[PersonaRecomendada],
  summary="Personas recomendadas",
)
def personas_recomendadas(
  limite: int = Query(10, ge=1, le=50, description="Cantidad máxima de resultados"),
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  # El orden por score ya lo hace el procedimiento custom.lightspace.recomendar_personas
  return session.run(_RECOMENDAR_PERSONAS, uid=usuario["id"], limite=limite).data()


@router.get(
  "/cursos",
  response_model=list[CursoRecomendado],
  summary="Cursos recomendados",
)
def cursos_recomendados(
  limite: int = Query(10, ge=1, le=50, description="Cantidad máxima de resultados"),
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  # El orden por score ya lo hace el procedimiento custom.lightspace.recomendar_cursos
  return session.run(_RECOMENDAR_CURSOS, uid=usuario["id"], limite=limite).data()
