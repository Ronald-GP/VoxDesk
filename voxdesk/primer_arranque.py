"""Primer arranque de `vox`: si no existe config.toml, unas pocas preguntas y se crea.

Pregunta el nombre, las carpetas permitidas, los comandos del editor y del asistente y el motor
de lenguaje (proveedor y, con "compatible", url_base, modelo y la variable de entorno de la clave).

Solo en una consola interactiva. En modo no interactivo (eval, pruebas, entrada redirigida) no
se pregunta nada ni se escribe ningún archivo: se usan los valores por defecto.
"""

from __future__ import annotations

import os
import re
import sys
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlsplit

from .acciones import AccionRechazada, Acciones
from .config import (
    COMANDO_ASISTENTE,
    COMANDO_EDITOR,
    PROVEEDOR_POR_DEFECTO,
    PROVEEDORES,
    VARIABLE_CLAVE_POR_DEFECTO,
    Configuracion,
    cargar_configuracion,
    es_url_local,
    ruta_configuracion,
    texto_toml,
    validar_comando,
    validar_raiz,
)
from .motor import INSTALAR_SDK, sdk_instalado

# Ejemplos de url_base que muestra el primer arranque: un servicio en la nube y un servidor local.
EJEMPLO_NUBE = "https://api.groq.com/openai/v1"
EJEMPLO_LOCAL = "http://localhost:11434/v1"
_VARIABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

Preguntar = Callable[[str], str]
Mostrar = Callable[[str], None]


def es_interactivo() -> bool:
    """La entrada y la salida son una consola (no un archivo, una tubería ni las pruebas)."""
    try:
        return sys.stdin.isatty() and sys.stdout.isatty()
    except (AttributeError, ValueError):
        return False


def preparar_configuracion(interactivo: bool, preguntar: Preguntar = input,
                           mostrar: Mostrar = print) -> Configuracion:
    """config.toml cargado; si no existe, el asistente de primer arranque o los valores por
    defecto. Puede lanzar `ErrorConfiguracion` si el archivo existe y está mal escrito."""
    archivo = ruta_configuracion()
    if archivo.is_file():
        return cargar_configuracion(archivo)
    if not interactivo:
        return Configuracion()
    try:
        return asistente_primer_arranque(archivo, preguntar, mostrar)
    except EOFError:
        mostrar("\nNo hay más entrada: sigo con los valores por defecto, sin crear config.toml.")
        return Configuracion()


def _comando_encontrado(programa: str, valor: str) -> bool:
    """Si el comando se encuentra ahora mismo (con la misma búsqueda que usa la app)."""
    campo = "comando_editor" if programa == "editor" else "comando_asistente"
    acciones = Acciones([], confirmar=lambda mensaje: False,
                        config=Configuracion(**{campo: valor}))
    try:
        acciones._buscar_ejecutable(programa)
    except AccionRechazada:
        return False
    return True


def _preguntar_comando(pregunta: str, programa: str, defecto: str, preguntar: Preguntar,
                       mostrar: Mostrar) -> str:
    while True:
        valor = preguntar(f"{pregunta} [{defecto}]: ").strip() or defecto
        motivo = validar_comando(valor)
        if motivo:
            mostrar(f"  Ese comando {motivo}. Escribe otro o pulsa Enter para usar {defecto}.")
            continue
        if not _comando_encontrado(programa, valor):
            mostrar(f'  Aviso: ahora no encuentro "{valor}". Lo guardo igual; VOX Desk te '
                    "avisará al usarlo y podrás cambiarlo en config.toml.")
        return valor


