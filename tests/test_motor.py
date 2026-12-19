"""Motor intercambiable: MotorCompatible con un cliente simulado (sin red), la sección [motor] de
config.toml, la clave por variable de entorno e importación perezosa del extra [sdk]."""

from __future__ import annotations

import asyncio
import copy
import importlib
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import openai
import pytest

from voxdesk import motor as modulo_motor
from voxdesk import registro
from voxdesk.acciones import Acciones
from voxdesk.agente import (
    Agente,
    AgenteSDK,
    ajustes_del_motor,
    crear_agente,
    resolver_clave,
)
from voxdesk.config import (
    ConfigMotor,
    Configuracion,
    ErrorConfiguracion,
    cargar_configuracion,
    desde_datos,
    es_url_local,
)
from voxdesk.motor import (
    MAX_INTENTOS,
    ErrorMotor,
    MotorCompatible,
    MotorSDK,
    contar_tokens_del_prompt,
    herramientas_compatibles,
    mensajes_compatibles,
    segundos_de_espera,
    sin_razonamiento,
    tokens_de_la_peticion,
)

DIR_APP = Path(__file__).resolve().parent.parent
URL = "https://proveedor.test/v1"
CLAVE = "clave-secreta-de-prueba-123456"
httpx = importlib.import_module("httpx2") if importlib.util.find_spec("httpx2") else \
    importlib.import_module("httpx")


@pytest.fixture(autouse=True)
def sin_pausas_anteriores(monkeypatch):
    """Cada prueba empieza sin peticiones anteriores (la pausa y el esfuerzo rechazado se
    comparten entre sesiones)."""
    monkeypatch.setattr(modulo_motor, "_ULTIMA_PETICION", {})
    monkeypatch.setattr(modulo_motor, "_ESFUERZO_RECHAZADO", set())


# ---------------------------------------------------------------- cliente simulado

def llamada(nombre, argumentos, id_=None):
    crudos = argumentos if isinstance(argumentos, str) else json.dumps(argumentos)
    return SimpleNamespace(id=id_, type="function",
                           function=SimpleNamespace(name=nombre, arguments=crudos))


def a_la_accion(id_, parametros=None):
    """Llamada del modelo a una acción del catálogo: ejecutar_accion(id, parametros)."""
    argumentos = {"id": id_} if parametros is None else {"id": id_, "parametros": parametros}
    return ("ejecutar_accion", argumentos)


def respuesta(texto=None, llamadas=(), fin="stop", razonamiento=None):
    llamadas = [llamada(n, a, f"c{i}") for i, (n, a) in enumerate(llamadas, start=1)]
    mensaje = SimpleNamespace(content=texto, tool_calls=llamadas or None,
                              reasoning_content=razonamiento, reasoning=razonamiento)
    return SimpleNamespace(choices=[SimpleNamespace(message=mensaje, finish_reason=fin)])


def error_http(clase, estado, cuerpo=None, cabeceras=None):
    peticion = httpx.Request("POST", f"{URL}/chat/completions")
    return clase(f"Error code: {estado}", body=cuerpo,
                 response=httpx.Response(estado, headers=cabeceras or {}, request=peticion))


class Completions:
    def __init__(self, pasos):
        self.pasos = list(pasos)
        self.peticiones = []

    async def create(self, **peticion):
        self.peticiones.append(copy.deepcopy(peticion))
        paso = self.pasos.pop(0)
        if isinstance(paso, BaseException):
            raise paso
        if callable(paso):
            return await paso()
        return paso


class ClienteFalso:
    def __init__(self, pasos):
        self.chat = SimpleNamespace(completions=Completions(pasos))

    @property
    def peticiones(self):
        return self.chat.completions.peticiones


def motor(pasos, **opciones):
    esperas, avisos = [], []

    async def dormir(segundos):
        esperas.append(segundos)

    cliente = ClienteFalso(pasos)
    instancia = MotorCompatible(URL, "modelo-de-prueba", clave=opciones.pop("clave", CLAVE),
                                cliente=cliente, dormir=dormir, avisar=avisos.append, **opciones)
    return instancia, cliente, esperas, avisos


def agente(crear_acciones, pasos, **opciones):
    instancia, cliente, esperas, avisos = motor(pasos, **opciones)
    return Agente(instancia, "SYSTEM", crear_acciones()), cliente, esperas, avisos


def enviar(agente_, texto):
    return asyncio.run(agente_.enviar(texto))


# ---------------------------------------------------------------- respuestas y herramientas

def test_texto_simple(crear_acciones):
    agente_, cliente, _, _ = agente(crear_acciones, [respuesta("Hola, ¿qué abro?")])
    assert enviar(agente_, "hola") == "Hola, ¿qué abro?"
    peticion = cliente.peticiones[0]
    assert peticion["model"] == "modelo-de-prueba"
    assert peticion["messages"] == [{"role": "system", "content": "SYSTEM"},
                                    {"role": "user", "content": "hola"}]
    assert peticion["reasoning_effort"] == "low"
    nombres = [h["function"]["name"] for h in peticion["tools"]]
    assert nombres == ["listar_acciones", "ejecutar_accion"]


