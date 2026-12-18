"""Fase 6, bloque A2: /comando, /logo y que `vox` solo admite --clasico. /modelo, junto a la prueba
de capacidad, en test_capacidad.py.

Sin red, sin archivos reales y sin terminal: config.toml es un archivo de la carpeta temporal de
cada prueba y la interfaz es la de verdad en el modo sin cabeza de Textual (interfaz_falsa.py)."""

from __future__ import annotations

import asyncio
import builtins
import os
import tomllib
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from interfaz_falsa import CON_SIXEL, Reloj, abrir, crear, hasta, mandar, textos
from textual.widgets import Static

from voxdesk import __main__ as modulo_main
from voxdesk import identidad
from voxdesk import interfaz_base as modulo_base
from voxdesk.acciones import Acciones
from voxdesk.agente import Agente
from voxdesk.comandos import (CAMPOS_LOGO, DESCONOCIDO, REGISTRO, SE_VE, SIN_CABECERA, Comandos,
                              leer_opciones_de_logo)
from voxdesk.config import (ConfigInterfaz, ErrorConfiguracion, con_interfaz, desde_datos,
                            guardar_interfaz)
from voxdesk.identidad import fotogramas
from voxdesk.interfaz_base import ensamblar
from voxdesk.motor import RespuestaMotor
from voxdesk.registro import RegistroAcciones

CONFIG = ('# Mi configuración\nperfil = "estandar"\n\n# La interfaz: la de siempre.\n[interfaz]\n'
          'logo = "auto"     # auto | imagen | texto\nanimacion = true  # quieto: false\n'
          'niveles = 8\n\n[motor]  # el de casa\nproveedor = "sdk"\n# niveles = 99\n')


class CabeceraFalsa:
    """La de la interfaz, sin interfaz: anota lo que recibe y dice cómo se vería."""

    def __init__(self, interfaz: ConfigInterfaz = ConfigInterfaz(), modo: str = "texto"):
        self.interfaz, self.modo, self.recibidas = interfaz, modo, []

    def recomponer(self, interfaz: ConfigInterfaz) -> str:
        self.recibidas.append(interfaz)
        self.interfaz = interfaz
        self.modo = {"imagen": "imagen", "ascii": "ascii", "linea": "una_linea",
                     "ninguno": "ninguno"}.get(interfaz.logo, "texto")
        return self.modo


def _comandos(tmp_path, config=CONFIG, cabecera: CabeceraFalsa | None = None):
    archivo = tmp_path / "config.toml"
    if config is not None:
        archivo.write_bytes(config.encode("utf-8"))
    leida = desde_datos(tomllib.loads(config or ""), archivo)
    acciones = Acciones(lambda mensaje: "", config=leida, registro=RegistroAcciones(None))
    return SimpleNamespace(archivo=archivo, cabecera=cabecera, acciones=acciones,
                           comandos=Comandos(acciones, lambda mensaje: "", cabecera=cabecera))


# ================================================================ /comando

def test_comando_lista_exactamente_los_comandos_del_registro(tmp_path):
    respuesta = _comandos(tmp_path).comandos.ejecutar("/comando")
    titulo, *lineas = respuesta.texto.splitlines()
    assert titulo == "Comandos de VOX Desk (no los recibe el modelo):" and not respuesta.salir
    # Una línea por comando, en el orden del registro, con su uso y lo que hace.
    assert [linea.split()[0] for linea in lineas] == [c.nombre for c in REGISTRO]
    assert all(linea.startswith(f"  {c.uso} ") and linea.endswith(f"  {c.que}")
               for c, linea in zip(REGISTRO, lineas))
    assert max(map(len, lineas)) <= 80
    assert len({c.nombre for c in REGISTRO}) == len(REGISTRO)


