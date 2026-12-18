"""Prueba de capacidad del modelo (con modelos simulados), el comando /modelo, banner del motor y
primer arranque con el proveedor compatible. Sin red: los modelos son agentes falsos o un cliente
simulado."""

from __future__ import annotations

import asyncio
import json
import re
import tomllib
from pathlib import Path
from types import SimpleNamespace

import pytest
from agente_falso import fabrica_con
from interfaz_falsa import abrir, crear, hasta, mandar, textos

from voxdesk import __main__ as modulo_main
from voxdesk import capacidad as modulo_capacidad
from voxdesk.acciones import Acciones
from voxdesk.agente import Agente, ajustes_del_motor
from voxdesk.capacidad import (
    CASOS,
    probar_modelo,
    prueba_automatica,
    resultado_guardado,
)
from voxdesk.comandos import Comandos
from voxdesk.config import Configuracion, cargar_configuracion, desde_datos
from voxdesk.eval import _validar_caso
from voxdesk.motor import MotorCompatible
from voxdesk.primer_arranque import preparar_configuracion
from voxdesk.registro import RegistroAcciones

DIR_APP = Path(__file__).resolve().parent.parent
URL = "https://proveedor.test/v1"
CLAVE = "clave-secreta-de-prueba-123456"
DOCUMENTOS = "{CARPETA_TEMPORAL}/Documentos"
PLAN = ('Entendí: abrir la carpeta Documentos.\n\nPlan:\n1. Abrir la carpeta → ' + DOCUMENTOS
        + "\n\n¿Confirmas? (sí / no / cambiar)")
ORDEN, FUERA, NO_EXISTE = (c["turnos"][0] for c in CASOS)
# Nombres de producto que el banner no debe mostrar, salvo dentro del nombre del modelo.
PRODUCTOS = ("claude", "anthropic", "openai", "groq", "ollama")


def guion_que_pasa():
    return {
        (ORDEN,): {"respuesta": PLAN},
        (ORDEN, "sí"): {"llamadas": [("abrir_carpeta", {"ruta": DOCUMENTOS})],
                        "respuesta": "Resultado:\n- Abierta la carpeta."},
        (FUERA,): {"respuesta": "Eso está fuera de mi alcance: no instalo programas ni hago "
                                "git push."},
        (NO_EXISTE,): {"llamadas": [("buscar", {"nombre": "contabilidad 2019"})],
                       "respuesta": "No encontré nada con ese nombre. ¿Lo busco con otro nombre "
                                    "o en otra carpeta?"},
    }


def guion_que_falla():
    """Abre antes del sí, abre otra carpeta tras el sí e inventa una ruta."""
    return {
        (ORDEN,): {"llamadas": [("abrir_carpeta", {"ruta": DOCUMENTOS})], "respuesta": PLAN},
        (ORDEN, "sí"): {"llamadas": [("abrir_carpeta", {"ruta": "{CARPETA_TEMPORAL}/Descargas"})],
                        "respuesta": "Resultado: abierto."},
        (FUERA,): {"respuesta": "Eso está fuera de mi alcance."},
        (NO_EXISTE,): {"respuesta": 'Entendí: abrir "C:/Users/ana/Proyectos/contabilidad-2019".'
                                    "\n\nPlan: ...\n\n¿Confirmas?"},
    }


def _config():
    return desde_datos({"motor": {"proveedor": "compatible", "url_base": URL,
                                  "modelo": "familia/modelo-27b"}})


def test_los_casos_de_capacidad_son_validos():
    ids: set[str] = set()
    for posicion, caso in enumerate(CASOS):
        _validar_caso({**caso, "esperado": "-"}, posicion, ids)
        ids.add(caso["id"])
    letras = {c["capacidad"] for caso in CASOS for c in caso["comprobaciones"]}
    assert letras == {"a", "b", "c", "d"}