def preguntar_motor(preguntar: Preguntar, mostrar: Mostrar) -> dict[str, str]:
    """Proveedor y, con "compatible", url_base, modelo y la variable de entorno de la clave.

    Pulsando Enter queda el proveedor sdk (el motor de siempre) y no se pregunta nada más. La
    clave nunca se pregunta ni se escribe en config.toml: solo el nombre de la variable.
    """
    mostrar("Motor de lenguaje: «compatible» usa cualquier proveedor con API de chat compatible "
            "(un servicio en la nube o un servidor local en este equipo); «sdk» es el motor "
            f"original (necesita {INSTALAR_SDK}).")
    while True:
        proveedor = (preguntar(f"Proveedor (compatible o sdk) [{PROVEEDOR_POR_DEFECTO}]: ").strip()
                     .lower() or PROVEEDOR_POR_DEFECTO)
        if proveedor in PROVEEDORES:
            break
        mostrar('  Escribe "compatible" o "sdk", o pulsa Enter para usar sdk.')
    if proveedor == "sdk":
        if not sdk_instalado():
            mostrar(f"  Aviso: el motor sdk necesita paquetes opcionales: {INSTALAR_SDK}")
        return {"proveedor": "sdk"}

    mostrar(f"  Ejemplos de url_base: {EJEMPLO_NUBE} (un servicio en la nube) o {EJEMPLO_LOCAL} "
            "(un servidor local en este equipo).")
    while True:
        url_base = (preguntar(f"Dirección de la API (url_base) [{EJEMPLO_LOCAL}]: ").strip()
                    .rstrip("/") or EJEMPLO_LOCAL)
        partes = urlsplit(url_base)
        if partes.scheme in ("http", "https") and partes.hostname:
            break
        mostrar("  Escribe una dirección que empiece por http:// o https://.")
    while True:
        modelo = preguntar("Modelo (el nombre exacto que da el proveedor): ").strip()
        if modelo:
            break
        mostrar("  El modelo es obligatorio con el proveedor compatible.")
    defecto = "" if es_url_local(url_base) else VARIABLE_CLAVE_POR_DEFECTO
    while True:
        variable = preguntar("Variable de entorno con la clave (vacía si el servidor no pide "
                             f"clave) [{defecto or 'ninguna'}]: ").strip() or defecto
        if variable.lower() == "ninguna":
            variable = ""
        if not variable or _VARIABLE.fullmatch(variable):
            break
        mostrar("  Solo letras, números y _ (por ejemplo VOXDESK_MOTOR_CLAVE).")
    if variable:
        mostrar(f"  Guarda la clave en el archivo .env como {variable}=... (no en config.toml).")
    if not es_url_local(url_base):
        mostrar("  Aviso: con un proveedor remoto, los nombres y las rutas de archivos salen del "
                "equipo.")
    return {"proveedor": "compatible", "url_base": url_base, "modelo": modelo,
            "variable_clave": variable}


def asistente_primer_arranque(archivo: Path, preguntar: Preguntar = input,
                              mostrar: Mostrar = print) -> Configuracion:
    """Pregunta nombre, raíces extra, comandos y motor; escribe config.toml y lo devuelve cargado."""
    mostrar("Primer arranque de VOX Desk: no existe config.toml. Unas preguntas rápidas; "
            "pulsa Enter para aceptar el valor entre corchetes.")
    nombre_defecto = os.environ.get("USERNAME") or os.environ.get("USER") or ""
    nombre = preguntar(f"Tu nombre [{nombre_defecto}]: ").strip() or nombre_defecto

    mostrar(f"VOX Desk podrá abrir cosas dentro de tu carpeta personal ({Path.home()}).")
    while True:
        texto = preguntar('Otras carpetas permitidas, separadas por ";" (por ejemplo D:/Proyectos)'
                          " [ninguna]: ").strip()
        extras = [t.strip() for t in texto.split(";") if t.strip()]
        motivos = [motivo for _, motivo in map(validar_raiz, extras) if motivo]
        if not motivos:
            break
        for motivo in motivos:
            mostrar(f"  No vale: {motivo}.")
        mostrar("  Vuelve a escribirlas sin esas carpetas, o pulsa Enter para no añadir ninguna.")
    raices = ["~", *(Path(os.path.expanduser(e)).as_posix() for e in extras)]

    editor = _preguntar_comando("Comando del editor", "editor", COMANDO_EDITOR, preguntar, mostrar)
    asistente = _preguntar_comando("Comando del asistente de código", "asistente",
                                   COMANDO_ASISTENTE, preguntar, mostrar)
    motor = preguntar_motor(preguntar, mostrar)

    archivo.parent.mkdir(parents=True, exist_ok=True)
    archivo.write_text(texto_toml(nombre, raices, editor, asistente, **motor), encoding="utf-8")
    mostrar(f"Configuración guardada en {archivo}. Puedes editarla cuando quieras "
            "(config.ejemplo.toml explica cada campo).")
    return cargar_configuracion(archivo)