@pytest.mark.parametrize("comando", REGISTRO, ids=lambda c: c.nombre)
def test_cada_comando_del_registro_se_atiende(tmp_path, comando):
    """Ninguno de la lista es desconocido, y ninguno llega al modelo ni al registro de acciones."""
    todo = _comandos(tmp_path, cabecera=CabeceraFalsa())
    respuesta = todo.comandos.ejecutar(comando.nombre)
    assert respuesta.texto != DESCONOCIDO and (respuesta.salir or respuesta.texto)
    assert todo.acciones.registro.entradas() == []
    assert comando.nombre.upper() in todo.comandos.ejecutar("/comando").texto.upper()


@pytest.mark.parametrize("linea", ["/ayuda", "/help", "/comandos", "/logos", "/modelos", "/salir"])
def test_lo_que_no_esta_en_el_registro_es_desconocido(tmp_path, linea):
    texto = _comandos(tmp_path).comandos.ejecutar(linea).texto
    assert texto == DESCONOCIDO == "Comando desconocido. Escribe /comando"
    assert linea not in _comandos(tmp_path).comandos.ejecutar("/comando").texto.split()


# ================================================================ /logo sin interfaz

def test_logo_sin_opciones_ensena_la_seccion_y_lo_que_admite(tmp_path):
    todo = _comandos(tmp_path, cabecera=CabeceraFalsa(ConfigInterfaz(niveles=16, medir=True)))
    lineas = todo.comandos.ejecutar("/logo").texto.splitlines()
    assert lineas[0] == "[interfaz] de esta sesión:"
    filas = {linea.split()[0]: linea.split(maxsplit=2)[1:] for linea in lineas[1:9]}
    assert list(filas) == [*CAMPOS_LOGO, "modo"]
    assert filas["logo"] == ["auto", "auto, imagen, texto, ascii, linea o ninguno"]
    assert filas["animacion"] == ["on", "on u off"] and filas["niveles"] == ["16", "8 o 16"]
    assert filas["filas"] == ["4", "4, 5 o 6"] and filas["marca"] == ["1", "1 o 2"]
    assert filas["tinta"] == ["auto", "auto o un color #rrggbb"]
    assert filas["medir"][0] == "on" and filas["modo"][1].endswith("solo en config.toml")
    assert "Se ve: texto." in lineas
    assert todo.cabecera.recibidas == [] and max(map(len, lineas)) <= 80


@pytest.mark.parametrize("linea, cambios", [
    ("/logo auto", {"logo": "auto"}), ("/logo imagen", {"logo": "imagen"}),
    ("/logo texto", {"logo": "texto"}), ("/logo ascii", {"logo": "ascii"}),
    ("/logo linea", {"logo": "linea"}), ("/logo línea", {"logo": "linea"}),
    ("/logo ninguno", {"logo": "ninguno"}),
    ("/logo animacion off", {"animacion": False}), ("/logo animación on", {"animacion": True}),
    ("/logo niveles 16", {"niveles": 16}), ("/logo filas 6", {"filas": 6}),
    ("/logo marca 2", {"marca": 2}), ("/logo tinta #FF8800", {"tinta": "#ff8800"}),
    ("/logo tinta auto", {"tinta": "auto"}), ("/logo medir on", {"medir": True}),
    ("/LOGO Imagen Niveles 16 filas 5", {"logo": "imagen", "niveles": 16, "filas": 5}),
    ("/logo medir on marca 2 tinta #00ff00 animacion off ascii",
     {"medir": True, "marca": 2, "tinta": "#00ff00", "animacion": False, "logo": "ascii"}),
])
def test_cada_opcion_y_sus_combinaciones_en_una_linea(tmp_path, linea, cambios):
    """Todo lo de la línea se aplica de una vez, solo para la sesión: config.toml no cambia."""
    todo = _comandos(tmp_path, cabecera=CabeceraFalsa(ConfigInterfaz(animacion=False,
                                                                     tinta="#123456")))
    antes = todo.archivo.read_bytes()
    respuesta = todo.comandos.ejecutar(linea)
    [nueva] = todo.cabecera.recibidas
    assert nueva == replace(ConfigInterfaz(animacion=False, tinta="#123456"), **cambios)
    assert not respuesta.aviso and respuesta.texto.endswith(f"Se ve: {_se_ve(nueva)}.")
    assert respuesta.texto.startswith("Logo hasta que cierres VOX Desk: ") or \
        respuesta.texto.startswith("Ya está así: ")
    assert todo.archivo.read_bytes() == antes


