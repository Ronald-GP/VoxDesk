"""Identidad de VOX Desk (fase 6b): el logo «Trazo», su animación y cómo se pinta en la terminal.

Tres piezas independientes, sin efectos salvo `abrir_terminal` y `aviso_vscode`:

a) Geometría y línea de tiempo: `primitivas(estado, t)` da los trazos y puntos del logo en un
   cuadro de 64×64, para la animación de arranque y los cuatro estados en bucle.
b) Imagen: `rasterizar` (Pillow), `codificar_sixel` (codificador propio) y `fotogramas`, que
   precalcula todos los de un estado una sola vez.
c) Detección: `detectar_modo` decide cómo se muestra el logo («imagen», «texto», «ascii»,
   «una_linea» o «ninguno») con lo que responde la terminal (`consultar`).
"""

from __future__ import annotations

import importlib.util
import math
import re
import sys
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Protocol

# ================================================================ a) geometría y línea de tiempo

LADO = 64  # cuadro de diseño
GROSOR = 5.0
RADIO = GROSOR / 2  # remates redondos: un trazo de longitud 0 es un punto de este radio
FPS = 30

Trazo = tuple[float, float, float, float]
BRAZO_IZQUIERDO: Trazo = (14, 16, 32, 48)
BRAZO_DERECHO: Trazo = (50, 16, 39, 36)
CURSOR: Trazo = (44, 44, 44, 52)

# Segundos de la animación de arranque y de un ciclo de cada estado en bucle.
DURACION = {"arranque": 1.8, "reposo": 2.4, "pensando": 1.6, "esperando": 1.2, "ejecutando": 1.5}
ESTADOS = ("reposo", "pensando", "esperando", "ejecutando")

# «Ejecutando»: los trazos se atenúan y un pulso con cola los recorre, como un cometa.
OPACIDAD_BASE = 0.38
OPACIDADES_COLA = (1.0, 0.75, 0.55)  # de la cabeza al final


@dataclass(frozen=True)
class Segmento:
    x1: float
    y1: float
    x2: float
    y2: float
    grosor: float = GROSOR
    opacidad: float = 1.0


@dataclass(frozen=True)
class Punto:
    x: float
    y: float
    radio: float = RADIO
    opacidad: float = 1.0


Primitiva = Segmento | Punto


def _limitar(x: float) -> float:
    return min(1.0, max(0.0, x))


def salida_suave(x: float) -> float:
    """s(x) = 1 − (1 − x)³: frena al llegar."""
    return 1 - (1 - _limitar(x)) ** 3


def entrada_salida(x: float) -> float:
    """e(x): acelera y frena."""
    x = _limitar(x)
    return 4 * x ** 3 if x < 0.5 else 1 - (-2 * x + 2) ** 3 / 2


def rebote(x: float, k: float = 1.4) -> float:
    """b(x) = 1 + (k+1)(x−1)³ + k(x−1)²: se pasa un poco y vuelve."""
    x = _limitar(x) - 1
    return 1 + (k + 1) * x ** 3 + k * x ** 2


def _trazar(trazo: Trazo, avance: float = 1.0, opacidad: float = 1.0, dy: float = 0.0) -> Primitiva:
    """El trazo dibujado hasta `avance` (0 a 1); con longitud 0, un punto."""
    x1, y1, x2, y2 = trazo
    if avance <= 0:
        return Punto(x1, y1 + dy, RADIO, opacidad)
    return Segmento(x1, y1 + dy, x1 + (x2 - x1) * avance, y1 + (y2 - y1) * avance + dy,
                    GROSOR, opacidad)


def _punto_en_arco(u: float) -> Punto:
    """Punto que salta del extremo del brazo izquierdo (u = 0) al del derecho (u = 1)."""
    return Punto(14 + 36 * u, 16 - 36 * u * (1 - u))


