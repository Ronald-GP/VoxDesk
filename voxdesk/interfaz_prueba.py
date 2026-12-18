"""Interfaz de prueba a pantalla completa (fase 6b): vox --prueba-interfaz.

Comprueba si Textual y Sixel sirven para la interfaz definitiva. No habla con el modelo ni ejecuta
acciones: muestra la disposición y el logo animado, y mide la fluidez.

Cómo se pinta la imagen: Textual no sabe de Sixel, así que la cabecera deja libre el hueco del logo
y la aplicación escribe ahí los fotogramas, ya preparados en `bytes`. Un hilo propio (`Compas`)
mira 30 veces por segundo cuál toca y solo lo escribe si no es el que ya está en la pantalla; si
Textual redibuja el hueco, se repite (`post_display_hook`). Todo sale por el hilo de escritura de
Textual (`SalidaConCuadros`), para que no se mezclen. CAMBIOS_V4.md tiene las mediciones y explica
por qué no se usa el widget de textual-image.
"""

from __future__ import annotations

import os
import shutil
import sys
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from typing import TextIO

from rich.console import RenderableType
from textual import events
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.driver import Driver
from textual.geometry import Region
from textual.screen import Screen
from textual.strip import Strip
from textual.widgets import Input, Static

from . import identidad
from .config import ConfigInterfaz
from .identidad import (CELDA, DURACION, ESTADOS, FILAS, FONDO, FPS, NIVELES, Celda, Color,
                        DatosTerminal, Opciones, Respuestas)

TITULO = "VOX Desk  v4"
AVISO_PRUEBA = "Interfaz de prueba: no ejecuta órdenes"
AYUDA = "F1 reposo · F2 pensando · F3 esperando · F4 ejecutando · F5 arranque · Esc salir"
AYUDA_CORTA = "F1–F5 estados · Esc salir"
AYUDA_MINIMA = "F1–F5 · Esc"
PRIMERA_MEDIDA = 0.5  # segundos que se dejan pasar antes de medir: el arranque no cuenta
VENTANA_MEDIDAS = 2.0  # el contador cambia cada tantos segundos, con la media de ese tiempo
# Ancho fijo, para que la ayuda no cambie de versión cuando el número gana una cifra.
ANCHO_MEDIDAS = len("30 fps · 100,0 % CPU")
TAMANO_CAPTURA = (100, 24)
ESPERA_CAPTURA = PRIMERA_MEDIDA + VENTANA_MEDIDAS + 0.2  # hasta la primera cifra del contador

# Si la aplicación cae sin cerrarse bien: fin de la salida sincronizada, ratón, foco y pegado
# desactivados, teclado normal, pantalla principal y cursor visible.
RESTAURAR = ("\x1b[?2026l\x1b[?1000l\x1b[?1003l\x1b[?1015l\x1b[?1006l\x1b[?1004l\x1b[?2004l\x1b[<u"
             "\x1b[?1049l\x1b[?25h")


@dataclass(frozen=True)
class DatosInterfaz:
    """Lo que muestra la interfaz, leído de la configuración."""

    modelo: str
    perfil: str
    local: bool
    carpeta: str
    avisos: tuple[str, ...] = ()


def abreviar(carpeta: Path, casa: Path) -> str:
    """La carpeta con ~ en lugar de la carpeta personal."""
    try:
        resto = carpeta.relative_to(casa)
    except ValueError:
        return str(carpeta)
    return "~" if resto == Path(".") else f"~{os.sep}{resto}"


def con_coma(numero: float) -> str:
    return f"{numero:.1f}".replace(".", ",")


def ensamblar(sixel: str) -> bytes:
    """Todo lo que se escribe para pintar un fotograma en la esquina de la cabecera: en una sola
    actualización de la pantalla y sin mover el cursor de Textual."""
    return f"\x1b[?2026h\x1b7\x1b[1;1H{sixel}\x1b8\x1b[?2026l".encode("ascii")