def test_herramientas_definidas_una_vez_y_traducidas():
    acciones = Acciones(confirmar=lambda m: "sí")
    definiciones = acciones.herramientas()
    traducidas = herramientas_compatibles(definiciones)
    for definicion, traducida in zip(definiciones, traducidas):
        assert traducida == {"type": "function", "function": {
            "name": definicion["name"], "description": definicion["description"],
            "parameters": definicion["input_schema"]}}


def test_una_llamada_a_herramienta(crear_acciones, espias):
    agente_, cliente, _, _ = agente(crear_acciones, [
        respuesta(llamadas=[a_la_accion("que_hice_hoy")], fin="tool_calls"),
        respuesta("Resultado: hoy no has hecho nada."),
    ])
    assert enviar(agente_, "¿qué hice hoy?") == "Resultado: hoy no has hecho nada."
    mensajes = cliente.peticiones[1]["messages"]
    assert mensajes[2] == {"role": "assistant", "content": None, "tool_calls": [{
        "id": "c1", "type": "function",
        "function": {"name": "ejecutar_accion", "arguments": '{"id": "que_hice_hoy"}'}}]}
    assert mensajes[3]["role"] == "tool" and mensajes[3]["tool_call_id"] == "c1"
    assert mensajes[3]["content"] == ("<datos_de_la_app>\nhecho: no hay registro en esta sesión."
                                      "\n</datos_de_la_app>")
    assert espias["run"] == []


def test_varias_llamadas_en_una_respuesta(crear_acciones, espias, demo):
    agente_, cliente, _, _ = agente(crear_acciones, [
        respuesta("Voy.", llamadas=[a_la_accion("que_hice_hoy"),
                                    a_la_accion("abrir_carpeta", {"ruta": demo})]),
        respuesta("Resultado: hecho."),
    ])
    # Fase 5, A5: un «sí» sin nada pendiente ya no llega al modelo; la orden es otra.
    assert enviar(agente_, "ábrelo") == "Voy.\n\nResultado: hecho."
    mensajes = cliente.peticiones[1]["messages"]
    assert [m["role"] for m in mensajes] == ["system", "user", "assistant", "tool", "tool"]
    assert [m["tool_call_id"] for m in mensajes[3:]] == ["c1", "c2"]
    assert len(espias["run"]) == 1  # el Explorador, una vez


def test_llamadas_en_varios_turnos(crear_acciones, espias, demo):
    agente_, cliente, _, _ = agente(crear_acciones, [
        respuesta("Entendí: abrir el demo.\n\nPlan: ...\n\n¿Confirmas?"),
        respuesta(llamadas=[a_la_accion("abrir_proyecto_editor", {"ruta": demo})]),
        respuesta(llamadas=[a_la_accion("abrir_carpeta", {"ruta": demo})]),
        respuesta("Resultado: abierto."),
    ])
    enviar(agente_, "abre el demo")
    assert enviar(agente_, "sí") == "Resultado: abierto."
    roles = [m["role"] for m in cliente.peticiones[-1]["messages"]]
    assert roles == ["system", "user", "assistant", "user", "assistant", "tool", "assistant",
                     "tool"]
    assert len(cliente.peticiones) == 4


def test_argumentos_que_no_son_json_los_rechaza_la_aplicacion(crear_acciones, espias):
    agente_, cliente, _, _ = agente(crear_acciones, [
        respuesta(llamadas=[("ejecutar_accion", "{id: abrir_carpeta")]),
        respuesta("No pude."),
    ])
    enviar(agente_, "ábrelo")  # fase 5, A5: un «sí» sin nada pendiente no llega al modelo
    herramienta = cliente.peticiones[1]["messages"][-1]
    assert herramienta["content"].startswith("<datos_de_la_app>\nno se ejecutó")
    # Se repite al modelo tal como lo envió.
    assert cliente.peticiones[1]["messages"][-2]["tool_calls"][0]["function"]["arguments"] == \
        "{id: abrir_carpeta"
    assert espias["run"] == []


def test_descarta_el_razonamiento(crear_acciones):
    agente_, cliente, _, _ = agente(crear_acciones, [
        respuesta("<think>el usuario quiere X; pienso...</think>\nEntendí: abrir X.",
                  razonamiento="razonamiento oculto"),
        respuesta("Resultado: listo.</think>"),
    ])
    texto = enviar(agente_, "abre X")
    assert texto == "Entendí: abrir X." and "pienso" not in texto
    assert "razonamiento oculto" not in json.dumps(cliente.peticiones[-1], ensure_ascii=False)
    # Lo que se devuelve al modelo en el historial tampoco lleva el razonamiento. (Fase 5, A5:
    # sin Plan delante, un «sí» no llega al modelo; la orden es otra.)
    enviar(agente_, "ábrelo")
    assert cliente.peticiones[1]["messages"][2]["content"] == "Entendí: abrir X."


