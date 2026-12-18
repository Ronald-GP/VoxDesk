"""La transcripción de la interfaz de `vox` (fase 6b-C): lo que escribe el usuario, las respuestas y
los avisos, partidos por palabras al ancho de la ventana.

Dibuja por líneas (`render_line`), así que sabe en qué fila de la pantalla está cada una:
`filas_de_ordenes` da las de las órdenes visibles, y ahí pinta la interfaz la marca del logo.
"""

from __future__ import annotations

import re
import unicodedata
from collections import deque
from dataclasses import dataclass

from rich.cells import cell_len, chop_cells
from rich.segment import Segment
from textual import events
from textual.geometry import Size
from textual.scroll_view import ScrollView
from textual.strip import Strip

MAXIMO_DE_LINEAS = 5000  # en memoria; las más antiguas se descartan


def limpiar(texto: str) -> str:
    """Sin caracteres de control (una secuencia de escape en un texto del modelo o en el nombre de un
    archivo no puede llegar a la terminal); los tabuladores, como espacios."""
    return "".join(c for c in texto.expandtabs(4) if unicodedata.category(c) not in ("Cc", "Cs"))


def partir(linea: str, ancho: int) -> list[str]:
    """La línea partida por palabras en trozos de `ancho` celdas como mucho. Conserva la sangría y
    los espacios de en medio, no los del corte. Una palabra que no cabe entera se corta."""
    linea = linea.rstrip()
    if cell_len(linea) <= ancho:
        return [linea]
    partes: list[str] = []
    actual = ""
    for trozo in re.findall(r"\s+|\S+", linea):
        if cell_len(actual) + cell_len(trozo) <= ancho:
            actual += trozo
            continue
        if actual.strip():
            partes.append(actual.rstrip())
        actual = ""
        if not trozo.isspace():
            *enteros, actual = chop_cells(trozo, ancho)
            partes += enteros
    return [*partes, actual] if actual else partes


@dataclass(frozen=True)
class Parrafo:
    """Una línea del texto original, antes de partirla."""

    texto: str
    tipo: str  # "orden", "respuesta" o "aviso" (en gris)


@dataclass(frozen=True)
class Linea:
    """Una línea de la pantalla."""

    texto: str
    tipo: str
    marcada: bool = False  # la primera de una orden