def _se_ve(interfaz: ConfigInterfaz) -> str:
    return {"imagen": "imagen", "ascii": "texto en ASCII", "linea": "en una línea",
            "ninguno": "sin logo"}.get(interfaz.logo, "texto")


def test_lo_que_ya_esta_asi_lo_dice(tmp_path):
    todo = _comandos(tmp_path, cabecera=CabeceraFalsa())
    assert todo.comandos.ejecutar("/logo auto filas 4").texto.splitlines() == [
        "Ya está así: logo auto, filas 4.", "Se ve: texto."]


@pytest.mark.parametrize("linea, motivo", [
    ("/logo filas 7", "filas 7 no vale (4, 5 o 6)."),
    ("/logo niveles 12", "niveles 12 no vale (8 o 16)."),
    ("/logo marca 3", "marca 3 no vale (1 o 2)."),
    ("/logo animacion si", "animacion si no vale (on u off)."),
    ("/logo medir true", "medir true no vale (on u off)."),
    ("/logo tinta rojo", "tinta rojo no vale (auto o un color #rrggbb)."),
    ("/logo tinta #fff", "tinta #fff no vale"),
    ("/logo tinta #ff88001", "tinta #ff88001 no vale"),
    ("/logo niveles", "falta el valor de niveles (8 o 16)."),
    ("/logo grande", "«grande» no es una opción de /logo."),
    ("/logo modo clasica", "«modo» no es una opción de /logo."),
    ("/logo imagen texto", "logo aparece dos veces."),
    ("/logo filas 5 filas 6", "filas aparece dos veces."),
    ("/logo guardar imagen", "«guardar» va al final."),
    ("/logo imagen filas 9 guardar", "filas 9 no vale"),
])
def test_un_valor_que_no_vale_avisa_en_gris_y_no_cambia_nada(tmp_path, linea, motivo):
    todo = _comandos(tmp_path, cabecera=CabeceraFalsa())
    antes = todo.archivo.read_bytes()
    respuesta = todo.comandos.ejecutar(linea)
    assert respuesta.aviso and respuesta.texto.startswith("/logo: ")
    assert motivo in respuesta.texto and "No cambia nada" in respuesta.texto
    assert todo.cabecera.recibidas == [] and todo.archivo.read_bytes() == antes


def test_leer_opciones_de_logo():
    assert leer_opciones_de_logo([]) == ({}, False)
    assert leer_opciones_de_logo(["guardar"]) == ({}, True)
    assert leer_opciones_de_logo(["linea", "medir", "off", "guardar"]) == (
        {"logo": "linea", "medir": False}, True)


# ---------------------------------------------------------------- guardar

def test_guardar_escribe_solo_esas_lineas_de_interfaz(tmp_path):
    todo = _comandos(tmp_path, cabecera=CabeceraFalsa())
    respuesta = todo.comandos.ejecutar("/logo imagen niveles 16 guardar")
    assert respuesta.texto.splitlines() == [
        "Logo para esta sesión y las siguientes: logo imagen, niveles 16.", "Se ve: imagen.",
        'Guardado en config.toml, en [interfaz]: logo = "imagen", niveles = 16.']
    # Los comentarios, el orden, los espacios y la falsa línea del [motor] siguen ahí.
    assert todo.archivo.read_text(encoding="utf-8") == CONFIG.replace(
        'logo = "auto"     #', 'logo = "imagen"     #').replace("niveles = 8\n", "niveles = 16\n")


