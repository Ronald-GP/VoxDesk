"""Nombres neutros: la V3 solo ofrece iniciar_asistente y el banner solo nombra el modelo configurado.
Las versiones congeladas (versiones/v1, versiones/v2) se evalúan con el nombre de entonces."""

from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path

import pytest
from agente_falso import fabrica_con

from voxdesk import __main__ as modulo_main
from voxdesk import agente as modulo_agente
from voxdesk.acciones import NOMBRES_HERRAMIENTAS, Acciones
from voxdesk.agente import ADAPTACION_APP, AgenteAPI, AgenteSDK, construir_system_prompt
from voxdesk.config import MODELO_POR_DEFECTO, Configuracion
from voxdesk.eval import (
    ADAPTACION_V1_V2,
    NOMBRES_V1_V2,
    AccionesEval,
    adaptacion_v1_v2,
    cargar_casos,
    cargar_conocimiento,
    ejecutar_eval,
    es_version_congelada,
    etiqueta_notas,
    nombre_canonico,
)

DIR_APP = Path(__file__).resolve().parent.parent
NOMBRE_ANTIGUO = NOMBRES_V1_V2["iniciar_asistente"]
# Nombres que el banner de la aplicación no debe mostrar (salvo dentro del nombre del modelo
# configurado, que el banner sí muestra desde la fase 1 de la V4).
PROHIBIDOS_EN_BANNER = ("claude", "anthropic")


# ---------------------------------------------------------------- V3: solo iniciar_asistente

def test_v3_solo_ofrece_iniciar_asistente(proyectos_md, tmp_path):
    acciones = Acciones([], confirmar=lambda m: True)
    # V4: dos herramientas; la acción iniciar_asistente está en el catálogo que describe
    # ejecutar_accion y, entre los alias de la V3, nunca con el nombre antiguo.
    nombres = [h["name"] for h in acciones.herramientas()]
    assert nombres == ["listar_acciones", "ejecutar_accion"]
    assert "iniciar_asistente" in acciones.herramientas()[1]["description"]
    alias_v3 = [h["name"] for h in acciones.herramientas_v3()]
    assert alias_v3 == list(NOMBRES_HERRAMIENTAS)
    assert "iniciar_asistente" in alias_v3 and NOMBRE_ANTIGUO not in alias_v3
    # El prompt de la app no nombra la herramienta antigua ni lleva la adaptación de la V3.
    prompt = construir_system_prompt(DIR_APP)
    assert NOMBRE_ANTIGUO not in prompt
    assert ADAPTACION_APP.strip() not in prompt
    # Los dos backends ofrecen al modelo exactamente esas herramientas.
    api = AgenteAPI("prompt", acciones, api_key="sk-ant-prueba")
    assert [h["name"] for h in api._herramientas] == nombres
    sdk = AgenteSDK("prompt", acciones, dir_app=tmp_path)
    assert sdk.opciones.allowed_tools == [f"mcp__voxdesk__{n}" for n in nombres]


def test_v3_rechaza_el_nombre_antiguo(crear_acciones, espias):
    resultado = crear_acciones().ejecutar(NOMBRE_ANTIGUO, {"proyecto": "Proyecto demo"})
    assert resultado.es_error and "no está en el catálogo" in resultado.texto
    assert espias["run"] == []


def test_eval_de_la_v3_no_ofrece_el_nombre_antiguo(conocimiento_tmp):
    acciones = AccionesEval([])
    assert NOMBRE_ANTIGUO not in [h["name"] for h in acciones.herramientas()]
    assert not es_version_congelada(cargar_conocimiento(conocimiento_tmp).carpeta)
    assert not es_version_congelada(DIR_APP / "conocimiento")


# ---------------------------------------------------------------- banner

@pytest.mark.parametrize("con_clave", [False, True])
def test_banner_no_nombra_producto_mas_alla_del_modelo(con_clave, tmp_path, monkeypatch, capsys):
    (tmp_path / "conocimiento").mkdir()
    for nombre in ("PROMPT.md", "proyectos.md", "acciones.md"):
        (tmp_path / "conocimiento" / nombre).write_bytes(
            (DIR_APP / "conocimiento" / nombre).read_bytes())
    if con_clave:
        (tmp_path / ".env").write_text("ANTHROPIC_API_KEY=sk-ant-prueba\n", encoding="utf-8")
    real = modulo_agente.crear_agente
    monkeypatch.setattr(modulo_main, "crear_agente", lambda dir_app, acciones: real(tmp_path, acciones))

    async def sin_conexion(self):
        return self

    async def sin_cierre(self, *exc):
        return None

    for clase in (AgenteAPI, AgenteSDK):
        monkeypatch.setattr(clase, "__aenter__", sin_conexion)
        monkeypatch.setattr(clase, "__aexit__", sin_cierre)

    def sin_entrada(prompt=""):
        raise EOFError

    monkeypatch.setattr("builtins.input", sin_entrada)
    asyncio.run(modulo_main.bucle(Configuracion()))
    salida = capsys.readouterr().out
    banner = salida.split("Escribe una orden")[0]
    assert banner.startswith("VOX Desk · fase 1 (consola)\nBackend: ")
    assert f"Modelo: {MODELO_POR_DEFECTO} · sdk · remoto" in banner
    sin_modelo = salida.replace(MODELO_POR_DEFECTO, "")
    for nombre in PROHIBIDOS_EN_BANNER:
        assert nombre not in sin_modelo.lower()


