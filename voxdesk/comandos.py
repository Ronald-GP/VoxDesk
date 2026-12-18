"""Comandos de la aplicación: las líneas que empiezan por «/» (fase 6, bloques A y A2).

No se envían al modelo, no entran en su historial y no pasan por la puerta de ejecución. Los
atienden igual la interfaz a pantalla completa y la consola clásica. Cada comando está en
`REGISTRO`, del que sale también la lista de /comando:

- /comando: la lista de comandos, una línea cada uno.
- /logo: [interfaz] de esta sesión y lo que admite cada opción. Con opciones (varias en la misma
  línea), las cambia hasta que se cierre VOX Desk: la interfaz recompone la cabecera al momento.
  Con «guardar» al final, además, las escribe en config.toml (`config.guardar_interfaz`, que solo
  cambia esas líneas). Un valor que no vale no cambia nada. En la consola clásica no hay cabecera:
  /logo solo informa y guarda.
- /modelo: el modelo, el proveedor, si es local o remoto y la prueba de capacidad guardada.
  /modelo probar la repite (capacidad.probar_modelo) y enseña el resultado mientras avanza.
- /niveles: las acciones del catálogo por nivel, con la confirmación que pide cada uno, qué niveles
  tiene cada perfil y hasta dónde llega el actual.
- /perfil: un menú corto con los cuatro perfiles y el actual marcado. La línea siguiente, si es un
  número del menú (con o sin «guardar»), lo elige; cualquier otra lo cierra y sigue su camino
  (`Comandos.comando_de`).
- /perfil <nombre o número>: otro perfil para esta sesión. Subir pide «confirmo» por teclado; bajar,
  no. admin se rechaza: solo se activa editando config.toml a mano.
- /perfil <nombre> guardar: además, lo escribe en config.toml (`config.guardar_perfil`, que solo
  cambia esa línea).
- /exit: sale.

Lo único de config.toml que puede tocar un comando es la línea del perfil y las de [interfaz] que
nombra /logo (nunca modo).
"""

from __future__ import annotations

import textwrap
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Protocol

from .acciones import NO_HACE
from .agente import ajustes_del_motor
from .capacidad import COMPROBACIONES, probar_modelo, resultado_guardado
from .catalogo import (NIVELES, PALABRA_CONFIRMO, PERFIL_A_MANO, PERFILES, Catalogo,
                       normalizar_respuesta)
from .config import (DIR_APP, FILAS_LOGO, FILAS_MARCA, LOGOS, MODOS, NIVELES_LOGO, ConfigInterfaz,
                     ErrorConfiguracion, es_color, guardar_interfaz, guardar_perfil,
                     ruta_configuracion, valor_toml)

GUARDAR = "guardar"
PROBAR = "probar"
USA_NIVELES = "Usa /niveles"  # lo que era /perfil detalle
DESCONOCIDO = "Comando desconocido. Escribe /comando"
ADMIN_A_MANO = "admin se activa editando config.toml a mano."
PLAN_DESCARTADO = "El Plan que estaba pendiente ya no vale: repite la orden."
ANCHO = 78

# El menú de /perfil: el número de cada perfil y qué permite, en pocas palabras.
NUMEROS = {str(n): perfil for n, perfil in enumerate(PERFILES, 1)}
EN_POCAS_PALABRAS = {
    "lectura": "solo mira: buscar, información, qué hizo hoy",
    "estandar": "abre, crea, mueve y ordena con tu «sí»",
    "completo": "además edita, Papelera, mantenimiento e instala",
    PERFIL_A_MANO: "reparación del sistema; solo editando config.toml",
}

# /logo: cada opción, su campo de [interfaz] y los valores que admite (lo que se escribe → valor).
SI_NO = {"on": True, "off": False}
OPCIONES_LOGO: dict[str, dict[str, Any]] = {
    "animacion": SI_NO,
    "niveles": {str(n): n for n in NIVELES_LOGO},
    "filas": {str(n): n for n in FILAS_LOGO},
    "marca": {str(n): n for n in FILAS_MARCA},
    "tinta": {"auto": "auto"},  # o un color #rrggbb
    "medir": SI_NO,
}
# Los campos que cambia /logo, en el orden en que se enseñan y se guardan.
CAMPOS_LOGO = ("logo", "animacion", "niveles", "filas", "marca", "tinta", "medir")
NOTAS_LOGO = {"medir": "fps y procesador en la línea de estado"}
# Cómo se ve el logo, por modo (InterfazBase.modo).
SE_VE = {"imagen": "imagen", "texto": "texto", "ascii": "texto en ASCII",
         "una_linea": "en una línea", "ninguno": "sin logo"}