@lru_cache(maxsize=32)
def cuadros(estado: str, celda: Celda, tinta: Color, fondo: Color, niveles: int = NIVELES,
            filas: int = FILAS) -> tuple[bytes, ...]:
    """Los fotogramas de un estado, listos para escribir. Los que son idénticos comparten objeto."""
    sixeles = identidad.fotogramas(estado, celda, tinta, fondo, niveles, filas)
    listos = {sixel: ensamblar(sixel) for sixel in set(sixeles)}
    return tuple(listos[sixel] for sixel in sixeles)


class SalidaConCuadros:
    """La salida de Textual, que además acepta fotogramas (`bytes`): los escribe de una vez en el
    descriptor, sin codificar ni pasar por el búfer de texto.

    Solo la usa el hilo de escritura de Textual, que recibe por la misma cola el texto y los
    fotogramas: por eso un fotograma nunca cae en medio de una secuencia de Textual. Con `os.write`
    desde otro hilo no habría ese orden."""

    def __init__(self, archivo: TextIO):
        self._archivo = archivo
        self._descriptor = archivo.fileno()
        self.flush = archivo.flush

    def write(self, datos: str | bytes) -> None:
        if isinstance(datos, str):
            self._archivo.write(datos)
            return
        self._archivo.flush()  # primero, el texto anterior
        while datos:  # una sola vuelta, salvo que el sistema no lo acepte entero
            datos = datos[os.write(self._descriptor, datos):]

    def __getattr__(self, nombre: str):
        return getattr(self._archivo, nombre)


def linea_de_estado(ancho: int, perfil: str) -> tuple[str, bool]:
    """(ayuda, si se ve el contador) para una ventana de `ancho` columnas, siempre en una fila: la
    versión más larga que cabe entera al lado del contador. Si no cabe ni la mínima, el contador
    desaparece."""
    libre = ancho - ANCHO_MEDIDAS - 2
    for ayuda in (f"perfil {perfil} · {AYUDA}", f"perfil {perfil} · {AYUDA_CORTA}", AYUDA_MINIMA):
        if len(ayuda) <= libre:
            return ayuda, True
    return AYUDA_MINIMA, False


class Reproductor:
    """Qué fotograma toca en cada momento y cuántos se han mostrado y perdido.

    El tiempo se cuenta en una rejilla de `FPS` por segundo desde el primer fotograma: si uno
    llega tarde, los que tocaban entre medias se cuentan como perdidos y la animación no se
    retrasa. Al terminar «arranque» sigue en «reposo»."""

    def __init__(self, reloj: Callable[[], float], estado: str = "arranque"):
        self.reloj = reloj
        self.estado = estado
        self.mostrados = self.perdidos = 0
        self._origen: float | None = None
        self._numero = -1  # último fotograma de la rejilla
        self._desde = 0  # fotograma de la rejilla en que empezó el estado
        self._ultimo = 0.0  # cuándo se mostró el último

    def cambiar(self, estado: str) -> None:
        self.estado = estado
        self._desde = self._numero + 1

    def avanzar(self) -> int | None:
        """Índice del fotograma que toca en el estado actual, o None si ya se mostró."""
        ahora = self.reloj()
        if self._origen is None:
            self._origen = ahora
        numero = round((ahora - self._origen) * FPS)
        if numero <= self._numero:
            return None
        self.perdidos += numero - self._numero - 1
        self.mostrados += 1
        self._numero = numero
        self._ultimo = ahora
        final = round(DURACION["arranque"] * FPS)
        if self.estado == "arranque" and numero - self._desde > final:
            self.estado, self._desde = "reposo", self._desde + final
        indice = numero - self._desde
        return indice if self.estado == "arranque" else indice % round(DURACION[self.estado] * FPS)

    def fps_medios(self) -> float:
        """Del primer fotograma al último, sin contar lo que tarda en cerrarse."""
        if self._origen is None or self._ultimo <= self._origen:
            return 0.0
        return (self.mostrados - 1) / (self._ultimo - self._origen)


