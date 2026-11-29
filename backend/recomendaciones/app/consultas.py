from pathlib import Path

_CARPETA = Path(__file__).resolve().parent / "cypher_queries"


def leer_consulta(nombre: str) -> str:
  """Lee app/cypher_queries/<nombre>.cypher y le quita el ';' final, que el driver no necesita."""
  texto = (_CARPETA / f"{nombre}.cypher").read_text(encoding="utf-8")
  return texto.strip().rstrip(";").strip()
