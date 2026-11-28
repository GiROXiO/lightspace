from fastapi import APIRouter, Depends
from neo4j import Session
from pydantic import BaseModel

from . import db

router = APIRouter(tags=["Catálogos"])


class ProgramaOut(BaseModel):
  id: str
  codigo: str
  nombre: str
  facultad: str


@router.get("/api/programas", response_model=list[ProgramaOut])
def listar_programas(session: Session = Depends(db.get_session)):
  filas = session.run(
    "MATCH (p:Programa) RETURN p {.id, .codigo, .nombre, .facultad} AS programa ORDER BY p.nombre"
  )
  return [f["programa"] for f in filas]


@router.get("/api/intereses", response_model=list[str])
def listar_intereses(session: Session = Depends(db.get_session)):
  filas = session.run("MATCH (i:Interes) RETURN i.nombre AS nombre ORDER BY nombre")
  return [f["nombre"] for f in filas]
