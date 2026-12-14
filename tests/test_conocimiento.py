"""Lectura de proyectos.md (o proyectos.local.md) y resolución de alias."""

from __future__ import annotations

from pathlib import Path

import pytest

from voxdesk import __main__ as modulo_main
from voxdesk import conocimiento as modulo_conocimiento
from voxdesk.agente import construir_system_prompt
from voxdesk.conocimiento import (
    archivo_de_proyectos,
    cargar_proyectos,
    leer_texto,
    normalizar,
    parsear_proyectos,
    resolver,
)
from voxdesk.config import Configuracion
from voxdesk.eval import cargar_conocimiento

DIR_APP = Path(__file__).resolve().parent.parent
EJEMPLOS = DIR_APP / "conocimiento" / "proyectos.md"


@pytest.fixture(scope="module")
def reales():
    """Los favoritos versionados: solo ejemplos genéricos."""
    return cargar_proyectos(EJEMPLOS)


def test_proyectos_de_ejemplo_sin_plantilla(reales):
    assert [p.nombre for p in reales.proyectos] == ["Mi web", "Mi app"]


def test_ruta_y_archivo_de_mi_web(reales):
    web = reales.proyectos[0]
    assert web.ruta == "C:/Users/<usuario>/Proyectos/mi-web"
    assert web.archivo_principal == "index.html"
    assert "mi-web" in web.alias
    assert web.notas.startswith("Proyecto web en HTML y JavaScript")
    assert "index.html" in web.notas


def test_ejemplos_sin_datos_de_este_equipo(reales):
    """Las rutas de proyectos.md son genéricas: ni el usuario ni la carpeta personal del equipo."""
    texto = EJEMPLOS.read_text(encoding="utf-8")
    assert Path.home().name not in texto
    assert Path.home().as_posix() not in texto
    for proyecto in reales.proyectos:
        assert proyecto.ruta.startswith("C:/Users/<usuario>/Proyectos/")


def test_rutina_inicio_de_jornada(reales):
    assert len(reales.rutinas) == 1
    rutina = reales.rutinas[0]
    assert rutina.nombre == "Inicio de jornada de programación"
    assert "empezar a programar" in rutina.alias


def test_ruta_ignora_notas_fuera_de_los_backticks(proyectos_md, carpetas):
    perdido = parsear_proyectos(proyectos_md).proyectos[1]
    assert perdido.ruta == (carpetas["tmp"] / "no-existe").as_posix()


@pytest.mark.parametrize("texto", [
    "mi-web",
    "Mi Web",
    "MI-WEB",
    "abre el proyecto de mi web",
    "quiero trabajar en mi web",
])
def test_alias_de_mi_web(reales, texto):
    assert [p.nombre for p in resolver(texto, reales.proyectos)] == ["Mi web"]


def test_la_web_ya_no_es_alias_de_mi_web(reales):
    """V4: «la web» se quitó del favorito de ejemplo (fallo C4: «la página web de la empresa» se
    tomaba por «Mi web»)."""
    assert resolver("la web", reales.proyectos) == []
    assert resolver("abre el proyecto de la página web de la empresa", reales.proyectos) == []


@pytest.mark.parametrize("texto, esperado", [
    ("mi app", "Mi app"),
    ("mi-app", "Mi app"),
    ("abre la app en vs code", "Mi app"),
    ("la app", "Mi app"),
])
def test_otros_alias(reales, texto, esperado):
    assert [p.nombre for p in resolver(texto, reales.proyectos)] == [esperado]


@pytest.mark.parametrize("texto", ["proyecto inexistente", "", "mi-we", "miwebsite"])
def test_sin_coincidencias(reales, texto):
    assert resolver(texto, reales.proyectos) == []


def test_normalizar():
    assert normalizar("  Ingeniería   EN Prompts ") == "ingenieria en prompts"


def test_leer_texto_inexistente(tmp_path):
    assert leer_texto(tmp_path / "no-existe.md") is None


# ---------------------------------------------------------------- proyectos.local.md

LOCAL = """# Favoritos de este equipo

## Proyectos

### Tienda
- **Alias:** mi-tienda, la tienda
- **Ruta:** `{ruta}`
- **Descripción:** Favorito local de prueba.
"""


