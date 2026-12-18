"""Consola de VOX Desk V4 (sin voz todavía): python -m voxdesk (o vox).

    vox                   arranca la consola
    vox --probar-modelo   repite la prueba de capacidad del modelo configurado y termina
    vox --prueba-interfaz interfaz de prueba a pantalla completa: ni modelo ni acciones (fase 6b)
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from . import __version__
from .acciones import Acciones
from .agente import ajustes_del_motor, crear_agente, en_hilo
from .capacidad import probar_modelo, prueba_automatica, resultado_guardado
from .config import Configuracion, ErrorConfiguracion, activar, cargar_configuracion
from .motor import ErrorMotor
from .primer_arranque import es_interactivo, preparar_configuracion
from .registro import (RegistroAcciones, RegistroCreados, archivo_de_creados, carpeta_de_datos,
                       carpeta_de_registro)

DIR_APP = Path(__file__).resolve().parent.parent
SALIR = {"salir", "exit", "quit", "adios", "adiós"}


def preparar_consola() -> None:
    """UTF-8 en la consola de Windows (tildes, ¿, ñ) también con entrada redirigida."""
    for flujo in (sys.stdout, sys.stderr):
        if hasattr(flujo, "reconfigure"):
            flujo.reconfigure(encoding="utf-8", errors="replace")
    if not sys.stdin.isatty() and hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")


def confirmar_en_consola(mensaje: str) -> str:
    """Pregunta de la aplicación (niveles 2 a 4): devuelve lo que escribe el usuario por
    teclado; la puerta de ejecución decide si vale (cualquier otra respuesta cancela)."""
    print()
    try:
        return input(mensaje)
    except EOFError:
        return ""


def primera_linea(texto: str) -> str:
    return next((l.strip() for l in texto.splitlines() if l.strip()), "(sin respuesta)")


def crear_acciones(config: Configuracion) -> Acciones:
    """Las acciones de la app: raíces, comandos y perfil de config.toml, nada más (sin raíces
    del eval), con el registro en ~/.voxdesk/registro y lo que crea VOX Desk en
    ~/.voxdesk/creados.jsonl."""
    return Acciones(confirmar=confirmar_en_consola, config=config,
                    registro=RegistroAcciones(carpeta_de_registro()),
                    creados=RegistroCreados(archivo_de_creados()))


def lineas_del_banner(agente: Any, config: Configuracion,
                      capacidad: dict[str, Any] | None = None) -> list[str]:
    """Banner: versión (la de pyproject.toml, que la toma de voxdesk.__version__), motor y
    modelo configurados, sin otros nombres de producto ni la clave."""
    local = bool(getattr(agente, "local", False))
    lineas = [
        f"VOX Desk V4 · versión {__version__}",
        f"Backend: {agente.descripcion}",
        f"Modelo: {agente.modelo} · {agente.proveedor} · {'local' if local else 'remoto'}",
    ]
    if not local:
        lineas.append("Aviso: el modelo no está en este equipo. Los nombres y las rutas de archivos "
                      "(de tus órdenes, de tus carpetas conocidas y de los resultados de las acciones) salen "
                      "del equipo hacia el proveedor.")
    if capacidad and capacidad.get("aprobadas", 0) < capacidad.get("total", 0):
        lineas.append(f"Este modelo no pasó la prueba de capacidad ({capacidad['aprobadas']}/"
                      f"{capacidad['total']}). VOX Desk funciona igual, con las mismas reglas de "
                      "seguridad; repite la prueba con vox --probar-modelo.")
    if not config.motor.seccion:
        lineas.append("Aviso: config.toml no tiene sección [motor]: se usa el proveedor sdk, el "
                      "motor de siempre. Puedes configurar otro proveedor (config.ejemplo.toml y "
                      "la sección Modelos del README lo explican).")
    return lineas


async def bucle(config: Configuracion) -> None:
    acciones = crear_acciones(config)
    agente = crear_agente(DIR_APP, acciones)
    capacidad = resultado_guardado(ajustes_del_motor(DIR_APP, config))

    for linea in lineas_del_banner(agente, config, capacidad):
        print(linea)
    print('Escribe una orden ("salir" para terminar).\n')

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

            print("…pensando")
            respuesta = await agente.enviar(orden)
            print(f"\n{respuesta}\n")

            # Cada acción ya quedó en el registro (la puerta de ejecución); una orden sin
            # acciones queda como "sin acción".
            if not acciones.tomar_historial() and acciones.registro is not None:
                acciones.registro.escribir({
                    "orden": acciones.puerta.orden, "confirmacion": acciones.puerta.confirmacion,
                    "accion": "sin acción", "parametros": {}, "nivel": None,
                    "resultado": primera_linea(respuesta), "deshacer": "",
                })

    print("Hasta luego.")


def comprobar_motor(config: Configuracion) -> None:
    """Crea el motor sin llamarlo, para que una clave o un paquete que falta dé su error claro
    antes de la prueba de capacidad. Lanza `ErrorMotor`."""
    crear_agente(DIR_APP, Acciones(confirmar=lambda mensaje: False, config=config),
                 system_prompt="")


def probar_interfaz(config: Configuracion, silencioso: bool, sin_logo: bool) -> int:
    """vox --prueba-interfaz: la interfaz de prueba (interfaz_prueba.py), con el modelo, el perfil
    y los avisos del banner de la configuración real. No crea el motor ni las acciones."""
    try:
        from .interfaz_prueba import DatosInterfaz, abreviar, ejecutar
    except ModuleNotFoundError as error:
        print(f"Falta el paquete {error.name}: reinstala VOX Desk con python -m pip install -e .",
              file=sys.stderr)
        return 2
    from .identidad import Opciones

    ajustes = ajustes_del_motor(DIR_APP, config)
    banner = lineas_del_banner(SimpleNamespace(descripcion="", modelo=ajustes.modelo,
                                               proveedor=ajustes.proveedor, local=ajustes.local),
                               config)
    avisos = [f"Aviso de configuración: {aviso}" for aviso in config.avisos]
    avisos += [linea for linea in banner if linea.startswith("Aviso")]
    datos = DatosInterfaz(ajustes.modelo, config.perfil, ajustes.local,
                          abreviar(Path.cwd(), Path.home()), tuple(avisos))
    return ejecutar(datos, config.interfaz, Opciones(silencioso, sin_logo), es_interactivo(),
                    carpeta_de_datos())


def leer_argumentos(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="vox", allow_abbrev=False,
                                     description="VOX Desk en la consola.")
    parser.add_argument("--probar-modelo", action="store_true",
                        help="Repite la prueba de capacidad del modelo configurado (4 "
                             "comprobaciones en simulación) y termina.")
    parser.add_argument("--prueba-interfaz", action="store_true",
                        help="Abre la interfaz de prueba a pantalla completa, sin modelo ni "
                             "acciones, y termina.")
    parser.add_argument("--silencioso", action="store_true",
                        help="Con --prueba-interfaz: el logo en una línea.")
    parser.add_argument("--sin-logo", action="store_true",
                        help="Con --prueba-interfaz: sin logo.")
    argumentos, desconocidos = parser.parse_known_args(sys.argv[1:] if argv is None else argv)
    if desconocidos and argv is not None:
        print(f"Aviso: se ignoran estos argumentos: {' '.join(desconocidos)}")
    return argumentos


def main(argv: list[str] | None = None) -> None:
    preparar_consola()
    argumentos = leer_argumentos(argv)
    try:
        if argumentos.prueba_interfaz:  # sin las preguntas del primer arranque ni el motor
            sys.exit(probar_interfaz(cargar_configuracion(), argumentos.silencioso,
                                     argumentos.sin_logo))
        config = preparar_configuracion(es_interactivo())
        for aviso in config.avisos:
            print(f"Aviso de configuración: {aviso}")
        activar(config)
        comprobar_motor(config)
        if argumentos.probar_modelo:
            probar_modelo(config)
            return
        # La primera vez con una combinación de proveedor, url_base y modelo.
        prueba_automatica(config)
        asyncio.run(bucle(config))
    except ErrorConfiguracion as error:
        print(f"Error de configuración: {error}", file=sys.stderr)
        sys.exit(2)
    except ErrorMotor as error:
        print(error, file=sys.stderr)
        sys.exit(2)
    except KeyboardInterrupt:
        print("\nHasta luego.")


if __name__ == "__main__":
    main()
