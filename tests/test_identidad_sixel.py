"""Codificador Sixel y rasterizador del logo (fase 6b): salida escrita a mano, ida y vuelta con un
decodificador mínimo y fotogramas precalculados. Sin terminal."""

from __future__ import annotations

import re

import pytest

from voxdesk import identidad
from voxdesk.identidad import Punto, Segmento, codificar_sixel, mezclar_paleta

NEGRO, BLANCO = (0, 0, 0), (255, 255, 255)

# Imagen de control de 6×12 px (índices de la paleta de 8 colores: 0 fondo, 7 tinta).
IMAGEN = [
    "007700",  # banda 1: filas 0 a 5, todas iguales
    "007700",
    "007700",
    "007700",
    "007700",
    "007700",
    "777777",  # banda 2: filas 6 a 11
    "000000",
    "000000",
    "330000",
    "000000",
    "000007",
]

# Salida esperada, calculada a mano antes de escribir el codificador. Cada carácter es una columna
# de 6 píxeles: chr(63 + suma de los bits encendidos), con el bit 0 (valor 1) en la fila de arriba.
ESPERADO = (
    # Entrada en modo Sixel (fondo opaco) y atributos de raster: aspecto 1:1, 6 de ancho, 12 de alto.
    '\x1bP0;0;0q"1;1;6;12'
    # Paleta: 8 niveles del negro al blanco, en tanto por ciento (100·i/7 redondeado).
    "#0;2;0;0;0#1;2;14;14;14#2;2;29;29;29#3;2;43;43;43"
    "#4;2;57;57;57#5;2;71;71;71#6;2;86;86;86#7;2;100;100;100"
    # Banda 1. Color 0: columnas 0, 1, 4 y 5 con los 6 bits (63 → "~"); la 2 y la 3 sin ninguno
    # (0 → "?"). Son repeticiones de 2: no compensa comprimirlas.
    "#0~~??~~"
    # Vuelta al principio de la banda ("$"). Color 7: las columnas 2 y 3 llenas; las vacías del
    # final no se escriben. "-" pasa a la banda siguiente.
    "$#7??~~-"
    # Banda 2. Color 0: columnas 0 y 1 en las filas 7, 8, 10 y 11 (2+4+16+32 = 54 → "u"); columnas
    # 2, 3 y 4 en las filas 7 a 11 (62 → "}"); columna 5 en las filas 7 a 10 (30 → "]").
    "#0uu}}}]"
    # Color 3: columnas 0 y 1 en la fila 9 (8 → "G").
    "$#3GG"
    # Color 7: la fila 6 entera (1 → "@"), 5 columnas iguales comprimidas con "!5"; la columna 5,
    # además, en la fila 11 (1+32 = 33 → "`").
    "$#7!5@`"
    # Fin (ST). Sin "-" tras la última banda, para no bajar el cursor.
    "\x1b\\"
)


# Otra de 6×12 px, con la paleta de 16 colores (en hexadecimal: 0 fondo, F tinta).
IMAGEN_16 = [
    "00FF00",  # banda 1: filas 0 a 5
    "00FF00",
    "0AFFA0",
    "0AFFA0",
    "00FF00",
    "00FF00",
    "FFFFFF",  # banda 2: filas 6 a 11
    "000000",
    "890000",
    "000000",
    "00000E",
    "000000",
]

# Calculada a mano, como la de 8 colores.
ESPERADO_16 = (
    '\x1bP0;0;0q"1;1;6;12'
    # Paleta: 16 niveles del negro al blanco, en tanto por ciento (100·i/15 redondeado).
    "#0;2;0;0;0#1;2;7;7;7#2;2;13;13;13#3;2;20;20;20#4;2;27;27;27#5;2;33;33;33#6;2;40;40;40"
    "#7;2;47;47;47#8;2;53;53;53#9;2;60;60;60#10;2;67;67;67#11;2;73;73;73#12;2;80;80;80"
    "#13;2;87;87;87#14;2;93;93;93#15;2;100;100;100"
    # Banda 1. Color 0: columnas 0 y 5 llenas ("~"); la 1 y la 4 en las filas 0, 1, 4 y 5
    # (1+2+16+32 = 51 → "r").
    "#0~r??r~"
    # Color 10: columnas 1 y 4 en las filas 2 y 3 (4+8 = 12 → "K").
    "$#10?K??K"
    "$#15??~~-"
    # Banda 2. Color 0: columnas 0 y 1 en las filas 7, 9, 10 y 11 (2+8+16+32 = 58 → "y"); 2, 3 y 4
    # en las filas 7 a 11 (62 → "}"); la 5 en las filas 7, 8, 9 y 11 (2+4+8+32 = 46 → "m").
    "#0yy}}}m"
    # Colores 8 y 9: un píxel en la fila 8 (4 → "C"), en las columnas 0 y 1.
    "$#8C"
    "$#9?C"
    # Color 14: la columna 5 en la fila 10 (16 → "O"), tras 5 vacías.
    "$#14!5?O"
    # Color 15: la fila 6 entera (1 → "@").
    "$#15!6@"
    "\x1b\\"
)


