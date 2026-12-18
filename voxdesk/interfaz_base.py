"""La base de la interfaz de `vox` (interfaz.py), fase 6b: la cabecera con el logo, la caja de
entrada, la línea de estado con su medidor de fluidez y cómo se pintan las imágenes. /logo cambia
[interfaz] en caliente (`InterfazBase.cambiar_interfaz`).

Cómo se pinta una imagen: Textual no sabe de Sixel, así que la cabecera deja libre el hueco del logo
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
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from typing import TextIO

from rich.console import RenderableType
from textual import events
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical
from textual.driver import Driver
from textual.geometry import Region
from textual.screen import Screen
from textual.strip import Strip
from textual.widget import Widget
from textual.widgets import Input, Static

from . import identidad
from .config import ConfigInterfaz
from .identidad import (CELDA, DURACION, FILAS, FONDO, FPS, NIVELES, Celda, Color, DatosTerminal,
                        Respuestas)

TITULO = "VOX Desk  v4"

# Medidor de la línea de estado ([interfaz] medir o /logo medir on).
PRIMERA_MEDIDA = 0.5  # segundos que se dejan pasar al abrir antes de medir: el arranque no cuenta
VENTANA_MEDIDAS = 2.0  # el contador cambia cada tantos segundos, con la media de ese tiempo
# Ancho fijo, para que la línea de estado no cambie de versión cuando el número gana una cifra.
ANCHO_MEDIDAS = len("30 fps · 100,0 % CPU")
MIDIENDO = "midiendo…"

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

    @property
    def motor(self) -> str:
        """La segunda línea de la cabecera."""
        return f"{self.modelo} · {self.perfil} · {'local' if self.local else 'remoto'}"


def abreviar(carpeta: Path, casa: Path) -> str:
    """La carpeta con ~ en lugar de la carpeta personal."""
    try:
        resto = carpeta.relative_to(casa)
    except ValueError:
        return str(carpeta)
    return "~" if resto == Path(".") else f"~{os.sep}{resto}"


def con_coma(numero: float) -> str:
    return f"{numero:.1f}".replace(".", ",")


def texto_de_medidas(fps: float, procesador: float) -> str:
    return f"{fps:.0f} fps · {con_coma(procesador)} % CPU"


def ensamblar(sixel: str, filas: Sequence[int] = (1,)) -> bytes:
    """Todo lo que se escribe para pintar una imagen al principio de esas filas de la pantalla
    (desde 1; la primera es la esquina de la cabecera): en una sola actualización y sin mover el
    cursor de Textual."""
    imagenes = "".join(f"\x1b[{fila};1H{sixel}" for fila in filas)
    return f"\x1b[?2026h\x1b7{imagenes}\x1b8\x1b[?2026l".encode("ascii")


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

    @property
    def en_marcha(self) -> bool:
        return self._hilo is not None and self._hilo.is_alive()

    def arrancar(self) -> None:
        """Sin efecto si ya está en marcha; después de `parar`, vuelve a empezar."""
        if self.en_marcha:
            return
        self._fin = False
        self._hilo = threading.Thread(target=self._bucle, name="logo", daemon=True)
        self._hilo.start()

    def parar(self) -> None:
        """Al volver, el hilo ya no escribirá nada más."""
        self._fin = True
        if self._hilo is not None and self._hilo is not threading.current_thread():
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


class InterfazBase(App[None]):
    """La cabecera con el logo, la caja de entrada y la línea de estado con el medidor. La
    interfaz añade su transcripción, lo que va a la derecha de la línea de estado y qué versión de
    la línea de estado cabe."""

    ENABLE_COMMAND_PALETTE = False
    # Secuencias propias tras abrir la pantalla alternativa y justo antes de dejarla.
    AL_ABRIR = AL_CERRAR = ""
    CSS = """
    #cabecera { height: 4; }
    #logo { width: 10; height: 4; }
    #datos Static { text-wrap: nowrap; text-overflow: ellipsis; }
    #transcripcion { height: 1fr; scrollbar-size-vertical: 1; }
    #caja { height: 3; border: round ansi_bright_black; }
    #caja.ascii { border: ascii ansi_bright_black; }
    #simbolo { width: 2; }
    #entrada { width: 1fr; }
    #estado { height: 1; color: ansi_bright_black; }
    #ayuda { width: 1fr; text-wrap: nowrap; }
    #medidas { width: %d; margin-left: 2; text-align: right; text-wrap: nowrap; }
    """ % ANCHO_MEDIDAS

    def __init__(self, datos: DatosInterfaz, terminal: DatosTerminal,
                 variables: Mapping[str, str], interfaz: ConfigInterfaz = ConfigInterfaz(),
                 respuestas: Respuestas = Respuestas(),
                 reloj: Callable[[], float] = time.perf_counter,
                 escribir: Callable[[bytes], None] | None = None):
        super().__init__()
        self.theme = "ansi-dark"  # los colores y el fondo de la propia terminal
        self.datos, self.terminal, self.variables = datos, terminal, variables
        self.interfaz, self.respuestas = interfaz, respuestas
        self.tinta = identidad.elegir_tinta(interfaz.tinta, respuestas.fondo)
        self.reproductor = Reproductor(reloj)
        self.medidor = Medidor(reloj, lambda: self.reproductor.mostrados)
        self._medicion = None  # el temporizador del medidor, mientras se mide
        self.modo = self._detectar(terminal.columnas)
        self.modos_usados = [self.modo]
        self._ascii = identidad.solo_ascii(terminal.codificacion, interfaz.logo)
        self._escribir = escribir
        # El hilo del logo y el de Textual no escriben a la vez (ver `_display`).
        self._candado = threading.RLock()
        self._compas = Compas(self._tic)
        self._listos: dict[str, tuple[bytes, ...]] = {}  # los fotogramas de cada estado
        self._clave_listos: tuple | None = None  # con qué celda, colores, niveles y filas
        self._cursores = {estado: tuple(identidad.opacidad_del_cursor(estado, i / FPS) > 0.5
                                        for i in range(round(segundos * FPS) + 1))
                          for estado, segundos in DURACION.items()}
        self._cuadro = b""  # último fotograma pintado
        self._hueco = HuecoLogo(id="logo", markup=False)
        self._medidas = Static(MIDIENDO, id="medidas", markup=False)  # el texto del medidor
        self._cursor = not interfaz.animacion  # el del logo en las versiones de texto

    def get_driver_class(self) -> type[Driver]:
        """El de Textual para este sistema, con la salida que acepta fotogramas. Antes de dejar la
        pantalla alternativa, el logo se para: nunca escribe en la pantalla principal."""
        interfaz = self

        class DriverConCuadros(super().get_driver_class()):  # type: ignore[misc]
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self._file = SalidaConCuadros(self._file)

            def start_application_mode(self) -> None:
                super().start_application_mode()
                if interfaz.AL_ABRIR:
                    self.write(interfaz.AL_ABRIR)

            def stop_application_mode(self) -> None:
                interfaz._compas.parar()
                if interfaz.AL_CERRAR:
                    self.write(interfaz.AL_CERRAR)
                super().stop_application_mode()
        return DriverConCuadros

    # ------------------------------------------------------------ disposición

    def componer_transcripcion(self) -> Widget:
        """El widget con id «transcripcion»."""
        raise NotImplementedError

    def componer_derecha(self) -> Widget:
        """Lo que va a la derecha de la línea de estado, tras el medidor."""
        raise NotImplementedError

    def compose(self) -> ComposeResult:
        datos = self.datos
        with Horizontal(id="cabecera"):
            yield self._hueco
            with Vertical(id="datos"):
                yield Static(TITULO, id="titulo", markup=False)
                yield Static(datos.motor, id="motor", markup=False)
                yield Static(datos.carpeta, id="carpeta", markup=False)
        yield self.componer_transcripcion()
        with Horizontal(id="caja", classes="ascii" if self._ascii else ""):
            yield Static(">", id="simbolo", markup=False)
            yield Input(id="entrada", compact=True)
        with Horizontal(id="estado"):
            yield Static(id="ayuda", markup=False)
            yield self._medidas
            yield self.componer_derecha()

    def on_mount(self) -> None:
        self.query_one("#entrada", Input).focus()
        self._colocar_logo()
        self.al_montar()
        self._animar()
        if self.interfaz.medir:  # al abrir, sin contar la preparación
            self._medicion = self._medidas.set_timer(PRIMERA_MEDIDA, self._empezar_a_medir)

    def al_montar(self) -> None:
        """Lo que hace cada interfaz al abrir, con el logo ya colocado."""

    def on_unmount(self) -> None:
        self._compas.parar()
        self.al_desmontar()

    def al_desmontar(self) -> None:
        """Lo que hace cada interfaz al cerrar, por la vía que sea."""

    def on_resize(self, event: events.Resize) -> None:
        self.escribir_estado(event.size.width)
        modo = self._detectar(event.size.width)
        if modo != self.modo:
            if modo not in self.modos_usados:
                self.modos_usados.append(modo)
            with self._candado:
                self.modo = modo
                self._colocar_logo()

    def escribir_estado(self, ancho: int) -> None:
        """La línea de estado para una ventana de `ancho` columnas."""
        raise NotImplementedError

    def preparar(self) -> None:
        """Calcula los fotogramas de todos los estados antes de abrir, para no hacerlo durante la
        animación. También con la ventana estrecha: puede ensancharse después. Solo se vuelven a
        calcular si cambian la celda, los colores, los niveles o las filas."""
        if self._detectar(identidad.COLUMNAS_MINIMAS) != "imagen":
            return
        clave = (self.respuestas.celda or CELDA, self.tinta, self.respuestas.fondo or FONDO,
                 self.interfaz.niveles, self.interfaz.filas)
        if clave != self._clave_listos:
            self._clave_listos = clave
            self._listos = {estado: cuadros(estado, *clave) for estado in DURACION}

    def _detectar(self, columnas: int) -> str:
        return identidad.detectar_modo(replace(self.terminal, columnas=columnas), self.variables,
                                       self.interfaz.logo, self.respuestas)

    # ------------------------------------------------------------ [interfaz] en caliente

    def cambiar_interfaz(self, nueva: ConfigInterfaz) -> str:
        """Aplica [interfaz] nueva durante la sesión y devuelve el modo en que se ve el logo. La
        cabecera se recompone al momento; la animación sigue donde iba (no vuelve a «arranque»)."""
        antes = self.interfaz
        if nueva != antes:
            with self._candado:
                self.interfaz = nueva
                self.tinta = identidad.elegir_tinta(nueva.tinta, self.respuestas.fondo)
                self._ascii = identidad.solo_ascii(self.terminal.codificacion, nueva.logo)
                self.query_one("#caja").set_class(self._ascii, "ascii")
                self.modo = self._detectar(self.size.width)
                if self.modo not in self.modos_usados:
                    self.modos_usados.append(self.modo)
                if not nueva.animacion:
                    self._cursor = True  # el del fotograma final
                self._colocar_logo()
            self._animar()  # fuera del candado: parar espera al hilo del logo
            if nueva.medir != antes.medir:
                self.medir(nueva.medir)
            self.escribir_estado(self.size.width)
        return self.modo

    def _animar(self) -> None:
        """El hilo del logo, solo si hay algo que animar."""
        if self.interfaz.animacion and self.modo != "ninguno":
            self._compas.arrancar()
        else:
            self._compas.parar()

    # ------------------------------------------------------------ medidor
    #
    # Sus temporizadores son del texto, no de la aplicación: Textual los para con él al cerrar. Los
    # de la aplicación siguen un momento más, cuando los textos ya no están en la pantalla.

    def medir(self, si: bool) -> None:
        """Empieza o deja de medir. Cada vez que empieza, la media es desde ese momento."""
        if self._medicion is not None:
            self._medicion.stop()
            self._medicion = None
        if si:
            self._empezar_a_medir()

    def _empezar_a_medir(self) -> None:
        self.medidor = Medidor(self.reproductor.reloj, lambda: self.reproductor.mostrados)
        self.medidor.medir()  # la primera solo marca el principio
        self._escribir_medidas(MIDIENDO)
        self._medicion = self._medidas.set_interval(VENTANA_MEDIDAS, self._medir)

    def _medir(self) -> None:
        medidas = self.medidor.medir()
        if medidas is not None:  # el ancho es fijo: no hace falta recolocar nada
            self._escribir_medidas(texto_de_medidas(*medidas))

    def _escribir_medidas(self, texto: str) -> None:
        """Nada, si la interfaz se está cerrando y el texto ya no está en la pantalla."""
        if self._medidas.is_attached:
            self._medidas.update(texto, layout=False)

    def on_input_changed(self, event: Input.Changed) -> None:
        """Si la terminal no contestó a tiempo, su respuesta puede llegar ahora como si fueran
        teclas: se quita."""
        if self.respuestas.da1 is None:
            # El valor de ahora, no el del evento: pueden haber llegado más teclas entre medias.
            limpio = identidad.quitar_restos(event.input.value)
            if limpio != event.input.value:
                event.input.value = limpio
                event.input.cursor_position = len(limpio)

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
            self.emitir(self._cuadro)

    def emitir(self, imagen: bytes) -> None:
        """Escribe una imagen por el canal de salida de Textual."""
        (self._escribir or self._driver.write)(imagen)  # type: ignore[arg-type, union-attr]

    def post_display_hook(self) -> None:
        """Textual acaba de escribir en la pantalla. Si ha dibujado el hueco del logo, ha borrado la
        imagen: se repite."""
        if self.modo == "imagen" and self._hueco.tapado:
            self._hueco.tapado = False
            self._pintar()


# ---------------------------------------------------------------- arranque

@contextmanager
def terminal_restaurada(ademas: str = "") -> Iterator[None]:
    """Textual restaura la terminal al salir y ante un error suyo. Si aun así algo escapa (una
    interrupción en mal momento), se restauran aquí los modos y la pantalla; `ademas` son las
    secuencias propias de una interfaz."""
    modos = identidad.modos_de_windows if sys.platform == "win32" else identidad.modos_de_posix
    with modos(preparar=False):
        try:
            yield
        except BaseException:
            sys.__stdout__.write(ademas + RESTAURAR)
            sys.__stdout__.flush()
            raise


def conocer_terminal(interactivo: bool, interfaz: ConfigInterfaz,
                     carpeta_datos: Path) -> tuple[DatosTerminal, Respuestas, str | None]:
    """Lo que se sabe de la terminal, lo que contesta (si el logo puede llegar a ser una imagen) y
    el aviso de VS Code, si toca."""
    terminal = DatosTerminal(tty=interactivo, codificacion=sys.stdout.encoding,
                             columnas=shutil.get_terminal_size().columns,
                             pillow=identidad.pillow_disponible())
    if not identidad.conviene_consultar(terminal, os.environ):
        return terminal, Respuestas(), None
    respuestas = identidad.consultar_terminal()
    return terminal, respuestas, identidad.aviso_vscode(os.environ, interfaz.logo, respuestas,
                                                        carpeta_datos)


def captura_de_texto(app: InterfazBase, espera: float, tamano: tuple[int, int]) -> str:
    """La pantalla como texto, sin terminal, a los `espera` segundos, con el logo en reposo."""
    lineas: list[str] = []

    async def capturar(piloto) -> None:
        await piloto.pause()
        app.reproductor.cambiar("reposo")
        await piloto.pause(espera)
        lineas.extend(tira.text.rstrip() for tira in app.screen._compositor.render_strips())
        app.exit()

    app.run(headless=True, size=tamano, auto_pilot=capturar)
    return "\n".join(lineas)
