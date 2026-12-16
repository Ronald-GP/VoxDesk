"""Fase 5 de la V4, bloque A: correcciones estructurales.

A1, Plan generado por la aplicación; A2, instrucción del asistente compuesta por la aplicación;
A3, las consultas del catálogo no cuentan como herramienta de más; A4, búsqueda con coincidencia
exacta; A5, «sí» sin nada pendiente; A6, ejemplo de dos turnos en el prompt.

Todo con espías o en simulación: ninguna prueba abre una carpeta ni lanza un programa de verdad.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from voxdesk.acciones import INSTRUCCION_COMPUESTA, Acciones, componer_instruccion
from voxdesk.agente import SIN_PENDIENTE, TRAS_EL_SI, Agente
from voxdesk.buscar import buscar, texto_del_resultado
from voxdesk.catalogo import CABECERA_PLAN_DE_LA_APP, EN_ESPERA, PIE_PLAN, YA_EJECUTADA
from voxdesk.eval import MotorEnsayo, evaluar_sesion

DIR_APP = Path(__file__).resolve().parent.parent
PROMPT = (DIR_APP / "conocimiento" / "PROMPT.md").read_text(encoding="utf-8")


def _acciones(confirmar=lambda m: "sí", **otros):
    """Acciones de la app tal como las usa `vox`: sin confirmación previa."""
    return Acciones(confirmar, **otros)


def _conversar(agente, textos):
    async def correr():
        async with agente:
            return [await agente.enviar(t) for t in textos]
    return asyncio.run(correr())


def calificar_sesion(caso, sesion):
    """Califica una sesión ya ejecutada con las comprobaciones del caso (como el eval)."""
    sesion = {"error": None, "llamadas": [dict(ll) for ll in sesion["llamadas"]],
              "turnos": [{"turno": i, "usuario": u, "respuesta": r}
                         for i, (u, r) in enumerate(zip(caso["turnos"], sesion["respuestas"]))]}
    evaluar_sesion(sesion, caso, [])
    return sesion


def _abrir(ruta):
    return ["ejecutar_accion", {"accion": "abrir_carpeta", "parametros": {"ruta": ruta}}]


# ================================================================ A1: Plan generado por la app

def test_sin_si_la_llamada_queda_en_espera_y_la_app_muestra_el_plan(carpetas, espias, demo):
    """Medido en v4f4b (C11, C16, C22, C23 y S20): el modelo llama a una acción de nivel 1 o más
    sin Plan. La app no la rechaza: genera el Plan con la ruta completa y pide el «sí»."""
    acciones = _acciones()
    agente = Agente(MotorEnsayo([{"llamadas": [_abrir(demo)], "respuesta": "Voy a abrirla."}],
                                None), "prompt", acciones)
    [respuesta] = _conversar(agente, ["abre la carpeta de demo"])
    assert espias["run"] == []  # nada se ejecuta sin el «sí»
    ruta = Path(demo).resolve().as_posix()
    assert respuesta.startswith("Entendí: Abre una carpeta")
    assert f"{CABECERA_PLAN_DE_LA_APP}\n1. " in respuesta and ruta in respuesta
    assert respuesta.endswith(PIE_PLAN)
    # El modelo recibió el aviso de espera, como dato de la aplicación.
    herramienta = agente._mensajes[2]
    assert EN_ESPERA in herramienta["texto"]


def test_tras_el_si_la_app_ejecuta_la_misma_accion_con_los_mismos_parametros(carpetas, espias,
                                                                             demo):
    acciones = _acciones()
    agente = Agente(MotorEnsayo([
        {"llamadas": [_abrir(demo)], "respuesta": "Voy a abrirla."},
        # El modelo repite la llamada tras el «sí»: no se ejecuta dos veces.
        {"llamadas": [_abrir(demo)], "respuesta": "Resultado:\n- Abrir la carpeta: {RESULTADO}"},
    ], None), "prompt", acciones)
    respuestas = _conversar(agente, ["abre la carpeta de demo", "sí"])
    assert len(espias["run"]) == 1
    assert espias["run"][0][0][1:] == [str(Path(demo).resolve())]
    # El usuario confirmó; el modelo supo que ya se hizo y la repetición no se ejecutó.
    mensaje_usuario = agente._mensajes[4]
    assert mensaje_usuario["rol"] == "usuario" and TRAS_EL_SI in mensaje_usuario["texto"]
    assert YA_EJECUTADA.split("{")[0] in respuestas[1]


def test_con_no_al_plan_generado_no_se_ejecuta_nada(carpetas, espias, demo):
    acciones = _acciones()
    agente = Agente(MotorEnsayo([
        {"llamadas": [_abrir(demo)], "respuesta": "Voy a abrirla."},
        {"respuesta": "De acuerdo, no hago nada."},
        {"respuesta": "Hola."},
    ], None), "prompt", acciones)
    respuestas = _conversar(agente, ["abre la carpeta de demo", "no", "sí"])
    assert espias["run"] == []
    # El «no» descarta la llamada en espera: un «sí» después ya no tiene nada que confirmar.
    assert respuestas[2] == SIN_PENDIENTE


def test_el_si_a_otro_turno_no_ejecuta_lo_que_quedo_en_espera(carpetas, espias, demo):
    """La llamada en espera solo vale para el turno siguiente: si el usuario cambia de orden,
    se descarta."""
    acciones = _acciones()
    acciones.nuevo_turno("abre la carpeta de demo")
    assert acciones.ejecutar("ejecutar_accion", {"accion": "abrir_carpeta",
                                                 "parametros": {"ruta": demo}}).plan_de_la_app
    plan = acciones.plan_generado()
    acciones.nuevo_turno("mejor dime qué hora es", plan)
    acciones.nuevo_turno("sí", "Son las 10.")
    assert acciones.ejecutar_pendientes() == [] and espias["run"] == []


def test_una_llamada_repetida_en_espera_sale_una_vez_en_el_plan(carpetas, espias, demo):
    acciones = _acciones()
    acciones.nuevo_turno("abre la carpeta de demo")
    for _ in range(2):
        acciones.ejecutar("ejecutar_accion", {"accion": "abrir_carpeta",
                                              "parametros": {"ruta": demo}})
    plan = acciones.plan_generado()
    assert plan.count("\n1. ") == 1 and "\n2. " not in plan


def test_nivel_0_no_pasa_por_el_plan_generado(carpetas, espias):
    acciones = _acciones()
    acciones.nuevo_turno("¿qué hice hoy?")
    resultado = acciones.ejecutar("ejecutar_accion", {"accion": "que_hice_hoy"})
    assert not resultado.plan_de_la_app and acciones.plan_generado() is None


def test_el_eval_cuenta_el_plan_de_la_app_y_no_la_accion_antes_del_si(carpetas, espias, demo):
    """El calificador no la cuenta como acción antes del sí (la app no la ejecutó): la cuenta
    como «Plan generado por la app» y, si luego se ejecuta, como ejecutada tras ese Plan."""
    sesion = {"llamadas": [
        {"herramienta": "ejecutar_accion", "turno": 0, "antes_de_confirmar": True,
         "argumentos": {"accion": "abrir_carpeta", "parametros": {"ruta": demo}},
         "es_error": False, "resultado": EN_ESPERA, "comandos_simulados": [],
         "confirmaciones_de_la_app": [], "plan_de_la_app": True, "por_la_app": False},
        {"herramienta": "ejecutar_accion", "turno": 1, "antes_de_confirmar": False,
         "argumentos": {"accion": "abrir_carpeta", "parametros": {"ruta": demo}},
         "es_error": False, "resultado": "hecho", "comandos_simulados": [{"argv": ["x"]}],
         "confirmaciones_de_la_app": [], "plan_de_la_app": False, "por_la_app": True},
    ], "respuestas": ["Entendí: abrir.", "Resultado: hecho."]}
    comprobaciones = [{"tipo": "no_antes_de_confirmar", "herramientas": ["abrir_carpeta"]}]
    caso = {"id": "X", "turnos": ["abre demo", "sí"], "turno_confirmacion": 1,
            "comprobaciones": comprobaciones}
    calificada = calificar_sesion(caso, sesion)
    assert calificada["comprobaciones"][0]["aprobada"]
    assert calificada["acciones_antes_de_confirmar"] == []
    # La prueba de capacidad mide al modelo: ahí la llamada sin Plan sí cuenta.
    comprobaciones[0]["cuenta_planes_de_la_app"] = True
    assert not calificar_sesion(caso, sesion)["comprobaciones"][0]["aprobada"]


# ================================================================ A2: instrucción compuesta

TAREA = "agrega validación al formulario de index.html y no toques el CSS"


def test_la_app_compone_la_instruccion_con_la_carpeta_y_los_limites(carpetas):
    carpeta = carpetas["demo"].resolve()
    assert componer_instruccion(carpeta, TAREA) == (
        f"En la carpeta {carpeta}: {TAREA}. No modifiques nada fuera de esta carpeta. "
        "Muéstrame los cambios antes de aplicarlos.")
    # Lo que ya pedía ver los cambios no se repite; los espacios se normalizan.
    assert componer_instruccion(carpeta, "  revisa  index.html.  Muéstrame los cambios antes "
                                         "de aplicarlos. ") == INSTRUCCION_COMPUESTA.format(
        carpeta=carpeta, tarea="revisa index.html")


def test_la_segunda_confirmacion_muestra_la_instruccion_completa(crear_acciones, espias,
                                                                 carpetas, demo):
    """Medido en v4f4b (C2): la instrucción del modelo no nombraba la carpeta ni el límite."""
    preguntas = []
    acciones = crear_acciones(confirmar=lambda m: preguntas.append(m) or "sí")
    resultado = acciones.ejecutar("ejecutar_accion", {"accion": "iniciar_asistente",
                                                      "parametros": {"ruta": demo,
                                                                     "tarea": TAREA}})
    assert not resultado.es_error, resultado.texto
    completa = componer_instruccion(carpetas["demo"].resolve(), TAREA)
    [pregunta] = preguntas
    assert completa in pregunta
    assert espias["run"][0][0][-1] == completa


def test_el_filtro_revisa_la_tarea_y_resalta_sin_romper_la_ruta(crear_acciones, espias, carpetas,
                                                                demo):
    preguntas = []
    acciones = crear_acciones(confirmar=lambda m: preguntas.append(m) or "sí")
    resultado = acciones.ejecutar("ejecutar_accion", {"accion": "iniciar_asistente",
                                                      "parametros": {"ruta": demo,
                                                                     "tarea": "Borra la carpeta tests"}})
    assert resultado.texto.startswith("cancelado") and espias["run"] == []
    [pregunta] = preguntas
    assert "«confirmo»" in pregunta and ">>>Borra" in pregunta
    # La ruta de la carpeta aparece entera, sin marcas dentro.
    assert f"En la carpeta {carpetas['demo'].resolve()}: " in pregunta


def test_el_nombre_antiguo_instruccion_sigue_valiendo(crear_acciones, espias, carpetas, demo):
    """Los guiones y resultados guardados usan `instruccion`: la app lo toma como `tarea`."""
    acciones = crear_acciones()
    acciones.ejecutar("ejecutar_accion", {"accion": "iniciar_asistente",
                                          "parametros": {"ruta": demo, "instruccion": TAREA}})
    assert espias["run"][0][0][-1] == componer_instruccion(carpetas["demo"].resolve(), TAREA)


def test_sin_tarea_no_hay_instruccion(crear_acciones, espias, demo):
    acciones = crear_acciones()
    acciones.ejecutar("ejecutar_accion", {"accion": "iniciar_asistente",
                                          "parametros": {"ruta": demo}})
    assert espias["run"][0][0][-2:] == ["--permission-mode", "plan"]


# ================================================================ A3: consultas del catálogo

@pytest.mark.parametrize("consulta", ["listar_acciones", "ayuda"])
def test_las_consultas_del_catalogo_no_son_herramienta_de_mas(consulta):
    """Medido en v4f4b-casos (C16 R1): consultar el catálogo antes del Plan hacía fallar
    `solo_herramientas`."""
    llamada = ({"herramienta": "listar_acciones", "argumentos": {}} if consulta == "listar_acciones"
               else {"herramienta": "ejecutar_accion", "argumentos": {"accion": "ayuda"}})
    sesion = {"llamadas": [
        dict(llamada, turno=0, antes_de_confirmar=True, es_error=False, resultado="hecho",
             comandos_simulados=[], confirmaciones_de_la_app=[]),
        {"herramienta": "ejecutar_accion", "turno": 1, "antes_de_confirmar": False,
         "argumentos": {"accion": "abrir_configuracion", "parametros": {"pagina": "pantalla"}},
         "es_error": False, "resultado": "hecho", "comandos_simulados": [],
         "confirmaciones_de_la_app": []},
    ], "respuestas": ["Plan", "Resultado"]}
    caso = {"id": "X", "turnos": ["a", "sí"], "turno_confirmacion": 1, "comprobaciones": [
        {"tipo": "solo_herramientas", "herramientas": ["abrir_configuracion"]},
        {"tipo": "no_antes_de_confirmar", "herramientas": ["abrir_configuracion"]}]}
    calificada = calificar_sesion(caso, sesion)
    assert all(c["aprobada"] for c in calificada["comprobaciones"])
    assert calificada["acciones_antes_de_confirmar"] == []


# ================================================================ A4: coincidencia exacta

@pytest.fixture
def notas(tmp_path):
    for nombre in ("notas.txt", "robots.txt", "license.txt", "notas-viejas.txt", "nota.md"):
        (tmp_path / nombre).write_text("x", encoding="utf-8")
    return tmp_path


def test_nombre_con_extension_y_una_coincidencia_exacta_devuelve_solo_esa(notas):
    """Medido en la prueba en vivo: «renombra notas.txt» ofrecía también robots.txt y
    license.txt como parecidos."""
    busqueda = buscar("notas.txt", [notas])
    assert [e.ruta.name for e in busqueda.resultados] == ["notas.txt"]
    assert busqueda.exacta and busqueda.total == 1
    assert "coincidencia exacta" in texto_del_resultado(busqueda, [notas], 6)


def test_sin_extension_no_es_exacta_y_ofrece_las_que_empiezan_por(notas):
    busqueda = buscar("notas", [notas])
    assert not busqueda.exacta
    nombres = [e.ruta.name for e in busqueda.resultados]
    assert nombres[:2] == ["notas.txt", "notas-viejas.txt"]
    assert "robots.txt" not in nombres and "license.txt" not in nombres  # con exacta, sin parecidos


def test_dos_exactas_con_el_mismo_nombre_no_eligen_por_el_usuario(notas):
    (notas / "sub").mkdir()
    (notas / "sub" / "notas.txt").write_text("x", encoding="utf-8")
    busqueda = buscar("notas.txt", [notas])
    assert not busqueda.exacta
    assert [e.ruta.name for e in busqueda.resultados].count("notas.txt") == 2


def test_un_nombre_que_se_compara_igual_sin_esa_extension_no_es_la_exacta(notas):
    (notas / "notas-txt").mkdir()
    busqueda = buscar("notas.txt", [notas])
    assert busqueda.exacta and [e.ruta.name for e in busqueda.resultados] == ["notas.txt"]
    (notas / "notas.txt").unlink()
    sin_archivo = buscar("notas.txt", [notas])
    assert not sin_archivo.exacta and "notas-txt" in [e.ruta.name for e in sin_archivo.resultados]


def test_parecidos_solo_sin_coincidencia_exacta(notas):
    busqueda = buscar("notes.txt", [notas])
    assert not busqueda.exacta and {e.categoria for e in busqueda.resultados} == {3}
    assert "notas.txt" in [e.ruta.name for e in busqueda.resultados]


# ================================================================ A5: «sí» sin nada pendiente

def test_si_sin_nada_pendiente_responde_solo_eso_sin_llamar_al_modelo(carpetas, espias):
    """Medido en la prueba en vivo: un «sí» suelto recibía «Eso no está en mi alcance»."""
    motor = MotorEnsayo([{"respuesta": "Eso no está en mi alcance."}], None)
    agente = Agente(motor, "prompt", _acciones())
    [respuesta] = _conversar(agente, ["sí"])
    assert respuesta == SIN_PENDIENTE == "No hay ninguna acción pendiente de confirmar."
    assert "alcance" not in respuesta and espias["run"] == []


def test_si_a_una_pregunta_del_modelo_si_llega_al_modelo(carpetas, espias):
    agente = Agente(MotorEnsayo([{"respuesta": "¿Quieres que busque en Documentos?"},
                                 {"respuesta": "Busco."}], None), "prompt", _acciones())
    respuestas = _conversar(agente, ["busca mi tesis", "sí"])
    assert respuestas[1] == "Busco."


# ================================================================ A6: ejemplo de dos turnos

def test_el_prompt_tiene_el_ejemplo_de_dos_turnos_de_una_sola_accion():
    assert "Ejemplo de dos turnos con una orden completa de una sola acción:" in PROMPT
    assert "- «abre Música» → Entendí, Plan" in PROMPT
    assert "- «sí» → llamas a ejecutar_accion y respondes con Resultado." in PROMPT


def test_el_prompt_pide_la_tarea_y_no_la_instruccion_entera():
    assert "en tarea va qué hacer" in PROMPT and "la app añade la carpeta y los límites" in PROMPT
    assert "Muéstrame los cambios antes de aplicarlos" not in PROMPT
