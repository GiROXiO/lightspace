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

// Los mismos dominios que admite el servicio de archivos (previews.py)
const CON_VISTA_PREVIA = [
  "facebook.com",
  "fb.watch",
  "instagram.com",
  "threads.net",
  "tiktok.com",
  "youtube.com",
  "youtu.be",
  "youtube-nocookie.com",
  "x.com",
  "twitter.com",
  "linkedin.com",
  "lnkd.in",
  "reddit.com",
  "redd.it",
  "spotify.com",
  "soundcloud.com",
  "vimeo.com",
  "discord.com",
  "discord.gg",
  "twitch.tv",
  "t.me",
  "telegram.me",
  "pinterest.com",
  "pin.it",
];

export function tieneVistaPrevia(url: string): boolean {
  try {
    const host = new URL(url).hostname.toLowerCase();
    return CON_VISTA_PREVIA.some((d) => host === d || host.endsWith(`.${d}`));
  } catch {
    return false;
  }
}
