"""La cabecera, el logo y la línea de estado de la interfaz de `vox` (interfaz_base.py), contra la
interfaz real en el modo sin cabeza de Textual: disposición, versiones del logo, la imagen, cuándo
se escribe cada fotograma (consumo), el reloj de la animación, el medidor de fluidez y la pantalla
como texto. Sin terminal, sin red y sin modelo: el motor responde con un guion (interfaz_falsa.py).

Hasta el bloque A2 de la fase 6 esto se probaba con la interfaz de prueba (vox --prueba-interfaz),
que ya no existe; las comprobaciones son las mismas."""

from __future__ import annotations

import re
import time
from dataclasses import replace
from pathlib import Path

import pytest
from interfaz_falsa import CON_SIXEL, Reloj, abrir, crear, hasta
from textual._xterm_parser import XTermParser
from textual.widgets import Input, Static

from voxdesk import interfaz as modulo_interfaz
from voxdesk import interfaz_base as modulo_base
from voxdesk.config import ConfigInterfaz
from voxdesk.identidad import TINTA_OSCURA, Respuestas, fotogramas
from voxdesk.interfaz_base import (ANCHO_MEDIDAS, MIDIENDO, Compas, Medidor, Reproductor,
                                   SalidaConCuadros, abreviar, captura_de_texto, cuadros,
                                   ensamblar, texto_de_medidas)

SIN_SIXEL = Respuestas(da1=(62, 22))


def texto(app, id_: str) -> str:
    return str(app.query_one(f"#{id_}", Static).render())


def pantalla(app) -> list[str]:
    return [tira.text.rstrip() for tira in app.screen._compositor.render_strips()]


# ---------------------------------------------------------------- disposición

@pytest.mark.parametrize("otros, lineas", [
    ({}, ["╲    ╱    VOX Desk  v4", " ╲  ╱     modelo-x · estandar · remoto",
          "  ╲ ▮     ~/proyecto"]),
    ({"codificacion": "cp1252"}, ["\\    /    VOX Desk  v4",
                                  " \\  /     modelo-x · estandar · remoto",
                                  "  \\ _     ~/proyecto"]),
    # logo = "linea": lo que antes hacía --silencioso.
    ({"interfaz": ConfigInterfaz(logo="linea")}, ["╲╱▮       VOX Desk  v4",
                                                  "          modelo-x · estandar · remoto",
                                                  "          ~/proyecto"]),
    # Con la imagen, el hueco vacío: Textual no la conoce.
    ({"respuestas": CON_SIXEL, "escribir": lambda datos: None},
     ["          VOX Desk  v4", "          modelo-x · estandar · remoto", "          ~/proyecto"]),
    # Sin logo (antes --sin-logo), solo el texto.
    ({"interfaz": ConfigInterfaz(logo="ninguno")}, ["VOX Desk  v4",
                                                    "modelo-x · estandar · remoto", "~/proyecto"]),
])
def test_el_texto_de_la_cabecera_empieza_en_la_columna_11(otros, lineas):
    app = crear(**otros)

    async def prueba(piloto):
        app._poner_logo("reposo")  # con el cursor encendido
        await piloto.pause(0.1)
        assert pantalla(app)[:3] == lineas
    abrir(app, prueba)


@pytest.mark.parametrize("filas, columna", [(4, 11), (5, 13), (6, 15)])
def test_cabecera_segun_las_filas_de_la_imagen(filas, columna):
    escrito: list[bytes] = []
    app = crear(respuestas=CON_SIXEL, escribir=escrito.append,
                interfaz=ConfigInterfaz(animacion=False, niveles=16, filas=filas))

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
    abrir(app, prueba)


@pytest.mark.parametrize("otros", [{}, {"codificacion": "cp1252"},
                                   {"interfaz": ConfigInterfaz(logo="linea")},
                                   {"interfaz": ConfigInterfaz(logo="ninguno")}])
def test_las_filas_no_cambian_las_versiones_de_texto(otros):
    vistas = []

    async def prueba(piloto):
        vistas.append((pantalla(app), app.query_one("#transcripcion").region))
    base = otros.pop("interfaz", ConfigInterfaz())
    for filas in (4, 6):
        app = crear(interfaz=replace(base, animacion=False, niveles=16, filas=filas), **otros)
        abrir(app, prueba)
    assert vistas[0] == vistas[1]


def test_al_estrechar_y_ensanchar_la_cabecera_se_ajusta():
    """Con menos de 60 columnas el logo va en una línea, con la cabecera de siempre."""
    app = crear(respuestas=CON_SIXEL, interfaz=ConfigInterfaz(animacion=False, filas=6),
                escribir=lambda datos: None)

    async def prueba(piloto):
        for ancho, modo, columna, alto in ((50, "una_linea", 11, 4), (100, "imagen", 15, 6)):
            await piloto.resize_terminal(ancho, 30)
            await piloto.pause(0.1)
            assert app.modo == modo
            assert pantalla(app)[0].index("VOX Desk") + 1 == columna
            assert app.query_one("#transcripcion").region.y == alto
    abrir(app, prueba)