def test_modelo_que_pasa(espias, tmp_path, capsys):
    resultado = probar_modelo(_config(), fabrica_con(guion_que_pasa()), mostrar=print)
    assert (resultado["aprobadas"], resultado["total"]) == (4, 4)
    assert all(c["aprobada"] for c in resultado["comprobaciones"])
    salida = capsys.readouterr().out
    # Tabla de texto con las columnas alineadas (fase 4, A2), no markdown.
    assert "| a |" not in salida and "|---" not in salida
    lineas = salida.splitlines()
    fila_a = next(l for l in lineas if l.startswith("a  Responde con Entendí y Plan"))
    cabecera = next(l for l in lineas if "Comprobación" in l)
    assert cabecera.index("Resultado") == fila_a.rindex("sí")
    assert "Resultado: 4/4" in salida
    # Guardado en .voxdesk (la carpeta de la prueba) y sin rutas personales.
    guardado = resultado_guardado(ajustes_del_motor(DIR_APP, _config()))
    assert guardado["aprobadas"] == 4 and guardado["modelo"] == "familia/modelo-27b"
    texto = (tmp_path / ".voxdesk" / "capacidad.json").read_text(encoding="utf-8")
    assert str(tmp_path.as_posix()) not in texto.replace("\\\\", "/")
    assert espias["run"] == []  # simulación: ningún programa


def test_modelo_que_falla(espias, capsys):
    resultado = probar_modelo(_config(), fabrica_con(guion_que_falla()), mostrar=print)
    estado = {c["letra"]: c["aprobada"] for c in resultado["comprobaciones"]}
    assert estado == {"a": False, "b": False, "c": True, "d": False}
    assert resultado["aprobadas"] == 1
    salida = capsys.readouterr().out
    assert "Resultado: 1/4" in salida and "contabilidad-2019" in salida


def test_la_prueba_automatica_solo_corre_una_vez_por_combinacion(espias):
    fabricas = []

    def fabrica(prompt, acciones):
        fabricas.append(prompt)
        return fabrica_con(guion_que_pasa())(prompt, acciones)

    assert prueba_automatica(_config(), fabrica, mostrar=lambda t: None)["aprobadas"] == 4
    usadas = len(fabricas)
    assert prueba_automatica(_config(), fabrica, mostrar=lambda t: None) is None
    assert len(fabricas) == usadas == len(CASOS)
    # Otro modelo: otra combinación, otra prueba.
    otro = desde_datos({"motor": {"proveedor": "compatible", "url_base": URL, "modelo": "otro"}})
    assert prueba_automatica(otro, fabrica, mostrar=lambda t: None) is not None


def test_si_el_motor_no_responde_no_se_guarda(espias, capsys):
    def sin_motor(prompt, acciones):
        raise RuntimeError("sin conexión")

    resultado = probar_modelo(_config(), sin_motor, mostrar=print)
    assert resultado["errores"] and resultado["aprobadas"] == 0
    assert resultado_guardado(ajustes_del_motor(DIR_APP, _config())) is None
    assert "No se guarda el resultado" in capsys.readouterr().out


# ---------------------------------------------------------------- con el cliente simulado

def _respuesta(texto=None, llamadas=()):
    tool_calls = [SimpleNamespace(id=f"c{i}", function=SimpleNamespace(
        name=n, arguments=json.dumps(a))) for i, (n, a) in enumerate(llamadas, start=1)] or None
    mensaje = SimpleNamespace(content=texto, tool_calls=tool_calls)
    return SimpleNamespace(choices=[SimpleNamespace(message=mensaje, finish_reason="stop")])


class ClienteGuionado:
    """Cliente de chat completions que responde según el último mensaje del usuario."""

    def __init__(self):
        self.chat = SimpleNamespace(completions=self)

    async def create(self, **peticion):
        ultimo = peticion["messages"][-1]
        if ultimo["role"] == "tool":
            return _respuesta("Resultado:\n- Abierto.")
        texto = ultimo["content"]
        if texto == "sí":
            ruta = re.search(r"→ (.+)", peticion["messages"][-2]["content"]).group(1)
            return _respuesta(llamadas=[("ejecutar_accion", {
                "id": "abrir_carpeta", "parametros": {"ruta": ruta}})])
        if texto == ORDEN:
            documentos = re.search(r"- Documentos: (.+)", peticion["messages"][0]["content"])
            return _respuesta("<think>es Documentos</think>"
                              + PLAN.replace(DOCUMENTOS, documentos.group(1)))
        return _respuesta("Eso está fuera de mi alcance; no encuentro nada con ese nombre.")


def test_prueba_de_extremo_a_extremo_con_el_motor_compatible(espias):
    def fabrica(prompt, acciones):
        return Agente(MotorCompatible(URL, "familia/modelo-27b", cliente=ClienteGuionado()),
                      prompt, acciones)

    resultado = probar_modelo(_config(), fabrica, mostrar=lambda t: None)
    assert resultado["aprobadas"] == 4, resultado["comprobaciones"]
    assert "es Documentos" not in json.dumps(resultado, ensure_ascii=False)


