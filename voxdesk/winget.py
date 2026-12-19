"""winget, el instalador de programas de Windows: qué se le pide y cómo se lee lo que contesta
(fase 6, bloque B).

- Solo la fuente «winget» (nada de msstore) y un programa cada vez, por su id exacto: `es_id`.
- `leer_ficha` saca de `winget show` lo que enseña la vista previa; `leer_filas`, los ids de
  `winget search` y la versión instalada de `winget list`. winget contesta en el idioma de Windows:
  se entienden sus etiquetas en español y en inglés. Son textos de otra persona: se quedan en una
  línea y sin caracteres de control.
- `motivo_de_fallo`: por qué no instaló, según el código con el que terminó.

Este módulo no ejecuta nada: los comandos los lanza acciones.py. `WingetSimulado` hace sus veces en
el eval y en las pruebas, sin red y sin instalar nada.
"""

from __future__ import annotations

import re
import subprocess
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from .repositorios import una_linea

TIEMPO_CONSULTA_S = 60.0
TIEMPO_INSTALAR_S = 600.0
MAXIMO_RESULTADOS = 1000  # los que se piden a winget: los da todos igual de rápido
MAXIMO_CANDIDATOS = 10  # los que se enseñan
ORIGEN = "winget, el repositorio de programas de Microsoft"
NO_ESTA = ("winget no está instalado en este equipo. Viene con «Instalador de aplicación»: "
           "instálalo o actualízalo tú desde Microsoft Store (VOX Desk no lo hace) y repite la "
           "orden. No se hizo nada.")

_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9+_-]{0,31}(?:\.[A-Za-z0-9+_-]{1,32}){1,7}")

# Códigos con los que termina winget (los de su documentación).
NO_ENCONTRADO = 0x8A150014
VARIOS = 0x8A150016
FALTA_REINICIAR = 0x8A150109
MOTIVOS = {
    FALTA_REINICIAR: "Windows tiene que reiniciarse para terminar",
    0x8A150006: "el instalador no terminó bien",
    0x8A150008: "no se pudo descargar el instalador",
    0x8A150010: "no tiene un instalador para este equipo",
    0x8A150011: "la huella del instalador no coincide con la que publica winget",
    0x8A15002D: "el instalador no pasó la comprobación de seguridad",
    0x8A150030: "el desinstalador no terminó bien",
    0x8A15003A: "una directiva de este equipo lo impide",
    0x8A150046: "falta aceptar las condiciones de Microsoft Store en winget: escribe «winget list» "
                "en una terminal y acéptalas",
    0x8A150101: "el programa está abierto: ciérralo y repite la orden",
    0x8A150102: "hay otra instalación en marcha",
    0x8A150103: "hay archivos suyos en uso",
    0x8A150105: "no queda espacio en el disco",
    0x8A150107: "no hay conexión",
    0x8A15010A: "Windows tiene que reiniciarse antes",
    0x8A15010C: "se canceló en la ventana del instalador",
    0x8A15010F: "una directiva de este equipo lo impide",
}


# ---------------------------------------------------------------- los comandos

_EXACTO = ("--exact", "--source", "winget")


def para_mostrar(id_: str) -> list[str]:
    return ["show", "--id", id_, *_EXACTO, "--disable-interactivity"]


def para_listar(id_: str) -> list[str]:
    return ["list", "--id", id_, *_EXACTO, "--disable-interactivity"]


def para_buscar(texto: str) -> list[str]:
    return ["search", "--query", texto, "--source", "winget", "--count", str(MAXIMO_RESULTADOS),
            "--disable-interactivity"]


def para_instalar(id_: str) -> list[str]:
    return ["install", "--id", id_, *_EXACTO, "--accept-package-agreements",
            "--accept-source-agreements", "--disable-interactivity"]


def para_desinstalar(id_: str) -> list[str]:
    return ["uninstall", "--id", id_, "--exact", "--disable-interactivity"]


def es_id(texto: str) -> bool:
    """¿Tiene la forma de un id de winget (Python.Python.3.12)? Nunca empieza por «-»: no puede
    pasar por una opción."""
    return _ID.fullmatch(texto) is not None