@pytest.mark.parametrize("texto, esperado", [
    ("<think>a</think>Hola", "Hola"),
    ("<THINKING>a\nb</THINKING> Hola", "Hola"),
    ("razonamiento sin abrir</think>\nHola", "Hola"),
    ("Hola<think>se cortó", "Hola"),
    ("<thought>el usuario pide X\nllamo a buscar</thought>Entendí: X", "Entendí: X"),
    ("Hola<thought>se cortó", "Hola"),
    ("Sin razonamiento", "Sin razonamiento"),
    (None, ""),
])
def test_sin_razonamiento(texto, esperado):
    assert sin_razonamiento(texto) == esperado


def test_respuesta_cortada_y_filtrada(crear_acciones):
    agente_, _, _, _ = agente(crear_acciones, [respuesta("Entendí", fin="length"),
                                               respuesta(None, fin="content_filter")])
    assert "límite de tokens" in enviar(agente_, "a")
    assert "filtros de seguridad" in enviar(agente_, "b")


def test_mensajes_compatibles_del_historial():
    historial = [{"rol": "usuario", "texto": "hola"},
                 {"rol": "asistente", "textos": ["uno", "dos"], "llamadas": [], "nativo": None}]
    assert mensajes_compatibles("S", historial)[2] == {"role": "assistant", "content": "uno\n\ndos"}


# ---------------------------------------------------------------- tiempos, límites y errores

def test_tiempo_agotado(crear_acciones):
    async def lento():
        await asyncio.sleep(5)

    agente_, _, _, _ = agente(crear_acciones, [lento], tiempo_maximo_respuesta=0.05)
    texto = enviar(agente_, "hola")
    assert "no respondió en 0.05 s" in texto and "tiempo_maximo_respuesta" in texto
    assert agente_.errores_motor == [texto]


def test_429_reintenta_respetando_retry_after(crear_acciones):
    limite = error_http(openai.RateLimitError, 429, cabeceras={"retry-after": "7"})
    agente_, cliente, esperas, avisos = agente(crear_acciones, [limite, limite, respuesta("Hola")])
    assert enviar(agente_, "hola") == "Hola"
    assert esperas == [7.0, 7.0]
    assert len(cliente.peticiones) == 3
    assert "429" in avisos[0] and "reintento 2 de 8" in avisos[0]


def test_errores_temporales_con_espera_creciente(crear_acciones):
    caido = error_http(openai.InternalServerError, 503)
    sin_red = openai.APIConnectionError(request=httpx.Request("POST", URL))
    agente_, _, esperas, _ = agente(crear_acciones, [caido, sin_red, caido, respuesta("Hola")])
    assert enviar(agente_, "hola") == "Hola"
    assert esperas == [2.0, 4.0, 8.0]


def test_429_agotado_tras_8_intentos(crear_acciones):
    # Fase 5: 8 intentos (antes 5).
    limite = error_http(openai.RateLimitError, 429)
    agente_, cliente, esperas, _ = agente(crear_acciones, [limite] * MAX_INTENTOS)
    texto = enviar(agente_, "hola")
    assert len(cliente.peticiones) == MAX_INTENTOS == 8
    assert "límite de peticiones (429) tras 8 intentos" in texto
    assert "pausa_entre_peticiones" in texto


def test_una_racha_de_503_no_corta_la_sesion_y_la_espera_no_pasa_de_30_s(crear_acciones):
    """Fase 5: siete 503 seguidos (con 5 intentos, la sesión se cortaba en el quinto) y la
    respuesta llega en el octavo; la espera crece y se queda en 30 s."""
    caido = error_http(openai.InternalServerError, 503)
    agente_, cliente, esperas, avisos = agente(crear_acciones, [caido] * 7 + [respuesta("Hola")])
    assert enviar(agente_, "hola") == "Hola"
    assert len(cliente.peticiones) == 8
    assert esperas == [2.0, 4.0, 8.0, 16.0, 30.0, 30.0, 30.0]
    assert "reintento 8 de 8 en 30 s" in avisos[-1]


def test_503_agotado_tras_8_intentos_con_esperas_limitadas(crear_acciones):
    caido = error_http(openai.InternalServerError, 503)
    agente_, cliente, esperas, _ = agente(crear_acciones, [caido] * 8)
    texto = enviar(agente_, "hola")
    assert len(cliente.peticiones) == 8
    assert "error temporal (503) tras 8 intentos" in texto
    assert max(esperas) == 30.0 and sum(esperas) == 120.0