def test_guardar_tambien_lo_cambiado_antes_en_la_sesion(tmp_path):
    """«guardar» deja en config.toml lo que se ve: lo de la línea y lo que la sesión tenga distinto
    de lo guardado. Lo que falta en la sección, al final de ella."""
    todo = _comandos(tmp_path, cabecera=CabeceraFalsa())
    todo.comandos.ejecutar("/logo filas 5 medir on")
    assert todo.archivo.read_text(encoding="utf-8") == CONFIG
    respuesta = todo.comandos.ejecutar("/logo marca 2 guardar")
    assert respuesta.texto.splitlines()[-1] == (
        "Guardado en config.toml, en [interfaz]: filas = 5, marca = 2, medir = true.")
    assert todo.archivo.read_text(encoding="utf-8") == CONFIG.replace(
        "niveles = 8\n", "niveles = 8\nfilas = 5\nmarca = 2\nmedir = true\n")
    assert todo.comandos.ejecutar("/logo guardar").texto.splitlines()[-1] == \
        "config.toml ya tiene estos valores."
    assert tomllib.loads(todo.archivo.read_text(encoding="utf-8"))["interfaz"] == {
        "logo": "auto", "animacion": True, "niveles": 8, "filas": 5, "marca": 2, "medir": True}


def test_guardar_sin_seccion_interfaz_con_crlf_y_marca_de_orden(tmp_path):
    archivo = tmp_path / "config.toml"
    texto = '\ufeff# solo esto\r\nperfil = "lectura"\r\n'
    todo = _comandos(tmp_path, config=None, cabecera=CabeceraFalsa())
    archivo.write_bytes(texto.encode("utf-8"))
    todo.comandos.ejecutar("/logo tinta #A0B1C2 animacion off guardar")
    assert archivo.read_bytes() == (texto + '\r\n[interfaz]\r\nanimacion = false\r\n'
                                    'tinta = "#a0b1c2"\r\n').encode("utf-8")


def test_si_no_se_puede_guardar_lo_dice_y_la_sesion_cambia(tmp_path):
    todo = _comandos(tmp_path, config=None, cabecera=CabeceraFalsa())
    respuesta = todo.comandos.ejecutar("/logo ninguno guardar")
    assert "No se guardó en config.toml: no existe" in respuesta.texto
    assert todo.cabecera.interfaz.logo == "ninguno" and not todo.archivo.exists()
    roto = _comandos(tmp_path, config='interfaz = {logo = "auto"}\n', cabecera=CabeceraFalsa())
    respuesta = roto.comandos.ejecutar("/logo texto guardar")
    assert "no pude cambiar [interfaz] sin tocar nada más" in respuesta.texto
    assert roto.archivo.read_text(encoding="utf-8") == 'interfaz = {logo = "auto"}\n'


@pytest.mark.parametrize("texto", [
    "", "# solo un comentario", 'perfil = "x"', CONFIG, CONFIG.replace("\n", "\r\n"),
    "[interfaz]", "[interfaz] # la mía\n\n\n[motor]\n", '[interfaz]\n"logo" = \'texto\'\n',
    '[interfaz]\nmedir = false # no\n[[otra]]\nx = 1\n',
])
def test_con_interfaz_conserva_todo_lo_demas(texto):
    cambios = {"logo": "linea", "medir": True, "tinta": "#00ff00"}
    nuevo = con_interfaz(texto, cambios)
    antes = tomllib.loads(texto)
    assert tomllib.loads(nuevo) == antes | {"interfaz": antes.get("interfaz", {}) | cambios}
    quitadas = [linea for linea in texto.splitlines() if linea not in nuevo.splitlines()]
    assert all(linea.split("=")[0].strip(' "\'') in cambios for linea in quitadas)
    assert con_interfaz(nuevo, cambios) == nuevo


@pytest.mark.parametrize("cambios", [{"modo": "clasica"}, {"filas": 7}, {"logo": "grande"},
                                     {"medir": "on"}, {"niveles": True}, {"tinta": "rojo"}])
def test_guardar_interfaz_solo_admite_valores_de_logo(tmp_path, cambios):
    archivo = tmp_path / "config.toml"
    archivo.write_text(CONFIG, encoding="utf-8")
    with pytest.raises(ValueError):
        guardar_interfaz(archivo, cambios)
    assert archivo.read_text(encoding="utf-8") == CONFIG
    with pytest.raises(ErrorConfiguracion):
        guardar_interfaz(tmp_path / "no-existe.toml", {"logo": "auto"})


