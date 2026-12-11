"""Registro de la sesión en registro/acciones.log: fecha | orden | acción | resultado."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

_CLAVES = re.compile(r"sk-ant-[A-Za-z0-9_\-]+")
_CONFIRMACIONES = {"si", "sí", "s", "no", "n", "ok", "vale", "dale", "confirmo", "adelante"}


def _limpiar(texto: str) -> str:
    """Una sola línea y sin claves de API."""
    return _CLAVES.sub("sk-ant-***", " ".join(str(texto).split()))


def es_confirmacion(texto: str) -> bool:
    """True si el texto es solo un sí/no (la orden real es la anterior)."""
    return texto.strip().strip(".!¡?¿").lower() in _CONFIRMACIONES


def registrar(archivo: Path, orden: str, accion: str, resultado: str,
              momento: datetime | None = None) -> str:
    """Añade una línea al final del log (crea carpeta y archivo si no existen)."""
    momento = momento or datetime.now()
    linea = " | ".join((
        momento.strftime("%Y-%m-%d %H:%M:%S"),
        f"orden: {_limpiar(orden)}",
        f"acción: {_limpiar(accion)}",
        f"resultado: {_limpiar(resultado)}",
    ))
    archivo = Path(archivo)
    archivo.parent.mkdir(parents=True, exist_ok=True)
    with archivo.open("a", encoding="utf-8") as f:
        f.write(linea + "\n")
    return linea