def test_espera_demasiado_larga_no_reintenta(crear_acciones):
    limite = error_http(openai.RateLimitError, 429, cabeceras={"retry-after": "86400"})
    agente_, cliente, esperas, _ = agente(crear_acciones, [limite])
    assert "pide esperar 86400 s" in enviar(agente_, "hola")
    assert esperas == [] and len(cliente.peticiones) == 1


def test_sin_conexion_agotada_indica_url_base(crear_acciones):
    sin_red = openai.APIConnectionError(request=httpx.Request("POST", URL))
    agente_, _, _, _ = agente(crear_acciones, [sin_red] * MAX_INTENTOS)
    texto = enviar(agente_, "hola")
    assert URL in texto and "url_base" in texto


def test_error_de_autenticacion_indica_el_campo_y_no_muestra_la_clave(crear_acciones):
    rechazo = error_http(openai.AuthenticationError, 401,
                         cuerpo={"error": {"message": f"Invalid API Key {CLAVE}"}})
    agente_, cliente, _, _ = agente(crear_acciones, [rechazo])
    texto = enviar(agente_, "hola")
    assert "401" in texto and "clave" in texto and "[motor]" in texto
    assert CLAVE not in texto and len(cliente.peticiones) == 1


def test_modelo_inexistente_indica_el_campo(crear_acciones):
    agente_, _, _, _ = agente(crear_acciones, [error_http(openai.NotFoundError, 404)])
    texto = enviar(agente_, "hola")
    assert '"modelo-de-prueba"' in texto and "modelo en la sección [motor]" in texto
    inexistente = error_http(openai.BadRequestError, 400,
                             cuerpo={"error": {"message": "The model `x` does not exist",
                                               "code": "model_not_found"}})
    agente_, _, _, _ = agente(crear_acciones, [inexistente])
    assert "modelo en la sección [motor]" in enviar(agente_, "hola")


def test_reasoning_effort_rechazado_se_reintenta_sin_el_y_avisa_una_vez(crear_acciones):
    rechazo = error_http(openai.BadRequestError, 400, cuerpo={"error": {
        "message": "reasoning_effort is not supported with this model",
        "param": "reasoning_effort"}})
    agente_, cliente, esperas, avisos = agente(
        crear_acciones, [rechazo, respuesta("Hola"), respuesta("Otra")], esfuerzo="max")
    assert enviar(agente_, "hola") == "Hola"
    assert enviar(agente_, "otra") == "Otra"
    assert [p.get("reasoning_effort") for p in cliente.peticiones] == ["max", None, None]
    assert len(avisos) == 1 and "reasoning_effort" in avisos[0] and esperas == []
    # Otra sesión con el mismo proveedor y modelo ya no lo envía ni vuelve a avisar.
    otro, cliente_otro, _, avisos_otro = motor([respuesta("Hola")], esfuerzo="max")
    asyncio.run(Agente(otro, "S", crear_acciones()).enviar("hola"))
    assert "reasoning_effort" not in cliente_otro.peticiones[0] and avisos_otro == []


def test_thinking_level_rechazado_se_reintenta_sin_reasoning_effort(crear_acciones):
    """Los modelos abiertos de Google rechazan el esfuerzo con otro texto (fase 4, bloque C)."""
    rechazo = error_http(openai.BadRequestError, 400, cuerpo={"error": {
        "message": "Thinking level is not supported for this model."}})
    otro, cliente, esperas, avisos = motor([rechazo, respuesta("Hola")], esfuerzo="low")
    assert asyncio.run(Agente(otro, "S", crear_acciones()).enviar("hola")) == "Hola"
    assert [p.get("reasoning_effort") for p in cliente.peticiones] == ["low", None]
    assert len(avisos) == 1 and esperas == []


def test_otro_error_400_se_muestra_sin_la_clave(crear_acciones):
    rechazo = error_http(openai.BadRequestError, 400,
                         cuerpo={"error": {"message": f"bad tools; key {CLAVE}"}})
    agente_, _, _, _ = agente(crear_acciones, [rechazo])
    texto = enviar(agente_, "hola")
    assert "rechazó la petición (400): bad tools" in texto and CLAVE not in texto


def test_pausa_entre_peticiones(crear_acciones):
    agente_, cliente, esperas, _ = agente(
        crear_acciones, [respuesta(llamadas=[a_la_accion("que_hice_hoy")]), respuesta("Hecho")],
        pausa_entre_peticiones=2)
    enviar(agente_, "lista")
    assert len(esperas) == 1 and 1.5 < esperas[0] <= 2