def _indices(filas: list[str]) -> bytes:
    return bytes(int(c, 16) for fila in filas for c in fila)


def decodificar(datos: str) -> tuple[int, int, dict[int, tuple[int, int, int]], list[list[int]]]:
    """Decodificador Sixel mínimo: (ancho, alto, paleta en tanto por ciento, índices por fila).
    Falla si dos colores pintan el mismo píxel, si se sale del raster o si queda alguno sin pintar."""
    cabecera = re.match(r'\x1bP[\d;]*q"1;1;(\d+);(\d+)', datos)
    assert cabecera and datos.endswith("\x1b\\")
    ancho, alto = int(cabecera.group(1)), int(cabecera.group(2))
    cuerpo = datos[cabecera.end():-2]
    paleta: dict[int, tuple[int, int, int]] = {}
    filas = [[-1] * ancho for _ in range(alto)]
    x = banda = color = 0
    fichas = re.compile(r"#(\d+);2;(\d+);(\d+);(\d+)|#(\d+)|!(\d+)([?-~])|([?-~])|(\$)|(-)")
    posicion = 0
    while posicion < len(cuerpo):
        ficha = fichas.match(cuerpo, posicion)
        assert ficha, f"carácter inesperado en {posicion}: {cuerpo[posicion:posicion + 10]!r}"
        posicion = ficha.end()
        if ficha.group(1):
            paleta[int(ficha.group(1))] = tuple(int(ficha.group(i)) for i in (2, 3, 4))
        elif ficha.group(5):
            color = int(ficha.group(5))
        elif ficha.group(9):
            x = 0
        elif ficha.group(10):
            x, banda = 0, banda + 1
        else:
            veces = int(ficha.group(6) or 1)
            bits = ord(ficha.group(7) or ficha.group(8)) - 63
            for columna in range(x, x + veces):
                for bit in range(6):
                    if bits >> bit & 1:
                        assert filas[banda * 6 + bit][columna] == -1
                        filas[banda * 6 + bit][columna] = color
            x += veces
    assert all(c >= 0 for fila in filas for c in fila), "píxeles sin pintar"
    return ancho, alto, paleta, filas


# ---------------------------------------------------------------- codificador

def test_salida_escrita_a_mano():
    assert codificar_sixel(_indices(IMAGEN), 6, 12, mezclar_paleta(NEGRO, BLANCO)) == ESPERADO


def test_salida_escrita_a_mano_con_16_colores():
    assert codificar_sixel(_indices(IMAGEN_16), 6, 12,
                           mezclar_paleta(NEGRO, BLANCO, 16)) == ESPERADO_16


@pytest.mark.parametrize("esperado, imagen, niveles", [(ESPERADO, IMAGEN, 8),
                                                       (ESPERADO_16, IMAGEN_16, 16)])
def test_el_decodificador_lee_la_salida_escrita_a_mano(esperado, imagen, niveles):
    ancho, alto, paleta, filas = decodificar(esperado)
    assert (ancho, alto) == (6, 12) and len(paleta) == niveles
    assert ["".join(f"{c:X}" for c in fila) for fila in filas] == imagen


