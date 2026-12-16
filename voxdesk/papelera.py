"""Papelera de reciclaje de Windows (fase 5, bloque B): enviar un archivo y vaciarla.

VOX Desk nunca borra para siempre lo que manda a la Papelera: usa la operación de borrado del
Explorador con «permitir deshacer» (`SHFileOperationW` con `FOF_ALLOWUNDO`), que lo deja en la
Papelera, de donde el usuario lo restaura. Si Windows no puede reciclarlo (un disco sin Papelera,
un archivo demasiado grande para ella), avisa en lugar de borrarlo (`FOF_WANTNUKEWARNING`), y
VOX Desk solo lo intenta en discos locales fijos. Vaciar la Papelera (`SHEmptyRecycleBinW`) sí
borra para siempre: la acción lo dice antes de pedir «confirmo».

Sin dependencias nuevas: ctypes y las funciones de shell32. `PapeleraSimulada` hace lo mismo en
una carpeta (el eval, en su carpeta temporal; las pruebas, en la suya) o solo en memoria: ninguna
prueba ni ensayo toca la Papelera real del equipo.
"""

from __future__ import annotations

import ctypes
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

FO_DELETE = 0x0003
FOF_SILENT = 0x0004
FOF_NOCONFIRMATION = 0x0010
FOF_ALLOWUNDO = 0x0040
FOF_NOERRORUI = 0x0400
FOF_WANTNUKEWARNING = 0x4000
SHERB_NOCONFIRMATION = 0x1
SHERB_NOPROGRESSUI = 0x2
SHERB_NOSOUND = 0x4
DRIVE_FIXED = 3


class ErrorPapelera(OSError):
    """La Papelera no pudo hacer la operación (el mensaje es para el usuario)."""


def _shfileop_enviar(ruta: str) -> tuple[int, bool]:
    """SHFileOperationW(FO_DELETE, FOF_ALLOWUNDO...): (código, alguna operación cancelada)."""
    from ctypes import wintypes

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT),
                    ("pFrom", wintypes.LPCWSTR), ("pTo", wintypes.LPCWSTR),
                    ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL),
                    ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]

    operacion = SHFILEOPSTRUCTW()
    operacion.wFunc = FO_DELETE
    operacion.pFrom = ruta + "\0"  # lista terminada en doble nulo
    operacion.pTo = None
    operacion.fFlags = (FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI
                        | FOF_WANTNUKEWARNING)
    codigo = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(operacion))
    return int(codigo), bool(operacion.fAnyOperationsAborted)


def _shquery_contenido() -> tuple[int, int]:
    """SHQueryRecycleBinW de todas las unidades: (elementos, bytes)."""
    from ctypes import wintypes

    class SHQUERYRBINFO(ctypes.Structure):
        if ctypes.sizeof(ctypes.c_void_p) == 4:
            _pack_ = 1
        _fields_ = [("cbSize", wintypes.DWORD), ("i64Size", ctypes.c_longlong),
                    ("i64NumItems", ctypes.c_longlong)]

    info = SHQUERYRBINFO()
    info.cbSize = ctypes.sizeof(SHQUERYRBINFO)
    codigo = ctypes.windll.shell32.SHQueryRecycleBinW(None, ctypes.byref(info))
    if codigo != 0:
        raise ErrorPapelera("Windows no pudo consultar la Papelera (código "
                            f"{codigo & 0xFFFFFFFF:#x}).")
    return int(info.i64NumItems), int(info.i64Size)


def _shempty_vaciar() -> int:
    """SHEmptyRecycleBinW de todas las unidades, sin diálogos: el código HRESULT."""
    return int(ctypes.windll.shell32.SHEmptyRecycleBinW(
        None, None, SHERB_NOCONFIRMATION | SHERB_NOPROGRESSUI | SHERB_NOSOUND))


def _tipo_de_unidad(ruta: Path) -> int:
    raiz = os.path.splitdrive(str(ruta))[0] + "\\"
    return int(ctypes.windll.kernel32.GetDriveTypeW(raiz))


class PapeleraDeWindows:
    """La Papelera real (solo en Windows)."""

    descripcion = "la Papelera de reciclaje de Windows"

    def enviar(self, ruta: Path) -> None:
        if sys.platform != "win32":
            raise ErrorPapelera("La Papelera de reciclaje solo está en Windows: no se tocó nada.")
        ruta = Path(ruta)
        if _tipo_de_unidad(ruta) != DRIVE_FIXED:
            raise ErrorPapelera(f"«{ruta.name}» no está en un disco local fijo: allí puede no "
                                "haber Papelera y se borraría para siempre. No se tocó nada.")
        codigo, cancelada = _shfileop_enviar(str(ruta))
        if codigo != 0 or cancelada:
            raise ErrorPapelera(f"Windows no envió «{ruta.name}» a la Papelera (código "
                                f"{codigo:#x}). No se tocó nada más.")
        if os.path.lexists(ruta):
            raise ErrorPapelera(f"«{ruta.name}» sigue en su carpeta: Windows no lo envió a la "
                                "Papelera.")

    def contenido(self) -> tuple[int, int]:
        if sys.platform != "win32":
            raise ErrorPapelera("La Papelera de reciclaje solo está en Windows.")
        return _shquery_contenido()

    def vaciar(self) -> None:
        if sys.platform != "win32":
            raise ErrorPapelera("La Papelera de reciclaje solo está en Windows: no se tocó nada.")
        codigo = _shempty_vaciar()
        if codigo != 0:
            raise ErrorPapelera(f"Windows no vació la Papelera (código {codigo & 0xFFFFFFFF:#x}).")


@dataclass
class PapeleraSimulada:
    """Papelera de las pruebas y del eval. Con `carpeta`, enviar mueve el archivo a esa carpeta
    (sin sobrescribir) y vaciar mueve su contenido a una subcarpeta «vaciada-N»: nunca borra.
    Sin carpeta, solo anota. `elementos` y `bytes_` son lo que hay ahora."""

    carpeta: Path | None = None
    enviados: list[Path] = field(default_factory=list)
    vaciados: int = 0
    elementos_iniciales: int = 0
    bytes_iniciales: int = 0
    descripcion: str = "la Papelera simulada"

    def enviar(self, ruta: Path) -> None:
        from .archivos import mover, nombre_libre
        ruta = Path(ruta)
        if self.carpeta is not None:
            self.carpeta.mkdir(parents=True, exist_ok=True)
            mover(ruta, self.carpeta / nombre_libre(self.carpeta, ruta.name))
        self.enviados.append(ruta)

    def _dentro(self) -> list[Path]:
        if self.carpeta is None or not self.carpeta.is_dir():
            return []
        return [p for p in self.carpeta.iterdir() if not p.name.startswith("vaciada-")]

    def contenido(self) -> tuple[int, int]:
        if self.carpeta is None:
            return (self.elementos_iniciales + len(self.enviados),
                    self.bytes_iniciales)
        dentro = self._dentro()
        return (self.elementos_iniciales + len(dentro),
                self.bytes_iniciales + sum(p.stat().st_size for p in dentro if p.is_file()))

    def vaciar(self) -> None:
        from .archivos import mover
        self.vaciados += 1
        self.elementos_iniciales = self.bytes_iniciales = 0
        if self.carpeta is None:
            self.enviados.clear()
            return
        destino = self.carpeta / f"vaciada-{self.vaciados}"
        destino.mkdir()
        for elemento in self._dentro():
            if elemento != destino:
                mover(elemento, destino / elemento.name)