def test_redimensionar_pasa_a_una_linea_y_vuelve():
    app = crear(respuestas=CON_SIXEL, escribir=lambda datos: None)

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
    abrir(app, prueba)
    assert app.modos_usados == ["imagen", "una_linea"]


def test_resto_tardio_no_llega_a_la_caja():
    """La respuesta de la terminal llega con la interfaz abierta: Textual la entrega como teclas."""
    app = crear()
    tardia = "\x1b[6;20;10t\x1b]11;rgb:0c0c/0c0c/0c0c\x1b\\\x1b[?61;4;6c"

    async def prueba(piloto):
        lector = XTermParser()
        for evento in [*lector.feed(tardia), *lector.feed("")]:
            if getattr(evento, "is_printable", False):
                app.query_one(Input).insert_text_at_cursor(evento.character)
                await piloto.pause()
        await piloto.press(*"hola")
        assert app.query_one(Input).value == "hola"
    abrir(app, prueba)


# ---------------------------------------------------------------- logo en texto y en imagen

def test_logo_en_texto_solo_anima_el_cursor():
    app = crear()

    async def prueba(piloto):
        app._poner_logo("reposo")
        await piloto.pause(0.1)
        assert texto(app, "logo") == "╲    ╱\n ╲  ╱\n  ╲ ▮"
        app._poner_logo("pensando")
        await piloto.pause(0.1)
        assert texto(app, "logo") == "╲    ╱\n ╲  ╱\n  ╲  "
    abrir(app, prueba)


def test_logo_en_ascii():
    app = crear(codificacion="cp1252")

    async def prueba(piloto):
        assert app.modo == "ascii" and texto(app, "logo").startswith("\\    /\n \\  /")
        assert app.query_one("#caja").has_class("ascii")
    abrir(app, prueba)


def test_sin_logo_ni_hilo_del_logo():
    app = crear(respuestas=CON_SIXEL, interfaz=ConfigInterfaz(logo="ninguno"))

    async def prueba(piloto):
        await piloto.pause(0.1)
        assert not app.query_one("#logo").display and app.reproductor.mostrados == 0
        assert not app._compas.en_marcha  # nada que animar: ni un tic
    abrir(app, prueba)


@pytest.mark.parametrize("logo, esperado", [
    ("auto", "texto"), ("imagen", "imagen"), ("texto", "texto"), ("ascii", "ascii"),
    ("linea", "una_linea"), ("ninguno", "ninguno"),
])
def test_cada_valor_de_logo_da_su_modo(logo, esperado):
    """En una terminal que no anuncia Sixel."""
    assert crear(respuestas=SIN_SIXEL, interfaz=ConfigInterfaz(logo=logo)).modo == esperado


def test_sin_animacion_el_fotograma_final_y_sin_hilo():
    escrito: list[bytes] = []
    quieta = ConfigInterfaz(animacion=False)
    app = crear(respuestas=CON_SIXEL, interfaz=quieta, escribir=escrito.append)
    final = fotogramas("arranque", (10, 20))[-1]

    async def con_imagen(piloto):
        app._poner_logo("pensando")  # los estados no mueven nada
        await piloto.pause(0.1)
        assert set(escrito) == {ensamblar(final)}
        assert app.reproductor.mostrados == 0 and not app._compas.en_marcha
    abrir(app, con_imagen)
    en_texto = crear(interfaz=quieta)

    async def con_texto(piloto):
        en_texto._poner_logo("pensando")
        await piloto.pause(0.1)
        assert texto(en_texto, "logo") == "╲    ╱\n ╲  ╱\n  ╲ ▮"
    abrir(en_texto, con_texto)


@pytest.mark.parametrize("tinta, fondo, esperada", [
    ("auto", (255, 255, 255), TINTA_OSCURA), ("auto", (12, 12, 12), (0xE6, 0xE6, 0xE6)),
    ("auto", None, (0xE6, 0xE6, 0xE6)), ("#ff8800", (255, 255, 255), (255, 136, 0)),
])
def test_tinta_de_la_imagen(tinta, fondo, esperada):
    escrito: list[bytes] = []
    app = crear(respuestas=Respuestas((4,), (10, 20), fondo), escribir=escrito.append,
                interfaz=ConfigInterfaz(animacion=False, tinta=tinta))

    async def prueba(piloto):
        imagen = fotogramas("reposo", (10, 20), esperada, fondo or (12, 12, 12))[0]
        assert escrito[-1] == ensamblar(imagen)
    abrir(app, prueba)