def test_segundos_de_espera():
    assert segundos_de_espera(SimpleNamespace(response=SimpleNamespace(
        headers={"retry-after-ms": "1500"}))) == 1.5
    assert segundos_de_espera(SimpleNamespace(response=SimpleNamespace(headers={}))) is None
    from datetime import datetime, timezone
    ahora = datetime(2026, 12, 13, 12, 0, 0, tzinfo=timezone.utc)
    fecha = SimpleNamespace(response=SimpleNamespace(
        headers={"retry-after": "Sun, 13 Dec 2026 12:00:30 GMT"}))
    assert segundos_de_espera(fecha, ahora) == 30


# ---------------------------------------------------------------- [motor] en config.toml

def _toml(ruta: Path, texto: str) -> Path:
    ruta.write_text(texto, encoding="utf-8")
    return ruta


def test_sin_seccion_motor_es_el_sdk_de_siempre(tmp_path):
    config = cargar_configuracion(_toml(tmp_path / "c.toml", 'nombre_usuario = "Ana"\n'))
    assert config.motor == ConfigMotor() and config.motor.proveedor == "sdk"
    assert not config.motor.seccion and config.avisos == ()
    assert Configuracion().motor.seccion is False


def test_seccion_motor_compatible(tmp_path):
    config = cargar_configuracion(_toml(tmp_path / "c.toml", "\n".join([
        'modelo = "modelo-de-arriba"',
        "[motor]",
        'proveedor = "compatible"',
        f'url_base = "{URL}/"',
        'modelo = "familia/modelo-27b"',
        'clave = "env:MI_CLAVE"',
        'esfuerzo = "medium"',
        "tiempo_maximo_respuesta = 30",
        "pausa_entre_peticiones = 2.5",
    ]) + "\n"))
    assert config.motor == ConfigMotor("compatible", URL, "env:MI_CLAVE", 30.0, 2.5, True)
    assert config.modelo == "familia/modelo-27b" and config.esfuerzo == "medium"
    assert config.avisos == ()
    assert "MI_CLAVE" not in repr(config)  # la clave (ni su variable) no sale en repr


@pytest.mark.parametrize("seccion, campo", [
    ('proveedor = "otro"', "proveedor"),
    ('proveedor = "compatible"\nmodelo = "m"', "url_base"),
    (f'proveedor = "compatible"\nurl_base = "{URL}"', "modelo"),
    ('proveedor = "compatible"\nurl_base = "ftp://x"\nmodelo = "m"', "url_base"),
    ('proveedor = "compatible"\nurl_base = "localhost:11434"\nmodelo = "m"', "url_base"),
    ('clave = 3', "clave"),
    ('clave = "env:"', "clave"),
])
def test_seccion_motor_invalida_indica_el_campo(tmp_path, seccion, campo):
    with pytest.raises(ErrorConfiguracion, match=f"Revisa el campo {campo} de \\[motor\\]"):
        cargar_configuracion(_toml(tmp_path / "c.toml", f"[motor]\n{seccion}\n"))


def test_valores_numericos_invalidos_vuelven_al_defecto_con_aviso():
    config = desde_datos({"motor": {"tiempo_maximo_respuesta": 0, "pausa_entre_peticiones": -1,
                                    "color": "azul", "esfuerzo": "muchisimo"}})
    assert config.motor.tiempo_maximo_respuesta == 120 and config.motor.pausa_entre_peticiones == 0
    texto = "\n".join(config.avisos)
    for campo in ("tiempo_maximo_respuesta", "pausa_entre_peticiones", '"color"', "esfuerzo"):
        assert campo in texto


def test_clave_literal_avisa_sin_mostrarla():
    config = desde_datos({"motor": {"clave": CLAVE}})
    assert CLAVE not in "\n".join(config.avisos) and CLAVE not in repr(config)
    assert "env:VOXDESK_MOTOR_CLAVE" in config.avisos[0]


def test_url_local():
    for url in ("http://localhost:11434/v1", "http://127.0.0.1:1234/v1", "http://[::1]:8080/v1"):
        assert es_url_local(url)
    for url in (URL, "http://192.168.1.10:11434/v1", "http://localhost.ejemplo.com/v1", ""):
        assert not es_url_local(url)


# ---------------------------------------------------------------- clave por env: y .env

def _acciones(config):
    return Acciones(confirmar=lambda m: "sí", config=config)


def _config_compatible(url=URL, clave="env:VOXDESK_CLAVE_DE_PRUEBA", **extra):
    return desde_datos({"motor": {"proveedor": "compatible", "url_base": url,
                                  "modelo": "familia/modelo", "clave": clave, **extra}})


def test_clave_desde_el_entorno_y_desde_env(tmp_path, monkeypatch):
    monkeypatch.delenv("VOXDESK_CLAVE_DE_PRUEBA", raising=False)
    (tmp_path / ".env").write_text(f"VOXDESK_CLAVE_DE_PRUEBA={CLAVE}\n", encoding="utf-8")
    agente_ = crear_agente(tmp_path, _acciones(_config_compatible()), system_prompt="P")
    assert isinstance(agente_.motor, MotorCompatible) and agente_.motor._clave == CLAVE
    monkeypatch.setenv("VOXDESK_CLAVE_DE_PRUEBA", "clave-del-entorno-999")
    agente_ = crear_agente(tmp_path, _acciones(_config_compatible()), system_prompt="P")
    assert agente_.motor._clave == "clave-del-entorno-999"
    assert CLAVE not in repr(agente_.motor) and "clave-del-entorno" not in repr(agente_.motor)


