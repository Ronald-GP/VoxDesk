"""Nombres neutros: el modelo solo ve las dos herramientas del catálogo, cualquier otro nombre se
rechaza, y el banner y los mensajes de los backends solo nombran el modelo configurado."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from voxdesk import __main__ as modulo_main
from voxdesk import __version__
from voxdesk import agente as modulo_agente
from voxdesk.acciones import HERRAMIENTAS, Acciones
from voxdesk.agente import AgenteAPI, AgenteSDK
from voxdesk.config import MODELO_POR_DEFECTO, Configuracion
from voxdesk.eval import AccionesEval

DIR_APP = Path(__file__).resolve().parent.parent
# Nombres que el banner de la aplicación no debe mostrar (salvo dentro del nombre del modelo
# configurado, que el banner sí muestra).
PROHIBIDOS_EN_BANNER = ("claude", "anthropic")


# ---------------------------------------------------------------- herramientas del modelo

def test_el_modelo_solo_ve_las_dos_herramientas(tmp_path):
    acciones = Acciones(confirmar=lambda m: "sí")
    nombres = [h["name"] for h in acciones.herramientas()]
    assert nombres == list(HERRAMIENTAS) == ["listar_acciones", "ejecutar_accion"]
    # Las acciones del catálogo se describen en ejecutar_accion.
    assert "iniciar_asistente" in acciones.herramientas()[1]["description"]
    # Los dos backends ofrecen al modelo exactamente esas herramientas.
    api = AgenteAPI("prompt", acciones, api_key="sk-ant-prueba")
    assert [h["name"] for h in api._herramientas] == nombres
    sdk = AgenteSDK("prompt", acciones, dir_app=tmp_path)
    assert sdk.opciones.allowed_tools == [f"mcp__voxdesk__{n}" for n in nombres]
    # El eval ofrece las mismas.
    assert [h["name"] for h in AccionesEval().herramientas()] == nombres


@pytest.mark.parametrize("nombre", ["ejecutar_comando", "borrar", "abrir"])
def test_cualquier_otro_nombre_se_rechaza(crear_acciones, espias, nombre):
    resultado = crear_acciones().ejecutar(nombre, {"ruta": "C:/"})
    assert resultado.es_error and "no está en el catálogo" in resultado.texto
    assert resultado.accion_normalizada is None
    assert espias["run"] == [] and espias["startfile"] == []


def test_el_nombre_de_una_accion_pasa_por_la_puerta(crear_acciones, espias):
    """Fase 4, bloque C: una herramienta con el nombre de una acción se normaliza a
    ejecutar_accion y pasa por la misma puerta (aquí, la política rechaza la ruta)."""
    resultado = crear_acciones().ejecutar("abrir_carpeta", {"ruta": "C:/"})
    assert resultado.es_error and resultado.accion_normalizada == "abrir_carpeta"
    assert "Llamada normalizada" in resultado.texto
    assert espias["run"] == [] and espias["startfile"] == []


# ---------------------------------------------------------------- banner

@pytest.mark.parametrize("con_clave", [False, True])
def test_banner_no_nombra_producto_mas_alla_del_modelo(con_clave, tmp_path, monkeypatch, capsys):
    (tmp_path / "conocimiento").mkdir()
    for nombre in ("PROMPT.md",):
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
    assert banner.startswith(f"VOX Desk V4 · versión {__version__}\nBackend: ")
    assert "fase 1" not in banner and "consola" not in banner.splitlines()[0]
    assert f"Modelo: {MODELO_POR_DEFECTO} · sdk · remoto" in banner
    sin_modelo = salida.replace(MODELO_POR_DEFECTO, "")
    for nombre in PROHIBIDOS_EN_BANNER:
        assert nombre not in sin_modelo.lower()


def test_mensajes_de_los_backends_son_neutros(tmp_path):
    acciones = Acciones(confirmar=lambda m: "sí")
    for agente in (AgenteAPI("p", acciones, api_key="sk-ant-prueba", modelo="m-1"),
                   AgenteSDK("p", acciones, dir_app=tmp_path, modelo="m-1")):
        assert "m-1" not in agente.descripcion
        for nombre in PROHIBIDOS_EN_BANNER:
            assert nombre not in agente.descripcion.lower()
