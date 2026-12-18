"""Identidad de VOX Desk (fase 6b): línea de tiempo del logo, versiones de texto y detección de lo
que admite la terminal. Sin terminal: las consultas usan una consola y un reloj simulados."""

from __future__ import annotations

import sys
import tomllib
from dataclasses import replace
from pathlib import Path

import pytest

from voxdesk import identidad
from voxdesk.config import ConfigInterfaz, desde_datos, texto_toml
from voxdesk.identidad import (
    CONSULTA,
    DatosTerminal,
    Punto,
    Respuestas,
    Segmento,
    consultar,
    conviene_consultar,
    detectar_modo,
    interpretar,
    primitivas,
)

solo_windows = pytest.mark.skipif(sys.platform != "win32", reason="modos de la consola de Windows")

IZQUIERDO = Segmento(14, 16, 32, 48)
DERECHO = Segmento(50, 16, 39, 36)
CURSOR = Segmento(44, 44, 44, 52)
FINAL = [IZQUIERDO, DERECHO, CURSOR]


def _valores(primitiva) -> list[float]:
    return list(vars(primitiva).values())


def comprobar(lista, esperadas) -> None:
    assert [type(p) for p in lista] == [type(p) for p in esperadas]
    for obtenida, esperada in zip(lista, esperadas):
        assert _valores(obtenida) == pytest.approx(_valores(esperada), abs=1e-3)


# ---------------------------------------------------------------- línea de tiempo

@pytest.mark.parametrize("t, esperadas", [
    (0.0, [Punto(14, 16, 2.5)]),
    (0.10, [Punto(14, 16, 3.0)]),
    (0.20, [Punto(14, 16, 2.5)]),  # un trazo de longitud 0 es un punto
    (0.5, [Segmento(14, 16, 29.75, 44)]),
    (0.875, [IZQUIERDO, Punto(32, 7)]),
    # t = 1,0: u = e(0,3/0,35) = 0,98834; x = 14 + 36u; y = 16 − 36u(1 − u)
    (1.0, [IZQUIERDO, Punto(49.5802, 15.5851)]),
    # t = 1,3: s(0,25/0,40) = 1 − 0,375³ = 0,94727 del brazo derecho
    (1.3, [IZQUIERDO, Segmento(50, 16, 39.5801, 34.9453)]),
    (1.48, [IZQUIERDO, DERECHO]),  # el cursor todavía no ha aparecido
    (1.65, [IZQUIERDO, DERECHO, Segmento(44, 44.3, 44, 52.3, 5.0, 1.0)]),
    (1.8, FINAL),
    (60.0, FINAL),
])
def test_arranque(t, esperadas):
    comprobar(primitivas("arranque", t), esperadas)


def test_arranque_el_cursor_aparece_mientras_cae():
    cursor = primitivas("arranque", 1.565)[2]
    assert cursor.opacidad == pytest.approx(0.5) and cursor.y1 < 44


def test_reposo_apaga_el_cursor_un_cuarto_de_segundo_por_ciclo():
    comprobar(primitivas("reposo", 0), FINAL)
    comprobar(primitivas("reposo", 2.1), FINAL)
    comprobar(primitivas("reposo", 2.2), [IZQUIERDO, DERECHO])
    comprobar(primitivas("reposo", 2.4 * 3 + 1), FINAL)
    apagados = sum(len(primitivas("reposo", i / 100)) == 2 for i in range(240))
    assert apagados == 25


def test_pensando_el_punto_va_y_vuelve_sin_cursor():
    comprobar(primitivas("pensando", 0), [IZQUIERDO, DERECHO, Punto(14, 16)])
    comprobar(primitivas("pensando", 0.4), [IZQUIERDO, DERECHO, Punto(32, 7)])
    comprobar(primitivas("pensando", 0.8), [IZQUIERDO, DERECHO, Punto(50, 16)])
    for dt in (0.1, 0.3, 0.6):  # la vuelta, por el mismo arco
        comprobar(primitivas("pensando", 0.8 + dt), primitivas("pensando", 0.8 - dt))
    comprobar(primitivas("pensando", 2.0), primitivas("pensando", 0.4))