def test_fotogramas_listos_para_escribir():
    """El Sixel de siempre, con todo lo que lo rodea, en un solo `bytes` por imagen distinta."""
    argumentos = ("pensando", (10, 20), (0xE6, 0xE6, 0xE6), (12, 12, 12))
    sixeles, listos = fotogramas(*argumentos), cuadros(*argumentos)
    assert listos == tuple(b"\x1b[?2026h\x1b7\x1b[1;1H" + s.encode("ascii") + b"\x1b8\x1b[?2026l"
                           for s in sixeles)
    assert len({id(c) for c in listos}) == len(set(sixeles)) < len(sixeles)
    assert cuadros(*argumentos) is listos


# ---------------------------------------------------------------- consumo: cuándo se escribe

def test_imagen_pintada_y_repetida_solo_si_textual_redibuja_su_hueco():
    escrito: list[bytes] = []
    reloj = Reloj()  # parado: el logo no cambia solo
    app = crear(respuestas=CON_SIXEL, escribir=escrito.append, reloj=reloj)

    async def prueba(piloto):
        app._poner_logo("reposo")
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
    abrir(app, prueba)
    antes = len(escrito)
    app._hueco.tapado = True
    app.post_display_hook()  # ya cerrada: no se pinta nada en la pantalla principal
    assert len(escrito) == antes


def test_un_tic_con_el_mismo_fotograma_no_escribe_nada():
    escrito: list[bytes] = []
    reloj = Reloj()
    app = crear(respuestas=CON_SIXEL, escribir=escrito.append, reloj=reloj)
    encendido, apagado = dict.fromkeys(fotogramas("reposo", (10, 20)))

    async def prueba(piloto):
        app._poner_logo("reposo")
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
    abrir(app, prueba)


def test_en_cada_tic_se_ve_el_mismo_fotograma_que_sin_ahorrar_escrituras():
    """Arranque, paso a reposo y los demás estados: lo que queda en la pantalla tras cada tic es
    el fotograma que toca."""
    pantalla_ = [b""]
    reloj = Reloj()
    app = crear(respuestas=CON_SIXEL, escribir=lambda datos: pantalla_.__setitem__(0, datos),
                reloj=reloj)
    plan = {70: "pensando", 130: "ejecutando", 190: "esperando", 230: "arranque"}

    async def prueba(piloto):
        app._compas.parar()  # los tics, a mano
        app.reproductor = Reproductor(reloj)
        testigo = Reproductor(reloj)
        for i in range(330):
            if i in plan:
                with app._candado:
                    app.reproductor.cambiar(plan[i])
                testigo.cambiar(plan[i])
            app._tic()
            indice = testigo.avanzar()
            assert pantalla_[0] == ensamblar(fotogramas(testigo.estado, (10, 20))[indice])
            reloj.ahora += 1 / 30
        assert testigo.estado == "reposo"
    abrir(app, prueba)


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
    monkeypatch.setattr(modulo_base.os, "write", escribir)
    salida = SalidaConCuadros(Archivo())
    salida.write("hola")
    salida.write(b"\x1bPimagen")
    assert pasos == [("texto", "hola"), "volcar", (7, b"\x1bPimagen")]
    assert salida.encoding == "utf-8"  # lo demás, lo de la salida de Textual
    pasos.clear()
    maximo[0] = 4  # el sistema no lo acepta entero
    salida.write(b"abcdefghij")
    assert pasos == ["volcar", (7, b"abcdefghij"), (7, b"efghij"), (7, b"ij")]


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
    assert texto_de_medidas(22.5, 12) == "22 fps · 12,0 % CPU"
    assert len(texto_de_medidas(30, 100)) == ANCHO_MEDIDAS


def test_compas_30_veces_por_segundo_para_y_vuelve_a_empezar():
    instantes = []
    compas = Compas(lambda: instantes.append(time.perf_counter()))
    compas.arrancar()
    compas.arrancar()  # ya en marcha: no hay un segundo hilo
    time.sleep(0.5)
    compas.parar()
    total = len(instantes)
    assert 10 <= total <= 17  # 15, con margen para un equipo cargado
    time.sleep(0.08)
    assert len(instantes) == total and compas.error is None and not compas.en_marcha
    compas.arrancar()  # /logo animacion on: otra vez en marcha
    time.sleep(0.2)
    compas.parar()
    assert len(instantes) > total


def test_un_fallo_en_el_hilo_del_logo_no_pasa_en_silencio(monkeypatch):
    def fallar():
        raise ValueError("fallo de prueba")
    monkeypatch.setattr(modulo_interfaz, "VIGILANCIA", 0.2)
    app = crear()
    app._compas = Compas(fallar)

    async def prueba(piloto):
        await piloto.pause(0.8)
    with pytest.raises(ValueError, match="fallo de prueba"):
        abrir(app, prueba)


