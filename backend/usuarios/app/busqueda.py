import re
import unicodedata

from fastapi import APIRouter, Depends, Query
from neo4j import Session

from . import db
from .auth import get_usuario_actual
from .comunes import Pagina, Paginacion, UsuarioResumen, limpiar, pagina_de, relacion_conexion, resumen

router = APIRouter(prefix="/api/busqueda", tags=["Búsqueda"])

# Caracteres especiales de Lucene (el índice de texto de Neo4j los interpreta)
_ESPECIALES = re.compile(r'[+\-&|!(){}\[\]^"~*?:\\/]')


class ResultadoBusqueda(UsuarioResumen):
  relacion_conexion: str

def _sin_tildes(texto: str) -> str:
  """'Andrés' -> 'Andres'. El índice ignora tildes, pero no las de los prefijos (palabra*)."""
  return "".join(c for c in unicodedata.normalize("NFD", texto) if not unicodedata.combining(c))



def armar_consulta(q: str) -> str:
  """'ana per' -> 'ana* AND per*'. Vacío si no queda ninguna palabra."""
  palabras = _ESPECIALES.sub(" ", _sin_tildes(q)).lower().split()
  return " AND ".join(f"{palabra}*" for palabra in palabras)


@router.get("/usuarios", response_model=Pagina[ResultadoBusqueda])
def buscar_usuarios(
  q: str = Query(min_length=2),
  p: Paginacion = Depends(),
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  consulta = armar_consulta(q)
  if not consulta:
    return pagina_de([], 0, p)

  total = session.run(
    """
    CALL db.index.fulltext.queryNodes("usuario_texto", $consulta) YIELD node AS u
    WHERE u.id <> $uid
    RETURN count(u) AS total
    """,
    consulta=consulta,
    uid=usuario["id"],
  ).single()["total"]
  filas = session.run(
    f"""
    MATCH (yo:Usuario {{id: $uid}})
    CALL db.index.fulltext.queryNodes("usuario_texto", $consulta) YIELD node AS u, score
    WHERE u <> yo
    WITH yo, u, score
    ORDER BY score DESC, u.apellido, u.nombre, u.id
    SKIP $salto LIMIT $tamano
    RETURN {resumen("u")} AS usuario, {relacion_conexion("yo", "u")} AS relacion_conexion
    """,
    consulta=consulta,
    uid=usuario["id"],
    salto=p.salto,
    tamano=p.tamano,
  )
  items = [limpiar({**f["usuario"], "relacion_conexion": f["relacion_conexion"]}) for f in filas]
  return pagina_de(items, total, p)
