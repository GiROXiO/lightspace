"""Piezas que comparten los módulos del servicio de usuarios."""
from datetime import timezone
from typing import Annotated, Generic, TypeVar

from fastapi import HTTPException, Query, status
from neo4j.time import DateTime
from pydantic import BaseModel, Field


def a_iso(valor: DateTime) -> str:
  """datetime de Neo4j -> ISO 8601 en UTC con Z (formato del contrato)."""
  nativo = valor.to_native()
  if nativo.tzinfo is not None:
    nativo = nativo.astimezone(timezone.utc)
  return nativo.isoformat().replace("+00:00", "Z")


def limpiar(valor):
  """Recorre lo que devuelve Neo4j y convierte las fechas a texto."""
  if isinstance(valor, DateTime):
    return a_iso(valor)
  if isinstance(valor, dict):
    return {clave: limpiar(v) for clave, v in valor.items()}
  if isinstance(valor, list):
    return [limpiar(v) for v in valor]
  return valor


# ---------------------------------------------------------------- entradas comunes
# Cada dirección de imagen la genera el servicio de archivos (docs/api.md, "Imágenes")
PATRON_IMAGEN = r"^/api/archivos/[0-9a-f]{32}\.webp$"
UrlImagen = Annotated[str, Field(pattern=PATRON_IMAGEN)]


class Paginacion:
  """Dependencia: ?pagina=1&tamano=20 (máximo 100)."""

  def __init__(self, pagina: int = Query(1, ge=1), tamano: int = Query(20, ge=1, le=100)):
    self.pagina = pagina
    self.tamano = tamano
    self.salto = (pagina - 1) * tamano


def pagina_de(items: list, total: int, p: Paginacion) -> dict:
  return {"total": total, "pagina": p.pagina, "tamano": p.tamano, "items": items}


def no_existe(mensaje: str) -> HTTPException:
  return HTTPException(status.HTTP_404_NOT_FOUND, mensaje)


# ---------------------------------------------------------------- respuestas comunes
T = TypeVar("T")


class Pagina(BaseModel, Generic[T]):
  total: int
  pagina: int
  tamano: int
  items: list[T]


class ProgramaResumen(BaseModel):
  codigo: str
  nombre: str


class UsuarioResumen(BaseModel):
  id: str
  nombre: str
  apellido: str
  semestre: int
  foto_url: str | None = None
  programa: ProgramaResumen


class CursoRef(BaseModel):
  id: str
  codigo: str
  nombre: str


class Publicacion(BaseModel):
  id: str
  tipo: str
  contenido: str
  imagenes: list[str]
  fecha: str
  enlace: str | None = None
  actividad: str | None = None
  cupos: int | None = None
  estado: str | None = None
  autor: UsuarioResumen
  curso: CursoRef | None = None
  total_likes: int
  total_comentarios: int
  me_gusta: bool
  total_unidos: int | None = None
  unido: bool | None = None


# ---------------------------------------------------------------- fragmentos de Cypher
def resumen(variable: str) -> str:
  """Proyección de UsuarioResumen para el nodo `variable`."""
  return (
    f"{variable} {{.id, .nombre, .apellido, .semestre, .foto_url, "
    f"programa: head([({variable})-[:ESTUDIA]->(pr:Programa) | pr {{.codigo, .nombre}}])}}"
  )


def relacion_conexion(yo: str, otro: str) -> str:
  """Expresión Cypher con la relación_conexion de `yo` hacia `otro`."""
  return f"""CASE
    WHEN {yo} = {otro} THEN "NINGUNA"
    WHEN EXISTS {{ ({yo})-[:CONECTA_CON {{estado: "ACEPTADA"}}]-({otro}) }} THEN "CONECTADOS"
    WHEN EXISTS {{ ({yo})-[:CONECTA_CON {{estado: "PENDIENTE"}}]->({otro}) }} THEN "ENVIADA"
    WHEN EXISTS {{ ({otro})-[:CONECTA_CON {{estado: "PENDIENTE"}}]->({yo}) }} THEN "RECIBIDA"
    ELSE "NINGUNA"
  END"""


# Misma forma que las vistas vista_feed y vista_muro_curso. Se usa donde no hay vista
# (una publicación suelta, las de un usuario).
PUBLICACION = (
  """p {
    .id, .tipo, .contenido, .fecha, .enlace, .actividad, .cupos, .estado,
    imagenes: coalesce(p.imagenes, []),
    autor: """
  + resumen("autor")
  + """,
    curso: head([(p)-[:EN_CURSO]->(c:Curso) | c {.id, .codigo, .nombre}]),
    total_likes: COUNT { (:Usuario)-[:LE_GUSTA]->(p) },
    total_comentarios: COUNT { (:Comentario)-[:COMENTA_EN]->(p) },
    me_gusta: EXISTS { (yo)-[:LE_GUSTA]->(p) },
    total_unidos: CASE WHEN p.tipo = "BUSCA_GRUPO" THEN COUNT { (:Usuario)-[:SE_UNIO]->(p) } ELSE null END,
    unido: CASE WHEN p.tipo = "BUSCA_GRUPO" THEN EXISTS { (yo)-[:SE_UNIO]->(p) } ELSE null END
  }"""
)


def leer_publicacion(sesion, pid: str, uid: str) -> dict | None:
  """Una Publicacion lista para responder, o None si no existe. Sirve con Session o transacción."""
  fila = sesion.run(
    f"""
    MATCH (yo:Usuario {{id: $uid}})
    MATCH (autor:Usuario)-[:PUBLICO]->(p:Publicacion {{id: $pid}})
    RETURN {PUBLICACION} AS publicacion
    """,
    uid=uid,
    pid=pid,
  ).single()
  return limpiar(fila["publicacion"]) if fila else None


def publicaciones_limpias(filas) -> list[dict]:
  return [limpiar(f["publicacion"]) for f in filas]