def _pulso(trazo: Trazo, u: float, largo: float) -> list[Primitiva]:
    """Pulso que recorre `trazo` con avance `u` (0 a 1) y una cola de `largo` unidades en tres
    tramos seguidos, cada uno más tenue. Sale entero por el final del trazo y al acabar se iguala
    con la base."""
    x1, y1, x2, y2 = trazo
    cola = largo / math.hypot(x2 - x1, y2 - y1)
    cabeza = u * (1 + cola)
    fuerza = 1 - _limitar((u - 0.8) / 0.2)
    tramos: list[Primitiva] = []
    for k, opacidad in enumerate(OPACIDADES_COLA):
        p1 = max(0.0, cabeza - cola * (k + 1) / 3)
        p2 = min(1.0, cabeza - cola * k / 3)
        if p1 < p2:  # si no, el tramo no ha entrado en el trazo o ya ha salido
            tramos.append(Segmento(
                x1 + (x2 - x1) * p1, y1 + (y2 - y1) * p1, x1 + (x2 - x1) * p2, y1 + (y2 - y1) * p2,
                GROSOR, OPACIDAD_BASE + (opacidad - OPACIDAD_BASE) * fuerza))
    return tramos


def opacidad_del_cursor(estado: str, t: float) -> float:
    """Opacidad del cursor del logo (0: apagado). También es lo único que se anima en las
    versiones de texto."""
    if estado == "arranque":
        return _limitar((t - 1.50) / 0.13) if t < DURACION["arranque"] else 1.0
    fase = t % DURACION[estado]
    if estado == "reposo":  # encendido, salvo los últimos 0,25 s de cada ciclo
        return 0.0 if fase >= DURACION["reposo"] - 0.25 else 1.0
    if estado == "pensando":
        return 0.0
    if estado == "esperando":
        return 0.35 + 0.65 * (1 + math.cos(2 * math.pi * fase / DURACION["esperando"])) / 2
    if 1.05 <= fase < 1.25:  # ejecutando: se enciende cuando el pulso ha recorrido los brazos
        return OPACIDAD_BASE + (1 - OPACIDAD_BASE) * math.sin(math.pi * (fase - 1.05) / 0.20)
    return OPACIDAD_BASE


def _arranque(t: float) -> list[Primitiva]:
    if t < 0.20:
        x, y = BRAZO_IZQUIERDO[:2]
        return [Punto(x, y, RADIO * (1 + 0.2 * math.sin(math.pi * max(0.0, t) / 0.20)))]
    lista = [_trazar(BRAZO_IZQUIERDO, salida_suave((t - 0.20) / 0.60))]
    if 0.70 <= t < 1.05:
        lista.append(_punto_en_arco(entrada_salida((t - 0.70) / 0.35)))
    elif t >= 1.05:
        lista.append(_trazar(BRAZO_DERECHO, salida_suave((t - 1.05) / 0.40)))
    opacidad = opacidad_del_cursor("arranque", t)
    if opacidad > 0:
        caida = -6 * (1 - rebote((t - 1.50) / 0.30))
        lista.append(_trazar(CURSOR, opacidad=opacidad, dy=caida))
    return lista


def primitivas(estado: str, t: float) -> list[Primitiva]:
    """Trazos y puntos del logo a los `t` segundos de empezar el estado. Función pura: lo que no
    se ve (opacidad 0) no está en la lista. Los estados en bucle se repiten; «arranque» se queda
    en la imagen final."""
    if estado == "arranque":
        if t < DURACION["arranque"]:
            return _arranque(t)
        return [_trazar(BRAZO_IZQUIERDO), _trazar(BRAZO_DERECHO), _trazar(CURSOR)]
    fase = t % DURACION[estado]
    brazos = OPACIDAD_BASE if estado == "ejecutando" else 1.0
    lista = [_trazar(BRAZO_IZQUIERDO, opacidad=brazos), _trazar(BRAZO_DERECHO, opacidad=brazos)]
    opacidad = opacidad_del_cursor(estado, t)
    if opacidad > 0:
        lista.append(_trazar(CURSOR, opacidad=opacidad))
    if estado == "pensando":  # ida y vuelta por el mismo arco
        mitad = DURACION["pensando"] / 2
        lista.append(_punto_en_arco(entrada_salida((fase if fase < mitad else 2 * mitad - fase)
                                                   / mitad)))
    if estado == "ejecutando":  # el segundo pulso empieza antes de que acabe el primero
        if fase < 0.62:
            lista += _pulso(BRAZO_IZQUIERDO, entrada_salida(fase / 0.62), 12)
        if 0.50 <= fase < 1.05:
            lista += _pulso(BRAZO_DERECHO, entrada_salida((fase - 0.50) / 0.55), 10)
    return lista


