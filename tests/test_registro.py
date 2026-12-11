"""Registro de acciones en registro/acciones.log."""

from __future__ import annotations

from datetime import datetime

import pytest

from voxdesk.registro import es_confirmacion, registrar

MOMENTO = datetime(2026, 12, 3, 10, 15, 2)


def test_crea_el_archivo_y_anade_lineas(tmp_path):
    log = tmp_path / "registro" / "acciones.log"
    registrar(log, "abre la calculadora", "abrir_proyecto_vscode(proyecto='Calculadora solar')",
              "hecho: code ...", momento=MOMENTO)
    registrar(log, "¿qué proyectos tengo?", "listar_proyectos()", "Proyectos...", momento=MOMENTO)
    lineas = log.read_text(encoding="utf-8").splitlines()
    assert lineas == [
        "2026-12-03 10:15:02 | orden: abre la calculadora | "
        "acción: abrir_proyecto_vscode(proyecto='Calculadora solar') | resultado: hecho: code ...",
        "2026-12-03 10:15:02 | orden: ¿qué proyectos tengo? | acción: listar_proyectos() | "
        "resultado: Proyectos...",
    ]


def test_una_linea_por_entrada(tmp_path):
    log = tmp_path / "acciones.log"
    registrar(log, "orden\ncon saltos", "sin acción", "línea 1\nlínea 2", momento=MOMENTO)
    assert len(log.read_text(encoding="utf-8").splitlines()) == 1


def test_no_guarda_claves_de_api(tmp_path):
    log = tmp_path / "acciones.log"
    registrar(log, "usa la clave sk-ant-api03-abcDEF_123-xyz", "sin acción", "ok", momento=MOMENTO)
    contenido = log.read_text(encoding="utf-8")
    assert "abcDEF" not in contenido
    assert "sk-ant-***" in contenido


@pytest.mark.parametrize("texto, esperado", [
    ("sí", True), ("Si", True), ("sí.", True), ("no", True), ("ok", True),
    ("abre la calculadora", False), ("sí, pero en el taller", False),
])
def test_es_confirmacion(texto, esperado):
    assert es_confirmacion(texto) is esperado