# ---------------------------------------------------------------- /logo en la consola clásica

def test_logo_en_la_consola_clasica_solo_informa_y_guarda(tmp_path):
    todo = _comandos(tmp_path)
    lineas = todo.comandos.ejecutar("/logo").texto.splitlines()
    assert lineas[0] == "[interfaz] de esta sesión:" and "Se ve:" not in " ".join(lineas)
    assert " ".join(lineas[10:]) == f"{SIN_CABECERA} Por ejemplo: /logo imagen niveles 16 filas 5 guardar"
    assert "Vale hasta que cierres" not in " ".join(lineas)
    respuesta = todo.comandos.ejecutar("/logo imagen filas 5")
    assert respuesta.texto.startswith(SIN_CABECERA) and not respuesta.aviso
    assert respuesta.texto.endswith("/logo imagen filas 5 guardar")
    assert todo.archivo.read_text(encoding="utf-8") == CONFIG
    respuesta = todo.comandos.ejecutar("/logo imagen filas 5 guardar")
    assert respuesta.texto == ('Guardado en config.toml, en [interfaz]: logo = "imagen", filas = 5.'
                               " Se verá al abrir la interfaz a pantalla completa.")
    assert tomllib.loads(todo.archivo.read_text(encoding="utf-8"))["interfaz"]["filas"] == 5
    assert todo.comandos.ejecutar("/logo").texto.splitlines()[1].split()[:2] == ["logo", "imagen"]
    assert todo.comandos.ejecutar("/logo filas 7").aviso


def test_logo_en_el_bucle_de_la_consola_clasica(tmp_path, monkeypatch, capsys):
    archivo = tmp_path / "config.toml"
    archivo.write_text(CONFIG, encoding="utf-8")
    lineas = iter(["/logo", "/logo linea guardar", "/logo marca 9", "/exit"])
    monkeypatch.setattr(builtins, "input", lambda mensaje="": next(lineas))
    recibido = []

    class Motor:
        descripcion, modelo, esfuerzo, proveedor, url_base, local = "g", "m", "", "x", "", True

        async def abrir(self):
            pass

        async def cerrar(self):
            pass

        async def responder(self, system, mensajes, herramientas):
            recibido.append(mensajes)
            return RespuestaMotor(textos=["Hola."])
    monkeypatch.setattr(modulo_main, "crear_agente",
                        lambda dir_app, acciones, **otros: Agente(Motor(), "P", acciones))
    config = desde_datos(tomllib.loads(CONFIG), archivo)
    asyncio.run(modulo_main.bucle(config))
    salida = capsys.readouterr().out
    assert "/comando para ver los comandos" in salida and "[interfaz] de esta sesión:" in salida
    assert 'Guardado en config.toml, en [interfaz]: logo = "linea".' in salida
    assert "/logo: marca 9 no vale (1 o 2)." in salida and recibido == []
    assert 'logo = "linea"     # auto | imagen | texto' in archivo.read_text(encoding="utf-8")


def test_en_la_clasica_si_no_se_guarda_no_cambia_nada(tmp_path):
    todo = _comandos(tmp_path, config=None)
    respuesta = todo.comandos.ejecutar("/logo ninguno guardar")
    assert respuesta.texto == "No se guardó en config.toml: no existe; copia config.ejemplo.toml " \
                              "para crearlo."
    assert todo.comandos.ejecutar("/logo").texto.splitlines()[1].split()[:2] == ["logo", "auto"]


# ================================================================ /logo en la interfaz real

def pantalla(app) -> list[str]:
    return [tira.text.rstrip() for tira in app.screen._compositor.render_strips()]


def del_logo(escrito: list[bytes]) -> list[bytes]:
    """Lo escrito en la esquina de la cabecera; lo demás son las marcas de las órdenes."""
    esquina = ensamblar("")[:ensamblar("").index(b"\x1b8")]
    return [datos for datos in escrito if datos.startswith(esquina)]