# ================================================================ b) imagen y Sixel

Color = tuple[int, int, int]
Celda = tuple[int, int]  # (ancho, alto) de una celda de texto, en píxeles

TINTA: Color = (0xE6, 0xE6, 0xE6)
TINTA_OSCURA: Color = (0x1D, 0x1D, 0x1F)  # sobre un fondo claro
FONDO: Color = (0x0C, 0x0C, 0x0C)
CELDA: Celda = (10, 20)
# Valores por defecto de [interfaz] filas (alto del logo, en filas de texto) y niveles (tonos del
# fondo a la tinta).
FILAS = 4
NIVELES = 8
NIVELES_MAXIMOS = 16
SUPERMUESTREO = 3


def pillow_disponible() -> bool:
    return importlib.util.find_spec("PIL") is not None


def columnas_del_hueco(filas: int = FILAS) -> int:
    """Ancho del hueco del logo: las 2·filas columnas que ocupa y 2 de separación. El texto de la
    cabecera empieza en la siguiente."""
    return 2 * filas + 2


def lado_del_logo(celda: Celda, filas: int = FILAS) -> int:
    """Lado del lienzo en píxeles: `filas` filas de alto, salvo con celdas tan estrechas que
    taparía el texto de al lado."""
    return min(filas * celda[1], (columnas_del_hueco(filas) - 1) * celda[0])


def luminancia(color: Color) -> float:
    """Luminancia relativa (WCAG): de 0, negro, a 1, blanco."""
    r, g, b = (v / 255 / 12.92 if v / 255 <= 0.04045 else ((v / 255 + 0.055) / 1.055) ** 2.4
               for v in color)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def elegir_tinta(tinta: str, fondo: Color | None) -> Color:
    """El color "#rrggbb" de config.toml o, con "auto", la tinta que contrasta con el fondo de la
    terminal. Sin respuesta (None) se supone el fondo oscuro `FONDO`."""
    if tinta != "auto":
        return tuple(bytes.fromhex(tinta[1:]))  # type: ignore[return-value]
    return TINTA_OSCURA if luminancia(fondo or FONDO) > 0.5 else TINTA


# La marca de las órdenes en la transcripción: el logo final, recortado al cuadro del dibujo para que
# el trazo se lea a una o dos filas de alto. De 11 a 53 en x y de 13 a 55 en y: el pie del cursor
# llega a 54,5.
RECORTE = (11, 13, 42)  # origen en x, origen en y y lado


def columnas_de_la_marca(filas: int) -> int:
    """Ancho del margen de una orden: las 2·filas columnas de la marca y una de separación."""
    return 2 * filas + 1


def recortar(lista: Sequence[Primitiva],
             recorte: tuple[float, float, float] = RECORTE) -> list[Primitiva]:
    """Las primitivas con ese cuadro ampliado al lienzo entero."""
    izquierda, arriba, lado = recorte
    escala = LADO / lado

    def x(v: float) -> float:
        return (v - izquierda) * escala

    def y(v: float) -> float:
        return (v - arriba) * escala
    return [Punto(x(p.x), y(p.y), p.radio * escala, p.opacidad) if isinstance(p, Punto)
            else Segmento(x(p.x1), y(p.y1), x(p.x2), y(p.y2), p.grosor * escala, p.opacidad)
            for p in lista]


def mezclar_paleta(fondo: Color, tinta: Color, niveles: int = NIVELES) -> tuple[Color, ...]:
    """`niveles` colores, del fondo (0) a la tinta (el último)."""
    ultimo = niveles - 1
    return tuple(tuple(round(f + (t - f) * i / ultimo) for f, t in zip(fondo, tinta))
                 for i in range(niveles))  # type: ignore[misc]


