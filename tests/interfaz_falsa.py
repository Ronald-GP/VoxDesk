"""La interfaz de `vox` para las pruebas: la de verdad, con el agente y la puerta de verdad y un
motor que responde con un guion, en el modo sin cabeza de Textual (sin terminal ni red)."""

from __future__ import annotations

import asyncio
import time

from textual.widgets import Input, Static

from voxdesk.acciones import Acciones
from voxdesk.agente import Agente
from voxdesk.config import Configuracion
from voxdesk.identidad import DatosTerminal, Respuestas
from voxdesk.interfaz import Interfaz
from voxdesk.interfaz_base import DatosInterfaz
from voxdesk.motor import Llamada, RespuestaMotor
from voxdesk.registro import RegistroAcciones

DATOS = DatosInterfaz("modelo-x", "estandar", False, "~/proyecto", ("Aviso: sale del equipo.",))
CON_SIXEL = Respuestas(da1=(62, 4), celda=(10, 20), fondo=(12, 12, 12))


class MotorGuion:
    """Cada paso: un texto, una lista de llamadas [(acción, parámetros)] o una función async que
    devuelve una de las dos cosas."""

    descripcion, modelo, esfuerzo, proveedor, url_base, local = "guion", "m", "", "x", "", True

    def __init__(self, *pasos):
        self.pasos, self.abierto, self.pedidos = list(pasos), None, []

    async def abrir(self):
        self.abierto = True

    async def cerrar(self):
        self.abierto = False

    async def responder(self, system, mensajes, herramientas):
        self.pedidos.append([dict(m) for m in mensajes])
        paso = self.pasos.pop(0)
        if callable(paso):
            paso = await paso()
        if isinstance(paso, str):
            return RespuestaMotor(textos=[paso])
        return RespuestaMotor(fin="herramientas", llamadas=[
            Llamada(str(n), "ejecutar_accion", {"accion": a, "parametros": p})
            for n, (a, p) in enumerate(paso)])


async def sin_fin():
    await asyncio.sleep(60)


class Reloj:
    ahora = 100.0

    def __call__(self) -> float:
        return self.ahora


def crear(*pasos, columnas=100, respuestas=Respuestas(), codificacion="utf-8", datos=DATOS,
          preparar=lambda acciones: None, **otros) -> Interfaz:
    def piezas(interfaz):
        acciones = Acciones(confirmar=interfaz.confirmar, cuenta_atras=interfaz.cuenta_atras,
                            registro=RegistroAcciones(None), config=Configuracion())
        preparar(acciones)
        return acciones, Agente(MotorGuion(*pasos), "prompt", acciones, eventos=interfaz)
    app = Interfaz(piezas, datos, DatosTerminal(True, columnas, codificacion), {},
                   respuestas=respuestas, **otros)
    app.estados = []
    cambiar = app.reproductor.cambiar
    app.reproductor.cambiar = lambda estado: (app.estados.append(estado), cambiar(estado))
    return app


def abrir(app: Interfaz, prueba, tamano=(100, 30)) -> None:
    async def correr():
        async with app.run_test(size=tamano) as piloto:
            await piloto.pause()
            await prueba(piloto)
    asyncio.run(correr())


async def hasta(piloto, condicion, limite=5.0) -> None:
    final = time.monotonic() + limite
    while not condicion():
        assert time.monotonic() < final, "no llegó a pasar"
        await piloto.pause(0.02)


async def escribir(piloto, texto: str) -> None:
    piloto.app.query_one(Input).value = texto
    await piloto.press("enter")
    await piloto.pause()


async def ordenar(piloto, texto: str) -> None:
    """Escribe una orden y espera a que termine."""
    await escribir(piloto, texto)
    await hasta(piloto, lambda: piloto.app._envio is None)
    await piloto.pause()


def textos(app: Interfaz) -> list[str]:
    return app.transcripcion.textos()


def estado(app: Interfaz) -> str:
    return str(app.query_one("#ayuda", Static).render())


def cabecera(app: Interfaz) -> str:
    return str(app.query_one("#motor", Static).render())


async def mandar(piloto, linea: str) -> None:
    """Escribe un comando y espera a que la caja vuelva a estar lista."""
    await escribir(piloto, linea)
    await hasta(piloto, lambda: not piloto.app.query_one(Input).disabled)
    await piloto.pause()