@pytest.mark.parametrize("niveles", [8, 16])
@pytest.mark.parametrize("ancho, alto", [(1, 1), (7, 5), (80, 80), (13, 25), (36, 76)])
def test_ida_y_vuelta(ancho, alto, niveles):
    """También con alturas que no son múltiplo de 6 (la última banda queda incompleta)."""
    indices = bytes((x * x + 3 * y + x * y // 5) % niveles
                    for y in range(alto) for x in range(ancho))
    datos = codificar_sixel(indices, ancho, alto,
                            mezclar_paleta((12, 12, 12), (230, 230, 230), niveles))
    assert datos.isascii()
    ancho_leido, alto_leido, _, filas = decodificar(datos)
    assert (ancho_leido, alto_leido) == (ancho, alto)
    assert bytes(c for fila in filas for c in fila) == indices


def test_repeticiones_comprimidas():
    datos = codificar_sixel(bytes(80 * 6), 80, 6, mezclar_paleta(NEGRO, BLANCO))
    assert datos.endswith("#0!80~\x1b\\")


def test_paleta_del_fondo_a_la_tinta():
    for niveles in (8, 16):
        paleta = mezclar_paleta((12, 12, 12), (230, 230, 230), niveles)
        assert len(paleta) == niveles
        assert paleta[0] == (12, 12, 12) and paleta[-1] == (230, 230, 230)
        assert all(a[0] < b[0] for a, b in zip(paleta, paleta[1:]))
    assert mezclar_paleta(NEGRO, BLANCO) == mezclar_paleta(NEGRO, BLANCO, 8)


# ---------------------------------------------------------------- rasterizador

def test_rasterizar_brazo_con_remates_redondos():
    """A 1 px por unidad: la tinta llena el centro del trazo y el remate, y no llega a la esquina."""
    ancho = alto = 64
    indices = identidad.rasterizar([Segmento(14, 16, 32, 48)], 64)
    assert len(indices) == ancho * alto

    def pixel(x, y):
        return indices[y * ancho + x]
    assert pixel(23, 32) == 7 and pixel(14, 16) == 7 and pixel(32, 48) == 7
    assert pixel(13, 14) > 0  # el remate pasa del extremo
    assert pixel(10, 12) == 0 and pixel(0, 0) == 0 and pixel(40, 32) == 0
    assert set(indices) == set(range(8))  # bordes suavizados con los 8 niveles
    con_16 = identidad.rasterizar([Segmento(14, 16, 32, 48)], 64, 16)
    assert max(con_16) == 15 and len(set(con_16)) > 8
    # La misma imagen con más tonos: ningún píxel cambia en más de medio nivel de cada paleta.
    assert all(abs(a / 7 - b / 15) <= 0.5 / 7 + 0.5 / 15 + 1e-9 for a, b in zip(indices, con_16))


def test_rasterizar_opacidad_y_punto():
    medio = identidad.rasterizar([Punto(32, 32, 2.5, 0.5)], 64)
    assert 3 <= medio[32 * 64 + 32] <= 4 and max(medio) <= 4
    assert max(identidad.rasterizar([], 64)) == 0


# ---------------------------------------------------------------- fotogramas

def test_fotogramas_precalculados_una_sola_vez(monkeypatch):
    identidad.fotogramas.cache_clear()
    llamadas = []
    original = identidad.codificar_sixel
    monkeypatch.setattr(identidad, "codificar_sixel",
                        lambda *a: llamadas.append(1) or original(*a))
    primero = identidad.fotogramas("esperando", (8, 8))
    hechas = len(llamadas)
    assert hechas > 0 and identidad.fotogramas("esperando", (8, 8)) is primero
    assert len(llamadas) == hechas
    # Otro fondo u otra tinta: se calculan aparte.
    identidad.fotogramas("esperando", (8, 8), fondo=(0, 0, 80))
    assert len(llamadas) == 2 * hechas
    oscuro = identidad.fotogramas("esperando", (8, 8), tinta=identidad.TINTA_OSCURA)
    assert len(llamadas) == 3 * hechas and oscuro != primero
    # Y con otros niveles u otras filas.
    con_16 = identidad.fotogramas("esperando", (8, 8), niveles=16)
    assert len(llamadas) == 4 * hechas and con_16 != primero
    con_5 = identidad.fotogramas("esperando", (8, 8), filas=5)
    assert len(llamadas) == 5 * hechas and con_5 not in (primero, con_16)
    assert identidad.fotogramas("esperando", (8, 8), niveles=16) is con_16
    identidad.fotogramas.cache_clear()


def test_tamano_del_lienzo():
    """Cuadrado de 4 filas de alto: 80×80 px con la celda de 20×10 por defecto."""
    ancho, alto, _, _ = decodificar(identidad.fotogramas("reposo", (10, 20))[0])
    assert (ancho, alto) == (80, 80)
    assert identidad.lado_del_logo((9, 19)) == 76
    # Nunca pasa de la columna 9: el texto de la cabecera empieza en la 11.
    assert identidad.lado_del_logo((7, 17)) == 63


@pytest.mark.parametrize("filas, lado", [(4, 80), (5, 100), (6, 120)])
def test_tamano_del_lienzo_segun_las_filas(filas, lado):
    """N filas de alto y, con la celda de 20×10, las columnas 1 a 2N justas."""
    ancho, alto, paleta, _ = decodificar(identidad.fotogramas("reposo", (10, 20), niveles=16,
                                                              filas=filas)[0])
    assert (ancho, alto) == (lado, lado) == (2 * filas * 10, filas * 20) and len(paleta) == 16
    # Con celdas muy estrechas, nunca llega a la última columna antes del texto.
    assert identidad.lado_del_logo((7, 17), filas) <= (2 * filas + 1) * 7
