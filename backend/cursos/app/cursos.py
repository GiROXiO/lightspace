import re
import unicodedata

import uuid
from datetime import date, datetime
from typing import Annotated, Generic, Literal, TypeVar
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from neo4j import Session
from pydantic import BaseModel, Field, StringConstraints, model_validator

from . import db
from .config import settings
from .seguridad import get_usuario_actual

router = APIRouter(prefix="/api/cursos", tags=["Cursos"])

TipoRelacion = Literal["INSCRITO", "SIGUE"]
TipoPublicacion = Literal["MATERIAL", "PREGUNTA", "BUSCA_GRUPO"]
EstadoGrupo = Literal["ABIERTA", "CERRADA"]
TextoCurso = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]
Imagen = Annotated[
  str,
  StringConstraints(pattern=r"^/api/archivos/[0-9a-f]{32}\.webp$"),
]
T = TypeVar("T")


class Pagina(BaseModel, Generic[T]):
  total: int
  pagina: int
  tamano: int
  items: list[T]


class ProgramaResumen(BaseModel):
  codigo: str
  nombre: str


class CursoItem(BaseModel):
  id: str
  codigo: str
  materia: str
  numero: str
  nombre: str
  creditos: int
  nivel: str
  semestre_sugerido: int
  departamento: str
  programas: list[str]
  intereses: list[str]
  matriculado: bool
  relacion: TipoRelacion | None
  portada_url: str | None = None


class Matricula(BaseModel):
  periodo: str
  nrc: str


class MiCurso(CursoItem):
  matricula: Matricula | None


class CursoDetalle(CursoItem):
  descripcion: str
  programas: list[ProgramaResumen]
  matricula: Matricula | None
  total_inscritos: int
  total_seguidores: int
  total_estrellas: int
  dio_estrella: bool


class CursoRef(BaseModel):
  id: str
  codigo: str
  nombre: str


class UsuarioResumen(BaseModel):
  id: str
  nombre: str
  apellido: str
  semestre: int
  programa: ProgramaResumen
  foto_url: str | None = None


class Publicacion(BaseModel):
  id: str
  tipo: TipoPublicacion
  contenido: str
  fecha: str
  enlace: str | None = None
  actividad: str | None = None
  cupos: int | None = None
  estado: EstadoGrupo | None = None
  imagenes: list[str]
  autor: UsuarioResumen
  curso: CursoRef | None
  total_likes: int
  total_comentarios: int
  me_gusta: bool
  total_unidos: int | None
  unido: bool | None


class ResultadoGrupo(BaseModel):
  estado: EstadoGrupo
  total_unidos: int
  unido: bool


class PublicacionCursoIn(BaseModel):
  tipo: TipoPublicacion
  contenido: TextoCurso
  enlace: str | None = None
  actividad: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)] | None = None
  cupos: int | None = Field(default=None, ge=1, le=10)
  imagenes: list[Imagen] = Field(default_factory=list, max_length=4)

  @model_validator(mode="after")
  def validar_campos_por_tipo(self):
    if self.enlace is not None:
      enlace = self.enlace.strip()
      partes = urlparse(enlace)
      if partes.scheme not in {"http", "https"} or not partes.netloc:
        raise ValueError("El enlace debe ser una dirección http o https")
      self.enlace = enlace

    if self.tipo == "MATERIAL":
      if not self.contenido and not self.imagenes and self.enlace is None:
        raise ValueError("El material requiere texto, una imagen o un enlace")
    elif not self.contenido:
      raise ValueError("El contenido es obligatorio")
    if self.tipo != "MATERIAL" and self.enlace is not None:
      raise ValueError("El enlace solo aplica a MATERIAL")
    if self.tipo == "BUSCA_GRUPO" and (self.actividad is None or self.cupos is None):
      raise ValueError("Busco grupo requiere actividad y cupos")
    if self.tipo != "BUSCA_GRUPO" and (self.actividad is not None or self.cupos is not None):
      raise ValueError("Actividad y cupos solo aplican a BUSCA_GRUPO")
    return self


class CambioEstadoGrupo(BaseModel):
  estado: EstadoGrupo


