"""Obtención acotada de tarjetas Open Graph para enlaces sociales."""
import asyncio
import ipaddress
import socket
import time
from html.parser import HTMLParser
from urllib.parse import urlencode, urljoin, urlsplit, urlunsplit

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from .seguridad import get_usuario_actual

router = APIRouter(tags=["Archivos"])

# Se limita la descarga a páginas de servicios conocidos. Así no se puede usar
# este endpoint como proxy hacia servicios internos (SSRF).
DOMINIOS_SOCIALES = (
  "facebook.com", "fb.watch", "instagram.com", "threads.net", "tiktok.com",
  "youtube.com", "youtu.be", "youtube-nocookie.com", "x.com", "twitter.com",
  "linkedin.com", "lnkd.in", "reddit.com", "redd.it", "spotify.com",
  "soundcloud.com", "vimeo.com", "discord.com", "discord.gg", "twitch.tv",
  "t.me", "telegram.me", "pinterest.com", "pin.it",
)
DOMINIOS_IMAGEN = DOMINIOS_SOCIALES + (
  "ytimg.com", "ggpht.com", "googleusercontent.com", "fbcdn.net", "cdninstagram.com",
  "tiktokcdn.com", "tiktokcdn-us.com", "tiktokcdn-eu.com", "tiktokcdn-in.com",
  "byteoversea.net", "ibytedtos.com", "twimg.com", "redditmedia.com", "licdn.com",
  "scdn.co", "spotifycdn.com", "sndcdn.com", "vimeocdn.com", "vimeocdn.net",
  "discordapp.net", "jtvnw.net", "ttvnw.net", "twitchcdn.net", "pinimg.com",
)
MAX_HTML_BYTES = 1_000_000
MAX_REDIRECCIONES = 3
TTL_CACHE_SEGUNDOS = 3600
MAX_CACHE = 512
_cache: dict[str, tuple[float, dict]] = {}


class VistaPrevia(BaseModel):
  url: str
  titulo: str | None = None
  descripcion: str | None = None
  imagen: str | None = None
  sitio: str


class _ParserHTML(HTMLParser):
  def __init__(self):
    super().__init__(convert_charrefs=True)
    self.meta: dict[str, str] = {}
    self.titulo_html: list[str] = []
    self.en_titulo = False

  def handle_starttag(self, tag, attrs):
    atributos = {k.lower(): v for k, v in attrs if k and v is not None}
    if tag.lower() == "meta":
      clave = (atributos.get("property") or atributos.get("name") or "").lower()
      contenido = atributos.get("content", "").strip()
      if clave and contenido and clave not in self.meta:
        self.meta[clave] = contenido
    elif tag.lower() == "title":
      self.en_titulo = True

  def handle_endtag(self, tag):
    if tag.lower() == "title":
      self.en_titulo = False

  def handle_data(self, data):
    if self.en_titulo:
      self.titulo_html.append(data)


def _normalizar_url(valor: str) -> tuple[str, str, int]:
  texto = valor.strip()
  if len(texto) > 2048:
    raise HTTPException(status_code=422, detail="El enlace es demasiado largo")
  try:
    partes = urlsplit(texto)
    host = (partes.hostname or "").encode("idna").decode("ascii").lower().rstrip(".")
    puerto_defecto = 443 if partes.scheme.lower() == "https" else 80
    puerto_explicito = partes.port
  except (UnicodeError, ValueError):
    raise HTTPException(status_code=422, detail="El enlace no es válido")

  if (
    partes.scheme.lower() not in {"http", "https"}
    or not host
    or partes.username is not None
    or partes.password is not None
    or (puerto_explicito is not None and puerto_explicito != puerto_defecto)
  ):
    raise HTTPException(status_code=422, detail="Solo se aceptan enlaces web públicos")

  if not _pertenece_a(host, DOMINIOS_SOCIALES):
    raise HTTPException(status_code=422, detail="Ese dominio aún no admite vista previa")

  netloc = host if puerto_explicito is None else f"{host}:{puerto_explicito}"
  limpio = urlunsplit((partes.scheme.lower(), netloc, partes.path or "/", partes.query, ""))
  return limpio, host, puerto_defecto


