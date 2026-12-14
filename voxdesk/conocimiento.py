"""Carga la base de conocimiento: los favoritos de proyectos.md (o proyectos.local.md)."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

# Favoritos: proyectos.md (versionado) solo trae ejemplos genéricos; los de cada equipo van en
# proyectos.local.md, que git ignora. Si existe, se usa en lugar de proyectos.md.
PROYECTOS = "proyectos.md"
PROYECTOS_LOCAL = "proyectos.local.md"

_CAMPO = re.compile(r"^-\s+\*\*(?P<clave>[^*]+?):\*\*\s*(?P<valor>.*)$")
_ENTRE_BACKTICKS = re.compile(r"`([^`]*)`")


@dataclass(frozen=True)
class Proyecto:
    nombre: str
    alias: tuple[str, ...]
    ruta: str
    descripcion: str = ""
    archivo_principal: str = ""
    notas: str = ""


@dataclass(frozen=True)
class Rutina:
    nombre: str
    alias: tuple[str, ...]
    pasos: str = ""


@dataclass
class Conocimiento:
    proyectos: list[Proyecto] = field(default_factory=list)
    rutinas: list[Rutina] = field(default_factory=list)


def normalizar(texto: str) -> str:
    """Minúsculas, sin tildes y con espacios simples, para comparar nombres dictados."""
    sin_tildes = "".join(
        c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c)
    )
    return " ".join(sin_tildes.lower().split())


def _valor_literal(valor: str) -> str:
    """Devuelve el texto entre backticks si lo hay (ignora notas como '← COMPLETAR')."""
    coincidencia = _ENTRE_BACKTICKS.search(valor)
    return (coincidencia.group(1) if coincidencia else valor).strip()


def _lista_alias(valor: str) -> tuple[str, ...]:
    return tuple(a.strip() for a in valor.split(",") if a.strip())


def _es_plantilla(nombre: str, ruta: str) -> bool:
    return "plantilla" in normalizar(nombre) or not ruta or ruta.endswith("...")


def _notas(campos: dict[str, str]) -> str:
    """El campo "Notas para ...": "Notas para el asistente de código" o cualquier otra etiqueta
    que empiece igual (así un proyectos.local.md escrito con otra etiqueta no pierde sus notas)."""
    return next((valor for clave, valor in campos.items() if clave.startswith("notas para")), "")


def parsear_proyectos(texto: str) -> Conocimiento:
    """Lee el formato de proyectos.md: secciones '## Proyectos' y '## Rutinas' con entradas '###'."""
    conocimiento = Conocimiento()
    seccion = ""
    entradas: list[tuple[str, str, dict[str, str]]] = []
    actual: tuple[str, str, dict[str, str]] | None = None

    for linea in texto.splitlines():
        linea = linea.strip()
        if linea.startswith("## "):
            seccion = normalizar(linea[3:])
            actual = None
        elif linea.startswith("### "):
            actual = (seccion, linea[4:].strip(), {})
            entradas.append(actual)
        elif actual is not None:
            campo = _CAMPO.match(linea)
            if campo:
                actual[2][normalizar(campo.group("clave"))] = campo.group("valor").strip()

    for seccion, nombre, campos in entradas:
        if seccion == "proyectos":
            ruta = _valor_literal(campos.get("ruta", ""))
            if _es_plantilla(nombre, ruta):
                continue
            conocimiento.proyectos.append(
                Proyecto(
                    nombre=nombre,
                    alias=_lista_alias(campos.get("alias", "")),
                    ruta=ruta,
                    descripcion=campos.get("descripcion", ""),
                    archivo_principal=_valor_literal(campos.get("archivo principal", "")),
                    notas=_notas(campos),
                )
            )
        elif seccion == "rutinas":
            conocimiento.rutinas.append(
                Rutina(
                    nombre=nombre,
                    alias=_lista_alias(campos.get("alias", "")),
                    pasos=campos.get("pasos", ""),
                )
            )
    return conocimiento


def archivo_de_proyectos(carpeta: Path) -> Path:
    """proyectos.local.md de la carpeta si existe (favoritos de este equipo, fuera de git); si
    no, proyectos.md (favoritos de ejemplo)."""
    carpeta = Path(carpeta)
    local = carpeta / PROYECTOS_LOCAL
    return local if local.is_file() else carpeta / PROYECTOS


def cargar_proyectos(ruta_md: Path) -> Conocimiento:
    return parsear_proyectos(Path(ruta_md).read_text(encoding="utf-8"))


def leer_texto(ruta: Path) -> str | None:
    """Contenido de un archivo de texto, o None si no existe."""
    ruta = Path(ruta)
    return ruta.read_text(encoding="utf-8") if ruta.is_file() else None


def resolver(texto: str, proyectos: list[Proyecto]) -> list[Proyecto]:
    """Proyectos cuyo nombre o alias coincide con el texto.

    Primero busca coincidencia exacta (sin mayúsculas ni tildes); si no hay, busca nombres o
    alias que aparezcan como palabras dentro del texto ("abre el proyecto de mi web").
    """
    buscado = normalizar(texto)
    exactos = [
        p for p in proyectos
        if buscado in {normalizar(p.nombre), *(normalizar(a) for a in p.alias)}
    ]
    if exactos:
        return exactos

    contenidos = []
    for p in proyectos:
        for nombre in (p.nombre, *p.alias):
            patron = r"\b" + re.escape(normalizar(nombre)) + r"\b"
            if re.search(patron, buscado):
                contenidos.append(p)
                break
    return contenidos