def test_esperando_el_cursor_late():
    opacidades = [primitivas("esperando", i * 0.01)[2].opacidad for i in range(121)]
    assert opacidades[0] == pytest.approx(1) and opacidades[60] == pytest.approx(0.35)
    assert opacidades[120] == pytest.approx(1)
    assert min(opacidades) >= 0.35 - 1e-9 and max(opacidades) <= 1 + 1e-9


# «Ejecutando»: los tres trazos atenuados y un pulso con cola que los recorre.
BASE = [replace(trazo, opacidad=0.38) for trazo in FINAL]


def comprobar_pulso(lista, esperadas) -> None:
    """Como `comprobar`, con la tolerancia de los valores calculados a mano."""
    assert len(lista) == len(esperadas) and all(type(p) is Segmento for p in lista)
    for p, e in zip(lista, esperadas):
        assert (p.x1, p.y1, p.x2, p.y2) == pytest.approx((e.x1, e.y1, e.x2, e.y2), abs=0.01)
        assert p.grosor == 5 and p.opacidad == pytest.approx(e.opacidad, abs=0.005)


@pytest.mark.parametrize("f, pulso", [
    (0.0, []),
    (0.31, [Segmento(23.98, 33.74, 25.94, 37.23, 5, 1.0),  # u = 0,5 en el brazo izquierdo
            Segmento(22.02, 30.26, 23.98, 33.74, 5, 0.75),
            Segmento(20.06, 26.77, 22.02, 30.26, 5, 0.55)]),
    (0.775, [Segmento(43.70, 27.46, 42.09, 30.38, 5, 1.0),  # u = 0,5 en el brazo derecho
             Segmento(45.30, 24.54, 43.70, 27.46, 5, 0.75),
             Segmento(46.91, 21.62, 45.30, 24.54, 5, 0.55)]),
    (1.40, []),
    (1.50, []),  # vuelve a empezar
])
def test_ejecutando_el_pulso_recorre_los_brazos(f, pulso):
    comprobar_pulso(primitivas("ejecutando", f), BASE + pulso)


def test_ejecutando_el_cursor_se_enciende():
    comprobar_pulso(primitivas("ejecutando", 1.15), [*BASE[:2], CURSOR])
    assert primitivas("ejecutando", 1.10)[2].opacidad == pytest.approx(
        0.38 + 0.62 * 0.70711, abs=0.005)  # sen(π/4)


def test_ejecutando_en_texto_es_un_destello_por_ciclo():
    """Las versiones de texto encienden el cursor con una opacidad mayor que 0,5."""
    encendido = [i for i in range(45)
                 if identidad.opacidad_del_cursor("ejecutando", i / 30) > 0.5]
    assert encendido == [32, 33, 34, 35, 36, 37]  # de 1,07 a 1,23 s


def test_ejecutando_se_repite_cada_segundo_y_medio():
    for f in (0.2, 0.55, 0.9, 1.2):
        comprobar(primitivas("ejecutando", 1.5 + f), primitivas("ejecutando", f))


def test_ejecutando_los_pulsos_se_solapan_y_se_apagan():
    """El del brazo derecho empieza antes de que termine el del izquierdo. Cada pulso acaba con la
    opacidad de la base, sin salirse nunca de su brazo."""
    def en(brazo, f):
        return [p for p in primitivas("ejecutando", f)[3:] if (p.x1 < 33) == (brazo is IZQUIERDO)]
    assert en(IZQUIERDO, 0.56) and en(DERECHO, 0.56)
    assert en(IZQUIERDO, 0.45) and not en(DERECHO, 0.45)
    # u = 0,9 (f = 0,4387): head = 0,9·1,32684 = 1,19416. El primer tramo ya salió; los otros van
    # de 0,97627 a 1 y de 0,86732 a 0,97627, a medio apagar.
    comprobar_pulso(en(IZQUIERDO, 0.43870), [
        Segmento(31.57, 47.24, 32, 48, 5, 0.565), Segmento(29.61, 43.75, 31.57, 47.24, 5, 0.465)])
    for i in range(150):
        for p in primitivas("ejecutando", i / 100)[3:]:
            brazo = IZQUIERDO if p.x1 < 33 else DERECHO
            for x, y in ((p.x1, p.y1), (p.x2, p.y2)):
                avance = (y - brazo.y1) / (brazo.y2 - brazo.y1)
                assert -1e-9 <= avance <= 1 + 1e-9
                assert x == pytest.approx(brazo.x1 + (brazo.x2 - brazo.x1) * avance)


