"""La interfaz de `vox` a pantalla completa (fase 6b-C).

La cabecera, el logo, la caja y cómo se pintan las imágenes están en interfaz_base.py; la
transcripción, en transcripcion.py. Aquí, la conversación: cada orden es una tarea que llama a
`agente.enviar` en el bucle de eventos de Textual. El permiso de cada acción lo sigue decidiendo la
puerta de ejecución (catalogo.Puerta): la interfaz solo cambia por dónde entran las órdenes y por
dónde salen los textos.

Dos hilos: las acciones corren en el suyo (agente.en_hilo). Cuando la puerta pregunta
(`Interfaz.confirmar`) o hay una cuenta atrás (`Interfaz.cuenta_atras`), ese hilo espera a lo que
haga el usuario en la interfaz.

Las líneas que empiezan por «/» son comandos de la aplicación (comandos.py): no pasan por el agente.
Corren en su propio hilo, porque pueden pedir «confirmo» con la misma pregunta que las acciones.
/logo recompone la cabecera desde ese hilo (`Interfaz.recomponer`), en el de Textual.

Cancelar un turno (Esc) no corta nada a medias: se cancela la tarea, `Freno` no deja empezar más
acciones, se espera a la que esté en marcha y se anota en el historial del agente lo que pasó.
"""

from __future__ import annotations

import asyncio
import math
import os
import re
import threading
from collections.abc import Callable
from concurrent.futures import CancelledError, Future
from dataclasses import replace
from pathlib import Path
from typing import Any

from rich.console import RenderableType
from textual import events
from textual.binding import Binding
from textual.screen import Screen
from textual.widgets import Input, Static

from . import identidad
from .acciones import Resultado
from .agente import Eventos, en_hilo, espera_respuesta
from .catalogo import PALABRA_CONFIRMO
from .comandos import Comandos
from .config import SALIR, ConfigInterfaz
from .identidad import CELDA, FONDO
from .interfaz_base import (ANCHO_MEDIDAS, DatosInterfaz, InterfazBase, conocer_terminal,
                            ensamblar, terminal_restaurada)
from .motor import ErrorMotor, envolver_datos
from .registro import anotar_sin_accion
from .transcripcion import Transcripcion

ORDEN_DE_SALIR = "/exit"
ORDEN_DE_COMANDOS = "/comando"
PENSANDO = "…pensando"
CANCELANDO = "…cancelando: espero a que termine la acción en marcha"
CANCELADO = "(Cancelado.)"
PLAN_DESCARTADO = "(Plan descartado.)"
NOTA_CANCELADO = "(El usuario canceló esta orden antes de que terminara.)"
NO_EJECUTADA = "no se ejecutó: el usuario canceló la orden."
VIGILANCIA = 2.0  # segundos entre dos comprobaciones del hilo del logo
PASO_CUENTA = 0.1  # segundos entre dos miradas al reloj en la cuenta atrás

# Desplazamiento alternativo (DECSET 1007): sin captura del ratón, la terminal manda la rueda como
# flechas arriba y abajo.
RUEDA_COMO_FLECHAS, RUEDA_NORMAL = "\x1b[?1007h", "\x1b[?1007l"


class Freno:
    """Por aquí pasa cada acción del turno. Tras `cancelar` no empieza ninguna más, aunque la pida
    un hilo que ya estaba en marcha, y `esperar` da la vuelta cuando termina la que corría."""

    def __init__(self, ejecutar: Callable[[str, Any], Resultado]):
        self._ejecutar = ejecutar
        self._cambio = threading.Condition()
        self._en_marcha = 0
        self.cancelado = False

    def ejecutar(self, nombre: str, argumentos: Any) -> Resultado:
        with self._cambio:
            if self.cancelado:
                return Resultado(NO_EJECUTADA, es_error=True)
            self._en_marcha += 1
        try:
            return self._ejecutar(nombre, argumentos)
        finally:
            with self._cambio:
                self._en_marcha -= 1
                self._cambio.notify_all()

    def cancelar(self) -> None:
        with self._cambio:
            self.cancelado = True

    def soltar(self) -> None:
        with self._cambio:
            self.cancelado = False

    @property
    def en_marcha(self) -> bool:
        with self._cambio:
            return self._en_marcha > 0

    async def esperar(self) -> None:
        while self.en_marcha:
            await asyncio.sleep(0.05)


