import pytest
from fastapi import HTTPException

from app import previews

URL = "https://www.youtube.com/watch?v=abc123"
URL_CORTA = "https://youtu.be/1jEU8f5H7Q0?si=a2F8HXRsGM_VtAJB"
HTML = """
<html><head>
<meta property="og:title" content="Clase de bases de datos">
<meta property="og:description" content="Una explicación de &amp; ejemplos">
<meta property="og:site_name" content="YouTube">
<meta property="og:image" content="https://i.ytimg.com/vi/abc123/hqdefault.jpg">
</head><body></body></html>
""".encode("utf-8")


@pytest.fixture(autouse=True)
def limpiar_cache():
  previews._cache.clear()
  yield
  previews._cache.clear()


def test_preview_usa_open_graph_y_guarda_cache(cliente, cabeceras, monkeypatch):
  llamadas = []

  async def descargar(url):
    llamadas.append(url)
    return HTML, URL

  monkeypatch.setattr(previews, "_descargar", descargar)
  primera = cliente.get("/api/archivos/preview", params={"url": URL}, headers=cabeceras)
  segunda = cliente.get("/api/archivos/preview", params={"url": URL}, headers=cabeceras)

  esperado = {
    "url": URL,
    "titulo": "Clase de bases de datos",
    "descripcion": "Una explicación de & ejemplos",
    "imagen": "https://i.ytimg.com/vi/abc123/hqdefault.jpg",
    "sitio": "YouTube",
  }
  assert primera.status_code == segunda.status_code == 200
  assert primera.json() == segunda.json() == esperado
  assert llamadas == [URL]


def test_preview_usa_fallback_de_twitter_y_title(cliente, cabeceras, monkeypatch):
  async def descargar(_url):
    return (
      '<html><head><title>Título HTML</title><meta name="twitter:description" content="Resumen"></head></html>'.encode("utf-8"),
      URL,
    )

  monkeypatch.setattr(previews, "_descargar", descargar)
  respuesta = cliente.get("/api/archivos/preview", params={"url": URL}, headers=cabeceras)
  assert respuesta.status_code == 200
  assert respuesta.json()["titulo"] == "Título HTML"
  assert respuesta.json()["descripcion"] == "Resumen"


def test_preview_usa_oembed_si_youtube_no_entrega_metadatos(cliente, cabeceras, monkeypatch):
  async def descargar(_url):
    return b"<html><head><title>youtu.be</title></head></html>", URL

  async def oembed(url):
    assert url == URL_CORTA
    return previews.VistaPrevia(
      url=url,
      titulo="Video de prueba",
      descripcion=None,
      imagen="https://i.ytimg.com/vi/1jEU8f5H7Q0/hqdefault.jpg",
      sitio="YouTube",
    )

  monkeypatch.setattr(previews, "_descargar", descargar)
  monkeypatch.setattr(previews, "_descargar_oembed_youtube", oembed)
  respuesta = cliente.get(
    "/api/archivos/preview", params={"url": URL_CORTA}, headers=cabeceras
  )
  assert respuesta.status_code == 200
  assert respuesta.json()["titulo"] == "Video de prueba"
  assert respuesta.json()["imagen"] == "https://i.ytimg.com/vi/1jEU8f5H7Q0/hqdefault.jpg"


def test_preview_ignora_imagenes_de_dominios_no_admitidos():
  html = HTML.replace(
    b"https://i.ytimg.com/vi/abc123/hqdefault.jpg",
    b"https://127.0.0.1/private.png",
  )
  assert previews._interpretar(html, URL).imagen is None


def test_preview_requiere_sesion(cliente):
  assert cliente.get("/api/archivos/preview", params={"url": URL}).status_code == 401


@pytest.mark.parametrize("url", [
  "http://127.0.0.1/admin",
  "http://localhost:8000/health",
  "https://youtube.com.evil.example/watch?v=abc",
  "javascript:alert(1)",
  "https://usuario:clave@youtube.com/watch?v=abc",
  "https://youtube.com:8443/watch?v=abc",
])
def test_preview_rechaza_urls_no_permitidas(cliente, cabeceras, url):
  respuesta = cliente.get("/api/archivos/preview", params={"url": url}, headers=cabeceras)
  assert respuesta.status_code == 422


def test_validacion_de_dns_bloquea_ips_privadas(monkeypatch):
  monkeypatch.setattr(
    previews.socket,
    "getaddrinfo",
    lambda *_args, **_kwargs: [(None, None, None, None, ("127.0.0.1", 443))],
  )
  with pytest.raises(HTTPException) as error:
    previews._comprobar_ip_publica("youtube.com", 443)
  assert error.value.status_code == 422