def test_suavizados_limitados():
    for funcion in (identidad.salida_suave, identidad.entrada_salida, identidad.rebote):
        assert funcion(-3) == pytest.approx(0) and funcion(7) == pytest.approx(1)
    assert identidad.rebote(0.5) == pytest.approx(1.05)


# ---------------------------------------------------------------- versiones de texto

def test_logo_en_texto():
    assert identidad.logo_en_texto() == ("╲    ╱", " ╲  ╱", "  ╲ ▮")
    assert identidad.logo_en_texto(cursor=False)[2] == "  ╲  "
    assert identidad.logo_en_texto(ascii_=True) == ("\\    /", " \\  /", "  \\ _")
    assert identidad.logo_en_una_linea() == "╲╱▮"
    assert identidad.logo_en_una_linea(ascii_=True, cursor=False) == "\\/ "


# ---------------------------------------------------------------- detección

TERMINAL = DatosTerminal(tty=True, columnas=120)
CON_SIXEL = Respuestas(da1=(62, 4, 22))
SIN_SIXEL = Respuestas(da1=(62, 22))


def modo(terminal=TERMINAL, variables=None, logo="auto", respuestas=CON_SIXEL):
    return detectar_modo(terminal, variables or {}, logo, respuestas)


@pytest.mark.parametrize("cambios, esperado", [
    ({}, "imagen"),
    ({"respuestas": SIN_SIXEL}, "texto"),
    ({"respuestas": Respuestas()}, "texto"),  # la terminal no respondió
    ({"respuestas": Respuestas(da1=(64, 14, 40))}, "texto"),  # 14 y 40 no son el atributo 4
    ({"logo": "imagen", "respuestas": SIN_SIXEL}, "imagen"),
    ({"logo": "imagen", "respuestas": Respuestas()}, "imagen"),
    ({"logo": "imagen", "variables": {"NO_COLOR": "1"}}, "texto"),
    ({"logo": "texto"}, "texto"),
    ({"logo": "ascii"}, "ascii"),
    # "texto" y "ascii" no dependen de la terminal ni de su codificación.
    ({"logo": "texto", "terminal": DatosTerminal(True, 120, "cp1252")}, "texto"),
    ({"logo": "ascii", "respuestas": Respuestas()}, "ascii"),
    ({"logo": "ninguno"}, "ninguno"),
    ({"variables": {"NO_COLOR": "1"}}, "texto"),
    ({"variables": {"NO_COLOR": ""}}, "imagen"),  # vacía no cuenta (no-color.org)
    ({"terminal": DatosTerminal(tty=False, columnas=120)}, "texto"),
    ({"terminal": DatosTerminal(tty=False, columnas=120), "logo": "imagen"}, "texto"),
    ({"terminal": DatosTerminal(tty=True, columnas=120, pillow=False)}, "texto"),
    ({"terminal": DatosTerminal(tty=True, columnas=120, pillow=False), "logo": "imagen"}, "texto"),
    ({"terminal": DatosTerminal(True, 120, "cp1252"), "respuestas": SIN_SIXEL}, "ascii"),
    ({"terminal": DatosTerminal(True, 120, "cp1252")}, "imagen"),  # el Sixel es ASCII
    ({"terminal": DatosTerminal(tty=True, columnas=59)}, "una_linea"),
    ({"terminal": DatosTerminal(tty=True, columnas=60)}, "imagen"),
    # "linea" (antes --silencioso) y "ninguno" (antes --sin-logo) ganan a todo lo demás.
    ({"logo": "linea"}, "una_linea"),
    ({"logo": "linea", "terminal": DatosTerminal(tty=False, columnas=120)}, "una_linea"),
    ({"logo": "ninguno", "terminal": DatosTerminal(tty=True, columnas=40)}, "ninguno"),
])
def test_detectar_modo(cambios, esperado):
    assert modo(**cambios) == esperado