# ---------------------------------------------------------------- un turno cancelado

# Principio del resultado de una acción que sí llegó a ejecutarse.
_HECHAS = ("hecho", "lanzado", "deshecho", "falló")
_ACCION = re.compile(r"\b(?:accion|id)='(\w+)'")


def lo_que_se_hizo(historial: list[tuple[str, str]]) -> list[str]:
    """Una línea por acción ejecutada, con lo que da `Acciones.tomar_historial`. No están las que
    quedaron en espera, se rechazaron o se cancelaron."""
    lineas = []
    for llamada, resultado in historial:
        if resultado.startswith(_HECHAS):
            accion = _ACCION.search(llamada)
            nombre = accion.group(1) if accion else llamada.split("(", 1)[0]
            lineas.append(f"{nombre}: {resultado.splitlines()[0].removeprefix('hecho: ')}")
    return lineas


def anotar_cancelacion(agente: Any, orden: str, desde: int, hechas: list[str]) -> None:
    """Deja el historial del agente como si el turno hubiera terminado: la orden del usuario y una
    respuesta que dice que la canceló y lo que se hizo. Lo que hubiera a medias se quita: una
    llamada sin su resultado la rechazan los proveedores.

    La última respuesta pasa a ser esa nota, sin los resultados: ya no hay ningún Plan que un «sí»
    posterior pueda confirmar."""
    mensajes = agente._mensajes
    del mensajes[desde + 1:]
    if len(mensajes) == desde:  # se canceló antes de anotar la orden
        mensajes.append({"rol": "usuario", "texto": orden})
    nota = NOTA_CANCELADO
    if hechas:  # puede traer nombres de archivos: son datos
        nota += "\n\n" + envolver_datos("Se hizo:\n" + "\n".join(f"- {h}" for h in hechas))
    mensajes.append({"rol": "asistente", "textos": [nota], "llamadas": [], "nativo": None,
                     "cancelado": True})
    agente._ultima_respuesta = NOTA_CANCELADO


# ---------------------------------------------------------------- la aplicación

def filas_escritas(renderable: Any, alto: int) -> frozenset[int]:
    """Las filas de la pantalla (desde 1) en las que escribe un refresco de Textual: las de sus
    tramos o, si no los tiene, todas. No basta con saber qué widgets ha dibujado: también dibuja,
    sin escribirlos, los que están cerca de lo que cambia."""
    if renderable is None:
        return frozenset()
    tramos = getattr(renderable, "spans", None)
    return frozenset(range(1, alto + 1) if tramos is None else (y + 1 for y, _, _ in tramos))


