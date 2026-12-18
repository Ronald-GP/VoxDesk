"""Los ganchos que usa la interfaz (fase 6b-C): los avisos del agente (`Eventos`) y la interrupción
del motor sdk tras cancelar un turno. Sin red."""

from __future__ import annotations

import asyncio

import pytest

from voxdesk import motor as modulo_motor
from voxdesk.acciones import Acciones
from voxdesk.agente import Agente, Eventos, crear_agente
from voxdesk.config import ConfigMotor, Configuracion
from voxdesk.motor import Llamada, MotorSDK, RespuestaMotor, envolver_datos
from voxdesk.registro import RegistroAcciones


class Anotados(Eventos):
    def __init__(self):
        self.vistos = []

    def pensando(self):
        self.vistos.append("pensando")

    def ejecutando(self, accion):
        self.vistos.append(accion)

    def listo(self):
        self.vistos.append("listo")


class Motor:
    def __init__(self, *respuestas):
        self.respuestas = list(respuestas)

    async def responder(self, system, mensajes, herramientas):
        return self.respuestas.pop(0)


def llamar(*acciones):
    return RespuestaMotor(fin="herramientas", llamadas=[
        Llamada(str(n), nombre, argumentos) for n, (nombre, argumentos) in enumerate(acciones)])


def test_avisos_de_un_turno_con_herramientas_y_del_plan_confirmado(tmp_path):
    eventos = Anotados()
    acciones = Acciones(confirmar=lambda mensaje: "sí", registro=RegistroAcciones(None))
    crear = ("ejecutar_accion", {"accion": "crear_carpeta", "parametros": {
        "ruta_padre": tmp_path.as_posix(), "nombre": "fotos"}})
    agente = Agente(Motor(llamar(("listar_acciones", {}), crear), RespuestaMotor(["Entendí: crear."]),
                          RespuestaMotor(["Hecho."])), "prompt", acciones, eventos=eventos)
    asyncio.run(agente.enviar("crea fotos"))
    assert eventos.vistos == ["pensando", "listar_acciones", "crear_carpeta", "pensando", "listo"]
    eventos.vistos.clear()
    asyncio.run(agente.enviar("sí"))  # lo ejecuta la aplicación antes de preguntar al modelo
    assert eventos.vistos == ["crear_carpeta", "pensando", "listo"] and (tmp_path / "fotos").is_dir()
    eventos.vistos.clear()
    asyncio.run(agente.enviar("sí"))  # no confirma nada: ni modelo ni acciones
    assert eventos.vistos == ["listo"]


def test_sin_eventos_el_agente_es_el_de_siempre():
    agente = Agente(Motor(RespuestaMotor(["Hola."])), "prompt", Acciones(confirmar=lambda m: ""))
    assert asyncio.run(agente.enviar("hola")) == "Hola."


@pytest.mark.parametrize("motor", [
    ConfigMotor(proveedor="compatible", url_base="http://localhost:1/v1"), ConfigMotor()])
def test_crear_agente_pasa_los_eventos(motor, tmp_path):
    eventos = Anotados()
    acciones = Acciones(confirmar=lambda m: "", config=Configuracion(motor=motor))
    agente = crear_agente(tmp_path, acciones, system_prompt="", eventos=eventos)
    assert agente._eventos is eventos


# ---------------------------------------------------------------- motor sdk: turno cancelado

class ClienteSDK:
    """El cliente del SDK con su cola de mensajes: lo que no se lee de un turno se queda ahí."""

    def __init__(self, sdk):
        self.sdk, self.cola, self.enviados, self.interrupciones = sdk, asyncio.Queue(), [], 0
        self.responde = True

    def final(self):
        return self.sdk.ResultMessage(subtype="success", duration_ms=1, duration_api_ms=1,
                                      is_error=False, num_turns=1, session_id="s")

    def texto(self, texto):
        return self.sdk.AssistantMessage(content=[self.sdk.TextBlock(text=texto)], model="m")

    async def query(self, texto):
        self.enviados.append(texto)
        if texto.startswith("lenta"):
            self.cola.put_nowait(self.texto("a medias"))
        else:
            self.cola.put_nowait(self.texto(f"respuesta a {texto.splitlines()[0]}"))
            self.cola.put_nowait(self.final())

    async def interrupt(self):
        self.interrupciones += 1
        if self.responde:
            self.cola.put_nowait(self.final())

    async def receive_response(self):
        while True:
            mensaje = await self.cola.get()
            yield mensaje
            if isinstance(mensaje, self.sdk.ResultMessage):
                return


