"""Candado visual del logo (fase 6b): los fotogramas son, píxel a píxel, los que se aprobaron.

`datos/huellas_logo.json` tiene la sha256 de cada fotograma Sixel, en orden, por tamaño de celda
(alto×ancho) y estado. Solo se vuelve a generar si cambia el aspecto del logo a propósito."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from voxdesk.identidad import DURACION, fotogramas

HUELLAS = json.loads((Path(__file__).parent / "datos" / "huellas_logo.json").read_text("utf-8"))
CELDAS = {"20x10": (10, 20), "24x12": (12, 24)}


def test_el_archivo_tiene_todos_los_estados():
    assert set(HUELLAS) == set(CELDAS)
    assert all(set(estados) == set(DURACION) for estados in HUELLAS.values())


@pytest.mark.parametrize("celda", CELDAS)
@pytest.mark.parametrize("estado", DURACION)
def test_fotogramas_identicos(celda, estado):
    huellas = [hashlib.sha256(f.encode("ascii")).hexdigest()
               for f in fotogramas(estado, CELDAS[celda])]
    assert huellas == HUELLAS[celda][estado]