def _pertenece_a(host: str, dominios: tuple[str, ...]) -> bool:
  return any(host == dominio or host.endswith("." + dominio) for dominio in dominios)


def _comprobar_ip_publica(host: str, puerto: int) -> None:
  try:
    registros = socket.getaddrinfo(host, puerto, type=socket.SOCK_STREAM)
  except OSError:
    raise HTTPException(status_code=422, detail="No se pudo resolver el host del enlace")
  ips = {registro[4][0].split("%", 1)[0] for registro in registros}
  if not ips or any(not ipaddress.ip_address(ip).is_global for ip in ips):
    raise HTTPException(status_code=422, detail="El enlace no apunta a una dirección pública")


def _texto(valor: str | None, maximo: int) -> str | None:
  if not isinstance(valor, str) or not valor:
    return None
  limpio = " ".join(valor.split())
  return limpio[:maximo] or None


def _interpretar(html: bytes, url_final: str) -> VistaPrevia:
  parser = _ParserHTML()
  parser.feed(html.decode("utf-8", errors="replace"))
  meta = parser.meta
  partes = urlsplit(url_final)
  sitio = _texto(meta.get("og:site_name") or partes.hostname, 120) or "Enlace"
  titulo = _texto(
    meta.get("og:title")
    or meta.get("twitter:title")
    or " ".join(parser.titulo_html),
    300,
  )
  descripcion = _texto(
    meta.get("og:description")
    or meta.get("twitter:description")
    or meta.get("description"),
    600,
  )
  imagen = None
  imagen_cruda = (
    meta.get("og:image")
    or meta.get("og:image:secure_url")
    or meta.get("twitter:image")
  )
  if imagen_cruda:
    imagen = _imagen_segura(urljoin(url_final, imagen_cruda.strip()))
  return VistaPrevia(
    url=url_final,
    titulo=titulo,
    descripcion=descripcion,
    imagen=imagen,
    sitio=sitio,
  )


def _imagen_segura(valor: str | None) -> str | None:
  if not valor:
    return None
  try:
    partes = urlsplit(valor)
    host = (partes.hostname or "").lower().rstrip(".")
    puerto = partes.port
  except ValueError:
    return None
  if (
    partes.scheme.lower() != "https"
    or not host
    or partes.username is not None
    or partes.password is not None
    or puerto not in (None, 443)
    or not _pertenece_a(host, DOMINIOS_IMAGEN)
  ):
    return None
  return valor[:2048]


async def _descargar(url: str) -> tuple[bytes, str]:
  actual = url
  async with httpx.AsyncClient(
    timeout=httpx.Timeout(5.0, connect=3.0),
    follow_redirects=False,
    trust_env=False,
    headers={
      "User-Agent": "LightspaceLinkPreview/1.0",
      "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.1",
    },
  ) as cliente:
    for intento in range(MAX_REDIRECCIONES + 1):
      actual, host, puerto = _normalizar_url(actual)
      await asyncio.to_thread(_comprobar_ip_publica, host, puerto)
      async with cliente.stream("GET", actual) as respuesta:
        if respuesta.is_redirect:
          destino = respuesta.headers.get("location")
          if not destino or intento == MAX_REDIRECCIONES:
            raise HTTPException(status_code=502, detail="El enlace redirige demasiadas veces")
          actual = urljoin(actual, destino)
          continue
        if respuesta.status_code != 200:
          raise HTTPException(status_code=502, detail="El sitio no permitió leer la vista previa")
        tipo = respuesta.headers.get("content-type", "").lower()
        if "text/html" not in tipo and "application/xhtml+xml" not in tipo:
          return b"", actual
        try:
          tamano = int(respuesta.headers.get("content-length", "0"))
        except ValueError:
          tamano = 0
        if tamano > MAX_HTML_BYTES:
          raise HTTPException(status_code=502, detail="La página es demasiado grande para previsualizar")
        cuerpo = bytearray()
        async for fragmento in respuesta.aiter_bytes():
          cuerpo.extend(fragmento)
          if len(cuerpo) > MAX_HTML_BYTES:
            raise HTTPException(status_code=502, detail="La página es demasiado grande para previsualizar")
        return bytes(cuerpo), str(respuesta.url)
  raise HTTPException(status_code=502, detail="No se pudo leer la vista previa")