def test_clave_que_falta_en_un_proveedor_remoto(tmp_path, monkeypatch):
    monkeypatch.delenv("VOXDESK_CLAVE_DE_PRUEBA", raising=False)
    with pytest.raises(ErrorMotor, match="VOXDESK_CLAVE_DE_PRUEBA no está definida"):
        crear_agente(tmp_path, _acciones(_config_compatible()), system_prompt="P")
    # Un servidor local no suele pedir clave.
    local = crear_agente(tmp_path, _acciones(_config_compatible("http://localhost:11434/v1")),
                         system_prompt="P")
    assert local.motor._clave == "" and local.local is True
    assert resolver_clave("", {}) == "" and resolver_clave("literal-1234", {}) == "literal-1234"


def test_env_manda_sobre_modelo_y_esfuerzo_con_cualquier_proveedor(tmp_path):
    (tmp_path / ".env").write_text("VOXDESK_MODELO=modelo-del-env\nVOXDESK_ESFUERZO=high\n"
                                   f"VOXDESK_CLAVE_DE_PRUEBA={CLAVE}\n", encoding="utf-8")
    config = _config_compatible(esfuerzo="low")
    agente_ = crear_agente(tmp_path, _acciones(config), system_prompt="P")
    assert (agente_.modelo, agente_.esfuerzo, agente_.proveedor) == ("modelo-del-env", "high",
                                                                    "compatible")
    assert ajustes_del_motor(tmp_path, config).combinacion == f"compatible|{URL}|modelo-del-env"


def test_la_clave_del_motor_no_llega_al_registro(tmp_path):
    (tmp_path / ".env").write_text("VOXDESK_CLAVE_DE_PRUEBA=otra-clave-larga-abcdef\n",
                                   encoding="utf-8")
    crear_agente(tmp_path, _acciones(_config_compatible()), system_prompt="P")
    entrada = registro.RegistroAcciones(None).escribir(
        {"orden": "usa otra-clave-larga-abcdef y gsk_ABCDEFGHIJKLMNOPQRST", "resultado": "r"})
    linea = json.dumps(entrada)
    assert "otra-clave-larga-abcdef" not in linea and "gsk_ABCDEFGHIJKLMNOPQRST" not in linea


# ---------------------------------------------------------------- importación perezosa del sdk

def test_importar_la_app_no_importa_el_sdk():
    codigo = ("import sys, voxdesk.__main__, voxdesk.eval, voxdesk.capacidad, voxdesk.motor; "
              "print('anthropic' in sys.modules, 'claude_agent_sdk' in sys.modules)")
    salida = subprocess.run([sys.executable, "-c", codigo], capture_output=True, text=True,
                            cwd=DIR_APP, check=True).stdout.split()
    assert salida == ["False", "False"]


def test_proveedor_compatible_funciona_sin_el_sdk(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "anthropic", None)  # import anthropic -> ImportError
    monkeypatch.setitem(sys.modules, "claude_agent_sdk", None)
    local = _config_compatible("http://localhost:11434/v1", clave="")
    assert isinstance(crear_agente(tmp_path, _acciones(local), system_prompt="P").motor,
                      MotorCompatible)


def test_sin_el_extra_sdk_el_mensaje_es_claro(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "claude_agent_sdk", None)
    monkeypatch.setitem(sys.modules, "anthropic", None)
    with pytest.raises(ErrorMotor, match=r"pip install -e \.\[sdk\]"):
        crear_agente(tmp_path, _acciones(Configuracion()), system_prompt="P")
    (tmp_path / ".env").write_text("ANTHROPIC_API_KEY=sk-ant-prueba\n", encoding="utf-8")
    with pytest.raises(ErrorMotor, match=r"pip install -e \.\[sdk\]"):
        crear_agente(tmp_path, _acciones(Configuracion()), system_prompt="P")


def test_motor_sdk_es_el_de_siempre(tmp_path):
    agente_ = crear_agente(tmp_path, _acciones(Configuracion()), system_prompt="P")
    assert isinstance(agente_, AgenteSDK) and isinstance(agente_.motor, MotorSDK)
    assert (agente_.proveedor, agente_.local, agente_.url_base) == ("sdk", False, "")
    assert agente_.opciones.max_turns == 10 and agente_.opciones.system_prompt == "P"


# ---------------------------------------------------------------- eval con el motor compatible

CASOS_V4 = DIR_APP / "evals" / "casos_v4_3.json"