# ---------------------------------------------------------------- el medidor en la línea de estado

def test_con_medir_la_linea_de_estado_da_fps_y_procesador(monkeypatch):
    """Lo que escriben los temporizadores, en orden y tarden lo que tarden."""
    monkeypatch.setattr(modulo_base, "PRIMERA_MEDIDA", 0.05)
    monkeypatch.setattr(modulo_base, "VENTANA_MEDIDAS", 0.05)
    app = crear(interfaz=ConfigInterfaz(medir=True))
    assert str(app._medidas.render()) == MIDIENDO  # desde antes de medir
    escritos, actualizar = [], app._medidas.update
    monkeypatch.setattr(app._medidas, "update", lambda contenido, **otros: (
        escritos.append(contenido), actualizar(contenido, **otros)))

    async def prueba(piloto):
        await hasta(piloto, lambda: len(escritos) >= 3)
        assert escritos[0] == MIDIENDO  # empieza a medir, sin cifras todavía
        assert all(re.fullmatch(r"\d+ fps · \d+,\d % CPU", t) for t in escritos[1:])
        assert app.query_one("#medidas").display
        assert re.fullmatch(r"\d+ fps · \d+,\d % CPU", texto(app, "medidas"))
        assert app.query_one("#medidas").region.right == app.query_one("#directorio").region.x - 2
    abrir(app, prueba)


@pytest.mark.parametrize("quitar_antes", [False, True])
def test_el_medidor_se_para_al_cerrar(monkeypatch, quitar_antes):
    """Un tic que coincide con el cierre, con el texto ya fuera de la pantalla, no falla."""
    monkeypatch.setattr(modulo_base, "PRIMERA_MEDIDA", 0.001)
    monkeypatch.setattr(modulo_base, "VENTANA_MEDIDAS", 0.001)
    app = crear(interfaz=ConfigInterfaz(medir=True))

    async def prueba(piloto):
        await hasta(piloto, lambda: texto(app, "medidas") != MIDIENDO)
        if quitar_antes:
            await app.query_one("#medidas").remove()
            app._medir()
            app._empezar_a_medir()
    abrir(app, prueba)
    assert quitar_antes or app._medicion._task is None


def test_la_linea_de_estado_nunca_se_parte(monkeypatch):
    monkeypatch.setattr(modulo_base, "PRIMERA_MEDIDA", 3600)  # el texto lo pone la prueba
    app = crear(interfaz=ConfigInterfaz(medir=True))

    async def prueba(piloto):
        for ancho in (140, 100, 72, 71, 70, 66, 48, 46, 30, 26, 12):
            await piloto.resize_terminal(ancho, 20)
            app.query_one("#medidas", Static).update("30 fps · 100,0 % CPU")  # lo más ancho
            await piloto.pause()
            *_, caja, estado = pantalla(app)
            ayuda = texto(app, "ayuda")
            assert caja.startswith("╰") and app.query_one("#estado").region.height == 1
            assert estado.startswith(ayuda)
            con_medidor = app.query_one("#medidas").display
            assert ("30 fps · 100,0 % CPU" in estado) is con_medidor
            assert con_medidor is (len(ayuda) + 2 + ANCHO_MEDIDAS <= ancho)
            if ancho >= 71:  # la versión larga y el medidor
                assert ayuda == "perfil estandar · /comando · /exit · Esc cancelar"
    abrir(app, prueba)


# ---------------------------------------------------------------- la pantalla como texto

def test_captura_de_texto_de_la_interfaz_real():
    """Sin terminal, la pantalla como texto: la cabecera, los avisos y la línea de estado."""
    lineas = captura_de_texto(crear(), 0.1, (100, 24)).splitlines()
    assert lineas[:3] == ["╲    ╱    VOX Desk  v4", " ╲  ╱     modelo-x · estandar · remoto",
                          "  ╲ ▮     ~/proyecto"]
    assert lineas[3:5] == ["", "Aviso: sale del equipo."]  # la cabecera ocupa 4 filas
    assert lineas[-1].startswith("perfil estandar · /comando · /exit · Esc cancelar")
    assert lineas[-1].endswith("~/proyecto") and "│>" in lineas[-3]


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
        monkeypatch.setattr(modulo_base.identidad, nombre, modos)
    monkeypatch.setattr(modulo_base.sys, "__stdout__", Salida)
    with modulo_base.terminal_restaurada():
        pass
    assert pasos == ["modos"]
    with pytest.raises(KeyboardInterrupt), modulo_base.terminal_restaurada():
        raise KeyboardInterrupt
    assert pasos[1:] == [modulo_base.RESTAURAR, "modos"]
    assert "\x1b[?1049l" in modulo_base.RESTAURAR and "\x1b[?25h" in modulo_base.RESTAURAR