def rasterizar(lista: Sequence[Primitiva], lado: int, niveles: int = NIVELES) -> bytes:
    """El logo en un lienzo de `lado`×`lado` píxeles: un byte por píxel, del 0 (fondo) a
    `niveles` - 1 (tinta). Dibuja al triple de tamaño y reduce, para suavizar los bordes."""
    from PIL import Image, ImageChops, ImageDraw

    grande = lado * SUPERMUESTREO
    escala = grande / LADO
    lienzo = Image.new("L", (grande, grande), 0)
    for primitiva in lista:
        capa = Image.new("L", (grande, grande), 0)
        dibujo = ImageDraw.Draw(capa)
        valor = round(255 * _limitar(primitiva.opacidad))
        if isinstance(primitiva, Punto):
            extremos, radio = [(primitiva.x, primitiva.y)], primitiva.radio
        else:
            extremos = [(primitiva.x1, primitiva.y1), (primitiva.x2, primitiva.y2)]
            radio = primitiva.grosor / 2
            dibujo.line([(x * escala, y * escala) for x, y in extremos], fill=valor,
                        width=round(primitiva.grosor * escala))
        for x, y in extremos:  # remates redondos
            dibujo.ellipse([(x - radio) * escala, (y - radio) * escala,
                            (x + radio) * escala, (y + radio) * escala], fill=valor)
        lienzo = ImageChops.lighter(lienzo, capa)
    ultimo = niveles - 1
    return (lienzo.reduce(SUPERMUESTREO)
            .point([round(v * ultimo / 255) for v in range(256)]).tobytes())


def _comprimir(columnas: bytes) -> str:
    """Repeticiones de más de 3 caracteres como !n; las columnas vacías del final no se escriben."""
    texto = columnas.rstrip(b"?").decode("ascii")
    return re.sub(r"(.)\1{3,}", lambda r: f"!{len(r.group(0))}{r.group(1)}", texto)


# Por color y fila de la banda: traduce cada píxel al bit que enciende en su columna (o a 0).
_BITS = [[bytes(1 << fila if v == color else 0 for v in range(256)) for fila in range(6)]
         for color in range(NIVELES_MAXIMOS)]
_A_SIXEL = bytes((63 + v) % 256 for v in range(256))


def codificar_sixel(indices: bytes, ancho: int, alto: int, paleta: Sequence[Color]) -> str:
    """Imagen indexada (un byte por píxel, por filas) en Sixel opaco, con los atributos de raster,
    la paleta completa y las repeticiones comprimidas."""
    partes = [f'\x1bP0;0;0q"1;1;{ancho};{alto}']
    partes += [f"#{i};2;" + ";".join(str(round(c * 100 / 255)) for c in color)
               for i, color in enumerate(paleta)]
    bandas = []
    for arriba in range(0, alto, 6):
        filas = [indices[y * ancho:(y + 1) * ancho] for y in range(arriba, min(arriba + 6, alto))]
        colores = []
        for color in sorted(set(b"".join(filas))):
            # Las filas se suman como enteros grandes: cada una enciende un bit distinto de cada
            # byte, así que no hay acarreos.
            suma = sum(int.from_bytes(fila.translate(_BITS[color][n]), "big")
                       for n, fila in enumerate(filas))
            colores.append(f"#{color}"
                           + _comprimir(suma.to_bytes(ancho, "big").translate(_A_SIXEL)))
        bandas.append("$".join(colores))
    return "".join(partes) + "-".join(bandas) + "\x1b\\"


@lru_cache(maxsize=32)
def fotogramas(estado: str, celda: Celda = CELDA, tinta: Color = TINTA,
               fondo: Color = FONDO, niveles: int = NIVELES,
               filas: int = FILAS) -> tuple[str, ...]:
    """Todos los fotogramas de un estado en Sixel, a `FPS` por segundo. Se calculan una sola vez
    por tamaño de celda, colores, niveles y filas: reproducirlos no depende del procesador. El
    último de «arranque» es la imagen final."""
    lado = lado_del_logo(celda, filas)
    paleta = mezclar_paleta(fondo, tinta, niveles)
    total = round(DURACION[estado] * FPS) + (estado == "arranque")
    hechos: dict[tuple[Primitiva, ...], str] = {}
    salida = []
    for i in range(total):
        clave = tuple(primitivas(estado, i / FPS))
        if clave not in hechos:
            hechos[clave] = codificar_sixel(rasterizar(clave, lado, niveles), lado, lado, paleta)
        salida.append(hechos[clave])
    return tuple(salida)


