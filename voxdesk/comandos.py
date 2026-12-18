"""Comandos de la aplicación: las líneas que empiezan por «/» (fase 6, bloque A).

No se envían al modelo, no entran en su historial y no pasan por la puerta de ejecución. Los
atienden igual la interfaz a pantalla completa y la consola clásica:

- /ayuda: la lista de comandos.
- /perfil: el perfil actual y la tabla de los cuatro, generada del catálogo y de sus niveles.
- /perfil <nombre>: otro perfil para esta sesión. Subir pide «confirmo» por teclado; bajar, no.
  admin se rechaza: solo se activa editando config.toml a mano.
- /perfil <nombre> guardar: además, lo escribe en config.toml (`config.guardar_perfil`, que solo
  cambia esa línea). Es lo único de ese archivo que puede tocar un comando.
- /exit: sale.
"""

from __future__ import annotations

import textwrap
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .acciones import NO_HACE
from .catalogo import (NIVELES, PALABRA_CONFIRMO, PERFIL_A_MANO, PERFILES, Catalogo,
                       normalizar_respuesta)
from .config import ErrorConfiguracion, guardar_perfil, ruta_configuracion

COMANDOS = {
    "/ayuda": "esta lista de comandos",
    "/perfil": "tu perfil, y qué permite y qué no cada uno",
    "/perfil <nombre>": "cambia el perfil en esta sesión: lectura, estandar o completo",
    "/perfil <nombre> guardar": "además, lo deja escrito en config.toml",
    "/exit": "sale de VOX Desk",
}
GUARDAR = "guardar"
DESCONOCIDO = "Comando desconocido. Escribe /ayuda"
ADMIN_A_MANO = "admin se activa editando config.toml a mano."
PLAN_DESCARTADO = "El Plan que estaba pendiente ya no vale: repite la orden."
ANCHO = 78


@dataclass(frozen=True)
class Respuesta:
    """Lo que ve el usuario y lo que tiene que hacer la interfaz."""

    texto: str = ""
    salir: bool = False
    perfil: str | None = None  # el perfil nuevo, si cambió


def es_comando(linea: str) -> bool:
    return linea.lstrip().startswith("/")


def _palabra(texto: str) -> str:
    """Sin tildes ni mayúsculas: «Estándar» es estandar."""
    return "".join(c for c in unicodedata.normalize("NFKD", texto)
                   if not unicodedata.combining(c)).casefold()


def _niveles(perfil: str) -> str:
    return "0 a {}".format(PERFILES[perfil]) if PERFILES[perfil] else "0"


def _con_niveles(perfil: str) -> str:
    return f"{perfil} ({'niveles' if PERFILES[perfil] else 'nivel'} {_niveles(perfil)})"


def texto_de_comandos() -> str:
    ancho = max(map(len, COMANDOS))
    return "\n".join(["Comandos de VOX Desk (no los recibe el modelo):",
                      *(f"  {c.ljust(ancho)}  {que}" for c, que in COMANDOS.items())])


def texto_de_perfiles(catalogo: Catalogo, actual: str) -> str:
    """La tabla de perfiles y, por nivel, sus acciones y si el perfil actual las permite."""
    lineas = [f"Tu perfil: {_con_niveles(actual)}.", "",
              "  Perfil    Niveles  " + "  ".join(f"N{n}" for n in NIVELES)]
    for perfil, maximo in PERFILES.items():
        permite = "  ".join("sí" if n <= maximo else "no" for n in NIVELES)
        nota = "  (solo a mano, en config.toml)" if perfil == PERFIL_A_MANO else ""
        lineas.append(f"{'>' if perfil == actual else ' '} {perfil:<9} {_niveles(perfil):<8} "
                      f"{permite}{nota}")
    for nivel, confirmacion in NIVELES.items():
        estado = "tu perfil lo permite" if nivel <= PERFILES[actual] else "desactivado en tu perfil"
        lineas += ["", *textwrap.wrap(f"Nivel {nivel}, {confirmacion} ({estado}):", ANCHO)]
        ids = [a.id for a in catalogo if a.nivel == nivel and a.id != "deshacer"]
        lineas += textwrap.wrap(", ".join(ids) or "ninguna", ANCHO, initial_indent="  ",
                                subsequent_indent="  ")
    lineas += ["", "deshacer tiene el nivel de la acción que deshace.", "",
               *textwrap.wrap(f"Con ningún perfil: {NO_HACE}.", ANCHO), "",
               *textwrap.wrap("Para cambiar: /perfil lectura, /perfil estandar o /perfil completo. "
                              "Vale para esta sesión; con «guardar» al final, también para las "
                              f"siguientes. {ADMIN_A_MANO}", ANCHO)]
    return "\n".join(lineas)


