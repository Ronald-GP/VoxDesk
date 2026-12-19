"""Registro de VOX Desk: cada intento de acción (y cada orden sin acción), en
~/.voxdesk/registro/acciones-AAAA-MM.jsonl, con las claves ocultas (`RegistroAcciones`); lo que
crea VOX Desk, en ~/.voxdesk/creados.jsonl (`RegistroCreados`), y los programas que instala, en
~/.voxdesk/instalados.jsonl (`RegistroInstalados`).
"""

from __future__ import annotations

import json
import os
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
# El usuario y la contraseña de una dirección (https://usuario:contraseña@servidor/...).
_EN_LA_DIRECCION = re.compile(r"(?<=://)[^/\s@]+(?=@)")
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
    linea = _EN_LA_DIRECCION.sub("***", linea)
    for patron in _PATRONES_DEL_FILTRO:
        linea = patron.sub("***", linea)
    return linea


# ---------------------------------------------------------------- registro de acciones

def carpeta_de_datos() -> Path:
    """Datos de VOX Desk en la carpeta personal: ~/.voxdesk (protegida: ninguna acción la abre)."""
    return Path.home() / ".voxdesk"


def carpeta_de_registro() -> Path:
    return carpeta_de_datos() / "registro"


def carpeta_de_respaldos() -> Path:
    """Copias de seguridad de editar_texto (fase 5): ~/.voxdesk/respaldos/<fecha>/<ruta>."""
    return carpeta_de_datos() / "respaldos"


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


def primera_linea(texto: str) -> str:
    return next((l.strip() for l in texto.splitlines() if l.strip()), "(sin respuesta)")


def anotar_sin_accion(acciones: Any, respuesta: str) -> None:
    """Cada acción ya quedó en el registro (la puerta de ejecución); una orden sin acciones queda
    como "sin acción". La llama la consola o la interfaz con el historial de la orden vacío."""
    if acciones.registro is not None:
        acciones.registro.escribir({
            "orden": acciones.puerta.orden, "confirmacion": acciones.puerta.confirmacion,
            "accion": "sin acción", "parametros": {}, "nivel": None,
            "resultado": primera_linea(respuesta), "deshacer": "",
        })


# ---------------------------------------------------------------- lo que crea VOX Desk

def archivo_de_creados() -> Path:
    return carpeta_de_datos() / "creados.jsonl"


def _clave_de_ruta(ruta: str | Path) -> str:
    return os.path.normcase(os.path.normpath(str(ruta)))


class _RegistroDeEventos:
    """Una línea JSON por evento, con su fecha. Sin archivo (`None`), solo en memoria: lo usan el
    eval y la simulación."""

    def __init__(self, archivo: Path | None):
        self.archivo = Path(archivo) if archivo is not None else None
        self._memoria: list[dict[str, Any]] = []

    def _escribir(self, evento: str, datos: dict[str, Any]) -> dict[str, Any]:
        entrada = {"fecha": datetime.now().isoformat(timespec="seconds"), "evento": evento, **datos}
        if self.archivo is None:
            self._memoria.append(entrada)
            return entrada
        self.archivo.parent.mkdir(parents=True, exist_ok=True)
        with self.archivo.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entrada, ensure_ascii=False) + "\n")
        return entrada

    def entradas(self) -> list[dict[str, Any]]:
        if self.archivo is None:
            return list(self._memoria)
        if not self.archivo.is_file():
            return []
        entradas = []
        for linea in self.archivo.read_text(encoding="utf-8").splitlines():
            try:
                entrada = json.loads(linea)
            except json.JSONDecodeError:
                continue
            if isinstance(entrada, dict):
                entradas.append(entrada)
        return entradas


class RegistroCreados(_RegistroDeEventos):
    """Lo que crea VOX Desk (crear_carpeta, crear_archivo_texto, copiar, clonar_repositorio e
    instalar_paquetes): ruta, hash (sha256; el commit de un repositorio o la marca de una carpeta
    de paquetes) y fecha, en ~/.voxdesk/creados.jsonl. Es la base de la regla de borrado de la
    fase 5: solo se podrá enviar a la Papelera lo que VOX Desk creó y no cambió.

    Eventos: «creado»; «movido» (renombrar, mover u ordenar algo que VOX Desk creó: la ruta nueva
    y `ruta_anterior`); «deshecho» (deshacer lo borró); «papelera» (fase 5: se envió a la
    Papelera de reciclaje).
    """

    def anotar(self, evento: str, ruta: Path, tipo: str, hash_: str, accion: str,
               ruta_anterior: Path | None = None) -> dict[str, Any]:
        entrada: dict[str, Any] = {"ruta": Path(ruta).as_posix(), "tipo": tipo, "hash": hash_,
                                   "accion": accion}
        if ruta_anterior is not None:
            entrada["ruta_anterior"] = Path(ruta_anterior).as_posix()
        return self._escribir(evento, entrada)

    def vigentes(self) -> dict[str, dict[str, Any]]:
        """Lo creado por VOX Desk que sigue donde lo dejó: {ruta normalizada: última entrada}."""
        vigentes: dict[str, dict[str, Any]] = {}
        for entrada in self.entradas():
            clave = _clave_de_ruta(entrada.get("ruta", ""))
            evento = entrada.get("evento")
            if evento == "creado":
                vigentes[clave] = entrada
            elif evento == "movido":
                anterior = vigentes.pop(_clave_de_ruta(entrada.get("ruta_anterior", "")), None)
                if anterior is not None:
                    vigentes[clave] = {**anterior, **entrada}
            elif evento in ("deshecho", "papelera"):
                vigentes.pop(clave, None)
        return vigentes

    def creado(self, ruta: Path) -> dict[str, Any] | None:
        return self.vigentes().get(_clave_de_ruta(ruta))

    def movido(self, antes: Path, despues: Path, accion: str) -> None:
        """Si `antes` es algo que creó VOX Desk, anota que ahora está en `despues`."""
        entrada = self.creado(antes)
        if entrada is not None:
            self.anotar("movido", despues, entrada.get("tipo", ""), entrada.get("hash", ""),
                        accion, ruta_anterior=antes)


def archivo_de_instalados() -> Path:
    return carpeta_de_datos() / "instalados.jsonl"


class RegistroInstalados(_RegistroDeEventos):
    """Los programas que instala VOX Desk con winget (fase 6): id, nombre, versión y fecha, en
    ~/.voxdesk/instalados.jsonl. Son los únicos que desinstala. Eventos: «instalado» y
    «desinstalado»."""

    def anotar(self, evento: str, id_: str, nombre: str, version: str) -> dict[str, Any]:
        return self._escribir(evento, {"id": id_, "nombre": nombre, "version": version})

    def vigentes(self) -> dict[str, dict[str, Any]]:
        """Los que instaló y no ha desinstalado: {id: última entrada}."""
        vigentes: dict[str, dict[str, Any]] = {}
        for entrada in self.entradas():
            id_ = str(entrada.get("id", ""))
            if entrada.get("evento") == "instalado":
                vigentes[id_] = {"fecha": "", "nombre": id_, "version": "", **entrada, "id": id_}
            else:
                vigentes.pop(id_, None)
        return vigentes