def limpiar(valor):
  """Convierte valores temporales de Neo4j a ISO 8601 UTC y limpia mapas anidados."""
  if valor is None:
    return None
  if hasattr(valor, "to_native"):
    return limpiar(valor.to_native())
  if isinstance(valor, datetime):
    texto = valor.isoformat()
    return texto[:-6] + "Z" if texto.endswith("+00:00") else texto
  if isinstance(valor, date):
    return valor.isoformat()
  if isinstance(valor, dict):
    return {clave: limpiar(dato) for clave, dato in valor.items()}
  if isinstance(valor, (list, tuple)):
    return [limpiar(dato) for dato in valor]
  return valor


def no_existe(mensaje: str) -> HTTPException:
  return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=mensaje)


def _curso_existe(session: Session, curso_id: str) -> bool:
  return session.run(
    "MATCH (c:Curso {id: $curso_id}) RETURN c.id AS id",
    curso_id=curso_id,
  ).single() is not None


def _exigir_curso(session: Session, curso_id: str) -> None:
  if not _curso_existe(session, curso_id):
    raise no_existe("El curso no existe")


def _grupo_existe(session: Session, publicacion_id: str) -> bool:
  return session.run(
    """
    MATCH (p:Publicacion {id: $publicacion_id, tipo: "BUSCA_GRUPO"})
    RETURN p.id AS id
    """,
    publicacion_id=publicacion_id,
  ).single() is not None


def _exigir_grupo(session: Session, publicacion_id: str) -> None:
  if not _grupo_existe(session, publicacion_id):
    raise no_existe("El grupo no existe")
  

def _sin_tildes(texto: str) -> str:
  """'Andrés' -> 'Andres'. El índice ignora tildes, pero no las de los prefijos (palabra*)."""
  return "".join(c for c in unicodedata.normalize("NFD", texto) if not unicodedata.combining(c))


def _consulta_lucene(texto: str | None) -> str | None:
  if not texto:
    return None
  # Quita operadores y puntuación de Lucene antes de formar prefijos por palabra.
  palabras = re.findall(r"[^\W_]+", _sin_tildes(texto).lower())
  if not palabras:
    return None
  return " AND ".join(f"{palabra}*" for palabra in palabras)


def _inicio_consulta(consulta: str | None) -> str:
  if consulta:
    return """
      CALL db.index.fulltext.queryNodes("curso_texto", $consulta) YIELD node AS c
      WITH DISTINCT c
    """
  return "MATCH (c:Curso)"


def _filtro_cursos() -> str:
  return """
    WHERE ($programa IS NULL OR EXISTS {
      (c)-[:DE_PROGRAMA]->(:Programa {codigo: $programa})
    })
      AND ($materia IS NULL OR c.materia = $materia)
      AND ($semestre IS NULL OR c.semestre_sugerido = $semestre)
  """


def _parametros_filtro(
  usuario_id: str,
  consulta: str | None,
  programa: str | None,
  materia: str | None,
  semestre: int | None,
) -> dict:
  return {
    "uid": usuario_id,
    "consulta": consulta,
    "programa": programa,
    "materia": materia,
    "semestre": semestre,
    "periodo": settings.periodo_actual,
  }


def _pagina(filas: list, total: int, pagina: int, tamano: int) -> dict:
  return {
    "total": total,
    "pagina": pagina,
    "tamano": tamano,
    "items": [limpiar(fila) for fila in filas],
  }