@lru_cache(maxsize=4)
def marca(filas: int, celda: Celda = CELDA, tinta: Color = TINTA, fondo: Color = FONDO,
          niveles: int = NIVELES) -> str:
    """La marca de las órdenes en Sixel: cuadrada, de `filas` filas de alto. Un solo fotograma."""
    lado = min(filas * celda[1], columnas_de_la_marca(filas) * celda[0])
    final = recortar(primitivas("arranque", DURACION["arranque"]))
    return codificar_sixel(rasterizar(final, lado, niveles), lado, lado,
                           mezclar_paleta(fondo, tinta, niveles))


# ---------------------------------------------------------------- versiones de texto

GLIFOS = "╲╱▮"
GLIFOS_ASCII = "\\/_"


def admite_glifos(codificacion: str | None) -> bool:
    """Si la codificación de la salida puede escribir ╲ ╱ ▮ (cp1252 no puede)."""
    try:
        GLIFOS.encode(codificacion or "ascii")
    except (UnicodeEncodeError, LookupError):
        return False
    return True


def solo_ascii(codificacion: str | None, logo: str) -> bool:
    """Si las versiones de texto van en ASCII: lo pide `logo` o, si no pide "texto", la salida no
    puede escribir los glifos."""
    return logo == "ascii" or (logo != "texto" and not admite_glifos(codificacion))


def logo_en_texto(ascii_: bool = False, cursor: bool = True) -> tuple[str, str, str]:
    """El logo en tres líneas, con el cursor encendido o apagado."""
    izquierdo, derecho, barra = GLIFOS_ASCII if ascii_ else GLIFOS
    return (f"{izquierdo}    {derecho}", f" {izquierdo}  {derecho}",
            f"  {izquierdo} {barra if cursor else ' '}")


def marca_en_texto(ascii_: bool = False) -> str:
    """La marca de las órdenes donde el logo no es una imagen."""
    return "V_ " if ascii_ else "V▮ "


def logo_en_una_linea(ascii_: bool = False, cursor: bool = True) -> str:
    izquierdo, derecho, barra = GLIFOS_ASCII if ascii_ else GLIFOS
    return f"{izquierdo}{derecho}{barra if cursor else ' '}"


# ================================================================ c) detección de capacidades

COLUMNAS_MINIMAS = 60  # con menos, el logo va en una línea
LIMITE_CONSULTA = 0.2  # segundos en total para las tres respuestas
# Tamaño de celda, color de fondo y DA1, en una sola escritura. DA1 la responde cualquier
# terminal y va la última: cuando llega, ya no se espera nada más.
CONSULTA = "\x1b[16t\x1b]11;?\x1b\\\x1b[c"

_CELDA = re.compile(r"\x1b\[6;(\d{1,4});(\d{1,4})t")
_FONDO = re.compile(r"\x1b\]11;rgb:([0-9a-fA-F]{1,4})/([0-9a-fA-F]{1,4})/([0-9a-fA-F]{1,4})"
                    r"(?:\x1b\\|\x07)")
_DA1 = re.compile(r"\x1b\[\?([\d;]*)c")
# Esas mismas respuestas si llegan tarde y alguien las lee como teclas (sin el ESC o con «^» en su
# lugar). Solo completas: llegan carácter a carácter.
_RESTOS = re.compile(r"(?:[\x1b^]?\[)?6;\d+;\d+t|(?:[\x1b^]?\])?11;rgb:[0-9a-fA-F/]+"
                     r"(?:[\x1b^]?\\|\x07)|(?:[\x1b^]?\[)?\?\d+(?:;\d+)*c")


@dataclass(frozen=True)
class DatosTerminal:
    """Lo que se sabe de la terminal sin preguntarle nada."""

    tty: bool  # la entrada y la salida son una terminal
    columnas: int
    codificacion: str | None = "utf-8"
    pillow: bool = True


@dataclass(frozen=True)
class Opciones:
    """Opciones de la línea de órdenes."""

    silencioso: bool = False
    sin_logo: bool = False


@dataclass(frozen=True)
class Respuestas:
    """Lo que contestó la terminal; None es «sin respuesta»."""

    da1: tuple[int, ...] | None = None
    celda: Celda | None = None
    fondo: Color | None = None