SIN_CABECERA = ("En la consola clásica no hay logo: /logo solo guarda, con «guardar» al final, para "
                "la interfaz a pantalla completa.")


@dataclass(frozen=True)
class Respuesta:
    """Lo que ve el usuario y lo que tiene que hacer la interfaz."""

    texto: str = ""
    salir: bool = False
    perfil: str | None = None  # el perfil nuevo, si cambió
    aviso: bool = False  # en gris: un valor que no vale, y nada cambió


class Cabecera(Protocol):
    """La de la interfaz a pantalla completa (interfaz.Interfaz). En la consola clásica no hay."""

    interfaz: ConfigInterfaz  # [interfaz] de esta sesión
    modo: str  # cómo se ve el logo ahora: una clave de SE_VE

    def recomponer(self, interfaz: ConfigInterfaz) -> str:
        """Aplica esos valores y devuelve el modo en que se ve el logo. Desde el hilo del
        comando."""
        ...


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


def _lista(valores: list[str] | tuple[str, ...]) -> str:
    """«a, b o c»; «u» delante de una palabra que empieza por o."""
    *primeros, ultimo = valores
    if not primeros:
        return ultimo
    return f"{', '.join(primeros)} {'u' if ultimo.startswith('o') else 'o'} {ultimo}"


def posibles(campo: str) -> str:
    """Lo que admite una opción de /logo, para leerlo."""
    if campo == "logo":
        return _lista(LOGOS)
    if campo == "tinta":
        return "auto o un color #rrggbb"
    return _lista(tuple(OPCIONES_LOGO[campo]))


def _escrito(campo: str, valor: Any) -> str:
    """Un valor como se escribe en /logo: on/off en lugar de true/false."""
    if isinstance(valor, bool):
        return "on" if valor else "off"
    return str(valor)


def leer_opciones_de_logo(argumentos: list[str]) -> tuple[dict[str, Any], bool]:
    """Las opciones de /logo (ya en minúsculas y sin tildes) y si acaba en «guardar». Lanza
    ValueError con el motivo si algo no vale."""
    guardar = bool(argumentos) and argumentos[-1] == GUARDAR
    if guardar:
        argumentos = argumentos[:-1]
    cambios: dict[str, Any] = {}
    pendientes = list(argumentos)
    while pendientes:
        palabra = pendientes.pop(0)
        if palabra in LOGOS:
            campo, valor = "logo", palabra
        elif palabra in OPCIONES_LOGO:
            campo = palabra
            if not pendientes:
                raise ValueError(f"falta el valor de {campo} ({posibles(campo)}).")
            texto = pendientes.pop(0)
            if campo == "tinta" and es_color(texto):
                valor = texto
            elif texto in OPCIONES_LOGO[campo]:
                valor = OPCIONES_LOGO[campo][texto]
            else:
                raise ValueError(f"{campo} {texto} no vale ({posibles(campo)}).")
        elif palabra == GUARDAR:
            raise ValueError("«guardar» va al final.")
        else:
            raise ValueError(f"«{palabra}» no es una opción de /logo.")
        if campo in cambios:
            raise ValueError(f"{campo} aparece dos veces.")
        cambios[campo] = valor
    return cambios, guardar


def texto_de_comandos() -> str:
    """La lista de /comando: sale de `REGISTRO`."""
    ancho = max(len(c.uso) for c in REGISTRO)
    return "\n".join(["Comandos de VOX Desk (no los recibe el modelo):",
                      *(f"  {c.uso.ljust(ancho)}  {c.que}" for c in REGISTRO)])


def menu_de_perfiles(actual: str) -> str:
    """/perfil: los cuatro perfiles, con su número, y cuál es el actual."""
    ancho = max(map(len, PERFILES))
    return "\n".join([
        f"Tu perfil: {actual}",
        *(f"  {numero}  {perfil.ljust(ancho)}   {EN_POCAS_PALABRAS[perfil]}"
          + ("  ← actual" if perfil == actual else "") for numero, perfil in NUMEROS.items()),
        f"Escribe el número para cambiar (subir pide «{PALABRA_CONFIRMO}»). /niveles: qué permite "
        "cada nivel."])