@pytest.fixture
def app_local(tmp_path, monkeypatch):
    """Copia mínima de la app con proyectos.md de ejemplo y el nombre real de proyectos.local.md
    (la fixture automática de conftest.py lo cambia para que no se lea el del equipo)."""
    monkeypatch.setattr(modulo_conocimiento, "PROYECTOS_LOCAL", "proyectos.local.md")
    carpeta = tmp_path / "conocimiento"
    carpeta.mkdir()
    for nombre in ("PROMPT.md", "proyectos.md", "acciones.md"):
        (carpeta / nombre).write_bytes((DIR_APP / "conocimiento" / nombre).read_bytes())
    tienda = tmp_path / "tienda"
    tienda.mkdir()
    return tmp_path, carpeta, tienda


def _crear_local(carpeta: Path, tienda: Path) -> Path:
    local = carpeta / "proyectos.local.md"
    local.write_text(LOCAL.format(ruta=tienda.as_posix()), encoding="utf-8")
    return local


def test_con_proyectos_local_se_usan_sus_alias(app_local):
    _, carpeta, tienda = app_local
    local = _crear_local(carpeta, tienda)
    assert archivo_de_proyectos(carpeta) == local
    proyectos = cargar_proyectos(archivo_de_proyectos(carpeta)).proyectos
    assert [p.nombre for p in resolver("abre mi-tienda", proyectos)] == ["Tienda"]
    assert resolver("mi-web", proyectos) == []  # los ejemplos no se mezclan


def test_sin_proyectos_local_se_usan_los_de_proyectos_md(app_local):
    _, carpeta, _ = app_local
    assert archivo_de_proyectos(carpeta) == carpeta / "proyectos.md"
    proyectos = cargar_proyectos(archivo_de_proyectos(carpeta)).proyectos
    assert [p.nombre for p in resolver("mi-web", proyectos)] == ["Mi web"]
    assert resolver("mi-tienda", proyectos) == []


def test_app_y_prompt_usan_proyectos_local_y_el_eval_no(app_local, monkeypatch):
    dir_app, carpeta, tienda = app_local
    _crear_local(carpeta, tienda)
    prompt = construir_system_prompt(dir_app)
    assert "- Tienda" in prompt and "- Mi web" not in prompt
    monkeypatch.setattr(modulo_main, "DIR_APP", dir_app)
    acciones = modulo_main.crear_acciones(Configuracion())
    herramienta = next(h for h in acciones.herramientas() if h["name"] == "ejecutar_accion")
    parametros = herramienta["input_schema"]["properties"]["parametros"]["properties"]
    assert parametros["proyecto"]["enum"] == ["Tienda"]
    # El eval, no: siempre los favoritos genéricos de proyectos.md (resultados reproducibles).
    proyectos = cargar_conocimiento(carpeta).proyectos
    assert proyectos == (carpeta / "proyectos.md").read_text(encoding="utf-8")
    assert "### Mi web" in proyectos and "### Tienda" not in proyectos


def test_versiones_congeladas_no_usan_proyectos_local(app_local):
    """Sin proyectos.local.md en la carpeta (versiones/v1, versiones/v2), el eval lee
    proyectos.md tal cual."""
    _, carpeta, _ = app_local
    assert cargar_conocimiento(carpeta).proyectos == (carpeta / "proyectos.md").read_text(
        encoding="utf-8")


def test_eval_con_conocimiento_usa_proyectos_md_aunque_exista_el_local(monkeypatch):
    """`--conocimiento conocimiento` evalúa siempre los favoritos genéricos de proyectos.md,
    aunque este equipo tenga conocimiento/proyectos.local.md (con su nombre real)."""
    monkeypatch.setattr(modulo_conocimiento, "PROYECTOS_LOCAL", "proyectos.local.md")
    base = cargar_conocimiento("conocimiento")
    assert base.proyectos == EJEMPLOS.read_text(encoding="utf-8")
    assert [p.nombre for p in parsear_proyectos(base.proyectos).proyectos] == ["Mi web", "Mi app"]


def test_las_pruebas_no_leen_el_proyectos_local_real():
    """La fixture automática de conftest.py: nunca se usa conocimiento/proyectos.local.md."""
    assert archivo_de_proyectos(DIR_APP / "conocimiento") == EJEMPLOS
    from voxdesk.agente import favoritos_compactos
    assert favoritos_compactos(EJEMPLOS.read_text(encoding="utf-8")) in \
        construir_system_prompt(DIR_APP)


def test_proyectos_local_esta_en_gitignore():
    lineas = (DIR_APP / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "conocimiento/proyectos.local.md" in lineas