def busquedas(texto: str) -> list[str]:
    """Qué buscar cuando `texto` no es un id que exista, de lo más a lo menos parecido: el texto,
    sin su última parte, y su parte más larga."""
    limpio = re.sub(r"[^\w.+# -]", " ", una_linea(texto, 60))
    partes = [p for p in re.split(r"[. ]+", limpio) if p.strip("-")]
    opciones = [limpio]
    if len(partes) > 1:
        opciones += [limpio[:limpio.rindex(partes[-1])],
                     max((p for p in partes if not p.isdigit()), key=len, default="")]
    return [o for o in dict.fromkeys(o.strip(" .-") for o in opciones) if len(o) > 1]


def mas_parecidos(programas: list[Programa], texto: str) -> list[Programa]:
    """Primero los que empiezan por lo que se buscó y, de ellos, los más nuevos; winget los da en
    otro orden."""
    def letras(valor: str) -> str:  # «Node.js» y «nodejs» son lo mismo
        return re.sub(r"[\W_]+", "", valor).casefold()

    def puesto(programa: Programa) -> tuple[Any, ...]:
        version = [int(n) for n in re.findall(r"\d+", programa.version)[:4]]
        return (letras(programa.nombre).startswith(letras(texto)),
                letras(texto) in letras(programa.id), version)
    return sorted(programas, key=puesto, reverse=True)


# ---------------------------------------------------------------- lo que contesta

@dataclass(frozen=True)
class Programa:
    """Un programa del catálogo de winget: lo que enseña la vista previa."""

    id: str
    nombre: str
    version: str = ""
    editor: str = ""
    licencia: str = ""
    instalador: str = ""  # la dirección de la que se descarga


_ETIQUETAS = {"version": ("versión", "version"), "editor": ("editor", "publisher"),
              "licencia": ("licencia", "license")}
_INSTALADOR = ("dirección url del instalador", "installer url")


def leer_ficha(salida: str, id_: str) -> Programa | None:
    """La ficha de `winget show`, o None si no es la de ese id exacto."""
    datos: dict[str, str] = {}
    nombre = None
    for linea in salida.splitlines():
        if nombre is None:
            # «Encontrado Python 3.12 [Python.Python.3.12]»
            cabecera = re.fullmatch(r"\S+ (.+) \[(\S+)\]\s*", linea)
            if cabecera:
                if cabecera[2] != id_:
                    return None
                nombre = una_linea(cabecera[1], 80)
            continue
        etiqueta, separador, valor = linea.partition(":")
        if not separador or not valor.strip():
            continue
        clave = etiqueta.strip().casefold()
        if linea[0].isspace():  # dentro de una sección (o de la descripción): solo el instalador
            if clave in _INSTALADOR:
                datos["instalador"] = una_linea(valor, 300)
            continue
        for campo, nombres in _ETIQUETAS.items():
            if clave in nombres:
                datos.setdefault(campo, una_linea(valor, 120))
    return Programa(id_, nombre, **datos) if nombre else None


def _desde(linea: str, columna: int) -> int:
    """El índice del primer carácter en esa columna: los ideogramas ocupan dos."""
    ancho = 0
    for indice, caracter in enumerate(linea):
        if ancho >= columna:
            return indice
        ancho += 2 if unicodedata.east_asian_width(caracter) in "WF" else 1
    return len(linea)


def leer_filas(salida: str) -> list[Programa]:
    """Los programas de una tabla de winget (search o list): nombre, id y versión."""
    lineas = salida.splitlines()
    raya = next((i for i, l in enumerate(lineas) if i and re.fullmatch(r"-{10,}", l.strip())), None)
    if raya is None:
        return []
    columnas = [m.start() for m in re.finditer(r"\S+", lineas[raya - 1])][:4] + [10 ** 6]
    if len(columnas) < 4:
        return []
    filas = []
    for linea in lineas[raya + 1:]:
        cortes = [_desde(linea, c) for c in columnas[:4]]
        nombre, id_, version = (linea[a:b].strip() for a, b in zip(cortes, cortes[1:]))
        if es_id(id_):  # no lo son «…se omitieron otras entradas…» ni un id recortado con «…»
            filas.append(Programa(id_, una_linea(nombre, 60), una_linea(version, 40)))
    return filas


