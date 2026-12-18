"""Interfaz de prueba a pantalla completa (fase 6b): vox --prueba-interfaz.

Comprueba si Textual y Sixel sirven para la interfaz definitiva. No habla con el modelo ni ejecuta
acciones: muestra la disposición y el logo animado, y mide la fluidez.

Cómo se pinta la imagen: Textual no sabe de Sixel, así que la cabecera deja libre el hueco del logo
y la aplicación escribe ahí cada fotograma, ya codificado, por el mismo canal de salida que usa
Textual (para que no se mezclen), y otra vez después de cada refresco de Textual
(`post_display_hook`). CAMBIOS_V4.md explica por qué no se usa el widget de textual-image.
"""

from __future__ import annotations

import os
import shutil
import sys
import time
from collections import deque
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path

from textual import events
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Input, Static

from . import identidad
from .config import ConfigInterfaz
from .identidad import CELDA, DURACION, ESTADOS, FONDO, FPS, DatosTerminal, Opciones, Respuestas

TITULO = "VOX Desk  v4"
AVISO_PRUEBA = "Interfaz de prueba: no ejecuta órdenes"
AYUDA = "F1 reposo · F2 pensando · F3 esperando · F4 ejecutando · F5 arranque · Esc salir"
AYUDA_CORTA = "F1–F5 estados · Esc salir"
AYUDA_MINIMA = "F1–F5 · Esc"
INTERVALO_MEDIDAS = 0.5  # segundos entre dos medidas
VENTANA_MEDIDAS = 2.0  # el contador da la media de estos últimos segundos
# Ancho fijo, para que la ayuda no cambie de versión cuando el número gana una cifra.
ANCHO_MEDIDAS = len("30 fps · 100,0 % CPU")
TAMANO_CAPTURA = (100, 24)
# Hasta que el contador tiene su media completa (la primera medida llega a los 0,5 s).
ESPERA_CAPTURA = INTERVALO_MEDIDAS + VENTANA_MEDIDAS + 0.2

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


def envolver_fotograma(sixel: str, fila: int, columna: int) -> str:
    """El fotograma en su sitio (desde 1), en una sola actualización de la pantalla y sin mover el
    cursor de Textual."""
    return f"\x1b[?2026h\x1b7\x1b[{fila};{columna}H{sixel}\x1b8\x1b[?2026l"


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


