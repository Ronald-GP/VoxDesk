"""Utilidades de conocimiento.py y retirada de los favoritos (fase 3 de la V4)."""

from __future__ import annotations

import re
from pathlib import Path

from voxdesk import __main__ as modulo_main
from voxdesk.agente import construir_system_prompt
from voxdesk.carpetas import CarpetaConocida
from voxdesk.config import Configuracion
from voxdesk.conocimiento import leer_texto, normalizar
from voxdesk.eval import cargar_conocimiento

DIR_APP = Path(__file__).resolve().parent.parent


def test_normalizar():
    assert normalizar("  Ingeniería   EN Prompts ") == "ingenieria en prompts"


def test_leer_texto_inexistente(tmp_path):
    assert leer_texto(tmp_path / "no-existe.md") is None


def _app_con_archivos_de_favoritos(tmp_path: Path) -> Path:
    """Copia mínima de la app con archivos de favoritos de la fase 2 que ya no deben leerse."""
    carpeta = tmp_path / "conocimiento"
    carpeta.mkdir()
    (carpeta / "PROMPT.md").write_bytes((DIR_APP / "conocimiento" / "PROMPT.md").read_bytes())
    favoritos = "# Favoritos\n\n## Proyectos\n\n### Tienda secreta\n- **Ruta:** `C:/x/tienda`\n"
    (carpeta / "proyectos.md").write_text(favoritos, encoding="utf-8")
    (carpeta / "proyectos.local.md").write_text(favoritos, encoding="utf-8")
    return tmp_path


def test_la_app_no_lee_archivos_de_favoritos(tmp_path, monkeypatch):
    """B1: ni el prompt ni las acciones leen proyectos.md o proyectos.local.md aunque existan."""
    dir_app = _app_con_archivos_de_favoritos(tmp_path)
    prompt = construir_system_prompt(dir_app)
    assert "Tienda secreta" not in prompt and "<favoritos>" not in prompt
    monkeypatch.setattr(modulo_main, "DIR_APP", dir_app)
    acciones = modulo_main.crear_acciones(Configuracion())
    assert "listar_favoritos" not in acciones.catalogo.ids()
    descripcion = acciones.herramientas()[1]["description"]  # fase 4, bloque C: firmas
    assert not re.search(r"[(,] ?proyecto", descripcion)


def test_el_eval_solo_necesita_el_prompt(tmp_path):
    carpeta = _app_con_archivos_de_favoritos(tmp_path) / "conocimiento"
    (carpeta / "proyectos.md").unlink()
    base = cargar_conocimiento(carpeta)
    assert base.prompt.startswith("# VOX Desk") and not hasattr(base, "proyectos")


def test_prompt_con_carpetas_conocidas(tmp_path):
    carpetas = [CarpetaConocida("documentos", "Documentos", tmp_path / "Docs")]
    prompt = construir_system_prompt(DIR_APP, carpetas)
    assert prompt.endswith(f"<carpetas_conocidas>\n- Documentos: {(tmp_path / 'Docs').as_posix()}"
                           "\n</carpetas_conocidas>")


def test_el_codigo_no_nombra_los_archivos_de_favoritos():
    """Ningún módulo lee ni menciona proyectos.md ni proyectos.local.md."""
    for archivo in (DIR_APP / "voxdesk").glob("*.py"):
        texto = archivo.read_text(encoding="utf-8")
        assert not re.search(r"proyectos(\.local)?\.md", texto), archivo.name


def test_proyectos_md_ya_no_esta_en_conocimiento():
    assert not (DIR_APP / "conocimiento" / "proyectos.md").exists()


def test_archivos_locales_en_gitignore():
    """*.local.md sigue ignorado (los archivos de cada equipo nunca van a git), sin nombrar el
    archivo de favoritos retirado."""
    lineas = (DIR_APP / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "*.local.md" in lineas
    assert not any("proyectos" in linea for linea in lineas)


def test_la_documentacion_no_menciona_favoritos():
    """B1: ni el prompt, ni el primer arranque, ni config.ejemplo.toml, ni .gitignore, ni la
    documentación de uso hablan de favoritos o de sus archivos. (CAMBIOS_V4.md y
    evals/comparacion_motores.md cuentan la historia de las fases anteriores y no se reescriben.)"""
    archivos = ["conocimiento/PROMPT.md", "voxdesk/primer_arranque.py", "config.ejemplo.toml",
                ".gitignore", "README.md", "ESPECIFICACION_app.md", "CONTRIBUTING.md"]
    for nombre in archivos:
        texto = (DIR_APP / nombre).read_text(encoding="utf-8").lower()
        for prohibido in ("favorit", "proyectos.md", "proyectos.local", "listar_favoritos"):
            assert prohibido not in texto, (nombre, prohibido)
