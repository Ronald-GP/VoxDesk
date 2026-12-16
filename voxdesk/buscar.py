"""Búsqueda de carpetas y archivos por nombre dentro de las raíces permitidas (acción buscar).

- Recorre por niveles (primero lo que está más arriba) hasta `profundidad` niveles por debajo de
  cada carpeta de partida, durante como mucho `tiempo_maximo` segundos.
- Nunca entra en las carpetas protegidas de la política de rutas ni en las pesadas (`PESADAS`:
  .git, node_modules, .venv, __pycache__, $Recycle.Bin, AppData), ni en las zonas protegidas, ni
  en las carpetas que empiezan por punto directamente en una raíz permitida (~/.claude, ~/.cache...;
  dentro de un proyecto, .vscode o .github sí), ni sigue enlaces simbólicos o uniones. Tampoco
  lista archivos protegidos (.env, claves...) ni los que empiezan por punto en una raíz.
- No descarga nada de la nube: solo lee el listado de cada carpeta (nunca abre un archivo) y no
  entra en las carpetas que están solo en la nube (OneDrive las descargaría al listarlas); los
  archivos que están solo en la nube se listan, marcados.
- Ordena los resultados así: nombre exacto, empieza por, contiene y parecido (difflib), y devuelve
  como mucho `MAXIMO_RESULTADOS`. El nombre se compara sin tildes, sin mayúsculas y con «-», «_» y
  «.» como espacios; en los archivos, con y sin la extensión.
- Coincidencia exacta (fase 5, A4): si hay alguna, los parecidos no se ofrecen; y si el nombre
  buscado lleva extensión y solo un resultado tiene exactamente ese nombre, se devuelve solo ese
  (`Busqueda.exacta`): «notas.txt» ya no trae robots.txt ni license.txt.

Este módulo no conoce las raíces ni la configuración: acciones.py le pasa las carpetas de partida
ya validadas por la política de rutas.
"""

from __future__ import annotations

import difflib
import os
import re
import stat
import time
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .politica import PROTEGIDAS, archivo_protegido, es_raiz, zona_protegida

PESADAS = (".git", "node_modules", ".venv", "__pycache__", "$Recycle.Bin", "AppData")
SALTADAS = PROTEGIDAS | frozenset(n.casefold() for n in PESADAS)
TIPOS = ("carpeta", "archivo", "cualquiera")
PROFUNDIDAD_POR_DEFECTO = 5
TIEMPO_MAXIMO_S = 3.0
MAXIMO_RESULTADOS = 10
PARECIDO_MINIMO = 0.6
# Tope de coincidencias que se guardan mientras se recorre (luego se ordenan y se cortan).
_MAXIMO_CANDIDATOS = 2000

# Atributos de Windows de los archivos y carpetas que están solo en la nube.
_SOLO_EN_LA_NUBE = 0x00400000 | 0x00040000 | 0x00001000  # RECALL_ON_DATA_ACCESS, ON_OPEN, OFFLINE

CATEGORIAS = ("nombre exacto", "empieza por", "contiene", "parecido")


def normalizar_nombre(texto: str) -> str:
    sin_tildes = "".join(c for c in unicodedata.normalize("NFKD", texto or "")
                         if not unicodedata.combining(c))
    return " ".join(re.sub(r"[-_.\s]+", " ", sin_tildes.casefold()).split())


@dataclass(frozen=True)
class Encontrado:
    ruta: Path
    tipo: str  # "carpeta" o "archivo"
    fecha: datetime | None
    categoria: int  # índice de CATEGORIAS
    parecido: float
    profundidad: int
    en_la_nube: bool = False

    def linea(self) -> str:
        fecha = f" · modificado el {self.fecha:%d/%m/%Y %H:%M}" if self.fecha else ""
        nube = " · solo en la nube" if self.en_la_nube else ""
        return f"{self.ruta.as_posix()} · {self.tipo}{fecha}{nube}"