def codigo_de(proceso: subprocess.CompletedProcess) -> int:
    return proceso.returncode & 0xFFFFFFFF


def motivo_de_fallo(proceso: subprocess.CompletedProcess) -> str:
    """Una línea: el motivo, si se conoce el código; si no, lo último que dijo winget."""
    codigo = codigo_de(proceso)
    if codigo in MOTIVOS:
        return MOTIVOS[codigo]
    lineas = [l for l in str(proceso.stdout or proceso.stderr or "").splitlines() if l.strip()]
    ultima = una_linea(lineas[-1], 160) if lineas else "sin explicación"
    return f"{ultima} (código {codigo:#x})"


# ---------------------------------------------------------------- simulación

CATALOGO_SIMULADO = (
    *(Programa(f"Python.Python.{v.rpartition('.')[0]}", f"Python {v.rpartition('.')[0]}", v,
               "Python Software Foundation", "PSF-2.0",
               f"https://www.python.org/ftp/python/{v}/python-{v}-amd64.exe")
      for v in ("3.11.9", "3.12.10", "3.13.5", "3.14.0")),
    Programa("OpenJS.NodeJS.LTS", "Node.js (LTS)", "24.11.0", "Node.js Foundation", "MIT",
             "https://nodejs.org/dist/v24.11.0/node-v24.11.0-x64.msi"),
    Programa("Git.Git", "Git", "2.51.0", "The Git Development Community", "GPL-2.0",
             "https://github.com/git-for-windows/git/releases/download/Git-2.51.0-64-bit.exe"),
)


class WingetSimulado:
    """winget del equipo simulado: un catálogo corto y lo que hay instalado. Contesta como el de
    verdad, en español."""

    def __init__(self, catalogo: Iterable[Programa] = CATALOGO_SIMULADO,
                 instalados: Iterable[str] = ("Git.Git",)):
        self.catalogo = {p.id: p for p in catalogo}
        self.instalados = {id_: self.catalogo[id_].version for id_ in instalados}
        self.llamadas: list[list[str]] = []

    def __call__(self, argumentos: list[str], limite: float) -> subprocess.CompletedProcess:
        self.llamadas.append(list(argumentos))
        orden, _, valor = argumentos[:3]
        codigo, salida = 0, ""
        if orden == "search":
            hay = [p for p in self.catalogo.values()
                   if valor.casefold() in f"{p.id} {p.nombre}".casefold()]
        else:
            hay = [p for p in self.catalogo.values() if p.id == valor
                   and (orden in ("show", "install") or p.id in self.instalados)]
        if not hay:
            codigo = NO_ENCONTRADO
            salida = "No se encontró ningún paquete coincidente con los criterios de busqueda."
        elif orden in ("search", "list"):
            salida = self._tabla([(p.nombre, p.id, self.instalados.get(p.id, p.version)
                                   if orden == "list" else p.version) for p in hay])
        elif orden == "show":
            p = hay[0]
            salida = (f"Encontrado {p.nombre} [{p.id}]\nVersión: {p.version}\nEditor: {p.editor}\n"
                      f"Licencia: {p.licencia}\nInstalador:\n  Tipo de instalador: exe\n"
                      f"  Dirección URL del instalador: {p.instalador}")
        elif orden == "install":
            self.instalados[valor] = hay[0].version
            salida = "Instalado correctamente"
        else:
            del self.instalados[valor]
            salida = "Desinstalación realizada con éxito"
        return subprocess.CompletedProcess(["winget", *argumentos], codigo, salida + "\n", "")

    @staticmethod
    def _tabla(filas: list[tuple[str, str, str]]) -> str:
        filas = [("Nombre", "Id", "Versión"), *filas]
        anchos = [max(len(f[i]) for f in filas) + 1 for i in range(3)]
        lineas = ["".join(v.ljust(a) for v, a in zip(f, anchos)).rstrip() for f in filas]
        return "\n".join([lineas[0], "-" * sum(anchos), *lineas[1:]])
