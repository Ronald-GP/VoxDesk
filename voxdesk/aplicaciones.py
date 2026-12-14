"""Aplicaciones del menú Inicio (acciones listar_aplicaciones y abrir_aplicacion).

Solo hay dos orígenes, los dos del propio sistema:

- los accesos directos (.lnk) de las carpetas de programas del menú Inicio del usuario y del
  sistema (FOLDERID_Programs y FOLDERID_CommonPrograms), sin los de desinstalar;
- las aplicaciones de la Store, por `Get-StartApps` (un comando fijo de PowerShell): las que
  tienen un AppID de aplicación empaquetada (`Paquete_editor!App`).

Se abre el acceso directo o el AppID de la lista, nunca un programa por una ruta que diga el
modelo: un nombre con barras, con unidad o terminado en .exe se rechaza. La lista se lee una vez
por sesión (`Menu.aplicaciones`).

Este módulo no lanza nada ni llama a subprocess: acciones.py le pasa la función que consulta
Get-StartApps y lanza lo elegido.
"""

from __future__ import annotations

import difflib
import json
import os
import re
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from .buscar import normalizar_nombre

FOLDERID_PROGRAMAS = "A77F5D77-2E2B-44C3-A6A2-ABA601054A51"
FOLDERID_PROGRAMAS_COMUNES = "0139D44E-6AFE-49F2-8690-3DAFCAE6FFB8"
GET_START_APPS = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                  "Get-StartApps | ConvertTo-Json -Compress"]
# AppID de una aplicación empaquetada: familia del paquete, «!» e id de la aplicación.
APPID = re.compile(r"^[\w.\-]+_[a-z0-9]+![\w.\-]+$", re.IGNORECASE)
_DESINSTALAR = re.compile(r"\b(uninstall|desinstal\w*)\b", re.IGNORECASE)
MAXIMO_LISTADO = 40
PARECIDO_MINIMO = 0.6
_PROFUNDIDAD_MENU = 4

Consultar = Callable[[list[str]], str]


@dataclass(frozen=True)
class Aplicacion:
    nombre: str
    origen: str  # "acceso directo" o "Store"
    lanzador: str  # ruta del .lnk o AppID


def carpetas_del_menu_inicio() -> list[Path]:
    """Las carpetas de programas del menú Inicio del usuario y del sistema (vacía fuera de
    Windows)."""
    if sys.platform != "win32":
        return []
    from .carpetas import sh_get_known_folder_path

    carpetas = []
    for folderid, variable, relativa in (
        (FOLDERID_PROGRAMAS, "APPDATA", r"Microsoft\Windows\Start Menu\Programs"),
        (FOLDERID_PROGRAMAS_COMUNES, "ProgramData", r"Microsoft\Windows\Start Menu\Programs"),
    ):
        try:
            carpetas.append(Path(sh_get_known_folder_path(folderid)))
        except (OSError, AttributeError, ValueError):
            base = os.environ.get(variable)
            if base:
                carpetas.append(Path(base) / relativa)
    return carpetas


def leer_accesos_directos(carpetas: Sequence[Path]) -> list[Aplicacion]:
    """Los .lnk de las carpetas del menú Inicio (sin los de desinstalar)."""
    aplicaciones = []
    for carpeta in carpetas:
        carpeta = Path(carpeta)
        if not carpeta.is_dir():
            continue
        for raiz, subcarpetas, archivos in os.walk(carpeta):
            if len(Path(raiz).relative_to(carpeta).parts) >= _PROFUNDIDAD_MENU:
                subcarpetas[:] = []
            for archivo in sorted(archivos):
                if not archivo.lower().endswith(".lnk"):
                    continue
                nombre = archivo[:-4]
                if _DESINSTALAR.search(nombre):
                    continue
                aplicaciones.append(Aplicacion(nombre, "acceso directo",
                                               str(Path(raiz) / archivo)))
    return aplicaciones


def leer_apps_store(consultar: Consultar) -> list[Aplicacion]:
    """Las aplicaciones empaquetadas de Get-StartApps (AppID con «!»). Si el comando falla, ninguna."""
    try:
        salida = consultar(list(GET_START_APPS))
        datos = json.loads(salida) if salida.strip() else []
    except (OSError, ValueError):
        return []
    if isinstance(datos, dict):
        datos = [datos]
    aplicaciones = []
    for dato in datos if isinstance(datos, list) else []:
        if not isinstance(dato, dict):
            continue
        nombre, appid = str(dato.get("Name") or "").strip(), str(dato.get("AppID") or "").strip()
        if nombre and APPID.match(appid) and not _DESINSTALAR.search(nombre):
            aplicaciones.append(Aplicacion(nombre, "Store", appid))
    return aplicaciones


class Menu:
    """Las aplicaciones del menú Inicio de esta sesión (se leen la primera vez que hacen falta)."""

    def __init__(self, consultar: Consultar, carpetas: Callable[[], Sequence[Path]] | None = None):
        self._consultar = consultar
        self._carpetas = carpetas or carpetas_del_menu_inicio
        self._aplicaciones: list[Aplicacion] | None = None

    def aplicaciones(self) -> list[Aplicacion]:
        if self._aplicaciones is None:
            vistas: dict[str, Aplicacion] = {}
            for app in [*leer_accesos_directos(self._carpetas()),
                        *leer_apps_store(self._consultar)]:
                vistas.setdefault(normalizar_nombre(app.nombre), app)
            self._aplicaciones = sorted(vistas.values(), key=lambda a: a.nombre.casefold())
        return self._aplicaciones


def es_nombre_de_aplicacion(nombre: str) -> bool:
    """Un nombre, no una ruta ni un ejecutable."""
    texto = nombre.strip()
    return bool(texto) and not re.search(r"[\\/:]", texto) and not re.search(
        r"\.(exe|bat|cmd|com|ps1|vbs|lnk|msi|scr|appref-ms)$", texto, re.IGNORECASE)


def elegir(nombre: str, aplicaciones: Sequence[Aplicacion]) -> list[Aplicacion]:
    """Las aplicaciones que mejor coinciden con `nombre`: las de nombre exacto, si no las que
    empiezan por él, si no las que lo contienen y, si no, las parecidas (difflib)."""
    buscado = normalizar_nombre(nombre)
    if not buscado:
        return []
    por_nombre = {normalizar_nombre(a.nombre): a for a in aplicaciones}
    for prueba in (lambda n: n == buscado, lambda n: n.startswith(buscado),
                   lambda n: buscado in n.split() or f" {buscado}" in f" {n}"):
        encontradas = [a for n, a in por_nombre.items() if prueba(n)]
        if encontradas:
            return encontradas
    cercanos = difflib.get_close_matches(buscado, list(por_nombre), n=5, cutoff=PARECIDO_MINIMO)
    return [por_nombre[c] for c in cercanos]


def filtrar(nombre: str | None, aplicaciones: Sequence[Aplicacion]) -> list[Aplicacion]:
    """Para listar_aplicaciones: las que contienen el nombre o se le parecen (todas sin él)."""
    if not nombre or not normalizar_nombre(nombre):
        return list(aplicaciones)
    buscado = normalizar_nombre(nombre)
    contienen = [a for a in aplicaciones if buscado in normalizar_nombre(a.nombre)]
    if contienen:
        return contienen
    nombres = {normalizar_nombre(a.nombre): a for a in aplicaciones}
    return [nombres[c] for c in difflib.get_close_matches(buscado, list(nombres), n=10,
                                                         cutoff=PARECIDO_MINIMO)]
