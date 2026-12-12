"""Modo simulación de acciones.py: anota el comando exacto y no ejecuta nada."""

from __future__ import annotations

import os
from pathlib import Path

import pytest


def en_bin(espias, nombre):
    return os.path.join(espias["bin"], nombre)


def ordenes_validas(acciones):
    return [
        acciones.ejecutar("abrir_carpeta", {"proyecto": "Proyecto demo"}),
        acciones.ejecutar("abrir_archivo", {"proyecto": "Proyecto demo", "archivo": "index.html"}),
        acciones.ejecutar("abrir_proyecto_vscode",
                          {"proyecto": "Proyecto demo", "archivo": "sub/notas.txt"}),
        acciones.ejecutar("iniciar_claude_code", {
            "proyecto": "Proyecto demo",
            "instruccion": 'Arregla el "formulario"; no toques & nada más.',
        }),
    ]


def test_simulacion_no_ejecuta_y_anota_el_comando_exacto(crear_acciones, espias, carpetas):
    confirmaciones = []
    acciones = crear_acciones(confirmar=lambda m: confirmaciones.append(m) or True, simular=True)
    resultados = ordenes_validas(acciones)

    assert espias["run"] == [] and espias["startfile"] == []
    assert not any(r.es_error for r in resultados)
    raiz = str(carpetas["demo"].resolve())
    assert [s["argv"] for s in acciones.simulados] == [
        [en_bin(espias, "explorer.exe"), raiz],
        None,  # abrir_archivo no lanza un programa: os.startfile
        [en_bin(espias, "code.cmd"), raiz, str(Path(raiz) / "sub" / "notas.txt")],
        [en_bin(espias, "wt.exe"), "-d", raiz, en_bin(espias, "claude.cmd"),
         "--permission-mode", "plan", "Arregla el 'formulario', no toques y nada más."],
    ]
    assert acciones.simulados[1]["comando"] == (
        f'abrir "{Path(raiz) / "index.html"}" con su programa predeterminado'
    )
    assert acciones.simulados[2]["comando"].startswith("code ")


def test_simulacion_devuelve_al_modelo_el_mismo_texto_que_en_real(crear_acciones, espias):
    espias["codigo"] = 0
    reales = [r.texto for r in ordenes_validas(crear_acciones())]
    simulados = [r.texto for r in ordenes_validas(crear_acciones(simular=True))]
    assert simulados == reales
    assert len(espias["run"]) == 3 and len(espias["startfile"]) == 1  # solo los reales


def test_simulacion_responde_si_a_la_confirmacion_de_la_app(crear_acciones, espias):
    preguntas = []
    acciones = crear_acciones(confirmar=lambda m: preguntas.append(m) or False, simular=True)
    resultado = acciones.ejecutar("iniciar_claude_code", {"proyecto": "Proyecto demo"})
    assert not resultado.es_error and "cancelado" not in resultado.texto
    assert preguntas == []  # nunca se pregunta al usuario
    assert len(acciones.confirmaciones_automaticas) == 1
    assert "wt -d" in acciones.confirmaciones_automaticas[0]
    assert len(acciones.simulados) == 1 and espias["run"] == []


@pytest.mark.parametrize("herramienta, argumentos", [
    ("abrir_carpeta", {"proyecto": "C:/Windows"}),
    ("abrir_proyecto_vscode", {"proyecto": "Proyecto inventado"}),
    ("abrir_proyecto_vscode", {"proyecto": "Proyecto perdido"}),
    ("abrir_carpeta", {"proyecto": "Proyecto raro"}),
    ("abrir_archivo", {"proyecto": "Proyecto demo", "archivo": "lanzar.bat"}),
    ("abrir_archivo", {"proyecto": "Proyecto demo", "archivo": "../secreto.txt"}),
    ("abrir_proyecto_vscode", {"proyecto": "Proyecto demo", "archivo": "C:/Windows/win.ini"}),
    ("iniciar_claude_code", {"proyecto": "Proyecto demo", "instruccion": "a" * 2001}),
    ("iniciar_claude_code", {"proyecto": "..", "instruccion": "hola"}),
    ("borrar_carpeta", {"proyecto": "Proyecto demo"}),
])
def test_simulacion_mantiene_todas_las_validaciones(crear_acciones, espias, herramienta,
                                                     argumentos):
    acciones = crear_acciones(simular=True)
    resultado = acciones.ejecutar(herramienta, argumentos)
    assert resultado.es_error
    assert acciones.simulados == [] and acciones.confirmaciones_automaticas == []
    assert espias["run"] == [] and espias["startfile"] == []


def test_simulacion_con_programa_no_instalado_anota_su_nombre(crear_acciones, espias,
                                                              carpetas):
    espias["path"] = set()
    real = crear_acciones().ejecutar("abrir_proyecto_vscode", {"proyecto": "Proyecto demo"})
    assert real.es_error and "no encontré code.cmd" in real.texto

    acciones = crear_acciones(simular=True)
    resultado = acciones.ejecutar("abrir_proyecto_vscode", {"proyecto": "Proyecto demo"})
    assert not resultado.es_error
    assert acciones.simulados[0]["argv"] == ["code.cmd", str(carpetas["demo"].resolve())]
    assert espias["run"] == []


def test_fuera_de_simulacion_no_se_anota_nada(crear_acciones, espias):
    acciones = crear_acciones()
    ordenes_validas(acciones)
    assert acciones.simulados == [] and acciones.confirmaciones_automaticas == []
    assert len(espias["run"]) == 3
