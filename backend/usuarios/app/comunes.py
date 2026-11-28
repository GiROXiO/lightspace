"""Piezas que comparten los módulos del servicio de usuarios."""
from datetime import timezone

from neo4j.time import DateTime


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