class Compas:
    """Hilo que llama a `tic` `FPS` veces por segundo, en una rejilla fija: si un tic se alarga, los
    siguientes no se corren.

    No es un temporizador de Textual porque en Windows cada tic de esos crea y destruye dos objetos
    del sistema y pasa por un hilo auxiliar y por el bucle de mensajes: costaba más que pintar."""

    def __init__(self, tic: Callable[[], None]):
        self.tic = tic
        self.error: Exception | None = None  # lo que falló en el hilo; `_medir` lo vuelve a lanzar
        self._fin = False
        self._hilo: threading.Thread | None = None

    def arrancar(self) -> None:
        self._hilo = threading.Thread(target=self._bucle, name="logo", daemon=True)
        self._hilo.start()

    def parar(self) -> None:
        """Al volver, el hilo ya no escribirá nada más."""
        self._fin = True
        if self._hilo is not None:
            self._hilo.join()

    def _bucle(self) -> None:
        inicio = time.perf_counter()
        try:
            while not self._fin:
                self.tic()
                ahora = time.perf_counter()
                siguiente = inicio + (int((ahora - inicio) * FPS) + 1) / FPS
                time.sleep(max(0.0, siguiente - ahora))
        except Exception as error:
            self.error = error


class Medidor:
    """Fotogramas por segundo y uso de procesador de este proceso (tanto por ciento de un núcleo):
    la media desde la medida anterior y, del procesador, la de toda la sesión."""

    def __init__(self, reloj: Callable[[], float], mostrados: Callable[[], int],
                 tiempo_de_proceso: Callable[[], float] = time.process_time):
        self.reloj, self.mostrados, self.tiempo_de_proceso = reloj, mostrados, tiempo_de_proceso
        self._inicio = (reloj(), tiempo_de_proceso())
        self._anterior: tuple[float, int, float] | None = None

    def medir(self) -> tuple[float, float] | None:
        """(fotogramas por segundo, procesador) desde la medida anterior; None en la primera."""
        ahora = (self.reloj(), self.mostrados(), self.tiempo_de_proceso())
        antes, self._anterior = self._anterior, ahora
        if antes is None or ahora[0] <= antes[0]:
            return None
        segundos = ahora[0] - antes[0]
        return (ahora[1] - antes[1]) / segundos, 100 * (ahora[2] - antes[2]) / segundos

    def procesador_medio(self) -> float:
        transcurrido = self.reloj() - self._inicio[0]
        return (100 * (self.tiempo_de_proceso() - self._inicio[1]) / transcurrido
                if transcurrido > 0 else 0.0)


class HuecoLogo(Static):
    """El sitio del logo en la cabecera. Anota cuándo Textual lo dibuja: si hay una imagen encima,
    la borra y hay que volver a pintarla."""

    tapado = False

    def render_lines(self, crop: Region) -> list[Strip]:
        self.tapado = True
        return super().render_lines(crop)


