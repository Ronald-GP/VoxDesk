"""Registro de la sesión en registro/acciones.log: fecha | orden | acción | resultado."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

_CLAVES = re.compile(r"sk-ant-[A-Za-z0-9_\-]+")
# Formatos habituales de claves de otros proveedores (sk-..., gsk_..., AIza...).
_OTRAS_CLAVES = re.compile(r"\b(?:sk-(?!ant-)[A-Za-z0-9_\-]{16,}|gsk_[A-Za-z0-9]{16,}"
                           r"|AIza[0-9A-Za-z_\-]{30,})")
_CONFIRMACIONES = {"si", "sí", "s", "no", "n", "ok", "vale", "dale", "confirmo", "adelante"}
# Claves de este proceso (la del motor), que nunca se escriben aunque aparezcan en una orden.
_SECRETOS: set[str] = set()


def ocultar(valor: str | None) -> None:
    """Anota un secreto (la clave del motor) para que el registro nunca lo escriba."""
    if valor and len(valor.strip()) >= 8:
        _SECRETOS.add(valor.strip())


def _limpiar(texto: str) -> str:
    """Una sola línea y sin claves de API."""
    linea = " ".join(str(texto).split())
    for secreto in sorted(_SECRETOS, key=len, reverse=True):
        linea = linea.replace(secreto, "***")
    linea = _CLAVES.sub("sk-ant-***", linea)
    return _OTRAS_CLAVES.sub("***", linea)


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
