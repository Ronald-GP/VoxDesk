"""Interfaz de prueba (vox --prueba-interfaz, fase 6b) con el modo sin cabeza de Textual: sin
terminal, sin modelo y sin acciones."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

import pytest
from textual._xterm_parser import XTermParser
from textual.widgets import Input, Static

from voxdesk import __main__ as modulo_main
from voxdesk import interfaz_prueba as modulo_interfaz
from voxdesk.config import ConfigInterfaz
from voxdesk.identidad import TINTA_OSCURA, DatosTerminal, Opciones, Respuestas, fotogramas
from voxdesk.interfaz_prueba import (
    AVISO_PRUEBA,
    DatosInterfaz,
    InterfazPrueba,
    Compas,
    Medidor,
    Reproductor,
    SalidaConCuadros,
    abreviar,
    cuadros,
    ensamblar,
    linea_de_estado,
)

DATOS = DatosInterfaz("modelo-x", "estandar", False, "~/proyecto", ("Aviso: sale del equipo.",))
SIN_SIXEL = Respuestas(da1=(62, 22))
CON_SIXEL = Respuestas(da1=(62, 4), celda=(10, 20), fondo=(12, 12, 12))


def crear(respuestas=SIN_SIXEL, columnas=100, codificacion="utf-8", **otros) -> InterfazPrueba:
    return InterfazPrueba(DATOS, DatosTerminal(True, columnas, codificacion), {},
                          respuestas=respuestas, **otros)


class Reloj:
    ahora = 100.0

    def __call__(self) -> float:
        return self.ahora


def en_interfaz(app: InterfazPrueba, prueba, tamano=(100, 30)) -> None:
    async def correr():
        async with app.run_test(size=tamano) as piloto:
            await piloto.pause()
            await prueba(piloto)
    asyncio.run(correr())


def texto(app: InterfazPrueba, id_: str) -> str:
    return str(app.query_one(f"#{id_}", Static).render())


def pantalla(app: InterfazPrueba) -> list[str]:
    return [tira.text.rstrip() for tira in app.screen._compositor.render_strips()]


def transcripcion(app: InterfazPrueba) -> list[str]:
    return [str(s.render()) for s in app.query_one("#transcripcion").query(Static)]


# ---------------------------------------------------------------- disposición

def test_las_cuatro_zonas():
    app = crear()

    async def prueba(piloto):
        zonas = [app.query_one(f"#{z}").region for z in ("cabecera", "transcripcion", "caja",
                                                         "estado")]
        assert [(z.y, z.height) for z in zonas] == [(0, 4), (4, 22), (26, 3), (29, 1)]
        assert all(z.width == 100 for z in zonas)
        assert app.query_one("#logo").region == (0, 0, 10, 4)
        assert texto(app, "titulo") == "VOX Desk  v4"
        assert texto(app, "motor") == "modelo-x · estandar · remoto"
        assert texto(app, "carpeta") == "~/proyecto"
        assert transcripcion(app) == ["Aviso: sale del equipo.", AVISO_PRUEBA]
        assert isinstance(app.focused, Input)
    en_interfaz(app, prueba)


@pytest.mark.parametrize("otros, lineas", [
    ({}, ["╲    ╱    VOX Desk  v4", " ╲  ╱     modelo-x · estandar · remoto",
          "  ╲ ▮     ~/proyecto"]),
    ({"codificacion": "cp1252"}, ["\\    /    VOX Desk  v4",
                                  " \\  /     modelo-x · estandar · remoto",
                                  "  \\ _     ~/proyecto"]),
    ({"opciones": Opciones(silencioso=True)}, ["╲╱▮       VOX Desk  v4",
                                               "          modelo-x · estandar · remoto",
                                               "          ~/proyecto"]),
    # Con la imagen, el hueco vacío: Textual no la conoce.
    ({"respuestas": CON_SIXEL}, ["          VOX Desk  v4",
                                 "          modelo-x · estandar · remoto",
                                 "          ~/proyecto"]),
    # Sin logo, solo el texto.
    ({"interfaz": ConfigInterfaz(logo="ninguno")}, ["VOX Desk  v4",
                                                    "modelo-x · estandar · remoto", "~/proyecto"]),
])
def test_el_texto_de_la_cabecera_empieza_en_la_columna_11(otros, lineas):
    app = crear(**otros)

    async def prueba(piloto):
        await piloto.press("f1")  # con el cursor encendido
        await piloto.pause(0.1)
        assert pantalla(app)[:3] == lineas
    en_interfaz(app, prueba)


@pytest.mark.parametrize("filas, columna", [(4, 11), (5, 13), (6, 15)])
def test_cabecera_segun_las_filas_de_la_imagen(filas, columna):
    escrito: list[bytes] = []
    app = crear(CON_SIXEL, interfaz=ConfigInterfaz(animacion=False, niveles=16, filas=filas),
                escribir=escrito.append)

    async def prueba(piloto):
        assert [linea.index(inicio) + 1 for linea, inicio in zip(
            pantalla(app), ("VOX Desk", "modelo-x", "~/proyecto"))] == [columna] * 3
        assert app.query_one("#logo").region == (0, 0, columna - 1, filas)
        # La transcripción cede lo que crece la cabecera; la caja y la línea de estado no se mueven.
        zonas = [app.query_one(f"#{z}").region for z in ("cabecera", "transcripcion", "caja",
                                                         "estado")]
        assert [(z.y, z.height) for z in zonas] == [(0, filas), (filas, 26 - filas), (26, 3),
                                                    (29, 1)]
        final = fotogramas("reposo", (10, 20), niveles=16, filas=filas)[0]
        assert set(escrito) == {ensamblar(final)}
    en_interfaz(app, prueba)


@pytest.mark.parametrize("otros", [{}, {"codificacion": "cp1252"},
                                   {"opciones": Opciones(silencioso=True)},
                                   {"opciones": Opciones(sin_logo=True)}])
def test_las_filas_no_cambian_las_versiones_de_texto(otros):
    vistas = []

    async def prueba(piloto):
        vistas.append((pantalla(app), app.query_one("#transcripcion").region))
    for filas in (4, 6):
        app = crear(interfaz=ConfigInterfaz(animacion=False, niveles=16, filas=filas), **otros)
        en_interfaz(app, prueba)
    # Sin la última fila: el contador.
    assert vistas[0][0][:-1] == vistas[1][0][:-1] and vistas[0][1] == vistas[1][1]


def test_al_estrechar_y_ensanchar_la_cabecera_se_ajusta():
    """Con menos de 60 columnas el logo va en una línea, con la cabecera de siempre."""
    app = crear(CON_SIXEL, interfaz=ConfigInterfaz(animacion=False, filas=6),
                escribir=lambda datos: None)

    async def prueba(piloto):
        for ancho, modo, columna, alto in ((50, "una_linea", 11, 4), (100, "imagen", 15, 6)):
            await piloto.resize_terminal(ancho, 30)
            await piloto.pause(0.1)
            assert app.modo == modo
            assert pantalla(app)[0].index("VOX Desk") + 1 == columna
            assert app.query_one("#transcripcion").region.y == alto
    en_interfaz(app, prueba)


# ---------------------------------------------------------------- línea de estado

LARGA = ("perfil estandar · F1 reposo · F2 pensando · F3 esperando · F4 ejecutando · "
         "F5 arranque · Esc salir")
CORTA = "perfil estandar · F1–F5 estados · Esc salir"
MINIMA = "F1–F5 · Esc"


@pytest.mark.parametrize("ancho, ayuda, contador", [
    (200, LARGA, True), (120, LARGA, True), (119, CORTA, True), (100, CORTA, True),
    (65, CORTA, True), (64, MINIMA, True), (33, MINIMA, True), (32, MINIMA, False),
])
def test_version_de_la_linea_de_estado(ancho, ayuda, contador):
    assert linea_de_estado(ancho, "estandar") == (ayuda, contador)


def test_la_linea_de_estado_nunca_se_parte():
    app = crear()

    async def prueba(piloto):
        for ancho in (140, 120, 119, 100, 70, 64, 40, 33, 25, 12):
            await piloto.resize_terminal(ancho, 20)
            app.query_one("#medidas", Static).update("30 fps · 100,0 % CPU")  # lo más ancho
            await piloto.pause()
            ayuda, contador = linea_de_estado(ancho, "estandar")
            *_, caja, estado = pantalla(app)
            assert caja.startswith("╰") and app.query_one("#estado").region.height == 1
            assert estado.startswith(ayuda)
            assert estado.endswith("30 fps · 100,0 % CPU") is contador
    en_interfaz(app, prueba)


def test_escribir_anade_la_orden_y_la_respuesta_de_prueba():
    app = crear()

    async def prueba(piloto):
        await piloto.press(*"hola", "enter")
        await piloto.pause()
        assert transcripcion(app)[-2:] == ["tú: hola", "VOX: (prueba) recibí: hola"]
        assert app.query_one(Input).value == ""
        await piloto.press("enter")  # vacía: nada
        app.query_one(Input).value = "abre [b]esto[/b]"  # sin interpretar como marcas
        await piloto.press("enter")
        await piloto.pause()
        assert transcripcion(app)[-2] == "tú: abre [b]esto[/b]" and len(transcripcion(app)) == 6
    en_interfaz(app, prueba)


def test_las_teclas_cambian_el_estado_del_logo():
    app = crear()

    async def prueba(piloto):
        assert app.reproductor.estado == "arranque"
        for tecla, estado in (("f2", "pensando"), ("f3", "esperando"), ("f4", "ejecutando"),
                              ("f1", "reposo"), ("f5", "arranque")):
            await piloto.press(tecla)
            assert app.reproductor.estado == estado
    en_interfaz(app, prueba)


@pytest.mark.parametrize("tecla", ["escape", "ctrl+c"])
def test_salir(tecla):
    app = crear()

    async def prueba(piloto):
        await piloto.press(tecla)
        assert app._exit
    en_interfaz(app, prueba)
    assert app.resumen.startswith("Logo: texto · ") and "perdidos" in app.resumen


def test_redimensionar_pasa_a_una_linea_y_vuelve():
    app = crear(CON_SIXEL, escribir=lambda datos: None)

    async def prueba(piloto):
        assert app.modo == "imagen"
        for columnas, filas in ((50, 20), (24, 6)):
            await piloto.resize_terminal(columnas, filas)
            await piloto.pause()
            assert app.modo == "una_linea" and texto(app, "logo").startswith("╲╱")
        await piloto.resize_terminal(90, 30)
        await piloto.pause()
        assert app.modo == "imagen" and texto(app, "logo") == ""
        assert app.query_one("#caja").region.width == 90
    en_interfaz(app, prueba)
    assert app.modos_usados == ["imagen", "una_linea"]


def test_resto_tardio_no_llega_a_la_caja():
    """La respuesta de la terminal llega con la interfaz abierta: Textual la entrega como teclas."""
    app = crear(Respuestas())
    tardia = "\x1b[6;20;10t\x1b]11;rgb:0c0c/0c0c/0c0c\x1b\\\x1b[?61;4;6c"

    async def prueba(piloto):
        lector = XTermParser()
        for evento in [*lector.feed(tardia), *lector.feed("")]:
            if getattr(evento, "is_printable", False):
                app.query_one(Input).insert_text_at_cursor(evento.character)
                await piloto.pause()
        await piloto.press(*"hola")
        assert app.query_one(Input).value == "hola"
    en_interfaz(app, prueba)


# ---------------------------------------------------------------- logo en texto y en imagen

def test_logo_en_texto_solo_anima_el_cursor():
    app = crear()

    async def prueba(piloto):
        await piloto.press("f1")
        await piloto.pause(0.1)
        assert texto(app, "logo") == "╲    ╱\n ╲  ╱\n  ╲ ▮"
        await piloto.press("f2")
        await piloto.pause(0.1)
        assert texto(app, "logo") == "╲    ╱\n ╲  ╱\n  ╲  "
    en_interfaz(app, prueba)


def test_logo_en_ascii():
    app = crear(codificacion="cp1252")

    async def prueba(piloto):
        assert app.modo == "ascii" and texto(app, "logo").startswith("\\    /\n \\  /")
        assert app.query_one("#caja").has_class("ascii")
    en_interfaz(app, prueba)


def test_sin_logo():
    app = crear(CON_SIXEL, opciones=Opciones(sin_logo=True))

    async def prueba(piloto):
        await piloto.pause(0.1)
        assert not app.query_one("#logo").display and app.reproductor.mostrados == 0
    en_interfaz(app, prueba)
    assert app.resumen.startswith("Logo: ninguno · sin animación · ")


@pytest.mark.parametrize("logo, esperado", [
    ("auto", "texto"), ("imagen", "imagen"), ("texto", "texto"), ("ascii", "ascii"),
    ("ninguno", "ninguno"),
])
def test_cada_valor_de_logo_da_su_modo(logo, esperado):
    """En una terminal que no anuncia Sixel."""
    assert crear(interfaz=ConfigInterfaz(logo=logo)).modo == esperado


def test_sin_animacion_el_fotograma_final():
    escrito: list[bytes] = []
    quieta = ConfigInterfaz(animacion=False)
    app = crear(CON_SIXEL, interfaz=quieta, escribir=escrito.append)
    final = fotogramas("arranque", (10, 20))[-1]

    async def con_imagen(piloto):
        await piloto.press("f2")  # los estados no mueven nada
        await piloto.pause(0.1)
        assert set(escrito) == {ensamblar(final)}
        assert app.reproductor.mostrados == 0
    en_interfaz(app, con_imagen)
    en_texto = crear(interfaz=quieta)

    async def con_texto(piloto):
        await piloto.press("f2")
        await piloto.pause(0.1)
        assert texto(en_texto, "logo") == "╲    ╱\n ╲  ╱\n  ╲ ▮"
    en_interfaz(en_texto, con_texto)


@pytest.mark.parametrize("tinta, fondo, esperada", [
    ("auto", (255, 255, 255), TINTA_OSCURA), ("auto", (12, 12, 12), (0xE6, 0xE6, 0xE6)),
    ("auto", None, (0xE6, 0xE6, 0xE6)), ("#ff8800", (255, 255, 255), (255, 136, 0)),
])
def test_tinta_de_la_imagen(tinta, fondo, esperada):
    escrito: list[bytes] = []
    app = crear(Respuestas((4,), (10, 20), fondo), escribir=escrito.append,
                interfaz=ConfigInterfaz(animacion=False, tinta=tinta))

    async def prueba(piloto):
        imagen = fotogramas("reposo", (10, 20), esperada, fondo or (12, 12, 12))[0]
        assert escrito[-1] == ensamblar(imagen)
    en_interfaz(app, prueba)


def test_fotogramas_listos_para_escribir():
    """El Sixel de siempre, con todo lo que lo rodea, en un solo `bytes` por imagen distinta."""
    argumentos = ("pensando", (10, 20), (0xE6, 0xE6, 0xE6), (12, 12, 12))
    sixeles, listos = fotogramas(*argumentos), cuadros(*argumentos)
    assert listos == tuple(b"\x1b[?2026h\x1b7\x1b[1;1H" + s.encode("ascii") + b"\x1b8\x1b[?2026l"
                           for s in sixeles)
    assert len({id(c) for c in listos}) == len(set(sixeles)) < len(sixeles)
    assert cuadros(*argumentos) is listos


def test_imagen_pintada_y_repetida_solo_si_textual_redibuja_su_hueco():
    escrito: list[bytes] = []
    reloj = Reloj()  # parado: el logo no cambia solo
    app = crear(CON_SIXEL, escribir=escrito.append, reloj=reloj)

    async def prueba(piloto):
        await piloto.press("f1")
        reloj.ahora += 1 / 30
        await piloto.pause(0.1)
        assert escrito[-1] == ensamblar(fotogramas("reposo", (10, 20))[0])
        antes = len(escrito)
        await piloto.press(*"hola")  # Textual redibuja la caja de entrada, no el logo
        await piloto.pause(0.1)
        assert len(escrito) == antes
        app.query_one("#logo").refresh()
        await piloto.pause(0.1)
        assert len(escrito) == antes + 1 and escrito[-1] == escrito[-2]
    en_interfaz(app, prueba)
    antes = len(escrito)
    app._hueco.tapado = True
    app.post_display_hook()  # ya cerrada: no se pinta nada en la pantalla principal
    assert len(escrito) == antes


def test_un_tic_con_el_mismo_fotograma_no_escribe_nada():
    escrito: list[bytes] = []
    reloj = Reloj()
    app = crear(CON_SIXEL, escribir=escrito.append, reloj=reloj)
    encendido, apagado = dict.fromkeys(fotogramas("reposo", (10, 20)))

    async def prueba(piloto):
        await piloto.press("f1")
        await piloto.pause(0.1)
        dibujos = []
        original = app._hueco.render_lines
        app._hueco.render_lines = lambda crop: dibujos.append(1) or original(crop)
        escrito.clear()
        mostrados = app.reproductor.mostrados
        for _ in range(72):  # un ciclo entero de reposo
            reloj.ahora += 1 / 30
            app._tic()
        assert app.reproductor.mostrados == mostrados + 72 and app.reproductor.perdidos == 0
        # 72 tics: solo se escribe al encender y al apagar el cursor.
        assert escrito[-2:] == [ensamblar(apagado), ensamblar(encendido)] or \
            escrito[-2:] == [ensamblar(encendido), ensamblar(apagado)]
        assert len(escrito) <= 3
        await piloto.pause(0.1)
        assert dibujos == []  # y Textual no redibuja la cabecera
    en_interfaz(app, prueba)


def test_en_cada_tic_se_ve_el_mismo_fotograma_que_sin_ahorrar_escrituras():
    """Arranque, paso a reposo y los demás estados: lo que queda en la pantalla tras cada tic es
    el fotograma que toca."""
    pantalla_ = [b""]
    reloj = Reloj()
    app = crear(CON_SIXEL, escribir=lambda datos: pantalla_.__setitem__(0, datos), reloj=reloj)
    plan = {70: "pensando", 130: "ejecutando", 190: "esperando", 230: "arranque"}

    async def prueba(piloto):
        app._compas.parar()  # los tics, a mano
        app.reproductor = Reproductor(reloj)
        testigo = Reproductor(reloj)
        for i in range(330):
            if i in plan:
                app.action_estado(plan[i])
                testigo.cambiar(plan[i])
            app._tic()
            indice = testigo.avanzar()
            assert pantalla_[0] == ensamblar(fotogramas(testigo.estado, (10, 20))[indice])
            reloj.ahora += 1 / 30
        assert testigo.estado == "reposo"
    en_interfaz(app, prueba)


def test_salida_con_cuadros(monkeypatch):
    """Texto y fotogramas en orden; cada fotograma, en una escritura al descriptor."""
    pasos = []

    class Archivo:
        encoding = "utf-8"
        fileno = staticmethod(lambda: 7)
        write = staticmethod(lambda datos: pasos.append(("texto", datos)))
        flush = staticmethod(lambda: pasos.append("volcar"))
    maximo = [100]

    def escribir(descriptor, datos):
        pasos.append((descriptor, datos))
        return min(len(datos), maximo[0])
    monkeypatch.setattr(modulo_interfaz.os, "write", escribir)
    salida = SalidaConCuadros(Archivo())
    salida.write("hola")
    salida.write(b"\x1bPimagen")
    assert pasos == [("texto", "hola"), "volcar", (7, b"\x1bPimagen")]
    assert salida.encoding == "utf-8"  # lo demás, lo de la salida de Textual
    pasos.clear()
    maximo[0] = 4  # el sistema no lo acepta entero
    salida.write(b"abcdefghij")
    assert pasos == ["volcar", (7, b"abcdefghij"), (7, b"efghij"), (7, b"ij")]


def test_el_logo_se_para_antes_de_dejar_la_pantalla_alternativa(monkeypatch):
    from textual.app import App
    pasos = []

    class DriverFalso:
        def __init__(self, *args):
            self._file = type("F", (), {"fileno": lambda s: 1, "flush": lambda s: None})()

        def stop_application_mode(self):
            pasos.append("pantalla principal")
    monkeypatch.setattr(App, "get_driver_class", lambda self: DriverFalso)
    app = crear()
    monkeypatch.setattr(app._compas, "parar", lambda: pasos.append("logo parado"))
    driver = app.driver_class()
    assert isinstance(driver._file, SalidaConCuadros)
    driver.stop_application_mode()
    assert pasos == ["logo parado", "pantalla principal"]


# ---------------------------------------------------------------- reproducción y medidas

def test_reproductor_arranque_y_luego_reposo():
    reloj = Reloj()
    reproductor = Reproductor(reloj)
    vistos = []
    for i in range(60):
        reloj.ahora = 100 + i / 30
        vistos.append((reproductor.avanzar(), reproductor.estado))
    assert vistos[0] == (0, "arranque") and vistos[54] == (54, "arranque")
    assert vistos[55] == (1, "reposo")  # la imagen final del arranque es el principio del reposo
    assert reproductor.mostrados == 60 and reproductor.perdidos == 0
    assert reproductor.fps_medios() == pytest.approx(30)


def test_reproductor_cuenta_los_perdidos_y_no_se_retrasa():
    reloj = Reloj()
    reproductor = Reproductor(reloj, "pensando")
    assert reproductor.avanzar() == 0
    reloj.ahora += 0.004
    assert reproductor.avanzar() is None  # el mismo fotograma
    reloj.ahora = 100 + 5 / 30 + 0.01  # llega tarde: tocaban 4 entre medias
    assert reproductor.avanzar() == 5 and reproductor.perdidos == 4
    reproductor.cambiar("ejecutando")
    reloj.ahora = 100 + 6 / 30
    assert reproductor.avanzar() == 0 and reproductor.estado == "ejecutando"
    reloj.ahora = 100 + 6 / 30 + 1.5  # un ciclo después, el mismo fotograma
    assert reproductor.avanzar() == 0


def test_el_contador_da_la_media_desde_la_medida_anterior():
    reloj, mostrados, proceso = Reloj(), [0], [2.0]
    medidor = Medidor(reloj, lambda: mostrados[0], lambda: proceso[0])
    reloj.ahora, mostrados[0], proceso[0] = 100.5, 15, 2.4  # el arranque: 400 ms de procesador
    assert medidor.medir() is None  # la primera solo marca el principio
    reloj.ahora, mostrados[0], proceso[0] = 102.5, 75, 2.44
    assert medidor.medir() == pytest.approx((30, 2))
    reloj.ahora, mostrados[0], proceso[0] = 104.5, 120, 2.68
    assert medidor.medir() == pytest.approx((22.5, 12))
    assert medidor.procesador_medio() == pytest.approx(100 * 0.68 / 4.5)


def test_compas_30_veces_por_segundo_y_para():
    instantes = []
    compas = Compas(lambda: instantes.append(time.perf_counter()))
    compas.arrancar()
    time.sleep(0.5)
    compas.parar()
    total = len(instantes)
    assert 10 <= total <= 17  # 15, con margen para un equipo cargado
    time.sleep(0.08)
    assert len(instantes) == total and compas.error is None


def test_un_fallo_en_el_hilo_del_logo_no_pasa_en_silencio():
    def fallar():
        raise ValueError("fallo de prueba")
    app = crear()
    app._compas = Compas(fallar)

    async def prueba(piloto):
        await piloto.pause(0.8)  # hasta la primera medida
    with pytest.raises(ValueError, match="fallo de prueba"):
        en_interfaz(app, prueba)


def test_antes_de_2_segundos_el_contador_no_da_cifras():
    app = crear()

    async def prueba(piloto):
        await piloto.pause(0.6)
        assert texto(app, "medidas") == "midiendo…"
    en_interfaz(app, prueba)


def test_abreviar(tmp_path):
    assert abreviar(tmp_path, tmp_path) == "~"
    assert Path(abreviar(tmp_path / "a" / "b", tmp_path)) == Path("~/a/b")
    assert abreviar(tmp_path, tmp_path / "otra") == str(tmp_path)


# ---------------------------------------------------------------- terminal restaurada

def test_terminal_restaurada_si_algo_escapa(monkeypatch):
    from contextlib import contextmanager
    pasos = []

    @contextmanager
    def modos(preparar=True):
        assert not preparar
        try:
            yield
        finally:
            pasos.append("modos")

    class Salida:
        write = staticmethod(pasos.append)
        flush = staticmethod(lambda: None)
    for nombre in ("modos_de_windows", "modos_de_posix"):
        monkeypatch.setattr(modulo_interfaz.identidad, nombre, modos)
    monkeypatch.setattr(modulo_interfaz.sys, "__stdout__", Salida)
    with modulo_interfaz.terminal_restaurada():
        pass
    assert pasos == ["modos"]
    with pytest.raises(KeyboardInterrupt), modulo_interfaz.terminal_restaurada():
        raise KeyboardInterrupt
    assert pasos[1:] == [modulo_interfaz.RESTAURAR, "modos"]
    assert "\x1b[?1049l" in modulo_interfaz.RESTAURAR and "\x1b[?25h" in modulo_interfaz.RESTAURAR


# ---------------------------------------------------------------- vox --prueba-interfaz

def test_orden_sin_terminal_imprime_la_pantalla(monkeypatch, tmp_path, capsys):
    """Ni modelo, ni acciones, ni preguntas del primer arranque, ni consultas a la terminal."""
    def prohibido(*args, **kwargs):
        raise AssertionError("la interfaz de prueba no usa esto")
    for nombre in ("crear_agente", "crear_acciones", "comprobar_motor", "preparar_configuracion",
                   "prueba_automatica", "Acciones"):
        monkeypatch.setattr(modulo_main, nombre, prohibido)
    monkeypatch.setattr(modulo_main, "DIR_APP", tmp_path)
    monkeypatch.setattr(modulo_interfaz.identidad, "consultar_terminal", prohibido)
    monkeypatch.setattr(modulo_interfaz, "ESPERA_CAPTURA", 0.1)  # sin esperar al contador
    with pytest.raises(SystemExit) as salida:
        modulo_main.main(["--prueba-interfaz"])
    assert salida.value.code == 0
    pantalla = capsys.readouterr().out
    assert pantalla.startswith("╲    ╱    VOX Desk  v4\n ╲  ╱     ")
    assert "estandar · remoto" in pantalla and AVISO_PRUEBA in pantalla
    # El mismo aviso que el banner, partido en líneas por el ancho de la pantalla.
    aviso = next(l for l in modulo_main.lineas_del_banner(
        type("A", (), {"descripcion": "", "modelo": "m", "proveedor": "sdk", "local": False}),
        modulo_main.Configuracion()) if "no está en este equipo" in l)
    assert aviso in " ".join(pantalla.split())
    assert "│>" in pantalla and pantalla.splitlines()[-1].startswith(CORTA)


def test_sin_el_paquete_de_la_interfaz_se_explica(monkeypatch, capsys):
    import builtins
    real = builtins.__import__

    def sin_textual(nombre, *args, **kwargs):
        if nombre.endswith("interfaz_prueba"):
            raise ModuleNotFoundError("No module named 'textual'", name="textual")
        return real(nombre, *args, **kwargs)
    monkeypatch.setattr(builtins, "__import__", sin_textual)
    assert modulo_main.probar_interfaz(modulo_main.Configuracion(), False, False) == 2
    assert "Falta el paquete textual" in capsys.readouterr().err