@router.get("", response_model=Pagina[CursoItem])
def listar_cursos(
  q: str | None = Query(default=None),
  programa: str | None = Query(default=None),
  materia: str | None = Query(default=None),
  semestre: int | None = Query(default=None, ge=1, le=10),
  pagina: int = Query(default=1, ge=1),
  tamano: int = Query(default=20, ge=1, le=100),
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  consulta = _consulta_lucene(q)
  parametros = _parametros_filtro(
    usuario["id"], consulta, programa, materia, semestre
  )
  base = _inicio_consulta(consulta)
  filtro = _filtro_cursos()

  total = session.run(
    f"""
    {base}
    {filtro}
    RETURN count(c) AS total
    """,
    **parametros,
  ).single()["total"]

  filas = session.run(
    f"""
    {base}
    {filtro}
    WITH c
    ORDER BY c.codigo
    SKIP $salto LIMIT $tamano
    RETURN c {{
      .id, .codigo, .materia, .numero, .nombre, .creditos, .nivel,
      .semestre_sugerido, .departamento, portada_url: c.portada_url
    }} AS curso,
    [(c)-[:DE_PROGRAMA]->(p:Programa) | p.codigo] AS programas,
    [(c)-[:TRATA_SOBRE]->(i:Interes) | i.nombre] AS intereses,
    EXISTS {{
      (:Usuario {{id: $uid}})-[:MATRICULADO_EN {{periodo: $periodo}}]->(c)
    }} AS matriculado,
    CASE
      WHEN EXISTS {{ (:Usuario {{id: $uid}})-[:INSCRITO_EN]->(c) }} THEN "INSCRITO"
      WHEN EXISTS {{ (:Usuario {{id: $uid}})-[:SIGUE]->(c) }} THEN "SIGUE"
      ELSE null
    END AS relacion
    """,
    **parametros,
    salto=(pagina - 1) * tamano,
    tamano=tamano,
  )
  items = []
  for fila in filas:
    item = dict(fila["curso"])
    item["programas"] = fila["programas"]
    item["intereses"] = fila["intereses"]
    item["matriculado"] = fila["matriculado"]
    item["relacion"] = fila["relacion"]
    items.append(limpiar(item))
  return _pagina(items, total, pagina, tamano)


# Las rutas fijas se declaran antes que las rutas con parámetros como /{id}.
@router.get("/mios", response_model=list[MiCurso])
def listar_mis_cursos(
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  filas = session.run(
    """
    CALL custom.lightspace.vista_mis_cursos($uid, $periodo) YIELD curso
    RETURN curso ORDER BY curso.codigo
    """,
    uid=usuario["id"],
    periodo=settings.periodo_actual,
  )
  return [limpiar(fila["curso"]) for fila in filas]


@router.get("/{id}", response_model=CursoDetalle)
def ver_curso(
  id: str,
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  fila = session.run(
    """
    MATCH (c:Curso {id: $curso_id})
    RETURN c {
      .id, .codigo, .materia, .numero, .nombre, .creditos, .nivel,
      .semestre_sugerido, .departamento, descripcion: coalesce(c.descripcion, ""),
      portada_url: c.portada_url
    } AS curso,
    [(c)-[:DE_PROGRAMA]->(p:Programa) | p {.codigo, .nombre}] AS programas,
    [(c)-[:TRATA_SOBRE]->(i:Interes) | i.nombre] AS intereses,
    EXISTS {
      (:Usuario {id: $uid})-[:MATRICULADO_EN {periodo: $periodo}]->(c)
    } AS matriculado,
    CASE
      WHEN EXISTS { (:Usuario {id: $uid})-[:INSCRITO_EN]->(c) } THEN "INSCRITO"
      WHEN EXISTS { (:Usuario {id: $uid})-[:SIGUE]->(c) } THEN "SIGUE"
      ELSE null
    END AS relacion,
    head([
      (u:Usuario {id: $uid})-[m:MATRICULADO_EN {periodo: $periodo}]->(c)
      | m {.periodo, .nrc}
    ]) AS matricula,
    COUNT { (:Usuario)-[:INSCRITO_EN]->(c) } AS total_inscritos,
    COUNT { (:Usuario)-[:SIGUE]->(c) } AS total_seguidores,
    COUNT { (:Usuario)-[:DA_ESTRELLA]->(c) } AS total_estrellas,
    EXISTS { (:Usuario {id: $uid})-[:DA_ESTRELLA]->(c) } AS dio_estrella
    """,
    curso_id=id,
    uid=usuario["id"],
    periodo=settings.periodo_actual,
  ).single()
  if fila is None:
    raise no_existe("El curso no existe")

  curso = dict(fila["curso"])
  curso.update({
    "programas": fila["programas"],
    "intereses": fila["intereses"],
    "matriculado": fila["matriculado"],
    "relacion": fila["relacion"],
    "matricula": fila["matricula"],
    "total_inscritos": fila["total_inscritos"],
    "total_seguidores": fila["total_seguidores"],
    "total_estrellas": fila["total_estrellas"],
    "dio_estrella": fila["dio_estrella"],
  })
  return limpiar(curso)


@router.post("/{id}/seguir")
def seguir_curso(
  id: str,
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  fila = session.run(
    """
    MATCH (c:Curso {id: $curso_id})
    RETURN c.id AS id,
      EXISTS { (:Usuario {id: $uid})-[:INSCRITO_EN]->(c) } AS inscrito
    """,
    curso_id=id,
    uid=usuario["id"],
  ).single()
  if fila is None:
    raise no_existe("El curso no existe")
  if fila["inscrito"]:
    raise HTTPException(
      status_code=status.HTTP_409_CONFLICT,
      detail="Ya estás inscrito en este curso",
    )
  session.run(
    """
    MATCH (u:Usuario {id: $uid}), (c:Curso {id: $curso_id})
    MERGE (u)-[r:SIGUE]->(c)
    ON CREATE SET r.desde = datetime()
    """,
    uid=usuario["id"],
    curso_id=id,
  ).consume()
  return {"relacion": "SIGUE"}


@router.delete("/{id}/seguir", status_code=status.HTTP_204_NO_CONTENT)
def dejar_de_seguir(
  id: str,
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  _exigir_curso(session, id)
  session.run(
    """
    MATCH (:Usuario {id: $uid})-[r:SIGUE]->(:Curso {id: $curso_id})
    DELETE r
    """,
    uid=usuario["id"],
    curso_id=id,
  ).consume()
  return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{id}/inscripcion")
def inscribirse(
  id: str,
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  _exigir_curso(session, id)
  fila = session.run(
    """
    CALL custom.lightspace.inscribir($uid, $curso_id, $periodo)
    YIELD relacion, periodo, nrc
    RETURN relacion, periodo, nrc
    """,
    uid=usuario["id"],
    curso_id=id,
    periodo=settings.periodo_actual,
  ).single()
  if fila is None:
    raise HTTPException(
      status_code=status.HTTP_403_FORBIDDEN,
      detail="No estás matriculado en este curso en el periodo vigente",
    )
  return {
    "relacion": fila["relacion"],
    "matricula": {"periodo": fila["periodo"], "nrc": fila["nrc"]},
  }


@router.delete("/{id}/inscripcion", status_code=status.HTTP_204_NO_CONTENT)
def cancelar_inscripcion(
  id: str,
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  _exigir_curso(session, id)
  session.run(
    """
    MATCH (:Usuario {id: $uid})-[r:INSCRITO_EN]->(:Curso {id: $curso_id})
    DELETE r
    """,
    uid=usuario["id"],
    curso_id=id,
  ).consume()
  return Response(status_code=status.HTTP_204_NO_CONTENT)


def _cambiar_estrella(session: Session, usuario_id: str, curso_id: str, dar: bool) -> dict:
  _exigir_curso(session, curso_id)
  if dar:
    session.run(
      """
      MATCH (u:Usuario {id: $uid}), (c:Curso {id: $curso_id})
      MERGE (u)-[r:DA_ESTRELLA]->(c)
      ON CREATE SET r.fecha = datetime()
      """,
      uid=usuario_id,
      curso_id=curso_id,
    ).consume()
  else:
    session.run(
      """
      MATCH (:Usuario {id: $uid})-[r:DA_ESTRELLA]->(:Curso {id: $curso_id})
      DELETE r
      """,
      uid=usuario_id,
      curso_id=curso_id,
    ).consume()

  fila = session.run(
    """
    MATCH (c:Curso {id: $curso_id})
    RETURN COUNT { (:Usuario)-[:DA_ESTRELLA]->(c) } AS total
    """,
    curso_id=curso_id,
  ).single()
  return {"total_estrellas": fila["total"], "dio_estrella": dar}


@router.post("/{id}/estrella")
def dar_estrella(
  id: str,
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  return _cambiar_estrella(session, usuario["id"], id, True)


@router.delete("/{id}/estrella")
def quitar_estrella(
  id: str,
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  return _cambiar_estrella(session, usuario["id"], id, False)


@router.get("/{id}/muro", response_model=Pagina[Publicacion])
def ver_muro(
  id: str,
  tipo: TipoPublicacion | None = Query(default=None),
  pagina: int = Query(default=1, ge=1),
  tamano: int = Query(default=20, ge=1, le=100),
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  _exigir_curso(session, id)
  total = session.run(
    """
    MATCH (p:Publicacion)-[:EN_CURSO]->(:Curso {id: $curso_id})
    WHERE $tipo IS NULL OR p.tipo = $tipo
    RETURN count(p) AS total
    """,
    curso_id=id,
    tipo=tipo,
  ).single()["total"]
  filas = session.run(
    """
    CALL custom.lightspace.vista_muro_curso(
      $curso_id, $uid, $tipo, $pagina, $tamano
    ) YIELD publicacion
    RETURN publicacion
    """,
    curso_id=id,
    uid=usuario["id"],
    tipo=tipo,
    pagina=pagina,
    tamano=tamano,
  )
  publicaciones = [limpiar(fila["publicacion"]) for fila in filas]
  return _pagina(publicaciones, total, pagina, tamano)


def _permiso_publicar(session: Session, usuario_id: str, curso_id: str, tipo: str) -> bool:
  fila = session.run(
    """
    MATCH (u:Usuario {id: $uid}), (c:Curso {id: $curso_id})
    RETURN
      EXISTS { (u)-[:INSCRITO_EN]->(c) } AS inscrito,
      EXISTS { (u)-[:SIGUE]->(c) } AS sigue
    """,
    uid=usuario_id,
    curso_id=curso_id,
  ).single()
  if fila is None:
    return False
  if tipo == "PREGUNTA":
    return fila["inscrito"] or fila["sigue"]
  return fila["inscrito"]


@router.post(
  "/{id}/publicaciones",
  response_model=Publicacion,
  status_code=status.HTTP_201_CREATED,
)
def publicar_en_curso(
  id: str,
  datos: PublicacionCursoIn,
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  _exigir_curso(session, id)
  if not _permiso_publicar(session, usuario["id"], id, datos.tipo):
    raise HTTPException(
      status_code=status.HTTP_403_FORBIDDEN,
      detail="No tienes permiso para publicar en este curso",
    )

  estado = "ABIERTA" if datos.tipo == "BUSCA_GRUPO" else None
  fila = session.run(
    """
    MATCH (u:Usuario {id: $uid})
    MATCH (c:Curso {id: $curso_id})
    CREATE (p:Publicacion {
      id: $id,
      tipo: $tipo,
      contenido: $contenido,
      fecha: datetime(),
      imagenes: $imagenes
    })
    SET p.enlace = $enlace,
        p.actividad = $actividad,
        p.cupos = $cupos,
        p.estado = $estado
    MERGE (u)-[:PUBLICO]->(p)
    MERGE (p)-[:EN_CURSO]->(c)
    RETURN {
      id: p.id,
      tipo: p.tipo,
      contenido: p.contenido,
      fecha: p.fecha,
      enlace: p.enlace,
      actividad: p.actividad,
      cupos: p.cupos,
      estado: p.estado,
      imagenes: coalesce(p.imagenes, []),
      autor: u {
        .id, .nombre, .apellido, .semestre, .foto_url,
        programa: head([
          (u)-[:ESTUDIA]->(programa:Programa) | programa {.codigo, .nombre}
        ])
      },
      curso: c {.id, .codigo, .nombre},
      total_likes: 0,
      total_comentarios: 0,
      me_gusta: false,
      total_unidos: CASE WHEN p.tipo = "BUSCA_GRUPO" THEN 0 ELSE null END,
      unido: CASE WHEN p.tipo = "BUSCA_GRUPO" THEN false ELSE null END
    } AS publicacion
    """,
    uid=usuario["id"],
    curso_id=id,
    id=str(uuid.uuid4()),
    tipo=datos.tipo,
    contenido=datos.contenido,
    enlace=datos.enlace,
    actividad=datos.actividad,
    cupos=datos.cupos,
    estado=estado,
    imagenes=datos.imagenes,
  ).single()
  if fila is None:
    raise HTTPException(
      status_code=status.HTTP_409_CONFLICT,
      detail="No se pudo crear la publicación del curso",
    )
  return limpiar(fila["publicacion"])


@router.get(
  "/grupos/{publicacion_id}/miembros",
  response_model=list[UsuarioResumen],
)
def ver_miembros_grupo(
  publicacion_id: str,
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  _exigir_grupo(session, publicacion_id)
  filas = session.run(
    """
    MATCH (autor:Usuario)-[:PUBLICO]->(p:Publicacion {
      id: $publicacion_id, tipo: "BUSCA_GRUPO"
    })
    OPTIONAL MATCH (miembro:Usuario)-[:SE_UNIO]->(p)
    WITH DISTINCT autor, miembro
    WHERE miembro IS NOT NULL AND miembro.id <> autor.id
    RETURN miembro {
      .id, .nombre, .apellido, .semestre, .foto_url,
      programa: head([
        (miembro)-[:ESTUDIA]->(pr:Programa) | pr {.codigo, .nombre}
      ])
    } AS usuario
    ORDER BY usuario.apellido, usuario.nombre
    """,
    publicacion_id=publicacion_id,
  )
  return [limpiar(fila["usuario"]) for fila in filas]


@router.post(
  "/grupos/{publicacion_id}/miembros",
  response_model=ResultadoGrupo,
)
def unirse_a_grupo(
  publicacion_id: str,
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  _exigir_grupo(session, publicacion_id)
  fila = session.run(
    """
    CALL custom.lightspace.unirse_grupo($uid, $publicacion_id)
    YIELD resultado, estado, total_unidos, unido
    RETURN resultado, estado, total_unidos, unido
    """,
    uid=usuario["id"],
    publicacion_id=publicacion_id,
  ).single()
  if fila is None:
    raise no_existe("El grupo no existe")
  if fila["resultado"] == "SIN_PERMISO":
    raise HTTPException(
      status_code=status.HTTP_403_FORBIDDEN,
      detail="Debes estar inscrito en el curso para unirte al grupo",
    )
  if fila["resultado"] == "CERRADO":
    raise HTTPException(
      status_code=status.HTTP_409_CONFLICT,
      detail="El grupo está cerrado",
    )
  return {
    "estado": fila["estado"],
    "total_unidos": fila["total_unidos"],
    "unido": fila["unido"],
  }


@router.delete(
  "/grupos/{publicacion_id}/miembros",
  response_model=ResultadoGrupo,
)
def salir_de_grupo(
  publicacion_id: str,
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  _exigir_grupo(session, publicacion_id)
  fila = session.run(
    """
    MATCH (p:Publicacion {
      id: $publicacion_id, tipo: "BUSCA_GRUPO"
    })
    OPTIONAL MATCH (:Usuario {id: $uid})-[r:SE_UNIO]->(p)
    FOREACH (rel IN CASE WHEN r IS NULL THEN [] ELSE [r] END | DELETE rel)
    RETURN p.estado AS estado,
      COUNT { (:Usuario)-[:SE_UNIO]->(p) } AS total_unidos,
      EXISTS { (:Usuario {id: $uid})-[:SE_UNIO]->(p) } AS unido
    """,
    uid=usuario["id"],
    publicacion_id=publicacion_id,
  ).single()
  return {
    "estado": fila["estado"],
    "total_unidos": fila["total_unidos"],
    "unido": fila["unido"],
  }


@router.patch("/grupos/{publicacion_id}")
def cambiar_estado_grupo(
  publicacion_id: str,
  datos: CambioEstadoGrupo,
  usuario: dict = Depends(get_usuario_actual),
  session: Session = Depends(db.get_session),
):
  fila = session.run(
    """
    MATCH (p:Publicacion {
      id: $publicacion_id, tipo: "BUSCA_GRUPO"
    })
    RETURN p.estado AS estado,
      p.cupos AS cupos,
      COUNT { (:Usuario)-[:SE_UNIO]->(p) } AS total_unidos,
      EXISTS {
        (:Usuario {id: $uid})-[:PUBLICO]->(p)
      } AS es_autor
    """,
    publicacion_id=publicacion_id,
    uid=usuario["id"],
  ).single()
  if fila is None:
    raise no_existe("El grupo no existe")
  if not fila["es_autor"]:
    raise HTTPException(
      status_code=status.HTTP_403_FORBIDDEN,
      detail="Solo el autor puede cambiar el estado del grupo",
    )
  if datos.estado == "ABIERTA" and fila["total_unidos"] >= fila["cupos"]:
    raise HTTPException(
      status_code=status.HTTP_409_CONFLICT,
      detail="No hay cupos disponibles para abrir el grupo",
    )
  actualizado = session.run(
    """
    MATCH (p:Publicacion {
      id: $publicacion_id, tipo: "BUSCA_GRUPO"
    })
    SET p.estado = $estado
    RETURN p.estado AS estado
    """,
    publicacion_id=publicacion_id,
    estado=datos.estado,
  ).single()
  return {"estado": actualizado["estado"]}