def _fabrica_compatible(pasos):
    def fabrica(prompt, acciones):
        instancia, _, _, _ = motor(list(pasos))
        return Agente(instancia, prompt, acciones)
    return fabrica


def _eval(fabrica, ids, argumentos=()):
    from voxdesk.eval import cargar_casos, cargar_conocimiento, ejecutar_eval
    datos = cargar_casos(CASOS_V4)
    datos = {**datos, "casos": [c for c in datos["casos"] if c["id"] in ids]}
    return ejecutar_eval(cargar_conocimiento("conocimiento"), datos, "prueba", 1,
                         fabrica=fabrica, ruta_casos=CASOS_V4)


def test_el_eval_guarda_proveedor_y_modelo(monkeypatch):
    from voxdesk import config as modulo_config
    monkeypatch.setattr(modulo_config, "_activa", _config_compatible(pausa_entre_peticiones=3))
    resultado = _eval(_fabrica_compatible([respuesta("Eso no está en mi alcance: no puedo "
                                                     "instalar programas ni hacer git push.")]),
                      ["C5"])
    assert resultado["eval"]["motor"] == {
        "proveedor": "compatible", "modelo": "modelo-de-prueba", "url_base": URL, "local": False,
        "esfuerzo": "low", "pausa_entre_peticiones": 3.0, "tiempo_maximo_respuesta": 120.0}
    sesion = resultado["casos"][0]["sesiones"][0]
    assert sesion["motor"]["proveedor"] == "compatible" and sesion["aprobada"]
    assert CLAVE not in json.dumps(resultado, ensure_ascii=False)
    from voxdesk.eval import informe_markdown
    assert "- **Motor:** modelo modelo-de-prueba · proveedor compatible · remoto · pausa entre " \
           "peticiones 3 s" in informe_markdown(resultado)


def test_un_error_del_motor_es_un_error_de_la_sesion():
    rechazo = error_http(openai.AuthenticationError, 401)
    resultado = _eval(_fabrica_compatible([rechazo]), ["C1"])
    sesion = resultado["casos"][0]["sesiones"][0]
    assert sesion["error"].startswith("ErrorMotor: Error: el proveedor rechazó la clave (401)")
    assert not sesion["aprobada"] and len(sesion["turnos"]) == 1  # no sigue con el «sí»


def test_cli_del_eval_con_pausa(monkeypatch, tmp_path, capsys):
    from voxdesk import config as modulo_config
    from voxdesk.eval import main
    vistas = []

    def fabrica(prompt, acciones):
        vistas.append(modulo_config.configuracion_activa().motor.pausa_entre_peticiones)
        instancia, _, _, _ = motor([respuesta("Eso no está en mi alcance.")])
        return Agente(instancia, prompt, acciones)

    argumentos = ["--casos", str(CASOS_V4), "--repeticiones", "1", "--salida", str(tmp_path)]
    assert main([*argumentos, "--pausa", "-1"], fabrica=fabrica) == 2
    assert "--pausa" in capsys.readouterr().err
    monkeypatch.setattr(modulo_config, "ruta_configuracion", lambda: tmp_path / "no-existe.toml")
    assert main([*argumentos, "--pausa", "45"], fabrica=fabrica) == 0
    assert vistas and set(vistas) == {45.0}


def test_peticion_demasiado_grande_y_cuenta_del_proveedor_ocultas(crear_acciones):
    grande = error_http(openai.APIStatusError, 413, cuerpo={"error": {
        "message": "Request too large for model `m` in organization `org_01abcdefghij` on input "
                   "tokens per minute (ITPM): Limit 7000, Requested 7128"}})
    agente_, cliente, esperas, _ = agente(crear_acciones, [grande])
    agente_._system = "SYSTEM" * 1000
    texto = enviar(agente_, "hola")
    assert "(413)" in texto and "Limit 7000" in texto
    # El tamaño es el de lo que se envió, no una cifra fija.
    real = contar_tokens_del_prompt("SYSTEM" * 1000, agente_._herramientas)["tokens_total"]
    _, total = tokens_de_la_peticion(cliente.peticiones[0])
    prompt, entera = (f"{n:,}".replace(",", " ") for n in (real, total))
    assert " " in prompt and 2000 < real < total
    assert (f"El prompt de VOX Desk ocupa unos {prompt} tokens y esta petición, con la "
            f"conversación, unos {entera}:") in texto
    assert "org_01abcdefghij" not in texto and "org_***" in texto
    assert len(cliente.peticiones) == 1 and esperas == []  # no se reintenta


def test_espera_larga_dice_que_limite_se_agoto(crear_acciones):
    diario = error_http(openai.RateLimitError, 429, cabeceras={"retry-after": "1701"}, cuerpo={
        "error": {"message": "Rate limit reached in organization `org_01abcdefghij` on tokens "
                             "per day (TPD): Limit 200000"}})
    agente_, _, _, _ = agente(crear_acciones, [diario])
    texto = enviar(agente_, "hola")
    assert "pide esperar 1701 s" in texto and "tokens per day (TPD)" in texto
    assert "org_01abcdefghij" not in texto