def texto_de_niveles(catalogo: Catalogo, actual: str) -> str:
    """/niveles: los niveles de cada perfil y, por nivel, su confirmación y sus acciones, con una
    marca donde acaba el perfil actual."""
    lineas = [f"Tu perfil: {_con_niveles(actual)}.", "",
              "  Perfil    Niveles  " + "  ".join(f"N{n}" for n in NIVELES)]
    for perfil, maximo in PERFILES.items():
        permite = "  ".join("sí" if n <= maximo else "no" for n in NIVELES)
        nota = "  (solo a mano, en config.toml)" if perfil == PERFIL_A_MANO else ""
        lineas.append(f"{'>' if perfil == actual else ' '} {perfil:<9} {_niveles(perfil):<8} "
                      f"{permite}{nota}")
    for nivel, confirmacion in NIVELES.items():
        lineas += ["", *textwrap.wrap(f"Nivel {nivel}, {confirmacion}:", ANCHO)]
        ids = [a.id for a in catalogo if a.nivel == nivel and a.id != "deshacer"]
        lineas += textwrap.wrap(", ".join(ids) or "ninguna", ANCHO, initial_indent="  ",
                                subsequent_indent="  ")
        if nivel == PERFILES[actual]:
            lineas += ["", f"--- Hasta aquí llega tu perfil: {actual} ---"]
    lineas += ["", "deshacer tiene el nivel de la acción que deshace.", "",
               *textwrap.wrap(f"Con ningún perfil: {NO_HACE}.", ANCHO), "",
               *textwrap.wrap("Para cambiar: /perfil lectura, /perfil estandar o /perfil completo. "
                              "Vale para esta sesión; con «guardar» al final, también para las "
                              f"siguientes. {ADMIN_A_MANO}", ANCHO)]
    return "\n".join(lineas)


def texto_de_logo(interfaz: ConfigInterfaz, se_ve: str | None) -> str:
    """/logo sin opciones: [interfaz] de la sesión, lo que admite cada opción y cómo se ve (None:
    en la consola clásica)."""
    filas = [(campo, _escrito(campo, getattr(interfaz, campo)), posibles(campo)
              + (f": {NOTAS_LOGO[campo]}" if campo in NOTAS_LOGO else ""))
             for campo in CAMPOS_LOGO]
    filas.append(("modo", interfaz.modo, f"{_lista(MODOS)}: solo en config.toml"))
    campo_ancho = max(len(f[0]) for f in filas)
    valor_ancho = max(len(f[1]) for f in filas)
    lineas = ["[interfaz] de esta sesión:",
              *(f"  {c.ljust(campo_ancho)}  {v.ljust(valor_ancho)}  {p}" for c, v, p in filas), ""]
    if se_ve is None:  # sin cabecera, solo se puede guardar
        lineas += textwrap.wrap(f"{SIN_CABECERA} Por ejemplo: /logo imagen niveles 16 filas 5 "
                                f"{GUARDAR}", ANCHO)
        return "\n".join(lineas)
    lineas += textwrap.wrap(f"Se ve: {SE_VE[se_ve]}.", ANCHO)
    lineas += textwrap.wrap("Para cambiar: /logo y las opciones, varias en la misma línea (/logo "
                            "imagen niveles 16 filas 5). Vale hasta que cierres VOX Desk; con "
                            "«guardar» al final, también para las siguientes veces.", ANCHO)
    return "\n".join(lineas)


