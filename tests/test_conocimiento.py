"""Lectura de proyectos.md y resolución de alias."""

from __future__ import annotations

from pathlib import Path

import pytest

from voxdesk.conocimiento import (
    cargar_proyectos,
    leer_texto,
    normalizar,
    parsear_proyectos,
    resolver,
)

DIR_APP = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def reales():
    return cargar_proyectos(DIR_APP / "conocimiento" / "proyectos.md")


def test_proyectos_reales_sin_plantilla(reales):
    assert [p.nombre for p in reales.proyectos] == [
        "Calculadora solar", "VOX Desk", "Taller de Ingeniería en Prompts",
    ]


def test_ruta_y_archivo_de_la_calculadora(reales):
    calculadora = reales.proyectos[0]
    assert calculadora.ruta == "C:/Users/sedes/Proyectos/Python/Calculadora solar"
    assert calculadora.archivo_principal == "index.html"
    assert "calculadora sedeste" in calculadora.alias
    assert calculadora.notas.startswith("Proyecto web en HTML y JavaScript")
    assert "index.html" in calculadora.notas
    assert "Proyecto en Python" not in calculadora.notas


def test_rutina_inicio_de_jornada(reales):
    assert len(reales.rutinas) == 1
    rutina = reales.rutinas[0]
    assert rutina.nombre == "Inicio de jornada de programación"
    assert "empezar a programar" in rutina.alias


def test_ruta_ignora_notas_fuera_de_los_backticks(proyectos_md, carpetas):
    perdido = parsear_proyectos(proyectos_md).proyectos[1]
    assert perdido.ruta == (carpetas["tmp"] / "no-existe").as_posix()


@pytest.mark.parametrize("texto", [
    "la calculadora",
    "Calculadora Solar",
    "calculadora sedeste",
    "CALCULADORA",
    "abre el proyecto de la calculadora",
    "app de dimensionamiento",
])
def test_alias_de_la_calculadora(reales, texto):
    assert [p.nombre for p in resolver(texto, reales.proyectos)] == ["Calculadora solar"]


@pytest.mark.parametrize("texto, esperado", [
    ("vox desk", "VOX Desk"),
    ("el asistente", "VOX Desk"),
    ("taller de ingenieria en prompts", "Taller de Ingeniería en Prompts"),
    ("abre la carpeta del taller", "Taller de Ingeniería en Prompts"),
])
def test_otros_alias(reales, texto, esperado):
    assert [p.nombre for p in resolver(texto, reales.proyectos)] == [esperado]


@pytest.mark.parametrize("texto", ["proyecto inexistente", "", "calculad", "voxdesktop"])
def test_sin_coincidencias(reales, texto):
    assert resolver(texto, reales.proyectos) == []


def test_normalizar():
    assert normalizar("  Ingeniería   EN Prompts ") == "ingenieria en prompts"


def test_leer_texto_inexistente(tmp_path):
    assert leer_texto(tmp_path / "no-existe.md") is None