@pytest.mark.parametrize("inicial, linea, dicho, modo, cabecera", [
    (ConfigInterfaz(), "/logo linea", "logo linea", "una_linea", "╲╱▮       VOX Desk  v4"),
    (ConfigInterfaz(), "/logo ninguno", "logo ninguno", "ninguno", "VOX Desk  v4"),
    (ConfigInterfaz(), "/logo ascii", "logo ascii", "ascii", "\\    /    VOX Desk  v4"),
    (ConfigInterfaz(), "/logo texto", "logo texto", "texto", "╲    ╱    VOX Desk  v4"),
    (ConfigInterfaz(logo="texto"), "/logo imagen", "logo imagen", "imagen",
     "          VOX Desk  v4"),
    (ConfigInterfaz(logo="texto"), "/logo auto", "logo auto", "imagen", "          VOX Desk  v4"),
    (ConfigInterfaz(), "/logo filas 6", "filas 6", "imagen", "              VOX Desk  v4"),
    (ConfigInterfaz(logo="ninguno"), "/logo imagen filas 5", "logo imagen, filas 5", "imagen",
     "            VOX Desk  v4"),
])
def test_cada_logo_recompone_la_cabecera_al_momento(inicial, linea, dicho, modo, cabecera):
    app = crear(respuestas=CON_SIXEL, interfaz=replace(inicial, animacion=False),
                escribir=lambda datos: None)

    async def prueba(piloto):
        await mandar(piloto, linea)
        assert app.modo == modo and pantalla(app)[0] == cabecera
        filas = app.interfaz.filas if modo == "imagen" else 4
        assert app.query_one("#cabecera").region.height == filas
        assert app.query_one("#caja").has_class("ascii") is (modo == "ascii")
        assert app.query_one("#logo").display is (modo != "ninguno")
        assert textos(app)[-3:] == [f"Logo hasta que cierres VOX Desk: {dicho}.",
                                    f"Se ve: {SE_VE[modo]}.", ""]
    abrir(app, prueba)


@pytest.mark.parametrize("linea, argumentos", [
    ("/logo niveles 16", {"niveles": 16}),
    ("/logo filas 5", {"filas": 5}),
    ("/logo tinta #ff8800", {"tinta": (255, 136, 0)}),
    ("/logo niveles 16 filas 6 tinta #ff8800", {"niveles": 16, "filas": 6, "tinta": (255, 136, 0)}),
])
def test_la_imagen_nueva_se_pinta_sin_reabrir(linea, argumentos):
    escrito: list[bytes] = []
    app = crear(respuestas=CON_SIXEL, interfaz=ConfigInterfaz(animacion=False),
                escribir=escrito.append)

    async def prueba(piloto):
        assert del_logo(escrito)[-1] == ensamblar(fotogramas("reposo", (10, 20))[0])
        await mandar(piloto, linea)
        await piloto.pause(0.1)
        tinta = argumentos.get("tinta", (0xE6, 0xE6, 0xE6))
        final = fotogramas("reposo", (10, 20), tinta, (12, 12, 12), argumentos.get("niveles", 8),
                           argumentos.get("filas", 4))[0]
        assert del_logo(escrito)[-1] == ensamblar(final)
    abrir(app, prueba)


def test_marca_de_dos_filas_al_momento():
    escrito: list[bytes] = []
    app = crear("Hola.", respuestas=CON_SIXEL, interfaz=ConfigInterfaz(animacion=False),
                escribir=escrito.append)

    async def prueba(piloto):
        await mandar(piloto, "/logo marca 2")
        # La propia orden ya lleva el margen de dos filas: 5 columnas y una línea debajo.
        i = textos(app).index("     /logo marca 2")
        assert textos(app)[i + 1] == ""
        escrito.clear()
        app.transcripcion.refresh()
        await piloto.pause(0.1)
        filas = app.transcripcion.filas_de_ordenes()
        assert filas and ensamblar(identidad.marca(2, (10, 20)), filas) in escrito
    abrir(app, prueba)