@pytest.mark.parametrize("cambios, esperado", [
    ({}, True),  # para saber si admite Sixel, el tamaño de celda y el fondo
    ({"terminal": DatosTerminal(tty=True, columnas=40)}, True),  # puede ensancharse después
    ({"terminal": DatosTerminal(tty=False, columnas=120)}, False),
    ({"terminal": DatosTerminal(tty=True, columnas=120, pillow=False)}, False),
    ({"variables": {"NO_COLOR": "1"}}, False),
])
def test_conviene_consultar(cambios, esperado):
    """Sea cual sea [interfaz] logo: /logo puede pasar a la imagen durante la sesión."""
    datos = {"terminal": TERMINAL, "variables": {}, **cambios}
    assert conviene_consultar(**datos) is esperado


def test_interpretar_respuestas():
    texto = "\x1b[6;20;10t\x1b]11;rgb:0c0c/1e1e/ffff\x1b\\\x1b[?61;4;6c"
    assert interpretar(texto) == Respuestas((61, 4, 6), (10, 20), (12, 30, 255))
    assert interpretar("") == Respuestas()
    assert interpretar("\x1b[?6c").da1 == (6,)
    assert interpretar("\x1b[6;0;0t\x1b[?6c").celda is None  # tamaño imposible


@pytest.mark.parametrize("color, esperado", [
    ("f/0/8", (255, 0, 136)), ("ff/00/80", (255, 0, 128)), ("fff/000/800", (255, 0, 128)),
    ("ffff/0000/8000", (255, 0, 128)),
])
def test_fondo_de_uno_a_cuatro_digitos(color, esperado):
    for fin in ("\x1b\\", "\x07"):
        assert interpretar(f"\x1b]11;rgb:{color}{fin}").fondo == esperado


# ---------------------------------------------------------------- tinta

CLARA, OSCURA = (0xE6, 0xE6, 0xE6), (0x1D, 0x1D, 0x1F)


@pytest.mark.parametrize("tinta, fondo, esperada", [
    ("auto", (255, 255, 255), OSCURA),
    ("auto", (253, 246, 227), OSCURA),
    ("auto", (12, 12, 12), CLARA),
    ("auto", (0, 0, 255), CLARA),  # un azul puro es oscuro: luminancia 0,07
    ("auto", (187, 187, 187), CLARA),  # 0,497: no pasa de 0,5
    ("auto", (188, 188, 188), OSCURA),  # 0,503
    ("auto", None, CLARA),  # la terminal no respondió: fondo #0c0c0c
    ("#ff8800", (255, 255, 255), (255, 136, 0)),
    ("#FF8800", (12, 12, 12), (255, 136, 0)),
    ("#1d1d1f", None, OSCURA),
])
def test_elegir_tinta(tinta, fondo, esperada):
    assert identidad.elegir_tinta(tinta, fondo) == esperada


def test_luminancia():
    assert identidad.luminancia((0, 0, 0)) == 0
    assert identidad.luminancia((255, 255, 255)) == pytest.approx(1)
    assert identidad.luminancia((0, 255, 0)) == pytest.approx(0.7152)


# ---------------------------------------------------------------- consulta

class ConsolaSimulada:
    """Entrega cada trozo a su hora (en segundos desde la primera lectura) con un reloj propio."""

    def __init__(self, *trozos: tuple[float, str]):
        self.trozos = list(trozos)
        self.ahora = 0.0
        self.escrito: list[str] = []

    def reloj(self) -> float:
        return self.ahora

    def escribir(self, texto: str) -> None:
        self.escrito.append(texto)

    def leer(self, espera: float) -> str:
        if self.trozos and self.trozos[0][0] <= self.ahora + espera:
            llegada, texto = self.trozos.pop(0)
            self.ahora = max(self.ahora, llegada)
            return texto
        self.ahora += espera
        return ""