class Medidor:
    """Fotogramas por segundo y uso de procesador de este proceso (tanto por ciento de un núcleo):
    la media de los últimos `VENTANA_MEDIDAS` segundos y, del procesador, la de toda la sesión."""

    def __init__(self, reloj: Callable[[], float], mostrados: Callable[[], int],
                 tiempo_de_proceso: Callable[[], float] = time.process_time):
        self.reloj, self.mostrados, self.tiempo_de_proceso = reloj, mostrados, tiempo_de_proceso
        self._inicio = (reloj(), tiempo_de_proceso())
        self._muestras: deque[tuple[float, int, float]] = deque(
            maxlen=round(VENTANA_MEDIDAS / INTERVALO_MEDIDAS) + 1)

    def medir(self) -> tuple[float, float] | None:
        """Toma una muestra y da (fotogramas por segundo, procesador). None mientras no haya
        muestras de toda la ventana: una media más corta sería la del arranque."""
        self._muestras.append((self.reloj(), self.mostrados(), self.tiempo_de_proceso()))
        (t0, m0, p0), (t1, m1, p1) = self._muestras[0], self._muestras[-1]
        if len(self._muestras) < (self._muestras.maxlen or 0) or t1 <= t0:
            return None
        return (m1 - m0) / (t1 - t0), 100 * (p1 - p0) / (t1 - t0)

    def procesador_medio(self) -> float:
        transcurrido = self.reloj() - self._inicio[0]
        return (100 * (self.tiempo_de_proceso() - self._inicio[1]) / transcurrido
                if transcurrido > 0 else 0.0)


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
                 escribir: Callable[[str], None] | None = None):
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
        self._sixel = ""  # último fotograma pintado
        self._cursor = not interfaz.animacion  # el del logo en las versiones de texto

    # ------------------------------------------------------------ disposición

    def compose(self) -> ComposeResult:
        datos = self.datos
        with Horizontal(id="cabecera"):
            yield Static(id="logo", markup=False)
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
        if self.interfaz.animacion:
            self.set_interval(1 / FPS, self._fotograma)
        self.set_interval(INTERVALO_MEDIDAS, self._medir)

    def on_resize(self, event: events.Resize) -> None:
        ayuda, contador = linea_de_estado(event.size.width, self.datos.perfil)
        self.query_one("#ayuda", Static).update(ayuda)
        self.query_one("#medidas").display = contador
        modo = self._detectar(event.size.width)
        if modo != self.modo:
            self.modo = modo
            if modo not in self.modos_usados:
                self.modos_usados.append(modo)
            self._colocar_logo()

    def preparar(self) -> None:
        """Calcula los fotogramas antes de abrir, para no hacerlo durante la animación. También
        con la ventana estrecha: puede ensancharse después."""
        if self._detectar(identidad.COLUMNAS_MINIMAS) == "imagen":
            for estado in DURACION if self.interfaz.animacion else ("reposo",):
                self._imagenes(estado)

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
        self.reproductor.cambiar(estado)

    # ------------------------------------------------------------ logo

    def _colocar_logo(self) -> None:
        """Ajusta la cabecera al modo actual. El hueco del logo mide siempre lo mismo, para que el
        texto no se mueva; sin logo, desaparece."""
        self.query_one("#logo").display = self.modo != "ninguno"
        self._sixel = ""
        if self.modo == "imagen" and not self.interfaz.animacion:
            self._sixel = self._imagenes("reposo")[0]  # la imagen final
        self._escribir_logo()

    def _imagenes(self, estado: str) -> tuple[str, ...]:
        return identidad.fotogramas(estado, self.respuestas.celda or CELDA, self.tinta,
                                    self.respuestas.fondo or FONDO)

    def _escribir_logo(self) -> None:
        """Las versiones de texto; con la imagen, el hueco vacío."""
        lineas: tuple[str, ...] = ()
        if self.modo in ("texto", "ascii"):
            lineas = identidad.logo_en_texto(self._ascii, self._cursor)
        elif self.modo == "una_linea":
            lineas = (identidad.logo_en_una_linea(self._ascii, self._cursor),)
        self.query_one("#logo", Static).update("\n".join(lineas))

    def _fotograma(self) -> None:
        if self.modo == "ninguno":
            return
        indice = self.reproductor.avanzar()
        if indice is None:
            return
        estado = self.reproductor.estado
        if self.modo == "imagen":
            self._sixel = self._imagenes(estado)[indice]
            self._pintar()
            return
        cursor = identidad.opacidad_del_cursor(estado, indice / FPS) > 0.5
        if cursor != self._cursor:
            self._cursor = cursor
            self._escribir_logo()

    def _pintar(self) -> None:
        if not self._sixel or self._exit or not self._running or self._driver is None:
            return
        region = self.query_one("#logo", Static).region
        if region.area:
            escribir = self._escribir or self._driver.write
            escribir(envolver_fotograma(self._sixel, region.y + 1, region.x + 1))

    def post_display_hook(self) -> None:
        """Textual acaba de escribir en la pantalla: puede haber borrado el logo."""
        if self.modo == "imagen":
            self._pintar()

    # ------------------------------------------------------------ medidas

    def _medir(self) -> None:
        medidas = self.medidor.medir()
        if medidas is not None:
            self.query_one("#medidas", Static).update(
                f"{medidas[0]:.0f} fps · {con_coma(medidas[1])} % CPU")

    def on_unmount(self) -> None:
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
