"""Primer arranque de `vox`: si no existe config.toml, unas pocas preguntas y se crea.

Solo en una consola interactiva. En modo no interactivo (eval, pruebas, entrada redirigida) no
se pregunta nada ni se escribe ningún archivo: se usan los valores por defecto.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from pathlib import Path

from .acciones import AccionRechazada, Acciones
from .config import (
    COMANDO_ASISTENTE,
    COMANDO_EDITOR,
    Configuracion,
    cargar_configuracion,
    ruta_configuracion,
    texto_toml,
    validar_comando,
    validar_raiz,
)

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


def asistente_primer_arranque(archivo: Path, preguntar: Preguntar = input,
                              mostrar: Mostrar = print) -> Configuracion:
    """Pregunta nombre, raíces extra y comandos; escribe config.toml y lo devuelve cargado."""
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

    archivo.parent.mkdir(parents=True, exist_ok=True)
    archivo.write_text(texto_toml(nombre, raices, editor, asistente), encoding="utf-8")
    mostrar(f"Configuración guardada en {archivo}. Puedes editarla cuando quieras "
            "(config.ejemplo.toml explica cada campo).")
    return cargar_configuracion(archivo)