def _sin_color(variables: Mapping[str, str]) -> bool:
    return bool(variables.get("NO_COLOR"))


def conviene_consultar(terminal: DatosTerminal, variables: Mapping[str, str], logo: str,
                       opciones: Opciones) -> bool:
    """Solo se pregunta a la terminal si el logo puede acabar siendo una imagen."""
    return (terminal.tty and terminal.pillow and not _sin_color(variables)
            and logo in ("auto", "imagen") and not opciones.silencioso and not opciones.sin_logo)


def detectar_modo(terminal: DatosTerminal, variables: Mapping[str, str], logo: str,
                  opciones: Opciones, respuestas: Respuestas = Respuestas()) -> str:
    """Cómo se muestra el logo: «imagen», «texto», «ascii», «una_linea» o «ninguno».

    `logo` es el campo de [interfaz]: "imagen" pide la imagen aunque la terminal no la anuncie;
    "auto" la exige en DA1 (atributo 4); "texto" y "ascii" no dependen de la terminal. Sin terminal
    o con NO_COLOR nunca hay imagen."""
    if opciones.sin_logo or logo == "ninguno":
        return "ninguno"
    if opciones.silencioso or terminal.columnas < COLUMNAS_MINIMAS:
        return "una_linea"
    texto = "ascii" if solo_ascii(terminal.codificacion, logo) else "texto"
    if not conviene_consultar(terminal, variables, logo, opciones):
        return texto
    if logo == "imagen" or 4 in (respuestas.da1 or ()):
        return "imagen"
    return texto


def interpretar(texto: str) -> Respuestas:
    """Las respuestas a `CONSULTA`, en cualquier orden y con otras cosas en medio."""
    da1 = _DA1.search(texto)
    celda = _CELDA.search(texto)
    fondo = _FONDO.search(texto)
    alto, ancho = (int(v) for v in celda.groups()) if celda else (0, 0)
    return Respuestas(
        da1=tuple(int(v) for v in da1.group(1).split(";") if v) if da1 else None,
        # Un tamaño imposible cuenta como sin respuesta.
        celda=(ancho, alto) if 4 <= ancho <= 100 and 4 <= alto <= 200 else None,
        fondo=tuple(round(int(v, 16) * 255 / (16 ** len(v) - 1))
                    for v in fondo.groups()) if fondo else None,  # type: ignore[arg-type]
    )


def quitar_restos(texto: str) -> str:
    """El texto sin restos de respuestas de la terminal que llegaron tarde."""
    return _RESTOS.sub("", texto)


class Consola(Protocol):
    def escribir(self, texto: str) -> None: ...

    def leer(self, espera: float) -> str:
        """Lo que haya llegado; espera como mucho `espera` segundos y da "" si no llega nada."""
        ...


def consultar(consola: Consola, reloj: Callable[[], float] = time.monotonic,
              limite: float = LIMITE_CONSULTA) -> Respuestas:
    """Escribe `CONSULTA` de una vez y lee hasta la respuesta de DA1 o hasta `limite` segundos en
    total. Lo que quede por leer se descarta."""
    consola.escribir(CONSULTA)
    final = reloj() + limite
    recibido = ""
    while not _DA1.search(recibido) and (queda := final - reloj()) > 0:
        recibido += consola.leer(queda)
    for _ in range(100):  # restos: lo que ya haya llegado, sin esperar
        if not consola.leer(0):
            break
    return interpretar(recibido)


# ---------------------------------------------------------------- terminal real

_ENTRADA, _SALIDA = -10, -11  # STD_INPUT_HANDLE y STD_OUTPUT_HANDLE
_LINE_INPUT, _ECHO_INPUT, _VT_INPUT = 0x0002, 0x0004, 0x0200
_VT_PROCESSING = 0x0004


def _leer_modo(canal: int) -> int:
    """Modo de consola de Windows de la entrada o la salida."""
    import ctypes
    from ctypes import wintypes

    modo = wintypes.DWORD()
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetStdHandle.restype = wintypes.HANDLE
    if not kernel32.GetConsoleMode(wintypes.HANDLE(kernel32.GetStdHandle(canal)),
                                   ctypes.byref(modo)):
        raise OSError(f"GetConsoleMode falló ({ctypes.get_last_error()})")
    return modo.value