def test_la_cache_de_fotogramas_solo_se_regenera_si_cambian_niveles_filas_marca_o_tinta(
        monkeypatch):
    calculados = {"logo": 0, "marca": 0}
    cuadros, marca = modulo_base.cuadros, identidad.marca

    def contar(que, funcion):
        def contada(*argumentos):
            calculados[que] += 1
            return funcion(*argumentos)
        return contada
    monkeypatch.setattr(modulo_base, "cuadros", contar("logo", cuadros))
    monkeypatch.setattr(identidad, "marca", contar("marca", marca))
    app = crear(respuestas=CON_SIXEL, escribir=lambda datos: None)
    estados = len(identidad.DURACION)

    async def prueba(piloto):
        assert calculados == {"logo": estados, "marca": 1}
        for linea, logo, de_la_marca in (
                ("/logo texto", 0, 0), ("/logo imagen", 0, 0), ("/logo animacion off", 0, 0),
                ("/logo animacion on", 0, 0), ("/logo medir on", 0, 0), ("/logo linea", 0, 0),
                ("/logo ninguno", 0, 0), ("/logo auto medir off", 0, 0),
                ("/logo niveles 16", estados, 1), ("/logo filas 5", estados, 0),
                ("/logo marca 2", 0, 1), ("/logo tinta #ff8800", estados, 1),
                ("/logo filas 5 marca 2", 0, 0),
                ("/logo niveles 8 filas 4 marca 1 tinta auto", estados, 1)):
            antes, listos = dict(calculados), app._listos
            await mandar(piloto, linea)
            assert (calculados["logo"] - antes["logo"], calculados["marca"] - antes["marca"]) == \
                (logo, de_la_marca), linea
            assert (app._listos is listos) is (logo == 0), linea
    abrir(app, prueba)


def test_logo_no_reinicia_la_animacion_de_arranque():
    """Con el reloj de la animación a mano: el hilo del logo solo avanza cuando él avanza. /logo
    recompone la cabecera con el mismo reproductor y el mismo reloj; como cualquier comando, al
    terminar deja el logo en reposo, nunca otra vez en «arranque»."""
    reloj = Reloj()
    app = crear(respuestas=CON_SIXEL, escribir=lambda datos: None, reloj=reloj)

    async def avanzar(piloto, fotogramas_):
        reloj.ahora += fotogramas_ / 30
        numero = app.reproductor._numero
        await hasta(piloto, lambda: app.reproductor._numero > numero)

    async def prueba(piloto):
        reproductor = app.reproductor
        await avanzar(piloto, 10)
        assert reproductor.estado == "arranque"
        for linea in ("/logo niveles 16 filas 5", "/logo animacion off", "/logo animacion on",
                      "/logo texto", "/logo imagen", "/logo ninguno", "/logo auto"):
            mostrados, numero = reproductor.mostrados, reproductor._numero
            await mandar(piloto, linea)
            assert app.reproductor is reproductor and reproductor.estado != "arranque", linea
            if not app._compas.en_marcha:  # animacion off y ninguno: sin hilo, nada avanza
                assert linea in ("/logo animacion off", "/logo ninguno")
                continue
            await avanzar(piloto, 1)
            # El mismo reloj: ni la cuenta ni la rejilla vuelven a cero.
            assert reproductor.mostrados == mostrados + 1 and reproductor._numero == numero + 1
        assert "arranque" not in app.estados and set(app.estados) == {"reposo"}
    abrir(app, prueba)


def test_animacion_off_para_el_hilo_y_on_lo_reanuda():
    escrito: list[bytes] = []
    app = crear(respuestas=CON_SIXEL, escribir=escrito.append)

    async def prueba(piloto):
        assert app._compas.en_marcha
        await mandar(piloto, "/logo animacion off")
        assert not app._compas.en_marcha
        await piloto.pause(0.1)
        # La imagen final, y nada más.
        assert del_logo(escrito)[-1] == ensamblar(fotogramas("reposo", (10, 20))[0])
        quieto = len(escrito)
        await piloto.pause(0.2)
        assert len(escrito) == quieto
        await mandar(piloto, "/logo animacion on")
        assert app._compas.en_marcha
        await mandar(piloto, "/logo ninguno")
        assert not app._compas.en_marcha  # sin logo, nada que animar
    abrir(app, prueba)


