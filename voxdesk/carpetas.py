"""Carpetas conocidas por nombre: Documentos, Descargas, Escritorio, Imágenes, Música, Vídeos y la
carpeta personal.

El usuario las nombra como quiera («documentos», «mis documentos», «Documents», «la carpeta de
descargas»): `clave_de` reconoce el nombre en español o en inglés, sin tildes ni mayúsculas. La
ruta sale del sistema, no del modelo:

- En Windows, de SHGetKnownFolderPath (por ctypes), que respeta las carpetas movidas a OneDrive o
  a otra unidad. Si falla, la carpeta personal más el nombre en inglés (Documents, Downloads...).
- En otros sistemas, la carpeta equivalente dentro de la carpeta personal.

Toda ruta que sale de aquí pasa después por la política de rutas (acciones.py): una carpeta
conocida fuera de las raíces permitidas o protegida no se ofrece ni se abre.
"""

from __future__ import annotations

import re
import sys
import unicodedata
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

# clave: (nombre visible, FOLDERID de Windows, nombre en inglés dentro de la carpeta personal,
#         nombres con los que el usuario la puede decir, ya normalizados).
CARPETAS: dict[str, tuple[str, str, str, tuple[str, ...]]] = {
    "documentos": ("Documentos", "FDD39AD0-238F-46AF-ADB4-6C85480369C7", "Documents",
                   ("documentos", "documents", "my documents")),
    "descargas": ("Descargas", "374DE290-123F-4565-9164-39C4925E467B", "Downloads",
                  ("descargas", "downloads")),
    "escritorio": ("Escritorio", "B4BFCC3A-DB2C-424C-B029-7FE99A87C641", "Desktop",
                   ("escritorio", "desktop")),
    "imagenes": ("Imágenes", "33E28130-4E1E-4676-835A-98395C3BC3BB", "Pictures",
                 ("imagenes", "pictures", "images")),
    "musica": ("Música", "4BD8D571-6D19-48D3-BE97-422220080E43", "Music",
               ("musica", "music")),
    "videos": ("Vídeos", "18989B1D-99B5-455B-841C-AB7C74E4DDFC", "Videos",
               ("videos", "video")),
    "personal": ("Carpeta personal", "5E6C858F-0E22-4760-9AFE-EA3317B67173", "",
                 ("carpeta personal", "personal", "carpeta de usuario", "usuario", "home",
                  "home folder", "user folder", "perfil de usuario")),
}

# Lo que se quita del principio al reconocer un nombre: «mis documentos», «la carpeta de
# descargas», «my documents»...
_PREFIJOS = re.compile(r"^(?:(?:abre|abrir)\s+)?(?:(?:la|el|las|los|the)\s+)?"
                       r"(?:(?:carpeta|folder)\s+(?:de\s+(?:mis\s+|mi\s+)?|del\s+)?)?"
                       r"(?:(?:mis|mi|my)\s+)?")

Resolver = Callable[[str], Path | None]


def _normalizar(texto: str) -> str:
    sin_tildes = "".join(c for c in unicodedata.normalize("NFKD", texto or "")
                         if not unicodedata.combining(c))
    limpio = re.sub(r"[^\w\s]", " ", sin_tildes.casefold().replace("_", " "))
    return " ".join(limpio.split())


def clave_de(texto: str) -> str | None:
    """La clave de la carpeta conocida que nombra `texto`, o None."""
    normal = _normalizar(texto)
    for candidato in dict.fromkeys((normal, _PREFIJOS.sub("", normal).strip())):
        for clave, (_, _, _, nombres) in CARPETAS.items():
            if candidato in nombres:
                return clave
    return None


def nombrada_en(nombre: str, texto: str) -> bool:
    """`texto` nombra la carpeta `nombre`; si es una conocida, vale cualquiera de sus nombres."""
    clave = clave_de(nombre)
    dicho = f" {_normalizar(texto)} "
    formas = (_normalizar(n) for n in (CARPETAS[clave][3] if clave else (nombre,)))
    return any(f" {forma} " in dicho for forma in formas if forma)


# ---------------------------------------------------------------- rutas

def _guid(texto: str):  # pragma: no cover — solo en Windows
    import ctypes

    class GUID(ctypes.Structure):
        _fields_ = [("Data1", ctypes.c_ulong), ("Data2", ctypes.c_ushort),
                    ("Data3", ctypes.c_ushort), ("Data4", ctypes.c_ubyte * 8)]

    valor = uuid.UUID(texto)
    guid = GUID()
    guid.Data1, guid.Data2, guid.Data3 = valor.fields[0], valor.fields[1], valor.fields[2]
    for i, byte in enumerate(valor.bytes[8:]):
        guid.Data4[i] = byte
    return guid


def sh_get_known_folder_path(folderid: str) -> str:  # pragma: no cover — solo en Windows
    """SHGetKnownFolderPath por ctypes. Lanza OSError si falla."""
    import ctypes
    from ctypes import wintypes

    guid = _guid(folderid)
    puntero = ctypes.c_void_p()
    funcion = ctypes.windll.shell32.SHGetKnownFolderPath
    funcion.argtypes = [ctypes.c_void_p, wintypes.DWORD, wintypes.HANDLE,
                        ctypes.POINTER(ctypes.c_void_p)]
    funcion.restype = ctypes.c_long
    resultado = funcion(ctypes.byref(guid), 0, None, ctypes.byref(puntero))
    try:
        if resultado != 0 or not puntero.value:
            raise OSError(f"SHGetKnownFolderPath devolvió {resultado:#x}")
        return ctypes.wstring_at(puntero.value)
    finally:
        if puntero.value:
            ctypes.windll.ole32.CoTaskMemFree(puntero)


def ruta_del_sistema(clave: str) -> Path | None:
    """La ruta de la carpeta conocida según el sistema (ver el docstring del módulo)."""
    _, folderid, en_ingles, _ = CARPETAS[clave]
    if sys.platform == "win32":
        try:
            return Path(sh_get_known_folder_path(folderid))
        except (OSError, AttributeError, ValueError):
            pass
    casa = Path.home()
    return casa / en_ingles if en_ingles else casa


@dataclass(frozen=True)
class CarpetaConocida:
    clave: str
    nombre: str
    ruta: Path


def carpetas_conocidas(resolver: Resolver | None = None) -> list[CarpetaConocida]:
    """Las carpetas conocidas con su ruta (sin validar: eso lo hace acciones.py)."""
    resolver = resolver or ruta_del_sistema
    carpetas = []
    for clave, (nombre, _, _, _) in CARPETAS.items():
        ruta = resolver(clave)
        if ruta is not None:
            carpetas.append(CarpetaConocida(clave, nombre, Path(ruta)))
    return carpetas