def test_una_sola_escritura_y_termina_con_da1():
    consola = ConsolaSimulada((0.01, "\x1b[6;20;10t\x1b]11;rgb:0c0c/0c"),
                              (0.02, "0c/0c0c\x1b\\\x1b[?61;4c"))
    respuestas = consultar(consola, consola.reloj)
    assert consola.escrito == [CONSULTA] == ["\x1b[16t\x1b]11;?\x1b\\\x1b[c"]
    assert respuestas == Respuestas((61, 4), (10, 20), (12, 12, 12))
    assert consola.ahora == pytest.approx(0.02)  # no espera más


def test_sin_respuesta_espera_200_ms_en_total():
    consola = ConsolaSimulada((0.15, "\x1b[6;20;10t"))  # responde a una y calla
    respuestas = consultar(consola, consola.reloj)
    assert respuestas == Respuestas(celda=(10, 20))
    assert consola.ahora == pytest.approx(0.2)
    assert modo(respuestas=respuestas) == "texto"


def test_resto_tardio_descartado():
    """Lo que llega justo tras el límite se lee y se tira: no acaba en la caja de entrada."""
    consola = ConsolaSimulada((0.2, "\x1b[6;20;"), (0.2, "10t"), (0.2, "\x1b[?61;4c"))
    assert consultar(consola, consola.reloj) == Respuestas()
    assert consola.trozos == []


def test_quitar_restos():
    assert identidad.quitar_restos("\x1b[6;20;10t\x1b]11;rgb:0c0c/0c0c/0c0c\x1b\\\x1b[?61;4;6chola") \
        == "hola"
    # Como los entrega Textual cuando los toma por teclas.
    assert identidad.quitar_restos("^[6;20;10t^]11;rgb:0c0c/0c0c/0c0c\\?61;4;6c") == ""
    assert identidad.quitar_restos("abre [notas] a las 6;20 ¿c?") == "abre [notas] a las 6;20 ¿c?"


def test_sin_terminal_no_hay_respuestas(monkeypatch):
    def abrir():
        raise OSError("no es una consola")
    monkeypatch.setattr(identidad, "abrir_terminal", abrir)
    assert identidad.consultar_terminal() == Respuestas()


@solo_windows
@pytest.mark.parametrize("falla", [False, True])
def test_modos_de_windows_restaurados(monkeypatch, falla):
    modos = {identidad._ENTRADA: 0x1F7, identidad._SALIDA: 0x3}
    vistos = []
    monkeypatch.setattr(identidad, "_leer_modo", modos.__getitem__)
    monkeypatch.setattr(identidad, "_fijar_modo", modos.__setitem__)
    try:
        with identidad.modos_de_windows():
            vistos.append(dict(modos))
            if falla:
                raise KeyboardInterrupt
    except KeyboardInterrupt:
        pass
    # Entrada: con secuencias (0x200), sin línea (0x2) ni eco (0x4). Salida: con secuencias (0x4).
    assert vistos == [{identidad._ENTRADA: 0x3F1, identidad._SALIDA: 0x7}]
    assert modos == {identidad._ENTRADA: 0x1F7, identidad._SALIDA: 0x3}


# ---------------------------------------------------------------- aviso de VS Code

VSCODE = {"TERM_PROGRAM": "vscode"}


def test_aviso_de_vscode_una_sola_vez(tmp_path):
    carpeta = tmp_path / "datos"
    aviso = identidad.aviso_vscode(VSCODE, "auto", SIN_SIXEL, carpeta)
    assert "terminal.integrated.enableImages" in aviso
    assert identidad.aviso_vscode(VSCODE, "auto", SIN_SIXEL, carpeta) is None


@pytest.mark.parametrize("variables, logo, respuestas", [
    (VSCODE, "auto", CON_SIXEL), ({}, "auto", SIN_SIXEL), (VSCODE, "imagen", SIN_SIXEL),
    (VSCODE, "auto", Respuestas()),
])
def test_sin_aviso_de_vscode(variables, logo, respuestas, tmp_path):
    assert identidad.aviso_vscode(variables, logo, respuestas, tmp_path / "datos") is None
    assert not (tmp_path / "datos").exists()


