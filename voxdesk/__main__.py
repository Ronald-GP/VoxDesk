"""Consola de VOX Desk (fase 1, sin voz): python -m voxdesk"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from .acciones import Acciones
from .agente import crear_agente, en_hilo
from .config import Configuracion, ErrorConfiguracion, activar
from .conocimiento import archivo_de_proyectos, cargar_proyectos
from .primer_arranque import es_interactivo, preparar_configuracion
from .registro import es_confirmacion, registrar

DIR_APP = Path(__file__).resolve().parent.parent
ARCHIVO_LOG = DIR_APP / "registro" / "acciones.log"
SALIR = {"salir", "exit", "quit", "adios", "adiós"}
SI = {"si", "sí", "s", "y", "yes"}


def preparar_consola() -> None:
    """UTF-8 en la consola de Windows (tildes, ¿, ñ) también con entrada redirigida."""
    for flujo in (sys.stdout, sys.stderr):
        if hasattr(flujo, "reconfigure"):
            flujo.reconfigure(encoding="utf-8", errors="replace")
    if not sys.stdin.isatty() and hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")


def confirmar_en_consola(mensaje: str) -> bool:
    print()
    try:
        respuesta = input(mensaje)
    except EOFError:
        return False
    return respuesta.strip().strip(".!¡").lower() in SI


def primera_linea(texto: str) -> str:
    return next((l.strip() for l in texto.splitlines() if l.strip()), "(sin respuesta)")


def crear_acciones(config: Configuracion) -> Acciones:
    """Las acciones de la app: raíces y comandos de config.toml, nada más (sin raíces del eval)."""
    # Favoritos de este equipo (proyectos.local.md) o, si no hay, los de ejemplo (proyectos.md).
    conocimiento = cargar_proyectos(archivo_de_proyectos(DIR_APP / "conocimiento"))
    return Acciones(conocimiento.proyectos, confirmar=confirmar_en_consola, config=config)


async def bucle(config: Configuracion) -> None:
    acciones = crear_acciones(config)
    agente = crear_agente(DIR_APP, acciones)

    print("VOX Desk · fase 1 (consola)")
    print(f"Backend: {agente.descripcion}")
    print('Escribe una orden ("salir" para terminar).\n')

    ultima_orden = ""
    async with agente:
        while True:
            try:
                orden = (await en_hilo(input, "> ")).strip()
            except EOFError:
                break
            if not orden:
                continue
            if orden.lower() in SALIR:
                break

            if es_confirmacion(orden) and ultima_orden:
                orden_registro = f"{ultima_orden} (respuesta: {orden})"
            else:
                ultima_orden = orden
                orden_registro = orden

            print("…pensando")
            respuesta = await agente.enviar(orden)
            print(f"\n{respuesta}\n")

            historial = acciones.tomar_historial()
            if historial:
                for accion, resultado in historial:
                    registrar(ARCHIVO_LOG, orden_registro, accion, resultado)
            else:
                registrar(ARCHIVO_LOG, orden_registro, "sin acción", primera_linea(respuesta))

    print("Hasta luego.")


def main() -> None:
    preparar_consola()
    try:
        config = preparar_configuracion(es_interactivo())
        for aviso in config.avisos:
            print(f"Aviso de configuración: {aviso}")
        activar(config)
        asyncio.run(bucle(config))
    except ErrorConfiguracion as error:
        print(f"Error de configuración: {error}", file=sys.stderr)
        sys.exit(2)
    except KeyboardInterrupt:
        print("\nHasta luego.")


if __name__ == "__main__":
    main()
