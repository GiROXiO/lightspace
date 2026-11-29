/** Devuelve el primer enlace web de un texto, sin signos de puntuación finales. */
export function extraerEnlace(texto: string): string | null {
  const encontrado = texto.match(/https?:\/\/[^\s<>"']+/i)?.[0];
  if (!encontrado) return null;

  const candidato = encontrado.replace(/[),.!?;:]+$/, "");
  try {
    const url = new URL(candidato);
    return url.protocol === "http:" || url.protocol === "https:"
      ? candidato
      : null;
  } catch {
    return null;
  }
}