class Comandos:
    """Atiende los comandos de una sesión. `confirmar` es la pregunta de la puerta (la de la
    consola o la de la interfaz): bloquea, así que `ejecutar` va en un hilo. `hay_plan` dice si el
    usuario tiene un Plan sin contestar. `cabecera`, la de la interfaz (None en la consola
    clásica). `progreso` enseña lo que dice un comando largo mientras avanza (la prueba de
    capacidad); `fabrica`, el agente de esa prueba (None: el del motor configurado)."""

    def __init__(self, acciones: Any, confirmar: Callable[[str], Any],
                 hay_plan: Callable[[], bool] = lambda: False, cabecera: Cabecera | None = None,
                 progreso: Callable[[str], None] = print, fabrica: Any = None,
                 dir_app: Path = DIR_APP):
        self._acciones = acciones
        self._confirmar = confirmar
        self._hay_plan = hay_plan
        self._cabecera = cabecera
        self._progreso = progreso
        self._fabrica = fabrica
        self._dir_app = dir_app
        self._guardado = acciones.config.perfil  # el de config.toml
        # [interfaz] de config.toml y, en la consola clásica, la de la sesión.
        self._interfaz_guardada = self._interfaz = acciones.config.interfaz
        self._menu = False  # lo último que vio el usuario es el menú de /perfil

    def comando_de(self, linea: str) -> str | None:
        """El comando que pide una línea del usuario, o None si es una orden para el modelo. Se llama
        una vez por línea: con el menú de /perfil abierto, «3» es /perfil 3 y «3 guardar», /perfil 3
        guardar; cualquier otra línea lo cierra."""
        menu, self._menu = self._menu, False
        if es_comando(linea):
            return linea
        numero, *resto = _palabra(linea).split() or [""]
        if menu and numero in NUMEROS and resto in ([], [GUARDAR]):
            return " ".join(["/perfil", numero, *resto])
        return None

    def ejecutar(self, linea: str) -> Respuesta:
        nombre, *argumentos = _palabra(linea).split()
        for comando in REGISTRO:
            if comando.nombre == nombre:
                return comando.atender(self, argumentos)
        return Respuesta(DESCONOCIDO)

    # ------------------------------------------------------------ /comando y /exit

    def _comando(self, argumentos: list[str]) -> Respuesta:
        return Respuesta(texto_de_comandos())

    def _exit(self, argumentos: list[str]) -> Respuesta:
        return Respuesta(salir=True)

    # ------------------------------------------------------------ /niveles y /perfil

    def _niveles(self, argumentos: list[str]) -> Respuesta:
        return Respuesta(texto_de_niveles(self._acciones.catalogo, self._acciones.puerta.perfil))

    def _perfil(self, argumentos: list[str]) -> Respuesta:
        puerta = self._acciones.puerta
        if not argumentos:
            self._menu = True
            return Respuesta(menu_de_perfiles(puerta.perfil))
        nuevo, *resto = argumentos
        if nuevo == "detalle":
            return Respuesta(USA_NIVELES)
        nuevo = NUMEROS.get(nuevo, nuevo)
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

    def _archivo(self) -> Path:
        return self._acciones.config.archivo or ruta_configuracion()

    def _guardar(self, perfil: str) -> str:
        try:
            guardar_perfil(self._archivo(), perfil)
        except (OSError, ErrorConfiguracion) as error:
            return f"No se guardó en config.toml: {error}"
        self._guardado = perfil
        return f'Guardado en config.toml: perfil = "{perfil}".'

    # ------------------------------------------------------------ /logo

    def _logo(self, argumentos: list[str]) -> Respuesta:
        cabecera = self._cabecera
        actual = cabecera.interfaz if cabecera is not None else self._interfaz
        if not argumentos:
            return Respuesta(texto_de_logo(actual, cabecera.modo if cabecera else None))
        try:
            cambios, guardar = leer_opciones_de_logo(argumentos)
        except ValueError as error:
            return Respuesta(f"/logo: {error} No cambia nada; /logo enseña las opciones.",
                             aviso=True)
        if cabecera is None and not guardar:  # la consola clásica no tiene nada que recomponer
            return Respuesta(f"{SIN_CABECERA} Por ejemplo: /logo {' '.join(argumentos)} {GUARDAR}")
        nueva = replace(actual, **cambios)
        lineas = []
        if cabecera is not None:
            cuales = ", ".join(f"{campo} {_escrito(campo, valor)}"
                               for campo, valor in cambios.items())
            if nueva == actual and not guardar:
                lineas.append(f"Ya está así: {cuales}.")
            elif cambios:
                cuando = "para esta sesión y las siguientes" if guardar else \
                    "hasta que cierres VOX Desk"
                lineas.append(f"Logo {cuando}: {cuales}.")
            lineas.append(f"Se ve: {SE_VE[cabecera.recomponer(nueva)]}.")
        if guardar:
            lineas.append(self._guardar_logo(nueva, cambios))
        return Respuesta("\n".join(lineas))

    def _guardar_logo(self, nueva: ConfigInterfaz, cambios: dict[str, Any]) -> str:
        """Escribe lo que nombra la línea y lo que la sesión tenga distinto de config.toml."""
        guardada = self._interfaz_guardada
        valores = {campo: getattr(nueva, campo) for campo in CAMPOS_LOGO
                   if campo in cambios or getattr(nueva, campo) != getattr(guardada, campo)}
        if not valores:
            return "config.toml ya tiene estos valores."
        try:
            guardar_interfaz(self._archivo(), valores)
        except (OSError, ErrorConfiguracion) as error:
            return f"No se guardó en config.toml: {error}"
        self._interfaz_guardada = replace(guardada, **valores)
        if self._cabecera is None:  # en la consola clásica, lo de la sesión es lo guardado
            self._interfaz = nueva
        escritos = ", ".join(f"{campo} = {valor_toml(valor)}" for campo, valor in valores.items())
        nota = (" Se verá al abrir la interfaz a pantalla completa." if self._cabecera is None
                else "")
        return f"Guardado en config.toml, en [interfaz]: {escritos}.{nota}"

    # ------------------------------------------------------------ /modelo

    def _modelo(self, argumentos: list[str]) -> Respuesta:
        if argumentos not in ([], [PROBAR]):
            return Respuesta(f"Después de /modelo solo puede ir «{PROBAR}»: /modelo {PROBAR}")
        config = self._acciones.config
        if argumentos:
            # La misma prueba que la del primer arranque. Lo que dice mientras corre se ve al
            # momento; la tabla del resultado es la respuesta.
            lineas: list[str] = []
            probar_modelo(config, self._fabrica, self._dir_app, mostrar=lineas.append,
                          progreso=self._progreso)
            return Respuesta("\n".join(lineas).strip("\n"))
        ajustes = ajustes_del_motor(self._dir_app, config)
        lineas = [f"Modelo: {ajustes.modelo} · {ajustes.proveedor} · "
                  f"{'local' if ajustes.local else 'remoto'}"]
        resultado = resultado_guardado(ajustes)
        if resultado is None:
            lineas.append("Prueba de capacidad: no hay ninguna guardada para este modelo.")
        else:
            fecha = str(resultado.get("fecha", "")).replace("T", " ")[:16]
            lineas.append(f"Prueba de capacidad: {resultado['aprobadas']}/{resultado['total']}, "
                          f"del {fecha}.")
            fallidas = [c for c in resultado.get("comprobaciones", []) if not c.get("aprobada")]
            if fallidas:
                lineas.append("No pasó:")
                lineas += [f"  {c['letra']}) {c['descripcion']}" for c in fallidas]
                lineas.append("VOX Desk funciona igual, con las mismas reglas de seguridad.")
        lineas.append(f"/modelo {PROBAR} la {'hace' if resultado is None else 'repite'}: "
                      f"{len(COMPROBACIONES)} comprobaciones en simulación, sin abrir nada.")
        return Respuesta("\n".join(lineas))


@dataclass(frozen=True)
class Comando:
    """Un comando del registro: su nombre, cómo se usa, qué hace (la línea de /comando) y quién
    lo atiende."""

    nombre: str
    uso: str
    que: str
    atender: Callable[[Comandos, list[str]], Respuesta]


REGISTRO: tuple[Comando, ...] = (
    Comando("/comando", "/comando", "esta lista", Comandos._comando),
    Comando("/logo", "/logo [opciones] [guardar]", "el logo: sin opciones, cómo está y qué admite",
            Comandos._logo),
    Comando("/modelo", "/modelo [probar]", "el modelo y su capacidad; probar repite la prueba",
            Comandos._modelo),
    Comando("/niveles", "/niveles", "qué permite cada nivel y dónde acaba tu perfil",
            Comandos._niveles),
    Comando("/perfil", "/perfil [nombre] [guardar]", "tu perfil y qué permite; con un nombre, lo "
            "cambia", Comandos._perfil),
    Comando("/exit", "/exit", "sale de VOX Desk", Comandos._exit),
)