def test_medir_on_y_off(monkeypatch):
    monkeypatch.setattr(modulo_base, "VENTANA_MEDIDAS", 0.2)
    app = crear()

    async def prueba(piloto):
        medidas = app.query_one("#medidas", Static)
        assert not medidas.display
        await mandar(piloto, "/logo medir on")
        assert medidas.display and str(medidas.render()) == "midiendo…"
        await hasta(piloto, lambda: "fps" in str(medidas.render()))
        await mandar(piloto, "/logo medir off")
        assert not medidas.display and app._medicion is None
    abrir(app, prueba)


def test_un_valor_que_no_vale_en_la_interfaz_va_en_gris():
    app = crear(respuestas=CON_SIXEL, escribir=lambda datos: None)

    async def prueba(piloto):
        antes = (app.interfaz, pantalla(app)[:4])
        await mandar(piloto, "/logo imagen filas 9")
        avisos = [linea.texto for linea in app.transcripcion._lineas if linea.tipo == "aviso"]
        assert any(t.startswith("/logo: filas 9 no vale") for t in avisos)
        assert (app.interfaz, pantalla(app)[:4]) == antes
    abrir(app, prueba)


def test_logo_guardar_desde_la_interfaz(monkeypatch):
    archivo = Path(os.environ["VOXDESK_CONFIG"])
    archivo.write_text(CONFIG, encoding="utf-8")
    app = crear(respuestas=CON_SIXEL, escribir=lambda datos: None)

    async def prueba(piloto):
        await mandar(piloto, "/logo filas 6 guardar")
        assert app.interfaz.filas == 6 and app.query_one("#cabecera").region.height == 6
        assert 'Guardado en config.toml, en [interfaz]: filas = 6.' in textos(app)
    abrir(app, prueba)
    assert archivo.read_text(encoding="utf-8") == CONFIG.replace("niveles = 8\n",
                                                                 "niveles = 8\nfilas = 6\n")


# ================================================================ vox: solo --clasico

@pytest.mark.parametrize("opcion", ["--prueba-interfaz", "--silencioso", "--sin-logo",
                                    "--probar-modelo", "--otra"])
def test_vox_rechaza_las_opciones_que_no_existen(monkeypatch, capsys, opcion):
    def prohibido(*args, **kwargs):
        raise AssertionError("con una opción desconocida no arranca nada")
    for nombre in ("preparar_configuracion", "comprobar_motor", "bucle", "abrir_interfaz"):
        monkeypatch.setattr(modulo_main, nombre, prohibido)
    monkeypatch.setattr(modulo_main, "preparar_consola", lambda: None)
    with pytest.raises(SystemExit) as salida:
        modulo_main.main([opcion])
    assert salida.value.code == 2
    error = capsys.readouterr().err
    assert f"opción desconocida: {opcion}" in error and "[--clasico]" in error


def test_la_ayuda_de_vox_solo_tiene_clasico(capsys):
    with pytest.raises(SystemExit) as salida:
        modulo_main.main(["--help"])
    assert salida.value.code == 0
    ayuda = capsys.readouterr().out
    assert "--clasico" in ayuda and "/comando" in ayuda
    for quitada in ("--prueba-interfaz", "--silencioso", "--sin-logo", "--probar-modelo"):
        assert quitada not in ayuda
    assert not any(nombre.startswith("probar_interfaz") for nombre in dir(modulo_main))


def test_ya_no_hay_interfaz_de_prueba():
    import importlib.util
    assert importlib.util.find_spec("voxdesk.interfaz_prueba") is None
    assert not hasattr(identidad, "Opciones")