class Interfaz(InterfazBase, Eventos):
    """`crear(interfaz)` da las acciones y el agente: las acciones preguntan con
    `interfaz.confirmar` e `interfaz.cuenta_atras`, y el agente le avisa de lo que hace."""

    AL_ABRIR, AL_CERRAR = RUEDA_COMO_FLECHAS, RUEDA_NORMAL
    BINDINGS = [
        Binding("escape,ctrl+c", "cancelar", priority=True),
        Binding("pageup", "paginas(-1)", priority=True),
        Binding("pagedown", "paginas(1)", priority=True),
        Binding("up", "lineas(-1)", priority=True),
        Binding("down", "lineas(1)", priority=True),
        Binding("end", "final", priority=True),
    ]
    CSS = InterfazBase.CSS + """
    #directorio { width: auto; margin-left: 2; }
    """

    def __init__(self, crear: Callable[[Interfaz], tuple[Any, Any]], datos: DatosInterfaz,
                 *args, **kwargs):
        super().__init__(datos, *args, **kwargs)
        self.transcripcion = Transcripcion(id="transcripcion")
        self.error: Exception | None = None  # el del motor al abrirse
        self._pregunta: Future[str] | None = None  # la confirmación que espera la puerta
        self._palabra = ""  # la que se espera: «sí» o «confirmo»
        self._cuenta: str | None = None  # el texto de la cuenta atrás
        self._tecla = threading.Event()  # la que para la cuenta atrás
        self._plan = False  # la última respuesta tiene un Plan sin contestar
        self._envio: asyncio.Task[str] | None = None  # la orden en curso
        self._escritas: frozenset[int] = frozenset()  # filas del último refresco de Textual
        self._salir_al_terminar = False
        self._abierto, self._cierre = asyncio.Event(), asyncio.Event()
        self._reabrir = False  # cerrar el motor y volver a abrirlo, sin salir
        self._sixel_marca = ""  # la marca de las órdenes como imagen
        self._clave_marca: tuple | None = None  # con qué filas, celda, colores y niveles
        self.acciones, self.agente = crear(self)
        self.comandos = Comandos(self.acciones, self.confirmar, self.agente.hay_plan,
                                 cabecera=self, progreso=self._progreso)
        self._freno = Freno(self.acciones.ejecutar)
        self.acciones.ejecutar = self._freno.ejecutar

    # ------------------------------------------------------------ disposición

    def componer_transcripcion(self) -> Transcripcion:
        return self.transcripcion

    def componer_derecha(self) -> Static:
        return Static(self.datos.carpeta, id="directorio", markup=False)

    def al_montar(self) -> None:
        self.begin_capture_print(self)  # los avisos del motor (reintentos...) van a stderr
        for aviso in self.datos.avisos:
            self.transcripcion.aviso(aviso)
        if self.datos.avisos:
            self.transcripcion.respuesta("")
        self._sesion = self.run_worker(self._abrir_motor(), name="motor")
        self.set_interval(VIGILANCIA, self._vigilar)

    def al_desmontar(self) -> None:
        """Nada de lo que espera un hilo se queda esperando; sin respuesta, no se confirma nada."""
        self._freno.cancelar()
        self._tecla.set()
        self._contestar("")

    def escribir_estado(self, ancho: int) -> None:
        perfil = f"perfil {self.datos.perfil} · "
        if self._cuenta is not None:
            versiones = [f"{self._cuenta} · cualquier tecla cancela", self._cuenta]
        elif self._pregunta is not None or self._plan:
            resto = f"esperando «{self._palabra if self._pregunta else 'sí'}» · Esc cancelar"
            versiones = [perfil + resto, resto]
        else:
            versiones = [f"{perfil}{ORDEN_DE_COMANDOS} · {ORDEN_DE_SALIR} · Esc cancelar",
                         f"{perfil}{ORDEN_DE_SALIR} salir · Esc cancelar",
                         f"{ORDEN_DE_SALIR} salir · Esc cancelar", f"{ORDEN_DE_SALIR} salir"]
        # El medidor ([interfaz] medir) tiene ancho fijo y va antes que la carpeta; si con él no
        # cabe ni la versión más corta, desaparece.
        medidor = ANCHO_MEDIDAS + 2 if self.interfaz.medir else 0
        izquierda = next((v for v in versiones if len(v) + medidor <= ancho), None)
        if izquierda is None:
            medidor = 0
            izquierda = next((v for v in versiones if len(v) <= ancho), versiones[-1])
        self.query_one("#ayuda", Static).update(izquierda)
        self.query_one("#medidas").display = bool(medidor)
        self.query_one("#directorio").display = (
            self._cuenta is None
            and len(izquierda) + medidor + 2 + len(self.datos.carpeta) <= ancho)

    def _vigilar(self) -> None:
        if self._compas.error is not None:
            raise self._compas.error

    # ------------------------------------------------------------ marca de las órdenes

    def _colocar_logo(self) -> None:
        super()._colocar_logo()
        if self.modo == "imagen":
            filas = self.interfaz.marca
            self._preparar_marca()
            self.transcripcion.fijar_marca(" " * identidad.columnas_de_la_marca(filas), filas)
        else:
            self.transcripcion.fijar_marca(identidad.marca_en_texto(self._ascii))

    def _preparar_marca(self) -> None:
        """La marca como imagen; solo se vuelve a calcular si cambian sus filas, la celda, los
        colores o los niveles."""
        clave = (self.interfaz.marca, self.respuestas.celda or CELDA, self.tinta,
                 self.respuestas.fondo or FONDO, self.interfaz.niveles)
        if clave != self._clave_marca:
            self._clave_marca = clave
            self._sixel_marca = identidad.marca(*clave)

    def _display(self, screen: Screen, renderable: RenderableType | None) -> None:
        self._escritas = filas_escritas(renderable, self.size.height)
        super()._display(screen, renderable)

    def post_display_hook(self) -> None:
        """Además del logo, las marcas. Lo que Textual escribe borra las que hubiera en esas filas;
        se pintan donde hay una orden ahora. Al desplazar o redimensionar escribe la transcripción
        entera, así que no queda ninguna en su sitio anterior."""
        super().post_display_hook()
        escritas, self._escritas = self._escritas, frozenset()
        if self.modo != "imagen" or self._exit or not self._running or self._driver is None:
            return
        filas = [fila for fila in self.transcripcion.filas_de_ordenes()
                 if not escritas.isdisjoint(range(fila, fila + self.interfaz.marca))]
        if filas:
            self.emitir(ensamblar(self._sixel_marca, filas))

    # ------------------------------------------------------------ estados

    def _poner_logo(self, estado: str) -> None:
        with self._candado:
            if self.reproductor.estado != estado:
                self.reproductor.cambiar(estado)

    def pensando(self) -> None:
        if not self._freno.cancelado:
            self._poner_logo("pensando")

    def ejecutando(self, accion: str) -> None:
        if not self._freno.cancelado:
            self._poner_logo("ejecutando")

    def listo(self) -> None:
        self._poner_logo("esperando" if espera_respuesta(self.agente._ultima_respuesta)
                         else "reposo")

    def _habilitar_caja(self, pista: str = "") -> None:
        caja = self.query_one("#entrada", Input)
        caja.placeholder, caja.disabled = pista, False
        caja.focus()
        self.escribir_estado(self.size.width)

    def _deshabilitar_caja(self) -> None:
        caja = self.query_one("#entrada", Input)
        caja.placeholder, caja.disabled = "", True
        self.escribir_estado(self.size.width)

    # ------------------------------------------------------------ motor y órdenes

    async def _abrir_motor(self) -> None:
        """Abre y cierra el motor en la misma tarea. La interfaz ya se puede usar mientras se abre:
        la primera orden espera. Lo vuelve a abrir si un perfil nuevo lo necesita."""
        try:
            abrir = True
            while abrir:
                async with self.agente:
                    self._abierto.set()
                    await self._cierre.wait()
                abrir = self._reabrir
                if abrir:
                    self._reabrir = False
                    self._cierre.clear()
        except ErrorMotor as error:
            self.error = error
        except asyncio.CancelledError:
            if not self._cierre.is_set():
                raise
        self.exit()

    def _cerrar(self) -> None:
        self._reabrir = False
        self._cierre.set()
        if not self._abierto.is_set():
            self._sesion.cancel()

    async def action_quit(self) -> None:
        """Ctrl+Q de Textual: lo mismo que /exit; con una orden en curso, la cancela antes."""
        if self._envio is None:
            self._cerrar()
            return
        self._salir_al_terminar = True
        self._contestar("")
        self._cancelar_turno()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        texto = event.value
        event.input.clear()
        if self._pregunta is not None:
            self._contestar(texto)
            return
        orden = texto.strip()
        if not orden or self._envio is not None:
            return
        if orden.lower() in SALIR | {ORDEN_DE_SALIR}:
            self._cerrar()
            return
        comando = self.comandos.comando_de(orden)
        if comando is not None:
            self._freno.soltar()
            self.transcripcion.siguiendo = True
            self.transcripcion.orden(orden)
            self._deshabilitar_caja()
            self.run_worker(self._atender_comando(comando), name="comando")
            return
        self._plan = False
        self._freno.soltar()
        self.transcripcion.siguiendo = True
        self.transcripcion.orden(orden)
        self.transcripcion.esperar(PENSANDO)
        desde = len(self.agente._mensajes)
        self._envio = asyncio.create_task(self._enviar(orden))
        self._deshabilitar_caja()
        self.run_worker(self._atender(orden, desde, self._envio), name="orden")

    async def _enviar(self, orden: str) -> str:
        await self._abierto.wait()
        return await self.agente.enviar(orden)

    async def _atender(self, orden: str, desde: int, envio: asyncio.Task[str]) -> None:
        """Espera la respuesta de una orden (o su cancelación) y la enseña. `desde`: los mensajes
        que tenía el historial del agente antes de ella."""
        respuesta = ""
        try:
            respuesta = await envio
        except asyncio.CancelledError:
            if not self._freno.cancelado or self._exit:  # no es Esc: se cierra la aplicación
                raise
        if self._freno.cancelado:
            respuesta = await self._rematar_cancelacion(orden, desde)
        else:
            self._plan = self.agente.hay_plan()
            if not self.acciones.tomar_historial():
                anotar_sin_accion(self.acciones, respuesta)
        self.transcripcion.esperar(None)
        self.transcripcion.respuesta(f"{respuesta}\n")
        self._envio = None
        if self._salir_al_terminar:
            self._cerrar()
        else:
            self._habilitar_caja()

    async def _atender_comando(self, linea: str) -> None:
        """Un comando de la aplicación: ni el agente ni su historial se enteran."""
        respuesta = await en_hilo(self.comandos.ejecutar, linea)
        if respuesta.salir:
            self._cerrar()
            return
        if respuesta.perfil:
            self._cambiar_perfil(respuesta.perfil)
        self.transcripcion.esperar(None)
        if respuesta.aviso:  # un valor que no vale: en gris
            self.transcripcion.aviso(f"{respuesta.texto}\n")
        else:
            self.transcripcion.respuesta(f"{respuesta.texto}\n")
        self.listo()
        self._habilitar_caja()

    def recomponer(self, interfaz: ConfigInterfaz) -> str:
        """/logo, desde el hilo del comando: [interfaz] nueva, aplicada en el de Textual. Devuelve
        el modo en que se ve el logo."""
        return self.call_from_thread(self.cambiar_interfaz, interfaz)

    def _progreso(self, texto: str) -> None:
        """Lo que dice un comando largo mientras avanza (/modelo probar), desde su hilo."""
        try:
            self.call_from_thread(self.transcripcion.respuesta, texto)
        except RuntimeError:  # la interfaz se está cerrando
            return
        self._poner_logo("pensando")

    def _cambiar_perfil(self, perfil: str) -> None:
        """La puerta ya tiene el perfil nuevo: lo muestran la cabecera y la línea de estado, y el
        agente recompone lo que sabe de él."""
        self.datos = replace(self.datos, perfil=perfil)
        self.query_one("#motor", Static).update(self.datos.motor)
        self._plan = False
        if self.agente.actualizar_perfil():
            self._abierto.clear()
            self._reabrir = True
            self._cierre.set()

    # ------------------------------------------------------------ cancelar

    def action_cancelar(self) -> None:
        """Esc y Ctrl+C: lo que esté en curso, de lo más concreto a lo más general. Nunca cierra."""
        caja = self.query_one("#entrada", Input)
        if self._pregunta is not None:
            caja.clear()
            self._contestar("")
        elif self._envio is not None:
            self._cancelar_turno()
        elif caja.value:
            caja.clear()
        elif self._plan:
            self._descartar_plan()

    def _cancelar_turno(self) -> None:
        if self._envio is None or self._freno.cancelado or self._envio.done():
            return
        self._freno.cancelar()
        self._envio.cancel()
        if self._freno.en_marcha:
            self.transcripcion.esperar(CANCELANDO)

    async def _rematar_cancelacion(self, orden: str, desde: int) -> str:
        """Espera a la acción en marcha, anota la cancelación y da lo que ve el usuario."""
        interrumpir = getattr(getattr(self.agente, "motor", None), "interrumpir", None)
        if interrumpir is not None:
            await interrumpir()
        await self._freno.esperar()
        historial = self.acciones.tomar_historial()
        hechas = lo_que_se_hizo(historial)
        anotar_cancelacion(self.agente, orden, desde, hechas)
        if not historial:
            anotar_sin_accion(self.acciones, CANCELADO)
        self._poner_logo("reposo")
        return "\n".join([CANCELADO, *(f"Se hizo: {h}" for h in hechas),
                          *self.acciones.pantalla_del_turno()])

    def _descartar_plan(self) -> None:
        """Esc con un Plan en pantalla: un «sí» posterior ya no lo confirma."""
        self.agente._ultima_respuesta = NOTA_CANCELADO
        self._plan = False
        self._poner_logo("reposo")
        self.transcripcion.aviso(f"{PLAN_DESCARTADO}\n")
        self.escribir_estado(self.size.width)

    # ------------------------------------------------------------ lo que pregunta la puerta

    def confirmar(self, mensaje: str) -> str:
        """La pregunta de la puerta (niveles 2 a 4), desde el hilo de la acción: la enseña y espera
        a la línea que escriba el usuario. Sin respuesta posible, cadena vacía (no se confirma)."""
        pregunta: Future[str] = Future()
        try:
            self.call_from_thread(self._preguntar, mensaje, pregunta)
            return pregunta.result()
        except (RuntimeError, CancelledError):  # la interfaz no está abierta o se está cerrando
            return ""

    def _preguntar(self, mensaje: str, pregunta: Future[str]) -> None:
        if self._freno.cancelado:
            pregunta.set_result("")
            return
        ultima = mensaje.rstrip().splitlines()[-1]
        confirmo = f"«{PALABRA_CONFIRMO}»" in ultima
        self._pregunta, self._palabra = pregunta, PALABRA_CONFIRMO if confirmo else "sí"
        self.transcripcion.siguiendo = True  # lo que se confirma tiene que verse
        self.transcripcion.esperar(None)
        self.transcripcion.respuesta(mensaje.rstrip())
        self._poner_logo("esperando")
        self._habilitar_caja(PALABRA_CONFIRMO if confirmo else "sí / no")

    def _contestar(self, linea: str) -> None:
        """Da a la puerta la línea del usuario, tal cual."""
        pregunta, self._pregunta = self._pregunta, None
        if pregunta is None:
            return
        if self._running and not self._exit:
            if linea.strip():
                self.transcripcion.orden(linea)
            self.transcripcion.esperar(PENSANDO)
            self._poner_logo("ejecutando")
            self._deshabilitar_caja()
        pregunta.set_result(linea)

    def cuenta_atras(self, segundos: int, aviso: str) -> bool:
        """La de apagar y reiniciar, desde el hilo de la acción, en la línea de estado. True si
        llega a cero; False con cualquier tecla o si la interfaz se cierra."""
        self._tecla.clear()
        reloj, quedan = self.reproductor.reloj, None
        fin = reloj() + segundos
        try:
            while (restante := fin - reloj()) > 0:
                if self._freno.cancelado or self._tecla.is_set():
                    return False
                if math.ceil(restante) != quedan:
                    quedan = math.ceil(restante)
                    self.call_from_thread(self._mostrar_cuenta, f"{aviso} en {quedan} s")
                self._tecla.wait(PASO_CUENTA)
            return not self._freno.cancelado and not self._tecla.is_set()
        except (RuntimeError, CancelledError):
            return False
        finally:
            self._cuenta = None
            self.call_later(self._mostrar_cuenta, None)

    def _mostrar_cuenta(self, texto: str | None) -> None:
        self._cuenta = texto
        self.escribir_estado(self.size.width)

    async def on_event(self, event: events.Event) -> None:
        if self._cuenta is not None and isinstance(event, (events.Key, events.Paste)):
            self._tecla.set()
            return
        await super().on_event(event)

    # ------------------------------------------------------------ desplazamiento y avisos

    def action_lineas(self, lineas: int) -> None:
        self.transcripcion.desplazar(lineas)

    def action_paginas(self, paginas: int) -> None:
        self.transcripcion.desplazar(paginas * max(1, self.transcripcion.size.height - 1))

    def action_final(self) -> None:
        """El final de la transcripción y, a la vez, el de lo escrito en la caja."""
        self.transcripcion.ir_al_final()
        self.query_one("#entrada", Input).action_end()

    def on_print(self, event: events.Print) -> None:
        if event.text.strip():
            self.transcripcion.aviso(event.text.rstrip())


def ejecutar(crear: Callable[[Interfaz], tuple[Any, Any]], datos: DatosInterfaz,
             interfaz: ConfigInterfaz, carpeta_datos: Path) -> int:
    """Abre la interfaz en la terminal de este proceso. Devuelve el código de salida; lanza
    `ErrorMotor` si el motor no se pudo abrir."""
    terminal, respuestas, aviso = conocer_terminal(True, interfaz, carpeta_datos)
    if aviso:
        datos = replace(datos, avisos=(*datos.avisos, aviso))
    app = Interfaz(crear, datos, terminal, os.environ, interfaz, respuestas)
    app.preparar()
    with terminal_restaurada(RUEDA_NORMAL):
        app.run(mouse=False)  # seleccionar y copiar son los de la terminal
    if app.error is not None:
        raise app.error
    return app.return_code or 0