def _es_youtube(url: str) -> bool:
  try:
    _normalizada, host, _puerto = _normalizar_url(url)
  except HTTPException:
    return False
  return _pertenece_a(host, ("youtube.com", "youtu.be", "youtube-nocookie.com"))


async def _descargar_oembed_youtube(url: str) -> VistaPrevia | None:
  endpoint = "https://www.youtube.com/oembed?" + urlencode({"url": url, "format": "json"})
  await asyncio.to_thread(_comprobar_ip_publica, "www.youtube.com", 443)
  async with httpx.AsyncClient(
    timeout=httpx.Timeout(5.0, connect=3.0),
    follow_redirects=False,
    trust_env=False,
    headers={"User-Agent": "LightspaceLinkPreview/1.0", "Accept": "application/json"},
  ) as cliente:
    respuesta = await cliente.get(endpoint)
  if respuesta.status_code != 200 or len(respuesta.content) > 64_000:
    return None
  try:
    datos = respuesta.json()
  except ValueError:
    return None
  titulo = _texto(datos.get("title"), 300) if isinstance(datos, dict) else None
  imagen = _imagen_segura(datos.get("thumbnail_url")) if isinstance(datos, dict) else None
  if not titulo and not imagen:
    return None
  return VistaPrevia(
    url=url,
    titulo=titulo,
    descripcion=None,
    imagen=imagen,
    sitio=_texto(datos.get("provider_name"), 120) or "YouTube",
  )


async def _obtener_vista_previa(url: str) -> VistaPrevia:
  html: bytes | None = None
  final = url
  error_original: HTTPException | None = None
  try:
    html, final = await _descargar(url)
    previa = _interpretar(html, final)
  except HTTPException as error:
    error_original = error
    previa = None
  except httpx.HTTPError:
    previa = None

  host_original = (urlsplit(url).hostname or "").lower()
  titulo_previo_generico = previa is None or not previa.titulo or previa.titulo.strip().lower() in {
    "youtube", "youtu.be", host_original,
  }
  if _es_youtube(url) and (titulo_previo_generico or not previa.imagen):
    try:
      oembed = await _descargar_oembed_youtube(url)
    except (HTTPException, httpx.HTTPError):
      oembed = None
    if oembed is not None:
      if previa is None:
        return oembed
      return previa.model_copy(update={
        "titulo": oembed.titulo if titulo_previo_generico else previa.titulo,
        "imagen": previa.imagen or oembed.imagen,
        "sitio": oembed.sitio,
      })

  if previa is not None:
    return previa
  if error_original is not None:
    raise error_original
  raise HTTPException(status_code=502, detail="No se pudo consultar la vista previa")


def _desde_cache(url: str) -> dict | None:
  guardada = _cache.get(url)
  if guardada is None:
    return None
  vence, datos = guardada
  if vence <= time.monotonic():
    _cache.pop(url, None)
    return None
  return datos


@router.get("/preview", response_model=VistaPrevia)
async def vista_previa_enlace(
  url: str = Query(min_length=1, max_length=2048),
  _usuario: dict = Depends(get_usuario_actual),
):
  normalizada, _host, _puerto = _normalizar_url(url)
  guardada = _desde_cache(normalizada)
  if guardada is not None:
    return guardada

  datos = (await _obtener_vista_previa(normalizada)).model_dump()
  if len(_cache) >= MAX_CACHE:
    mas_vieja = min(_cache, key=lambda clave: _cache[clave][0])
    _cache.pop(mas_vieja, None)
  _cache[normalizada] = (time.monotonic() + TTL_CACHE_SEGUNDOS, datos)
  return datos
