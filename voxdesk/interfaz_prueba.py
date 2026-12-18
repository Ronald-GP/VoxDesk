"""Interfaz de prueba a pantalla completa (fase 6b): vox --prueba-interfaz.

Comprueba si Textual y Sixel sirven para la interfaz de `vox` en una terminal. No habla con el
modelo ni ejecuta acciones: muestra la disposición y el logo animado, y mide la fluidez. Todo lo que
comparte con la interfaz real está en interfaz_base.py.
"""

from __future__ import annotations

import os
import sys
from dataclasses import replace
from pathlib import Path

from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.widgets import Input, Static

from . import identidad, interfaz_base
from .config import ConfigInterfaz
from .identidad import ESTADOS, Opciones
# Lo compartido, también con su nombre de siempre en este módulo.
from .interfaz_base import (  # noqa: F401
    RESTAURAR,
    Compas,
    DatosInterfaz,
    InterfazBase,
    Medidor,
    Reproductor,
    SalidaConCuadros,
    abreviar,
    con_coma,
    conocer_terminal,
    cuadros,
    ensamblar,
    terminal_restaurada,
)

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


def linea_de_estado(ancho: int, perfil: str) -> tuple[str, bool]:
    """(ayuda, si se ve el contador) para una ventana de `ancho` columnas, siempre en una fila: la
    versión más larga que cabe entera al lado del contador. Si no cabe ni la mínima, el contador
    desaparece."""
    libre = ancho - ANCHO_MEDIDAS - 2
    for ayuda in (f"perfil {perfil} · {AYUDA}", f"perfil {perfil} · {AYUDA_CORTA}", AYUDA_MINIMA):
        if len(ayuda) <= libre:
            return ayuda, True
    return AYUDA_MINIMA, False


class InterfazPrueba(InterfazBase):
    BINDINGS = [
        *(Binding(f"f{n}", f"estado('{estado}')", priority=True)
          for n, estado in enumerate((*ESTADOS, "arranque"), 1)),
        Binding("escape,ctrl+c", "quit", priority=True),
        Binding("pageup", "desplazar(-1)", priority=True),
        Binding("pagedown", "desplazar(1)", priority=True),
    ]
    CSS = InterfazBase.CSS + """
    .aviso { color: ansi_bright_black; }
    #medidas { width: 20; margin-left: 2; text-align: right; }
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.medidor = Medidor(self.reproductor.reloj, lambda: self.reproductor.mostrados)
        self.resumen = ""

    # ------------------------------------------------------------ disposición

    def componer_transcripcion(self) -> VerticalScroll:
        avisos = [Static(aviso, classes="aviso", markup=False) for aviso in self.datos.avisos]
        return VerticalScroll(*avisos, Static(AVISO_PRUEBA, markup=False), id="transcripcion",
                              can_focus=False)

    def componer_derecha(self) -> Static:
        return Static("midiendo…", id="medidas", markup=False)

    def al_montar(self) -> None:
        # Desde aquí: sin contar la preparación.
        self.medidor = Medidor(self.reproductor.reloj, lambda: self.reproductor.mostrados)
        self.set_timer(PRIMERA_MEDIDA, self._empezar_a_medir)

    def escribir_estado(self, ancho: int) -> None:
        ayuda, contador = linea_de_estado(ancho, self.datos.perfil)
        self.query_one("#ayuda", Static).update(ayuda)
        self.query_one("#medidas").display = contador

    # ------------------------------------------------------------ entrada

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

    def al_desmontar(self) -> None:
        fluidez = (f"{con_coma(self.reproductor.fps_medios())} fotogramas por segundo de media · "
                   f"{self.reproductor.perdidos} perdidos" if self.reproductor.mostrados
                   else "sin animación")
        self.resumen = (
            f"Logo: {', '.join(self.modos_usados)} · {fluidez} · "
            f"{con_coma(self.medidor.procesador_medio())} % de procesador de media (de un núcleo)")


# ---------------------------------------------------------------- arranque

def captura_de_texto(app: InterfazPrueba, tamano: tuple[int, int] = TAMANO_CAPTURA) -> str:
    """La pantalla como texto: lo que muestra la orden si la salida no es una terminal."""
    return interfaz_base.captura_de_texto(app, ESPERA_CAPTURA, tamano)


def ejecutar(datos: DatosInterfaz, interfaz: ConfigInterfaz, opciones: Opciones, interactivo: bool,
             carpeta_datos: Path) -> int:
    """Abre la interfaz de prueba y, al salir, imprime el resumen. Devuelve el código de salida."""
    terminal, respuestas, aviso = conocer_terminal(interactivo, interfaz, opciones, carpeta_datos)
    if aviso:
        datos = replace(datos, avisos=(*datos.avisos, aviso))
    app = InterfazPrueba(datos, terminal, os.environ, interfaz, opciones, respuestas)
    if not interactivo:
        print(captura_de_texto(app))
        return 0
    app.preparar()
    with terminal_restaurada():
        app.run()
    if app.resumen:
        print(app.resumen)
    return app.return_code or 0
