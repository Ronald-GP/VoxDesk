"""Registro de acciones (RegistroAcciones): una línea JSON por entrada, un archivo por mes, sin
claves ni secretos."""

from __future__ import annotations

import json
from datetime import datetime

import pytest

from voxdesk import registro as modulo_registro
from voxdesk.registro import RegistroAcciones, ocultar

MOMENTO = datetime(2026, 12, 3, 10, 15, 2)


def lineas(registro, momento=MOMENTO):
    return registro.archivo(momento).read_text(encoding="utf-8").splitlines()


def test_crea_el_archivo_del_mes_y_anade_lineas(tmp_path):
    registro = RegistroAcciones(tmp_path / "registro")
    registro.escribir({"orden": "abre mi web", "accion": "abrir_proyecto_editor",
                       "parametros": {"proyecto": "Mi web"}, "resultado": "hecho"},
                      momento=MOMENTO)
    registro.escribir({"orden": "¿qué favoritos tengo?", "accion": "listar_favoritos",
                       "resultado": "Favoritos..."}, momento=MOMENTO)
    assert registro.archivo(MOMENTO) == tmp_path / "registro" / "acciones-2026-12.jsonl"
    entradas = [json.loads(linea) for linea in lineas(registro)]
    assert [e["accion"] for e in entradas] == ["abrir_proyecto_editor", "listar_favoritos"]
    assert entradas[0] == {"fecha": "2026-12-03T10:15:02", "orden": "abre mi web",
                           "accion": "abrir_proyecto_editor", "parametros": {"proyecto": "Mi web"},
                           "resultado": "hecho"}
    assert registro.entradas(MOMENTO) == entradas
    # Otro mes, otro archivo.
    otro_mes = datetime(2027, 1, 2, 9, 0, 0)
    registro.escribir({"orden": "x"}, momento=otro_mes)
    assert registro.archivo(otro_mes).name == "acciones-2027-01.jsonl"
    assert len(lineas(registro)) == 2


def test_una_linea_por_entrada(tmp_path):
    registro = RegistroAcciones(tmp_path)
    registro.escribir({"orden": "orden\ncon saltos", "resultado": "línea 1\nlínea 2"},
                      momento=MOMENTO)
    [linea] = lineas(registro)
    assert json.loads(linea)["resultado"] == "línea 1 línea 2"


@pytest.mark.parametrize("clave, marca", [
    ("sk-ant-api03-abcDEF_123-xyz", "sk-ant-***"),
    ("sk-proj-abcDEF1234567890abcdef", "***"),
    ("gsk_abcDEF1234567890abcdef", "***"),
    ("AIza" + "abcDEF1234567890abcdef1234567890", "***"),
])
def test_no_guarda_claves_de_api(tmp_path, clave, marca):
    registro = RegistroAcciones(tmp_path)
    registro.escribir({"orden": f"usa la clave {clave}", "parametros": {"x": [clave]}},
                      momento=MOMENTO)
    contenido = registro.archivo(MOMENTO).read_text(encoding="utf-8")
    assert "abcDEF" not in contenido
    assert marca in contenido


def test_no_guarda_el_secreto_del_motor(tmp_path, monkeypatch):
    monkeypatch.setattr(modulo_registro, "_SECRETOS", set())
    ocultar("clave-del-motor-123")
    ocultar("corta")  # demasiado corta para ocultarla: no se anota
    registro = RegistroAcciones(tmp_path)
    registro.escribir({"orden": "mi clave es clave-del-motor-123 y corta"}, momento=MOMENTO)
    contenido = registro.archivo(MOMENTO).read_text(encoding="utf-8")
    assert "clave-del-motor-123" not in contenido and "mi clave es *** y corta" in contenido


def test_sin_carpeta_solo_en_memoria(tmp_path):
    registro = RegistroAcciones(None)
    registro.escribir({"orden": "abre mi web"}, momento=MOMENTO)
    assert registro.archivo(MOMENTO) is None
    assert [e["orden"] for e in registro.entradas()] == ["abre mi web"]
    assert list(tmp_path.iterdir()) == []


def test_del_dia_y_lineas_danadas(tmp_path):
    registro = RegistroAcciones(tmp_path)
    registro.escribir({"orden": "hoy"}, momento=MOMENTO)
    registro.escribir({"orden": "ayer"}, momento=datetime(2026, 12, 2, 23, 59, 0))
    with registro.archivo(MOMENTO).open("a", encoding="utf-8") as f:
        f.write("no es json\n[1, 2]\n")
    assert [e["orden"] for e in registro.del_dia(MOMENTO)] == ["hoy"]
    assert len(registro.entradas(MOMENTO)) == 2