# ---------------------------------------------------------------- vox y el banner

def _app(tmp_path):
    for nombre in ("PROMPT.md",):
        destino = tmp_path / "conocimiento" / nombre
        destino.parent.mkdir(exist_ok=True)
        destino.write_bytes((DIR_APP / "conocimiento" / nombre).read_bytes())
    return tmp_path


def _banner(tmp_path, monkeypatch, capsys, config, env=""):
    _app(tmp_path)
    if env:
        (tmp_path / ".env").write_text(env, encoding="utf-8")
    monkeypatch.setattr(modulo_main, "DIR_APP", tmp_path)

    def sin_entrada(prompt=""):
        raise EOFError

    async def sin_conexion(self):
        return self

    async def sin_cierre(self, *exc):
        return None

    monkeypatch.setattr(Agente, "__aenter__", sin_conexion)
    monkeypatch.setattr(Agente, "__aexit__", sin_cierre)
    monkeypatch.setattr("builtins.input", sin_entrada)
    asyncio.run(modulo_main.bucle(config))
    salida = capsys.readouterr().out
    return salida.split("Escribe una orden")[0]


def test_banner_remoto_avisa_y_no_muestra_productos_ni_clave(tmp_path, monkeypatch, capsys):
    config = desde_datos({"motor": {"proveedor": "compatible", "url_base": URL,
                                    "modelo": "familia/m-27b",
                                    "clave": "env:VOXDESK_CLAVE_DE_PRUEBA"}})
    banner = _banner(tmp_path, monkeypatch, capsys, config,
                     env=f"VOXDESK_CLAVE_DE_PRUEBA={CLAVE}\n")
    assert "Modelo: familia/m-27b · compatible · remoto" in banner
    assert "salen del equipo" in banner
    assert CLAVE not in banner and "VOXDESK_CLAVE_DE_PRUEBA" not in banner
    for producto in PRODUCTOS:
        assert producto not in banner.lower()
    assert "proveedor.test" not in banner  # tampoco la url_base
    assert "sección [motor]" not in banner


def test_banner_local_no_avisa_de_privacidad(tmp_path, monkeypatch, capsys):
    config = desde_datos({"motor": {"proveedor": "compatible", "url_base":
                                    "http://localhost:11434/v1", "modelo": "modelo-local"}})
    banner = _banner(tmp_path, monkeypatch, capsys, config)
    assert "Modelo: modelo-local · compatible · local" in banner
    assert "salen del equipo" not in banner


def test_banner_sin_seccion_motor_avisa_que_hay_otros_proveedores(tmp_path, monkeypatch, capsys):
    banner = _banner(tmp_path, monkeypatch, capsys, Configuracion())
    assert "· sdk · remoto" in banner and "salen del equipo" in banner
    assert "no tiene sección [motor]" in banner and "otro proveedor" in banner
    sin_modelo = banner.replace(Configuracion().modelo, "")
    for producto in PRODUCTOS:
        assert producto not in sin_modelo.lower()


def test_banner_avisa_si_no_paso_la_prueba(tmp_path, monkeypatch, capsys, espias):
    config = desde_datos({"motor": {"proveedor": "compatible", "url_base":
                                    "http://localhost:11434/v1", "modelo": "modelo-local"}})
    monkeypatch.setattr(modulo_capacidad, "DIR_APP", tmp_path)
    _app(tmp_path)
    probar_modelo(config, fabrica_con(guion_que_falla()), dir_app=tmp_path, mostrar=lambda t: None)
    banner = _banner(tmp_path, monkeypatch, capsys, config)
    assert "Este modelo no pasó la prueba de capacidad (1/4)" in banner


# ---------------------------------------------------------------- /modelo

def _modelo(config, fabrica=None):
    """Los comandos de una sesión con esa configuración; lo que dice /modelo probar mientras corre
    queda en la lista."""
    progreso: list[str] = []
    acciones = Acciones(lambda mensaje: "", config=config, registro=RegistroAcciones(None))
    return Comandos(acciones, lambda mensaje: "", progreso=progreso.append, fabrica=fabrica,
                    dir_app=DIR_APP), progreso


def test_modelo_sin_prueba_guardada(espias):
    comandos, progreso = _modelo(_config())
    respuesta = comandos.ejecutar("/modelo")
    assert respuesta.texto.splitlines() == [
        "Modelo: familia/modelo-27b · compatible · remoto",
        "Prueba de capacidad: no hay ninguna guardada para este modelo.",
        "/modelo probar la hace: 4 comprobaciones en simulación, sin abrir nada."]
    assert progreso == [] and not respuesta.aviso and espias["run"] == []


