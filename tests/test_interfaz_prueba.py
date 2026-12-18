"""Interfaz de prueba (vox --prueba-interfaz, fase 6b) con el modo sin cabeza de Textual: sin
terminal, sin modelo y sin acciones."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from textual._xterm_parser import XTermParser
from textual.widgets import Input, Static

from voxdesk import __main__ as modulo_main
from voxdesk import interfaz_prueba as modulo_interfaz
from voxdesk.identidad import DatosTerminal, Opciones, Respuestas, fotogramas
from voxdesk.interfaz_prueba import (
    AVISO_PRUEBA,
    DatosInterfaz,
    InterfazPrueba,
    MedidorProcesador,
    Reproductor,
    abreviar,
    envolver_fotograma,
)

DATOS = DatosInterfaz("modelo-x", "estandar", False, "~/proyecto", ("Aviso: sale del equipo.",))
SIN_SIXEL = Respuestas(da1=(62, 22))
CON_SIXEL = Respuestas(da1=(62, 4), celda=(10, 20), fondo=(12, 12, 12))


def crear(respuestas=SIN_SIXEL, columnas=100, codificacion="utf-8", **otros) -> InterfazPrueba:
    return InterfazPrueba(DATOS, DatosTerminal(True, columnas, codificacion), {},
                          respuestas=respuestas, **otros)


def en_interfaz(app: InterfazPrueba, prueba, tamano=(100, 30)) -> None:
    async def correr():
        async with app.run_test(size=tamano) as piloto:
            await piloto.pause()
            await prueba(piloto)
    asyncio.run(correr())


def texto(app: InterfazPrueba, id_: str) -> str:
    return str(app.query_one(f"#{id_}", Static).render())


def transcripcion(app: InterfazPrueba) -> list[str]:
    return [str(s.render()) for s in app.query_one("#transcripcion").query(Static)]


# ---------------------------------------------------------------- disposición

def test_las_cuatro_zonas():
    app = crear()

    async def prueba(piloto):
        zonas = [app.query_one(f"#{z}").region for z in ("cabecera", "transcripcion", "caja",
                                                         "estado")]
        assert [z.y for z in zonas] == [0, 4, 30 - zonas[3].height - 3, 30 - zonas[3].height]
        assert zonas[0].height == 4 and zonas[2].height == 3
        assert all(z.width == 100 for z in zonas)
        assert app.query_one("#logo").region[:3] == (0, 0, 8)  # columnas 1 a 8
        assert texto(app, "titulo") == "VOX Desk v4"
        assert texto(app, "motor") == "modelo-x · estandar · remoto"
        assert texto(app, "carpeta") == "~/proyecto"
        assert transcripcion(app) == ["Aviso: sale del equipo.", AVISO_PRUEBA]
        assert texto(app, "ayuda") == (
            "perfil estandar · F1 reposo · F2 pensando · F3 esperando · F4 ejecutando · "
            "F5 arranque · Esc salir")
        assert isinstance(app.focused, Input)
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
            assert app.modo == "una_linea" and not app.query_one("#logo").display
            assert texto(app, "titulo").startswith("╲╱") and "VOX Desk v4" in texto(app, "titulo")
        await piloto.resize_terminal(90, 30)
        await piloto.pause()
        assert app.modo == "imagen" and texto(app, "titulo") == "VOX Desk v4"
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
        await piloto.press("f4")
        await piloto.pause(0.1)
        assert texto(app, "logo") == "╲   ╱\n ╲ ╱ \n  ╲ ▮"
        await piloto.press("f2")
        await piloto.pause(0.1)
        assert texto(app, "logo") == "╲   ╱\n ╲ ╱ \n  ╲  "
    en_interfaz(app, prueba)


def test_logo_en_ascii():
    app = crear(codificacion="cp1252")

    async def prueba(piloto):
        assert app.modo == "ascii" and texto(app, "logo").startswith("\\   /\n \\ / ")
        assert app.query_one("#caja").has_class("ascii")
    en_interfaz(app, prueba)


def test_sin_logo():
    app = crear(CON_SIXEL, opciones=Opciones(sin_logo=True))

    async def prueba(piloto):
        await piloto.pause(0.1)
        assert not app.query_one("#logo").display and texto(app, "titulo") == "VOX Desk v4"
        assert app.reproductor.mostrados == 0
    en_interfaz(app, prueba)


def test_imagen_pintada_en_la_cabecera_y_tras_cada_refresco():
    escrito: list[str] = []
    app = crear(CON_SIXEL, escribir=escrito.append)

    async def prueba(piloto):
        await piloto.press("f1")
        await piloto.pause(0.2)
        reposo = fotogramas("reposo", (10, 20))[0]
        assert escrito[-1] == envolver_fotograma(reposo, 1, 1)
        assert escrito[-1].startswith("\x1b[?2026h\x1b7\x1b[1;1H\x1bP")
        assert escrito[-1].endswith("\x1b\\\x1b8\x1b[?2026l")
        antes = len(escrito)
        app.post_display_hook()  # Textual acaba de escribir
        assert len(escrito) == antes + 1 and escrito[-1] == escrito[-2]
    en_interfaz(app, prueba)
    antes = len(escrito)
    app.post_display_hook()  # ya cerrada: no se pinta nada en la pantalla principal
    assert len(escrito) == antes


# ---------------------------------------------------------------- reproducción y medidas

class Reloj:
    ahora = 100.0

    def __call__(self) -> float:
        return self.ahora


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
    assert reproductor.fps() == pytest.approx(30) == reproductor.fps_medios()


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
    reloj.ahora = 100 + 6 / 30 + 0.8  # un ciclo después, el mismo fotograma
    assert reproductor.avanzar() == 0


def test_medidor_de_procesador():
    reloj, proceso = Reloj(), [2.0]
    medidor = MedidorProcesador(reloj, lambda: proceso[0])
    reloj.ahora, proceso[0] = 102.0, 2.1
    assert medidor.reciente() == pytest.approx(5)
    reloj.ahora, proceso[0] = 104.0, 2.1
    assert medidor.reciente() == 0 and medidor.medio() == pytest.approx(2.5)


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
    with pytest.raises(SystemExit) as salida:
        modulo_main.main(["--prueba-interfaz"])
    assert salida.value.code == 0
    pantalla = capsys.readouterr().out
    assert pantalla.startswith("╲   ╱    VOX Desk v4\n ╲ ╱ ")
    assert "estandar · remoto" in pantalla and AVISO_PRUEBA in pantalla
    # El mismo aviso que el banner, partido en líneas por el ancho de la pantalla.
    aviso = next(l for l in modulo_main.lineas_del_banner(
        type("A", (), {"descripcion": "", "modelo": "m", "proveedor": "sdk", "local": False}),
        modulo_main.Configuracion()) if "no está en este equipo" in l)
    assert aviso in " ".join(pantalla.split())
    assert "F5" in pantalla and "│>" in pantalla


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