class Comandos:
    """Atiende los comandos de una sesión. `confirmar` es la pregunta de la puerta (la de la
    consola o la de la interfaz): bloquea, así que `ejecutar` va en un hilo. `hay_plan` dice si el
    usuario tiene un Plan sin contestar."""

    def __init__(self, acciones: Any, confirmar: Callable[[str], Any],
                 hay_plan: Callable[[], bool] = lambda: False):
        self._acciones = acciones
        self._confirmar = confirmar
        self._hay_plan = hay_plan
        self._guardado = acciones.config.perfil  # el de config.toml

    def ejecutar(self, linea: str) -> Respuesta:
        nombre, *argumentos = _palabra(linea).split()
        if nombre == "/exit":
            return Respuesta(salir=True)
        if nombre == "/ayuda":
            return Respuesta(texto_de_comandos())
        if nombre == "/perfil":
            return self._perfil(argumentos)
        return Respuesta(DESCONOCIDO)

    def _perfil(self, argumentos: list[str]) -> Respuesta:
        puerta = self._acciones.puerta
        if not argumentos:
            return Respuesta(texto_de_perfiles(self._acciones.catalogo, puerta.perfil))
        nuevo, *resto = argumentos
        if nuevo == PERFIL_A_MANO:
            return Respuesta(ADMIN_A_MANO)
        if nuevo not in PERFILES:
            elegibles = ", ".join(p for p in PERFILES if p != PERFIL_A_MANO)
            return Respuesta(f"No hay un perfil «{nuevo}». Los que puedes elegir: {elegibles}.")
        if resto not in ([], [GUARDAR]):
            return Respuesta(f"Después del perfil solo puede ir «{GUARDAR}»: /perfil {nuevo} "
                             f"{GUARDAR}")
        guardar, antes = bool(resto), puerta.perfil
        if nuevo == antes and not guardar:
            return Respuesta(f"Ya usas el perfil {nuevo}.")
        if not self._permitido(nuevo, guardar):
            return Respuesta(f"Cancelado: tu perfil sigue siendo {antes}.")
        lineas = []
        if nuevo != antes:
            puerta.cambiar_perfil(nuevo)
            lineas.append(f"Perfil {_con_niveles(nuevo)} "
                          + ("para esta sesión y las siguientes." if guardar
                             else "hasta que cierres VOX Desk."))
            if self._hay_plan():
                lineas.append(PLAN_DESCARTADO)
        if guardar:
            lineas.append(self._guardar(nuevo))
        return Respuesta("\n".join(lineas), perfil=nuevo if nuevo != antes else None)

    def _permitido(self, nuevo: str, guardar: bool) -> bool:
        """Bajar no se pregunta. Subir (la sesión o lo que queda escrito), con «confirmo»."""
        desde = self._acciones.puerta.perfil
        if guardar:
            desde = min(desde, self._guardado, key=PERFILES.__getitem__)
        if PERFILES[nuevo] <= PERFILES[desde]:
            return True
        suma = [a.id for a in self._acciones.catalogo
                if PERFILES[desde] < a.nivel <= PERFILES[nuevo]]
        cuanto = "en esta sesión y en las siguientes" if guardar else "en esta sesión"
        mensaje = (f"Subir del perfil {desde} al perfil {nuevo} permite, {cuanto}:\n"
                   + "\n".join(textwrap.wrap(", ".join(suma), ANCHO, initial_indent="  ",
                                             subsequent_indent="  "))
                   + f"\nEscribe «{PALABRA_CONFIRMO}» para continuar (cualquier otra respuesta "
                     "cancela): ")
        respuesta = self._confirmar(mensaje)
        return isinstance(respuesta, str) and normalizar_respuesta(respuesta) == PALABRA_CONFIRMO

    def _guardar(self, perfil: str) -> str:
        archivo = self._acciones.config.archivo or ruta_configuracion()
        try:
            guardar_perfil(archivo, perfil)
        except (OSError, ErrorConfiguracion) as error:
            return f"No se guardó en config.toml: {error}"
        self._guardado = perfil
        return f'Guardado en config.toml: perfil = "{perfil}".'