class Transcripcion(ScrollView, can_focus=False):
    DEFAULT_CSS = """
    Transcripcion { overflow-x: hidden; overflow-y: auto; scrollbar-gutter: stable; }
    Transcripcion > .transcripcion--aviso { color: ansi_bright_black; }
    """
    COMPONENT_CLASSES = {"transcripcion--aviso"}

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.siguiendo = True  # sigue el final hasta que el usuario sube
        self._parrafos: deque[tuple[Parrafo, int]] = deque()  # y cuántas líneas ocupa cada uno
        self._lineas: list[Linea] = []
        self._espera: str | None = None  # «…pensando»: siempre la última línea
        self._ancho = 80
        self._marca, self._filas_marca = "", 1

    # ------------------------------------------------------------ contenido

    def fijar_marca(self, margen: str, filas: int = 1) -> None:
        """Lo que va delante de una orden: la marca en texto, o el hueco de una imagen de `filas`
        filas."""
        if (margen, filas) != (self._marca, self._filas_marca):
            self._marca, self._filas_marca = margen, filas
            self._repartir()

    def orden(self, texto: str) -> None:
        self._anadir(texto, "orden")

    def respuesta(self, texto: str) -> None:
        self._anadir(texto, "respuesta")

    def aviso(self, texto: str) -> None:
        self._anadir(texto, "aviso")

    def esperar(self, texto: str | None) -> None:
        """La línea gris del final, mientras no hay respuesta; None la quita."""
        self._espera = texto
        self._actualizar()

    def textos(self) -> list[str]:
        """Las líneas tal como se ven, sin el margen de las imágenes."""
        return [linea.texto for linea in self._lineas] + ([self._espera] if self._espera else [])

    def _anadir(self, texto: str, tipo: str) -> None:
        for linea in texto.replace("\r\n", "\n").split("\n"):
            parrafo = Parrafo(limpiar(linea), tipo)
            partidas = self._partir(parrafo)
            self._parrafos.append((parrafo, len(partidas)))
            self._lineas += partidas
        quitadas = 0
        while len(self._parrafos) > MAXIMO_DE_LINEAS:
            quitadas += self._parrafos.popleft()[1]
        del self._lineas[:quitadas]
        self._actualizar(quitadas)

    def _partir(self, parrafo: Parrafo) -> list[Linea]:
        if parrafo.tipo != "orden":
            return [Linea(t, parrafo.tipo) for t in partir(parrafo.texto, self._ancho)]
        margen = cell_len(self._marca)
        textos = partir(parrafo.texto, max(1, self._ancho - margen))
        lineas = [Linea((self._marca if n == 0 else " " * margen) + t, "orden", n == 0)
                  for n, t in enumerate(textos)]
        # Con una imagen de 2 filas, la segunda no puede pisar lo que siga.
        lineas += [Linea("", "orden")] * (self._filas_marca - 1)
        return lineas

    def _repartir(self) -> None:
        """Vuelve a partirlo todo (otro ancho u otra marca). Si el usuario había subido, la línea de
        arriba sigue siendo la misma."""
        arriba, numero = self.scroll_offset.y, 0
        for n, (_, lineas) in enumerate(self._parrafos):
            numero = n
            if arriba < lineas:
                break
            arriba -= lineas
        self._lineas, parrafos, destino = [], deque(), 0
        for n, (parrafo, _) in enumerate(self._parrafos):
            if n == numero:
                destino = len(self._lineas)
            partidas = self._partir(parrafo)
            parrafos.append((parrafo, len(partidas)))
            self._lineas += partidas
        self._parrafos = parrafos
        self._actualizar(self.scroll_offset.y - destino)

    # ------------------------------------------------------------ desplazamiento

    def _actualizar(self, menos: int = 0) -> None:
        """Nuevo alto y posición: el final o, si el usuario ha subido, donde estaba (`menos` líneas
        más arriba si se han quitado del principio)."""
        arriba = self.scroll_offset.y - menos
        self.virtual_size = Size(self._ancho, len(self._lineas) + bool(self._espera))
        self._ir_a(self.max_scroll_y if self.siguiendo else arriba)
        self.refresh()

    def _ir_a(self, y: int) -> None:
        self.scroll_to(y=min(max(0, y), self.max_scroll_y), animate=False, force=True)

    def desplazar(self, lineas: int) -> None:
        self._ir_a(self.scroll_offset.y + lineas)
        self.siguiendo = self.scroll_offset.y >= self.max_scroll_y

    def ir_al_final(self) -> None:
        self.siguiendo = True
        self._ir_a(self.max_scroll_y)

    def on_resize(self, event: events.Resize) -> None:
        ancho = max(1, self.scrollable_content_region.width)
        if ancho != self._ancho:
            self._ancho = ancho
            self._repartir()
        elif self.siguiendo:
            self._ir_a(self.max_scroll_y)

    # ------------------------------------------------------------ dibujo

    def filas_de_ordenes(self) -> list[int]:
        """Filas de la pantalla (desde 1) donde empieza cada orden visible. Solo las que tienen
        sitio para la marca entera: a medias, pisaría la caja de entrada."""
        zona, arriba = self.scrollable_content_region, self.scroll_offset.y
        visibles = self._lineas[arriba:arriba + zona.height]
        return [zona.y + n + 1 for n, linea in enumerate(visibles)
                if linea.marcada and n + self._filas_marca <= zona.height]

    def render_line(self, y: int) -> Strip:
        estilo, ancho = self.rich_style, self.size.width
        numero = self.scroll_offset.y + y
        if numero < len(self._lineas):
            linea = self._lineas[numero]
        elif numero == len(self._lineas) and self._espera:
            linea = Linea(self._espera, "aviso")
        else:
            return Strip.blank(ancho, estilo)
        if linea.tipo == "aviso":
            estilo += self.get_component_rich_style("transcripcion--aviso", partial=True)
        return Strip([Segment(linea.texto, estilo)]).adjust_cell_length(ancho, self.rich_style)