class InterfazPrueba(App[None]):
    ENABLE_COMMAND_PALETTE = False
    BINDINGS = [
        *(Binding(f"f{n}", f"estado('{estado}')", priority=True)
          for n, estado in enumerate((*ESTADOS, "arranque"), 1)),
        Binding("escape,ctrl+c", "quit", priority=True),
        Binding("pageup", "desplazar(-1)", priority=True),
        Binding("pagedown", "desplazar(1)", priority=True),
    ]
    CSS = """
    #cabecera { height: 4; }
    #logo { width: 10; height: 4; }
    #datos Static { text-wrap: nowrap; text-overflow: ellipsis; }
    #transcripcion { height: 1fr; scrollbar-size-vertical: 1; }
    .aviso { color: ansi_bright_black; }
    #caja { height: 3; border: round ansi_bright_black; }
    #caja.ascii { border: ascii ansi_bright_black; }
    #simbolo { width: 2; }
    #entrada { width: 1fr; }
    #estado { height: 1; color: ansi_bright_black; }
    #ayuda { width: 1fr; text-wrap: nowrap; }
    #medidas { width: 20; margin-left: 2; text-align: right; }
    """

    def __init__(self, datos: DatosInterfaz, terminal: DatosTerminal,
                 variables: Mapping[str, str], interfaz: ConfigInterfaz = ConfigInterfaz(),
                 opciones: Opciones = Opciones(), respuestas: Respuestas = Respuestas(),
                 reloj: Callable[[], float] = time.perf_counter,
                 escribir: Callable[[bytes], None] | None = None):
        super().__init__()
        self.theme = "ansi-dark"  # los colores y el fondo de la propia terminal
        self.datos, self.terminal, self.variables = datos, terminal, variables
        self.interfaz, self.opciones, self.respuestas = interfaz, opciones, respuestas
        self.tinta = identidad.elegir_tinta(interfaz.tinta, respuestas.fondo)
        self.reproductor = Reproductor(reloj)
        self.medidor = Medidor(reloj, lambda: self.reproductor.mostrados)
        self.modo = self._detectar(terminal.columnas)
        self.modos_usados = [self.modo]
        self.resumen = ""
        self._ascii = identidad.solo_ascii(terminal.codificacion, interfaz.logo)
        self._escribir = escribir
        # El hilo del logo y el de Textual no escriben a la vez (ver `_display`).
        self._candado = threading.RLock()
        self._compas = Compas(self._tic)
        self._listos: dict[str, tuple[bytes, ...]] = {}  # los fotogramas de cada estado
        self._cursores = {estado: tuple(identidad.opacidad_del_cursor(estado, i / FPS) > 0.5
                                        for i in range(round(segundos * FPS) + 1))
                          for estado, segundos in DURACION.items()}
        self._cuadro = b""  # último fotograma pintado
        self._hueco = HuecoLogo(id="logo", markup=False)
        self._cursor = not interfaz.animacion  # el del logo en las versiones de texto

    def get_driver_class(self) -> type[Driver]:
        """El de Textual para este sistema, con la salida que acepta fotogramas. Antes de dejar la
        pantalla alternativa, el logo se para: nunca escribe en la pantalla principal."""
        interfaz = self

        class DriverConCuadros(super().get_driver_class()):  # type: ignore[misc]
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self._file = SalidaConCuadros(self._file)

            def stop_application_mode(self) -> None:
                interfaz._compas.parar()
                super().stop_application_mode()
        return DriverConCuadros

    # ------------------------------------------------------------ disposición

    def compose(self) -> ComposeResult:
        datos = self.datos
        with Horizontal(id="cabecera"):
            yield self._hueco
            with Vertical(id="datos"):
                yield Static(TITULO, id="titulo", markup=False)
                yield Static(f"{datos.modelo} · {datos.perfil} · "
                             f"{'local' if datos.local else 'remoto'}", id="motor", markup=False)
                yield Static(datos.carpeta, id="carpeta", markup=False)
        with VerticalScroll(id="transcripcion", can_focus=False):
            for aviso in datos.avisos:
                yield Static(aviso, classes="aviso", markup=False)
            yield Static(AVISO_PRUEBA, markup=False)
        with Horizontal(id="caja", classes="ascii" if self._ascii else ""):
            yield Static(">", id="simbolo", markup=False)
            yield Input(id="entrada", compact=True)
        with Horizontal(id="estado"):
            yield Static(id="ayuda", markup=False)
            yield Static("midiendo…", id="medidas", markup=False)

    def on_mount(self) -> None:
        self.query_one("#entrada", Input).focus()
        self._colocar_logo()
        # Desde aquí: sin contar la preparación.
        self.medidor = Medidor(self.reproductor.reloj, lambda: self.reproductor.mostrados)
        if self.interfaz.animacion and self.modo != "ninguno":
            self._compas.arrancar()
        self.set_timer(PRIMERA_MEDIDA, self._empezar_a_medir)

    def on_resize(self, event: events.Resize) -> None:
        ayuda, contador = linea_de_estado(event.size.width, self.datos.perfil)
        self.query_one("#ayuda", Static).update(ayuda)
        self.query_one("#medidas").display = contador
        modo = self._detectar(event.size.width)
        if modo != self.modo:
            if modo not in self.modos_usados:
                self.modos_usados.append(modo)
            with self._candado:
                self.modo = modo
                self._colocar_logo()

    def preparar(self) -> None:
        """Calcula los fotogramas antes de abrir, para no hacerlo durante la animación. También
        con la ventana estrecha: puede ensancharse después."""
        if self._detectar(identidad.COLUMNAS_MINIMAS) == "imagen":
            for estado in DURACION if self.interfaz.animacion else ("reposo",):
                self._listos[estado] = cuadros(estado, self.respuestas.celda or CELDA, self.tinta,
                                               self.respuestas.fondo or FONDO,
                                               self.interfaz.niveles, self.interfaz.filas)

    def _detectar(self, columnas: int) -> str:
        return identidad.detectar_modo(replace(self.terminal, columnas=columnas), self.variables,
                                       self.interfaz.logo, self.opciones, self.respuestas)

    # ------------------------------------------------------------ entrada

    def on_input_changed(self, event: Input.Changed) -> None:
        """Si la terminal no contestó a tiempo, su respuesta puede llegar ahora como si fueran
        teclas: se quita."""
        if self.respuestas.da1 is None:
            # El valor de ahora, no el del evento: pueden haber llegado más teclas entre medias.
            limpio = identidad.quitar_restos(event.input.value)
            if limpio != event.input.value:
                event.input.value = limpio
                event.input.cursor_position = len(limpio)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        texto = event.value.strip()
        event.input.clear()
        if texto:
            transcripcion = self.query_one("#transcripcion", VerticalScroll)
            transcripcion.mount(Static(f"tú: {texto}", markup=False),
                                Static(f"VOX: (prueba) recibí: {texto}", markup=False))
            transcripcion.scroll_end(animate=False)

    def action_desplazar(self, paginas: int) -> None:
        transcripcion = self.query_one("#transcripcion", VerticalScroll)
        transcripcion.scroll_relative(y=paginas * transcripcion.size.height, animate=False)

    def action_estado(self, estado: str) -> None:
        with self._candado:
            self.reproductor.cambiar(estado)

    # ------------------------------------------------------------ logo

    def _colocar_logo(self) -> None:
        """Ajusta la cabecera al modo actual. [interfaz] filas solo cambia el tamaño de la imagen:
        con las versiones de texto, el hueco es el de `FILAS`; sin logo, desaparece."""
        filas = self.interfaz.filas if self.modo == "imagen" else FILAS
        self.query_one("#cabecera").styles.height = filas
        self._hueco.styles.height = filas
        self._hueco.styles.width = identidad.columnas_del_hueco(filas)
        self._hueco.display = self.modo != "ninguno"
        self._cuadro = b""
        if self.modo == "imagen":
            self.preparar()
            if not self.interfaz.animacion:
                self._cuadro = self._listos["reposo"][0]  # la imagen final
        self._escribir_logo()

    def _escribir_logo(self) -> None:
        """Las versiones de texto; con la imagen, el hueco vacío."""
        lineas: tuple[str, ...] = ()
        if self.modo in ("texto", "ascii"):
            lineas = identidad.logo_en_texto(self._ascii, self._cursor)
        elif self.modo == "una_linea":
            lineas = (identidad.logo_en_una_linea(self._ascii, self._cursor),)
        self._hueco.update("\n".join(lineas))

    def _tic(self) -> None:
        """Lo que hace el hilo del logo en cada tic: qué fotograma toca y, solo si no es el que ya
        está en la pantalla, escribirlo. En las versiones de texto, lo mismo con el cursor."""
        with self._candado:
            indice = self.reproductor.avanzar()
            if indice is None:
                return
            estado = self.reproductor.estado
            if self.modo == "imagen":
                cuadro = self._listos[estado][indice]
                if cuadro != self._cuadro:
                    self._cuadro = cuadro
                    self._pintar()
                return
            cursor = self._cursores[estado][indice]
            if cursor != self._cursor:
                self._cursor = cursor
                self.call_later(self._escribir_logo)  # los widgets, solo desde el hilo de Textual

    def _display(self, screen: Screen, renderable: RenderableType | None) -> None:
        """Textual parte sus escrituras largas en trozos: mientras tanto, el logo espera."""
        with self._candado:
            super()._display(screen, renderable)

    def _pintar(self) -> None:
        if not self._cuadro or self._exit or not self._running or self._driver is None:
            return
        if self._hueco.region.area:
            (self._escribir or self._driver.write)(self._cuadro)  # type: ignore[arg-type]

    def post_display_hook(self) -> None:
        """Textual acaba de escribir en la pantalla. Si ha dibujado el hueco del logo, ha borrado la
        imagen: se repite."""
        if self.modo == "imagen" and self._hueco.tapado:
            self._hueco.tapado = False
            self._pintar()

    # ------------------------------------------------------------ medidas

    def _empezar_a_medir(self) -> None:
        self._medir()
        self.set_interval(VENTANA_MEDIDAS, self._medir)

    def _medir(self) -> None:
        if self._compas.error is not None:
            raise self._compas.error
        medidas = self.medidor.medir()
        if medidas is not None:  # el ancho es fijo: no hace falta recolocar nada
            self.query_one("#medidas", Static).update(
                f"{medidas[0]:.0f} fps · {con_coma(medidas[1])} % CPU", layout=False)

    def on_unmount(self) -> None:
        self._compas.parar()
        fluidez = (f"{con_coma(self.reproductor.fps_medios())} fotogramas por segundo de media · "
                   f"{self.reproductor.perdidos} perdidos" if self.reproductor.mostrados
                   else "sin animación")
        self.resumen = (
            f"Logo: {', '.join(self.modos_usados)} · {fluidez} · "
            f"{con_coma(self.medidor.procesador_medio())} % de procesador de media (de un núcleo)")


