"""Utilidades de la base de conocimiento: leer PROMPT.md y comparar nombres dictados.

Desde la fase 3 de la V4 no hay favoritos: el destino de una orden es una ruta del usuario, una
carpeta conocida (carpetas.py) o un resultado de la acción buscar (buscar.py).
"""

from __future__ import annotations

import unicodedata
from pathlib import Path


def normalizar(texto: str) -> str:
    """Minúsculas, sin tildes y con espacios simples, para comparar nombres dictados."""
    sin_tildes = "".join(
        c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c)
    )
    return " ".join(sin_tildes.lower().split())


def leer_texto(ruta: Path) -> str | None:
    """Contenido de un archivo de texto, o None si no existe."""
    ruta = Path(ruta)
    return ruta.read_text(encoding="utf-8") if ruta.is_file() else None
