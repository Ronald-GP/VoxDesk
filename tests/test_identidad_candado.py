"""Candado visual del logo (fase 6b): los fotogramas son, píxel a píxel, los que se aprobaron.

`datos/huellas_logo.json` tiene la sha256 de cada fotograma Sixel, en orden, por tamaño de celda
(alto×ancho) y estado. Solo se vuelve a generar si cambia el aspecto del logo a propósito.

Se comprueba dos veces: los fotogramas que calcula identidad.py y los que la interfaz real de `vox`
escribe en la pantalla, tic a tic, en cada estado."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from interfaz_falsa import Reloj, abrir, crear

from voxdesk.identidad import DURACION, FPS, Respuestas, fotogramas
from voxdesk.interfaz_base import Reproductor, ensamblar

HUELLAS = json.loads((Path(__file__).parent / "datos" / "huellas_logo.json").read_text("utf-8"))
CELDAS = {"20x10": (10, 20), "24x12": (12, 24)}


def huella(sixel: str | bytes) -> str:
    return hashlib.sha256(sixel.encode("ascii") if isinstance(sixel, str) else sixel).hexdigest()


def test_el_archivo_tiene_todos_los_estados():
    assert set(HUELLAS) == set(CELDAS)
    assert all(set(estados) == set(DURACION) for estados in HUELLAS.values())


@pytest.mark.parametrize("celda", CELDAS)
@pytest.mark.parametrize("estado", DURACION)
def test_fotogramas_identicos(celda, estado):
    huellas = [huella(f) for f in fotogramas(estado, CELDAS[celda])]
    assert huellas == HUELLAS[celda][estado]


@pytest.mark.parametrize("celda", CELDAS)
def test_la_interfaz_pinta_los_fotogramas_aprobados(celda):
    """Lo que queda en la pantalla tras cada tic del hilo del logo, en una terminal con Sixel y esa
    celda: el fotograma de las huellas que toca, en orden, en los cinco estados."""
    reloj, pantalla = Reloj(), [b""]
    app = crear(respuestas=Respuestas(da1=(62, 4), celda=CELDAS[celda]), reloj=reloj,
                escribir=lambda datos: pantalla.__setitem__(0, datos))
    marco = ensamblar("")
    inicio, fin = marco[:marco.index(b"\x1b8")], marco[marco.index(b"\x1b8"):]
    vistas: dict[str, list[str]] = {}

    async def prueba(piloto):
        app._compas.parar()  # los tics, a mano
        for estado in DURACION:
            with app._candado:
                app.reproductor = Reproductor(reloj, estado)
            vistas[estado] = []
            for _ in HUELLAS[celda][estado]:
                app._tic()
                assert pantalla[0].startswith(inicio) and pantalla[0].endswith(fin)
                vistas[estado].append(huella(pantalla[0][len(inicio):-len(fin)]))
                reloj.ahora += 1 / FPS
    abrir(app, prueba)
    assert vistas == HUELLAS[celda]