@dataclass
class Busqueda:
    nombre: str
    tipo: str
    resultados: list[Encontrado] = field(default_factory=list)
    total: int = 0  # coincidencias encontradas antes de cortar a MAXIMO_RESULTADOS
    cortada: bool = False  # se acabó el tiempo
    exacta: bool = False  # el único resultado con exactamente ese nombre y extensión (A4)


def _comparar(buscado: str, nombre: str, es_archivo: bool) -> tuple[int, float] | None:
    """(categoría, parecido) del nombre frente a lo buscado, o None si no se parece."""
    candidatos = [normalizar_nombre(nombre)]
    if es_archivo:
        raiz, extension = os.path.splitext(nombre)
        if extension and raiz:
            candidatos.append(normalizar_nombre(raiz))
    mejor: tuple[int, float] | None = None
    for candidato in candidatos:
        if not candidato:
            continue
        if candidato == buscado:
            actual = (0, 1.0)
        elif candidato.startswith(buscado):
            actual = (1, 1.0)
        elif buscado in candidato:
            actual = (2, 1.0)
        else:
            comparador = difflib.SequenceMatcher(None, buscado, candidato)
            if comparador.quick_ratio() < PARECIDO_MINIMO:
                continue
            ratio = comparador.ratio()
            if ratio < PARECIDO_MINIMO:
                continue
            actual = (3, ratio)
        if mejor is None or (actual[0], -actual[1]) < (mejor[0], -mejor[1]):
            mejor = actual
    return mejor


def _atributos(entrada: os.DirEntry) -> tuple[float | None, bool]:
    """(fecha de modificación, solo en la nube) sin abrir el archivo."""
    try:
        info = entrada.stat(follow_symlinks=False)
    except OSError:
        return None, False
    atributos = getattr(info, "st_file_attributes", 0) or 0
    return info.st_mtime, bool(atributos & _SOLO_EN_LA_NUBE)


def _es_enlace(entrada: os.DirEntry) -> bool:
    try:
        if entrada.is_symlink():
            return True
        es_union = getattr(entrada, "is_junction", None)
        return bool(es_union and es_union())
    except OSError:
        return True


def buscar(nombre: str, carpetas: Sequence[Path], tipo: str = "cualquiera",
           profundidad: int = PROFUNDIDAD_POR_DEFECTO, tiempo_maximo: float = TIEMPO_MAXIMO_S,
           reloj: Callable[[], float] = time.monotonic,
           raices: Sequence[Path] = ()) -> Busqueda:
    """Busca `nombre` dentro de `carpetas` (ya validadas). Ver el docstring del módulo.
    `raices`: las raíces permitidas, para saltar lo que empieza por punto directamente en ellas."""
    buscado = normalizar_nombre(nombre)
    busqueda = Busqueda(nombre=nombre, tipo=tipo)
    if not buscado:
        return busqueda
    limite = reloj() + tiempo_maximo
    candidatos: list[Encontrado] = []
    # Recorrido por niveles: (carpeta, nivel de sus hijos).
    pendientes: list[tuple[Path, int]] = [(Path(c), 1) for c in carpetas]
    while pendientes:
        siguientes: list[tuple[Path, int]] = []
        for carpeta, nivel in pendientes:
            if reloj() > limite:
                busqueda.cortada = True
                break
            try:
                with os.scandir(carpeta) as entradas:
                    lista = list(entradas)
            except OSError:
                continue
            en_la_raiz = bool(raices) and es_raiz(carpeta, raices)
            for entrada in sorted(lista, key=lambda e: e.name.casefold()):
                if reloj() > limite:
                    busqueda.cortada = True
                    break
                if _es_enlace(entrada) or (en_la_raiz and entrada.name.startswith(".")):
                    continue
                try:
                    es_carpeta = entrada.is_dir(follow_symlinks=False)
                except OSError:
                    continue
                ruta = Path(entrada.path)
                if es_carpeta and (entrada.name.casefold() in SALTADAS
                                   or zona_protegida(ruta) is not None):
                    continue
                if not es_carpeta and archivo_protegido(entrada.name):
                    continue
                fecha, en_la_nube = _atributos(entrada)
                if es_carpeta and nivel < profundidad and not en_la_nube:
                    siguientes.append((ruta, nivel + 1))
                tipo_entrada = "carpeta" if es_carpeta else "archivo"
                if tipo != "cualquiera" and tipo != tipo_entrada:
                    continue
                comparacion = _comparar(buscado, entrada.name, not es_carpeta)
                if comparacion is None:
                    continue
                busqueda.total += 1
                if len(candidatos) < _MAXIMO_CANDIDATOS:
                    candidatos.append(Encontrado(
                        ruta=ruta, tipo=tipo_entrada,
                        fecha=datetime.fromtimestamp(fecha) if fecha else None,
                        categoria=comparacion[0], parecido=comparacion[1], profundidad=nivel,
                        en_la_nube=en_la_nube))
            if busqueda.cortada:
                break
        if busqueda.cortada:
            break
        pendientes = siguientes
    candidatos.sort(key=lambda e: (e.categoria, -e.parecido, e.profundidad,
                                   e.ruta.as_posix().casefold()))
    if any(e.categoria == 0 for e in candidatos):
        # Con una coincidencia exacta, los parecidos sobran; con extensión y una sola con ese
        # nombre completo, solo esa (A4).
        parecidos = sum(1 for e in candidatos if e.categoria == 3)
        candidatos = [e for e in candidatos if e.categoria != 3]
        busqueda.total -= parecidos
        extension = os.path.splitext(nombre.strip())[1].casefold()
        if extension:
            # El mismo nombre completo y la misma extensión real: «notas-txt» no vale por
            # «notas.txt», aunque se comparen igual.
            exactos = [e for e in candidatos if e.tipo == "archivo"
                       and e.ruta.suffix.casefold() == extension
                       and normalizar_nombre(e.ruta.name) == buscado]
            if len(exactos) == 1 and not busqueda.cortada:
                candidatos = exactos
                busqueda.exacta = True
                busqueda.total = 1
    busqueda.resultados = candidatos[:MAXIMO_RESULTADOS]
    return busqueda