@pytest.fixture
def motor_sdk(tmp_path):
    sdk = pytest.importorskip("claude_agent_sdk")

    async def ejecutar(nombre, argumentos):
        raise AssertionError("no se llama")
    motor = MotorSDK("prompt", [], ejecutar, dir_app=tmp_path)
    return motor, lambda: ClienteSDK(sdk)


USUARIO = {"rol": "usuario", "texto": "lenta"}
CANCELADO = {"rol": "asistente", "textos": ["(Cancelada.)"], "llamadas": [], "nativo": None,
             "cancelado": True}


async def _cancelar_a_medias(motor):
    tarea = asyncio.create_task(motor.responder("", [USUARIO], []))
    await asyncio.sleep(0.02)
    tarea.cancel()
    with pytest.raises(asyncio.CancelledError):
        await tarea


def test_tras_cancelar_el_sdk_no_mezcla_los_turnos(motor_sdk):
    """Se interrumpe el turno y se descarta; la orden siguiente recibe su respuesta, y el SDK sabe
    que la anterior se canceló."""
    motor, cliente = motor_sdk

    async def prueba():
        motor._cliente = cliente()
        await motor.interrumpir()  # sin nada a medias, no hace nada
        assert motor._cliente.interrupciones == 0
        await _cancelar_a_medias(motor)
        await motor.interrumpir()
        assert motor._cliente.interrupciones == 1 and motor._cliente.cola.empty()
        respuesta = await motor.responder(
            "", [USUARIO, CANCELADO, {"rol": "usuario", "texto": "otra"}], [])
        assert respuesta.textos == ["respuesta a otra"]
        assert motor._cliente.enviados[-1] == f"otra\n\n{envolver_datos('(Cancelada.)')}"
        respuesta = await motor.responder("", [
            USUARIO, CANCELADO, {"rol": "usuario", "texto": "otra"},
            {"rol": "asistente", "textos": ["x"], "llamadas": [], "nativo": None},
            {"rol": "usuario", "texto": "tercera"}], [])
        assert motor._cliente.enviados[-1] == "tercera"  # la nota va una sola vez
    asyncio.run(prueba())


def test_si_el_sdk_tarda_en_interrumpirse_se_descarta_antes_de_la_orden_siguiente(motor_sdk,
                                                                                  monkeypatch):
    monkeypatch.setattr(modulo_motor, "ESPERA_INTERRUPCION", 0.05)
    motor, cliente = motor_sdk

    async def prueba():
        motor._cliente = cliente()
        motor._cliente.responde = False
        await _cancelar_a_medias(motor)
        await motor.interrumpir()  # no termina a tiempo
        asyncio.get_running_loop().call_later(
            0.05, motor._cliente.cola.put_nowait, motor._cliente.final())
        respuesta = await motor.responder("", [{"rol": "usuario", "texto": "otra"}], [])
        assert respuesta.textos == ["respuesta a otra"]
    asyncio.run(prueba())


def test_notas_de_los_turnos_cancelados_seguidos():
    from voxdesk.motor import _turnos_cancelados
    otra = {**CANCELADO, "textos": ["(Otra.)"]}
    assert _turnos_cancelados([USUARIO, CANCELADO, USUARIO, otra, USUARIO]) == ["(Cancelada.)",
                                                                                 "(Otra.)"]
    assert _turnos_cancelados([USUARIO]) == []