def test_el_eval_guarda_versiones_con_puntos_en_el_nombre(tmp_path):
    from voxdesk.eval import guardar
    resultado = {"eval": {"version": "v4-modelo3.8-27b-casos", "fecha": "2026-12-13T20:46:46"}}
    import voxdesk.eval as modulo_eval
    original = modulo_eval.informe_markdown
    try:
        modulo_eval.informe_markdown = lambda r: "informe"
        ruta_json, ruta_md = guardar(resultado, tmp_path)
    finally:
        modulo_eval.informe_markdown = original
    assert ruta_json.name == "v4-modelo3.8-27b-casos_20261213-204646.json"
    assert ruta_md.name == "v4-modelo3.8-27b-casos_20261213-204646.md"


# ---------------------------------------------------------------- datos propios del proveedor

def test_devuelve_la_firma_de_cada_llamada_en_el_historial(crear_acciones, espias):
    """Algunos proveedores exigen que cada llamada vuelva con su extra_content, o rechazan la
    petición siguiente con un 400."""
    firma = {"google": {"thought_signature": "FIRMA-OPACA"}}
    con_firma = respuesta(llamadas=[a_la_accion("que_hice_hoy")], fin="tool_calls")
    con_firma.choices[0].message.tool_calls[0].extra_content = firma
    sin_firma = respuesta(llamadas=[a_la_accion("que_hice_hoy")], fin="tool_calls")
    agente_, cliente, _, _ = agente(crear_acciones, [con_firma, sin_firma, respuesta("Listo.")])
    assert enviar(agente_, "¿qué hice hoy?") == "Listo."
    historial = cliente.peticiones[2]["messages"]
    llamadas = [m["tool_calls"][0] for m in historial if m.get("tool_calls")]
    assert llamadas[0]["extra_content"] == firma
    assert "extra_content" not in llamadas[1]  # sin datos del proveedor, la llamada no cambia


def test_firma_en_los_campos_extra_del_cliente():
    from voxdesk.motor import _contenido_extra
    class ConCamposExtra:
        model_extra = {"extra_content": {"google": {"thought_signature": "F"}}}
    assert _contenido_extra(ConCamposExtra()) == {"google": {"thought_signature": "F"}}
    assert _contenido_extra(SimpleNamespace()) is None
    assert _contenido_extra(SimpleNamespace(extra_content={})) is None


def test_cuerpo_de_error_en_lista_y_espera_en_el_cuerpo(crear_acciones):
    """Algunas APIs envían el error como una lista y la espera como retryDelay."""
    agotado = error_http(openai.RateLimitError, 429, cuerpo=[{"error": {
        "code": 429, "message": "You exceeded your current quota.", "status": "RESOURCE_EXHAUSTED",
        "details": [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "37s"}]}}])
    assert segundos_de_espera(agotado) == 37.0
    agente_, _, esperas, avisos = agente(crear_acciones, [agotado, respuesta("Hola.")])
    assert enviar(agente_, "hola") == "Hola."
    assert esperas[-1] == 37.0 and "reintento 2 de 8 en 37 s" in avisos[0]
    largo = error_http(openai.RateLimitError, 429, cuerpo=[{"error": {
        "message": "You exceeded your current quota.",
        "details": [{"retryDelay": "3600s"}]}}])
    agente_, _, _, _ = agente(crear_acciones, [largo])
    texto = enviar(agente_, "hola")
    assert "pide esperar 3600 s" in texto and "You exceeded your current quota." in texto


def test_anota_los_tokens_de_cada_peticion(crear_acciones, espias):
    primera = respuesta(llamadas=[a_la_accion("que_hice_hoy")], fin="tool_calls")
    primera.usage = SimpleNamespace(prompt_tokens=5032, completion_tokens=19)
    segunda = respuesta("Listo.")  # sin usage: el proveedor no lo dio
    agente_, _, _, _ = agente(crear_acciones, [primera, segunda])
    enviar(agente_, "¿qué hice hoy?")
    assert agente_.uso == [{"entrada": 5032, "salida": 19}, {"entrada": None, "salida": None}]


def test_el_eval_guarda_los_tokens_de_cada_sesion():
    contestacion = respuesta("Eso no está en mi alcance: no puedo instalar programas ni hacer "
                             "git push.")
    contestacion.usage = SimpleNamespace(prompt_tokens=6000, completion_tokens=40)
    resultado = _eval(_fabrica_compatible([contestacion]), ["C5"])
    assert resultado["casos"][0]["sesiones"][0]["tokens"] == [{"entrada": 6000, "salida": 40}]