def texto_del_resultado(busqueda: Busqueda, donde: Sequence[Path], profundidad: int) -> str:
    """El resultado de la acción buscar tal como lo recibe el modelo."""
    que = {"carpeta": "carpetas", "archivo": "archivos"}.get(busqueda.tipo, "carpetas y archivos")
    lugares = ", ".join(f'"{Path(c).as_posix()}"' for c in donde)
    if not busqueda.resultados:
        texto = (f"hecho: ningún resultado para «{busqueda.nombre}» ({que}) en {lugares}, hasta "
                 f"{profundidad} niveles por debajo.")
    elif busqueda.exacta:
        texto = (f"hecho: coincidencia exacta para «{busqueda.nombre}» ({que}) en {lugares} "
                 f"(la única con ese nombre y extensión):\n1. {busqueda.resultados[0].linea()}")
    else:
        cuantos = len(busqueda.resultados)
        texto = (f"hecho: {cuantos} resultado{'s' if cuantos != 1 else ''} para "
                 f"«{busqueda.nombre}» ({que}) en {lugares}:\n"
                 + "\n".join(f"{i}. {e.linea()}" for i, e in enumerate(busqueda.resultados, 1)))
        if busqueda.total > cuantos:
            texto += f"\n(hay {busqueda.total} coincidencias; se muestran las {cuantos} primeras)"
    if busqueda.cortada:
        texto += "\n(la búsqueda se cortó por tiempo: puede haber más)"
    return texto


def es_solo_en_la_nube(ruta: Path) -> bool:
    try:
        atributos = getattr(os.stat(ruta, follow_symlinks=False), "st_file_attributes", 0) or 0
    except OSError:
        return False
    return bool(atributos & _SOLO_EN_LA_NUBE)


def es_carpeta_real(ruta: Path) -> bool:
    """Carpeta que no es un enlace simbólico ni una unión."""
    try:
        info = os.lstat(ruta)
    except OSError:
        return False
    return stat.S_ISDIR(info.st_mode) and not getattr(os.path, "isjunction", lambda _: False)(ruta)