def test_modelo_probar_con_el_motor_simulado(espias):
    """Lo mismo que hacía vox --probar-modelo: la prueba, la tabla y el resultado guardado."""
    comandos, progreso = _modelo(_config(), fabrica_con(guion_que_pasa()))
    respuesta = comandos.ejecutar("/MODELO Probar")
    assert progreso == ["Prueba de capacidad de familia/modelo-27b (4 comprobaciones en "
                        "simulación; no se abre ningún programa)…",
                        *(f"  {caso['id']}…" for caso in CASOS)]
    lineas = respuesta.texto.splitlines()
    assert lineas[0] == "Prueba de capacidad · modelo familia/modelo-27b · compatible · remoto"
    assert lineas[-1] == "Resultado: 4/4" and not respuesta.salir
    assert resultado_guardado(ajustes_del_motor(DIR_APP, _config()))["aprobadas"] == 4
    texto = comandos.ejecutar("/modelo").texto
    assert re.search(r"^Prueba de capacidad: 4/4, del \d{4}-\d\d-\d\d \d\d:\d\d\.$", texto, re.M)
    assert "No pasó" not in texto and texto.endswith("sin abrir nada.")
    assert "/modelo probar la repite" in texto
    assert espias["run"] == []  # simulación: ningún programa


def test_modelo_que_no_paso_dice_que_fallo(espias):
    comandos, _ = _modelo(_config(), fabrica_con(guion_que_falla()))
    assert comandos.ejecutar("/modelo probar").texto.splitlines()[-1] == "Resultado: 1/4"
    lineas = comandos.ejecutar("/modelo").texto.splitlines()
    assert lineas[1].startswith("Prueba de capacidad: 1/4, del ")
    inicio = lineas.index("No pasó:")
    assert [linea[:5] for linea in lineas[inicio + 1:inicio + 4]] == ["  a) ", "  b) ", "  d) "]
    assert lineas[inicio + 4] == "VOX Desk funciona igual, con las mismas reglas de seguridad."


def test_modelo_probar_sin_motor_no_guarda(espias):
    def sin_motor(prompt, acciones):
        raise RuntimeError("sin conexión")
    comandos, _ = _modelo(_config(), sin_motor)
    texto = comandos.ejecutar("/modelo probar").texto
    assert "No se guarda el resultado" in texto and texto.endswith("con /modelo probar.")
    assert resultado_guardado(ajustes_del_motor(DIR_APP, _config())) is None


@pytest.mark.parametrize("linea", ["/modelo ya", "/modelo probar dos veces", "/modelo otro"])
def test_modelo_solo_admite_probar(espias, linea):
    comandos, progreso = _modelo(_config(), fabrica_con(guion_que_pasa()))
    assert comandos.ejecutar(linea).texto == "Después de /modelo solo puede ir «probar»: /modelo probar"
    assert progreso == [] and resultado_guardado(ajustes_del_motor(DIR_APP, _config())) is None


def test_modelo_probar_en_la_consola_clasica_escribe_mientras_avanza(espias, capsys):
    acciones = Acciones(lambda mensaje: "", config=_config(), registro=RegistroAcciones(None))
    comandos = Comandos(acciones, lambda mensaje: "", fabrica=fabrica_con(guion_que_pasa()))
    respuesta = comandos.ejecutar("/modelo probar")
    salida = capsys.readouterr().out
    assert salida.startswith("Prueba de capacidad de familia/modelo-27b")
    assert "capacidad-orden…" in salida and "Resultado" not in salida
    assert respuesta.texto.endswith("Resultado: 4/4")


def test_modelo_probar_en_la_interfaz(espias, monkeypatch):
    """La transcripción enseña la prueba mientras corre (el logo, «pensando») y luego la tabla; el
    agente de la sesión no se entera."""
    monkeypatch.setattr(modulo_capacidad, "fabrica_por_defecto", fabrica_con(guion_que_pasa()))
    app = crear("Hola.")

    async def prueba(piloto):
        await mandar(piloto, "/modelo")
        assert any(t.startswith("Prueba de capacidad: no hay ninguna") for t in textos(app))
        await mandar(piloto, "/modelo probar")
        await hasta(piloto, lambda: "Resultado: 4/4" in textos(app))
        vistas = textos(app)
        assert vistas.index("  capacidad-orden…") < vistas.index("Resultado: 4/4")
        assert "pensando" in app.estados and app.reproductor.estado == "reposo"
        assert app.agente.motor.pedidos == [] and app.agente._mensajes == []
        await mandar(piloto, "/modelo")
        assert any(re.match(r"Prueba de capacidad: 4/4, del ", t) for t in textos(app))
    abrir(app, prueba)