# ---------------------------------------------------------------- arranque

@contextmanager
def terminal_restaurada() -> Iterator[None]:
    """Textual restaura la terminal al salir y ante un error suyo. Si aun así algo escapa (una
    interrupción en mal momento), se restauran aquí los modos y la pantalla."""
    modos = identidad.modos_de_windows if sys.platform == "win32" else identidad.modos_de_posix
    with modos(preparar=False):
        try:
            yield
        except BaseException:
            sys.__stdout__.write(RESTAURAR)
            sys.__stdout__.flush()
            raise


def captura_de_texto(app: InterfazPrueba, tamano: tuple[int, int] = TAMANO_CAPTURA) -> str:
    """La pantalla como texto, sin terminal: lo que muestra la orden si la salida no es una."""
    lineas: list[str] = []

    async def capturar(piloto) -> None:
        await piloto.pause()
        app.reproductor.cambiar("reposo")
        await piloto.pause(ESPERA_CAPTURA)
        lineas.extend(tira.text.rstrip() for tira in app.screen._compositor.render_strips())
        app.exit()

    app.run(headless=True, size=tamano, auto_pilot=capturar)
    return "\n".join(lineas)


def ejecutar(datos: DatosInterfaz, interfaz: ConfigInterfaz, opciones: Opciones, interactivo: bool,
             carpeta_datos: Path) -> int:
    """Abre la interfaz de prueba y, al salir, imprime el resumen. Devuelve el código de salida."""
    variables = os.environ
    terminal = DatosTerminal(tty=interactivo, codificacion=sys.stdout.encoding,
                             columnas=shutil.get_terminal_size().columns,
                             pillow=identidad.pillow_disponible())
    respuestas, logo = Respuestas(), interfaz.logo
    if identidad.conviene_consultar(terminal, variables, logo, opciones):
        respuestas = identidad.consultar_terminal()
        aviso = identidad.aviso_vscode(variables, logo, respuestas, carpeta_datos)
        if aviso:
            datos = replace(datos, avisos=(*datos.avisos, aviso))
    app = InterfazPrueba(datos, terminal, variables, interfaz, opciones, respuestas)
    if not interactivo:
        print(captura_de_texto(app))
        return 0
    app.preparar()
    with terminal_restaurada():
        app.run()
    if app.resumen:
        print(app.resumen)
    return app.return_code or 0