# ---------------------------------------------------------------- config.toml

def test_interfaz_por_defecto():
    assert desde_datos({}).interfaz == ConfigInterfaz("auto", True, "auto")
    # Lo que escribe el primer arranque y lo que trae el ejemplo: los mismos valores, sin avisos.
    ejemplo = (Path(__file__).resolve().parent.parent / "config.ejemplo.toml").read_text("utf-8")
    nuevo = texto_toml("Ana", ["~"], "code", "asistente")
    for texto in (ejemplo, nuevo):
        seccion = tomllib.loads(texto)["interfaz"]
        assert seccion == {"logo": "auto", "animacion": True, "tinta": "auto", "niveles": 8,
                           "filas": 4, "marca": 1, "medir": False, "modo": "completa"}
        config = desde_datos({"interfaz": seccion})
        assert config.interfaz == ConfigInterfaz() and not config.avisos


def test_interfaz_valores_validos():
    for logo in ("auto", "imagen", "texto", "ascii", "linea", "ninguno"):
        config = desde_datos({"interfaz": {"logo": logo, "animacion": False, "tinta": "#A0b1C2"}})
        assert config.interfaz == ConfigInterfaz(logo, False, "#A0b1C2") and not config.avisos
    for niveles in (8, 16):
        for filas in (4, 5, 6):
            config = desde_datos({"interfaz": {"niveles": niveles, "filas": filas}})
            assert config.interfaz == ConfigInterfaz(niveles=niveles, filas=filas)
            assert not config.avisos
    for marca in (1, 2):
        for modo in ("completa", "clasica"):
            config = desde_datos({"interfaz": {"marca": marca, "modo": modo}})
            assert config.interfaz == ConfigInterfaz(marca=marca, modo=modo)
            assert not config.avisos
    for medir in (True, False):
        config = desde_datos({"interfaz": {"medir": medir}})
        assert config.interfaz == ConfigInterfaz(medir=medir) and not config.avisos


@pytest.mark.parametrize("seccion, aviso", [
    ({"logo": "gigante"}, "logo 'gigante' no es válido"),
    ({"logo": ["imagen"]}, "logo ['imagen'] no es válido"),
    ({"animacion": "no"}, "animacion debe ser true o false"),
    ({"animacion": 0}, "animacion debe ser true o false"),
    ({"medir": "on"}, "medir debe ser true o false; se usa false."),
    ({"medir": 1}, "medir debe ser true o false"),
    ({"tinta": "rojo"}, "tinta 'rojo' no es válida"),
    ({"tinta": "#fff"}, "tinta '#fff' no es válida"),
    ({"tinta": "#ff88001"}, "tinta '#ff88001' no es válida"),
    ({"tinta": 7}, "tinta 7 no es válida"),
    ({"niveles": 12}, "niveles 12 no es válido (8, 16); se usa 8."),
    ({"niveles": 0}, "niveles 0 no es válido"),
    ({"niveles": "16"}, "niveles '16' no es válido"),
    ({"niveles": 16.0}, "niveles 16.0 no es válido"),
    ({"filas": 3}, "filas 3 no es válido (4, 5, 6); se usa 4."),
    ({"filas": 7}, "filas 7 no es válido"),
    ({"filas": True}, "filas True no es válido"),
    ({"filas": [5]}, "filas [5] no es válido"),
    ({"marca": 3}, "marca 3 no es válido (1, 2); se usa 1."),
    ({"marca": True}, "marca True no es válido"),
    ({"modo": "nueva"}, "modo 'nueva' no es válido (completa, clasica); se usa \"completa\"."),
    ({"modo": ["clasica"]}, "modo ['clasica'] no es válido"),
    ({"brillo": 3}, 'campo desconocido "brillo" en [interfaz]'),
    ("auto", "[interfaz] debe ser una sección"),
])
def test_interfaz_valores_no_validos(seccion, aviso):
    config = desde_datos({"interfaz": seccion})
    assert config.interfaz == ConfigInterfaz()
    assert len(config.avisos) == 1 and aviso in config.avisos[0]