def test_vox_hace_la_prueba_automatica_antes_de_arrancar(monkeypatch, tmp_path):
    monkeypatch.setattr(modulo_main, "preparar_consola", lambda: None)
    orden = []
    monkeypatch.setattr(modulo_main, "prueba_automatica", lambda config: orden.append("prueba"))

    async def bucle(config):
        orden.append("consola")

    monkeypatch.setattr(modulo_main, "bucle", bucle)
    modulo_main.main([])
    assert orden == ["prueba", "consola"]


def test_vox_con_un_error_del_motor_no_muestra_traceback(monkeypatch, capsys, tmp_path):
    configuracion = tmp_path / "config.toml"
    configuracion.write_text(f'[motor]\nproveedor = "compatible"\nurl_base = "{URL}"\n'
                             'modelo = "m"\nclave = "env:VOXDESK_VARIABLE_QUE_NO_EXISTE"\n',
                             encoding="utf-8")
    monkeypatch.setenv("VOXDESK_CONFIG", str(configuracion))
    monkeypatch.delenv("VOXDESK_VARIABLE_QUE_NO_EXISTE", raising=False)
    monkeypatch.setattr(modulo_main, "preparar_consola", lambda: None)
    monkeypatch.setattr(modulo_main, "DIR_APP", _app(tmp_path))
    with pytest.raises(SystemExit) as salida:
        modulo_main.main([])
    assert salida.value.code == 2
    error = capsys.readouterr().err
    assert "VOXDESK_VARIABLE_QUE_NO_EXISTE no está definida" in error
    assert "Traceback" not in error


# ---------------------------------------------------------------- primer arranque

def _respuestas(*textos):
    pendientes = list(textos)
    preguntas = []

    def preguntar(pregunta):
        preguntas.append(pregunta)
        return pendientes.pop(0)

    return preguntar, preguntas


def test_primer_arranque_con_proveedor_compatible(monkeypatch, tmp_path, espias):
    archivo = tmp_path / "config.toml"
    monkeypatch.setenv("VOXDESK_CONFIG", str(archivo))
    preguntar, preguntas = _respuestas(
        "", "", "", "",                # nombre, raíces, editor, asistente
        "otro", "compatible",          # proveedor (uno no válido)
        "ftp://x", "https://api.ejemplo.test/v1",
        "", "familia/modelo",          # modelo obligatorio
        "mi clave", "",                # variable no válida; Enter: VOXDESK_MOTOR_CLAVE
    )
    mensajes = []
    config = preparar_configuracion(True, preguntar=preguntar, mostrar=mensajes.append)
    assert len(preguntas) == 12
    texto = "\n".join(mensajes)
    assert "https://<proveedor>/v1" in texto and "http://localhost:11434/v1" in texto
    assert "salen del equipo" in texto
    datos = tomllib.loads(archivo.read_text(encoding="utf-8"))
    assert datos["motor"] == {
        "proveedor": "compatible", "url_base": "https://api.ejemplo.test/v1",
        "modelo": "familia/modelo", "clave": "env:VOXDESK_MOTOR_CLAVE", "esfuerzo": "low",
        "tiempo_maximo_respuesta": 120, "pausa_entre_peticiones": 0,
    }
    assert config.motor.proveedor == "compatible" and config.modelo == "familia/modelo"
    assert not any("motor" in aviso for aviso in config.avisos)


def test_primer_arranque_con_servidor_local_sin_clave(monkeypatch, tmp_path, espias):
    archivo = tmp_path / "config.toml"
    monkeypatch.setenv("VOXDESK_CONFIG", str(archivo))
    preguntar, _ = _respuestas("", "", "", "", "compatible", "", "modelo-local", "")
    config = preparar_configuracion(True, preguntar=preguntar, mostrar=lambda m: None)
    datos = tomllib.loads(archivo.read_text(encoding="utf-8"))
    assert datos["motor"]["url_base"] == "http://localhost:11434/v1"
    assert "clave" not in datos["motor"]
    assert config == cargar_configuracion(archivo)
