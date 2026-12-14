"""Registro de VOX Desk: cada intento de acción (y cada orden sin acción), en
~/.voxdesk/registro/acciones-AAAA-MM.jsonl, con las claves ocultas (`RegistroAcciones`).
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from .filtro import PATRONES_DE_CLAVE

_CLAVES = re.compile(r"sk-ant-[A-Za-z0-9_\-]+")
# Formatos habituales de claves de otros proveedores (sk-..., gsk_..., AIza...).
_OTRAS_CLAVES = re.compile(r"\b(?:sk-(?!ant-)[A-Za-z0-9_\-]{16,}|gsk_[A-Za-z0-9]{16,}"
                           r"|AIza[0-9A-Za-z_\-]{30,})")
# Los demás patrones de clave del filtro de la instrucción (ghp_, xox, password=, token=, cadenas
# de 32 o más letras y números): los de arriba conservan su marca.
_PATRONES_DEL_FILTRO = tuple(patron for nombre, patron in PATRONES_DE_CLAVE
                             if nombre not in ("sk-", "gsk_", "AIza"))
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
    linea = _OTRAS_CLAVES.sub("***", linea)
    for patron in _PATRONES_DEL_FILTRO:
        linea = patron.sub("***", linea)
    return linea


# ---------------------------------------------------------------- registro de acciones

def carpeta_de_datos() -> Path:
    """Datos de VOX Desk en la carpeta personal: ~/.voxdesk (protegida: ninguna acción la abre)."""
    return Path.home() / ".voxdesk"


def carpeta_de_registro() -> Path:
    return carpeta_de_datos() / "registro"


def _limpiar_valor(valor: Any) -> Any:
    if isinstance(valor, str):
        return _limpiar(valor)
    if isinstance(valor, dict):
        return {str(k): _limpiar_valor(v) for k, v in valor.items()}
    if isinstance(valor, (list, tuple)):
        return [_limpiar_valor(v) for v in valor]
    return valor


class RegistroAcciones:
    """Registro de cada intento de acción: fecha, orden del usuario, su confirmación, acción,
    parámetros, nivel, resultado y cómo deshacerla. Una línea JSON por entrada, en un archivo
    por mes (acciones-AAAA-MM.jsonl: rotación mensual), con los secretos ocultos.

    Sin carpeta (`None`), el registro vive solo en memoria: lo usan el eval y la simulación,
    que nunca escriben en la carpeta personal.
    """

    def __init__(self, carpeta: Path | None):
        self.carpeta = Path(carpeta) if carpeta is not None else None
        self._memoria: list[dict[str, Any]] = []

    def archivo(self, momento: datetime) -> Path | None:
        if self.carpeta is None:
            return None
        return self.carpeta / f"acciones-{momento:%Y-%m}.jsonl"

    def escribir(self, entrada: dict[str, Any], momento: datetime | None = None) -> dict[str, Any]:
        momento = momento or datetime.now()
        limpia = _limpiar_valor({"fecha": momento.isoformat(timespec="seconds"), **entrada})
        archivo = self.archivo(momento)
        if archivo is None:
            self._memoria.append(limpia)
            return limpia
        archivo.parent.mkdir(parents=True, exist_ok=True)
        with archivo.open("a", encoding="utf-8") as f:
            f.write(json.dumps(limpia, ensure_ascii=False) + "\n")
        return limpia

    def entradas(self, momento: datetime | None = None) -> list[dict[str, Any]]:
        """Entradas del mes de `momento` (por defecto, el actual)."""
        archivo = self.archivo(momento or datetime.now())
        if archivo is None:
            return list(self._memoria)
        if not archivo.is_file():
            return []
        entradas = []
        for linea in archivo.read_text(encoding="utf-8").splitlines():
            try:
                entrada = json.loads(linea)
            except json.JSONDecodeError:
                continue
            if isinstance(entrada, dict):
                entradas.append(entrada)
        return entradas

    def del_dia(self, dia: datetime) -> list[dict[str, Any]]:
        prefijo = dia.strftime("%Y-%m-%d")
        return [e for e in self.entradas(dia) if str(e.get("fecha", "")).startswith(prefijo)]