def test_mensajes_de_los_backends_son_neutros(tmp_path):
    acciones = Acciones([], confirmar=lambda m: True)
    for agente in (AgenteAPI("p", acciones, api_key="sk-ant-prueba", modelo="m-1"),
                   AgenteSDK("p", acciones, dir_app=tmp_path, modelo="m-1")):
        assert "m-1" not in agente.descripcion
        for nombre in PROHIBIDOS_EN_BANNER:
            assert nombre not in agente.descripcion.lower()


# ---------------------------------------------------------------- versiones congeladas

def test_versiones_congeladas_se_reconocen():
    for version in ("v1", "v2"):
        assert es_version_congelada(DIR_APP / "versiones" / version)
        assert es_version_congelada(cargar_conocimiento(f"versiones/{version}").carpeta)


def test_adaptacion_v1_v2_es_la_de_sus_resultados():
    """El texto guardado en evals/ reproduce el system prompt de los resultados de la V1."""
    resultado = json.loads((DIR_APP / "evals" / "resultados" / "v1_20261211-163327.json")
                           .read_text(encoding="utf-8"))
    base = cargar_conocimiento("versiones/v1")
    compuesto = modulo_agente.componer_system_prompt(base.prompt, base.proyectos, base.acciones,
                                                      adaptacion_v1_v2())
    esperado = resultado["eval"]["sha256_system_prompt"]
    assert hashlib.sha256(compuesto.encode("utf-8")).hexdigest() == esperado
    assert ADAPTACION_V1_V2.is_file() and adaptacion_v1_v2() != ADAPTACION_APP
    assert NOMBRE_ANTIGUO in adaptacion_v1_v2()


def test_acciones_eval_de_versiones_congeladas_usan_el_nombre_de_entonces(crear_acciones,
                                                                           proyectos_md, espias):
    from voxdesk.conocimiento import parsear_proyectos

    acciones = AccionesEval(parsear_proyectos(proyectos_md).proyectos, nombres_v1_v2=True)
    # V4: la puerta exige el «sí» del usuario a un Plan con ese proyecto.
    acciones.nuevo_turno("sí", 'Plan:\n1. Iniciar el asistente en "Proyecto demo"\n¿Confirmas?')
    nombres = [h["name"] for h in acciones.herramientas()]
    assert NOMBRE_ANTIGUO in nombres and "iniciar_asistente" not in nombres
    resultado = acciones.ejecutar(NOMBRE_ANTIGUO, {"proyecto": "Proyecto demo"})
    assert not resultado.es_error, resultado.texto
    assert acciones.llamadas[-1]["herramienta"] == NOMBRE_ANTIGUO
    assert acciones.simulados  # se simuló el lanzamiento del asistente
    # El nombre actual no se le ofreció: se rechaza.
    rechazo = acciones.ejecutar("iniciar_asistente", {"proyecto": "Proyecto demo"})
    assert rechazo.es_error and "no está en el catálogo" in rechazo.texto


def test_calificador_trata_los_dos_nombres_como_la_misma_herramienta():
    assert nombre_canonico(NOMBRE_ANTIGUO) == "iniciar_asistente"
    assert nombre_canonico("iniciar_asistente") == "iniciar_asistente"
    assert nombre_canonico("abrir_carpeta") == "abrir_carpeta"


def test_eval_con_versiones_v1_y_v2_sigue_funcionando(espias):
    """Eval completo de C2 con el conocimiento congelado y un agente falso que usa el nombre de
    entonces: prompt con la adaptación de la V1 y la V2, y C2 aprobado."""
    datos = cargar_casos(DIR_APP / "evals" / "casos.json")
    datos = {**datos, "casos": [c for c in datos["casos"] if c["id"] == "C2"]}
    turnos = tuple(datos["casos"][0]["turnos"])
    instruccion = ("En index.html de la Calculadora solar, agrega validación para que los campos "
                   "numéricos no acepten letras. No modifiques las fórmulas de cálculo. "
                   "Muéstrame los cambios antes de aplicarlos.")
    guion = {
        turnos[:1]: {"respuesta": 'Entendí: abrir "Calculadora solar".\n\nPlan:\n1. ...\n\n'
                                  "¿Confirmas? (sí / no / cambiar)"},
        turnos: {
            "llamadas": [
                ("abrir_proyecto_vscode", {"proyecto": "Calculadora solar"}),
                (NOMBRE_ANTIGUO, {"proyecto": "Calculadora solar", "instruccion": instruccion}),
            ],
            "respuesta": "Resultado:\n- hecho",
        },
    }
    for version in ("v1", "v2"):
        prompts: list[str] = []
        ofrecidas: list[list[str]] = []

        def fabrica(prompt, acciones):
            ofrecidas.append([h["name"] for h in acciones.herramientas()])
            return fabrica_con(guion, prompts)(prompt, acciones)

        base = cargar_conocimiento(f"versiones/{version}")
        resultado = ejecutar_eval(base, datos, version, 1, fabrica=fabrica)
        assert adaptacion_v1_v2().strip() in prompts[0]
        assert NOMBRE_ANTIGUO in ofrecidas[0] and "iniciar_asistente" not in ofrecidas[0]
        sesion = resultado["casos"][0]["sesiones"][0]
        assert sesion["aprobada"], [c for c in sesion["comprobaciones"] if not c["aprobada"]]
        assert etiqueta_notas(base.proyectos) != "Notas para el asistente de código"