def _fijar_modo(canal: int, modo: int) -> None:
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetStdHandle.restype = wintypes.HANDLE
    if not kernel32.SetConsoleMode(wintypes.HANDLE(kernel32.GetStdHandle(canal)), modo):
        raise OSError(f"SetConsoleMode falló ({ctypes.get_last_error()})")


@contextmanager
def modos_de_windows(preparar: bool = True) -> Iterator[None]:
    """Secuencias de escape en la entrada y la salida, sin eco ni modo línea; al salir, también
    con un error, los modos de antes. Sin `preparar`, solo los restaura."""
    entrada, salida = _leer_modo(_ENTRADA), _leer_modo(_SALIDA)
    try:
        if preparar:
            _fijar_modo(_SALIDA, salida | _VT_PROCESSING)
            _fijar_modo(_ENTRADA, (entrada | _VT_INPUT) & ~(_LINE_INPUT | _ECHO_INPUT))
        yield
    finally:
        _fijar_modo(_ENTRADA, entrada)
        _fijar_modo(_SALIDA, salida)


@contextmanager
def modos_de_posix(preparar: bool = True) -> Iterator[None]:
    """Entrada en modo cbreak sin eco; al salir, también con un error, el modo de antes. Sin
    `preparar`, solo lo restaura."""
    import termios
    import tty

    descriptor = sys.__stdin__.fileno()
    antes = termios.tcgetattr(descriptor)
    try:
        if preparar:
            tty.setcbreak(descriptor, termios.TCSANOW)  # cbreak ya apaga el eco
        yield
    finally:
        termios.tcsetattr(descriptor, termios.TCSANOW, antes)


class _ConsolaReal:
    def escribir(self, texto: str) -> None:
        sys.__stdout__.write(texto)
        sys.__stdout__.flush()

    def leer(self, espera: float) -> str:
        return _leer_windows(espera) if sys.platform == "win32" else _leer_posix(espera)


def _leer_windows(espera: float) -> str:
    import msvcrt

    final = time.monotonic() + espera
    while not msvcrt.kbhit():
        if time.monotonic() >= final:
            return ""
        time.sleep(0.001)
    leido = ""
    while msvcrt.kbhit():
        leido += msvcrt.getwch()
    return leido


def _leer_posix(espera: float) -> str:
    import os
    import select

    descriptor = sys.__stdin__.fileno()
    listos, _, _ = select.select([descriptor], [], [], espera)
    return os.read(descriptor, 4096).decode("latin-1") if listos else ""


@contextmanager
def abrir_terminal() -> Iterator[Consola]:
    """La terminal de este proceso, lista para `consultar`."""
    with modos_de_windows() if sys.platform == "win32" else modos_de_posix():
        yield _ConsolaReal()


def consultar_terminal() -> Respuestas:
    """`consultar` con la terminal de este proceso; si no se puede, sin respuestas."""
    try:
        with abrir_terminal() as consola:
            return consultar(consola)
    except (OSError, ValueError, AttributeError):
        return Respuestas()


# ---------------------------------------------------------------- aviso de VS Code

AVISO_VSCODE = ("La terminal de VS Code puede mostrar el logo como imagen: activa "
                "terminal.integrated.enableImages en su configuración y abre una terminal nueva. "
                "Este aviso no se repite.")
ARCHIVO_AVISO_VSCODE = "aviso-vscode-imagenes"


def aviso_vscode(variables: Mapping[str, str], logo: str, respuestas: Respuestas,
                 carpeta: Path) -> str | None:
    """El aviso de VS Code si su terminal respondió que no tiene Sixel. Solo una vez: lo recuerda
    con un archivo vacío en `carpeta` (la de datos de VOX Desk)."""
    if (variables.get("TERM_PROGRAM") != "vscode" or logo != "auto" or respuestas.da1 is None
            or 4 in respuestas.da1):
        return None
    marca = carpeta / ARCHIVO_AVISO_VSCODE
    if marca.exists():
        return None
    try:
        carpeta.mkdir(parents=True, exist_ok=True)
        marca.touch()
    except OSError:
        pass  # sin permiso para recordarlo: se repetirá
    return AVISO_VSCODE
