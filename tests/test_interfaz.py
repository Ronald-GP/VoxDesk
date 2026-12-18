"""La interfaz de `vox` a pantalla completa (fase 6b-C), con el modo sin cabeza de Textual: sin
terminal, sin red y sin archivos reales. El agente y la puerta son los de verdad; el motor responde
con un guion y las acciones de archivos solo crean carpetas en la carpeta temporal de la prueba."""

from __future__ import annotations

import asyncio
import re
import threading
import time
from pathlib import Path

import pytest
from textual.app import App
from textual.widgets import Input, Static

from voxdesk import __main__ as modulo_main
from voxdesk import identidad
from voxdesk import interfaz as modulo_interfaz
from voxdesk.acciones import Acciones, Resultado
from voxdesk.agente import SIN_PENDIENTE, Agente
from voxdesk.config import ConfigInterfaz, Configuracion
from voxdesk.identidad import DatosTerminal, Respuestas
from voxdesk.interfaz import (CANCELADO, NOTA_CANCELADO, PENSANDO, PLAN_DESCARTADO,
                              RUEDA_COMO_FLECHAS, RUEDA_NORMAL, Interfaz, lo_que_se_hizo)
from voxdesk.interfaz_base import DatosInterfaz
from voxdesk.motor import ErrorMotor, Llamada, RespuestaMotor
from voxdesk.registro import RegistroAcciones

DATOS = DatosInterfaz("modelo-x", "estandar", False, "~/proyecto", ("Aviso: sale del equipo.",))
CON_SIXEL = Respuestas(da1=(62, 4), celda=(10, 20), fondo=(12, 12, 12))


class MotorGuion:
    """Cada paso: un texto, una lista de llamadas [(acción, parámetros)] o una función async que
    devuelve una de las dos cosas."""

    descripcion, modelo, esfuerzo, proveedor, url_base, local = "guion", "m", "", "x", "", True

    def __init__(self, *pasos):
        self.pasos, self.abierto, self.pedidos = list(pasos), None, []

    async def abrir(self):
        self.abierto = True

    async def cerrar(self):
        self.abierto = False

    async def responder(self, system, mensajes, herramientas):
        self.pedidos.append([dict(m) for m in mensajes])
        paso = self.pasos.pop(0)
        if callable(paso):
            paso = await paso()
        if isinstance(paso, str):
            return RespuestaMotor(textos=[paso])
        return RespuestaMotor(fin="herramientas", llamadas=[
            Llamada(str(n), "ejecutar_accion", {"accion": a, "parametros": p})
            for n, (a, p) in enumerate(paso)])


async def sin_fin():
    await asyncio.sleep(60)


class Reloj:
    ahora = 100.0

    def __call__(self) -> float:
        return self.ahora


def crear(*pasos, columnas=100, respuestas=Respuestas(), codificacion="utf-8", datos=DATOS,
          preparar=lambda acciones: None, **otros) -> Interfaz:
    def piezas(interfaz):
        acciones = Acciones(confirmar=interfaz.confirmar, cuenta_atras=interfaz.cuenta_atras,
                            registro=RegistroAcciones(None), config=Configuracion())
        preparar(acciones)
        return acciones, Agente(MotorGuion(*pasos), "prompt", acciones, eventos=interfaz)
    app = Interfaz(piezas, datos, DatosTerminal(True, columnas, codificacion), {},
                   respuestas=respuestas, **otros)
    app.estados = []
    cambiar = app.reproductor.cambiar
    app.reproductor.cambiar = lambda estado: (app.estados.append(estado), cambiar(estado))
    return app


def abrir(app: Interfaz, prueba, tamano=(100, 30)) -> None:
    async def correr():
        async with app.run_test(size=tamano) as piloto:
            await piloto.pause()
            await prueba(piloto)
    asyncio.run(correr())


async def hasta(piloto, condicion, limite=5.0) -> None:
    final = time.monotonic() + limite
    while not condicion():
        assert time.monotonic() < final, "no llegó a pasar"
        await piloto.pause(0.02)


async def escribir(piloto, texto: str) -> None:
    piloto.app.query_one(Input).value = texto
    await piloto.press("enter")
    await piloto.pause()


async def ordenar(piloto, texto: str) -> None:
    """Escribe una orden y espera a que termine."""
    await escribir(piloto, texto)
    await hasta(piloto, lambda: piloto.app._envio is None)
    await piloto.pause()


def textos(app: Interfaz) -> list[str]:
    return app.transcripcion.textos()


def estado(app: Interfaz) -> str:
    return str(app.query_one("#ayuda", Static).render())


def carpeta(tmp_path: Path, nombre: str) -> tuple[str, dict[str, str]]:
    return "crear_carpeta", {"ruta_padre": tmp_path.as_posix(), "nombre": nombre}


# ---------------------------------------------------------------- transcripción y estados

def test_una_orden_y_su_respuesta():
    seguir = asyncio.Event()

    async def responder():
        await seguir.wait()
        return "Entendí: saludar.\nHola."
    app = crear(responder)

    async def prueba(piloto):
        assert textos(app) == ["Aviso: sale del equipo.", ""]
        assert app.agente.motor.abierto
        await escribir(piloto, "hola")
        await hasta(piloto, lambda: app.estados == ["pensando"])
        assert textos(app)[2:] == ["V▮ hola", PENSANDO]
        assert app.query_one(Input).disabled
        seguir.set()
        await hasta(piloto, lambda: app._envio is None)
        assert textos(app)[2:] == ["V▮ hola", "Entendí: saludar.", "Hola.", ""]
        assert app.estados == ["pensando", "reposo"]
        assert not app.query_one(Input).disabled and app.focused is app.query_one(Input)
        assert [(e["orden"], e["accion"], e["resultado"])
                for e in app.acciones.registro.entradas()] == [
                    ("hola", "sin acción", "Entendí: saludar.")]
    abrir(app, prueba)
    assert app.agente.motor.abierto is False


def test_la_misma_pantalla_que_la_prueba():
    app = crear()

    async def prueba(piloto):
        zonas = [app.query_one(f"#{z}").region for z in ("cabecera", "transcripcion", "caja",
                                                         "estado")]
        assert [(z.y, z.height) for z in zonas] == [(0, 4), (4, 22), (26, 3), (29, 1)]
        assert estado(app) == "perfil estandar · /exit salir · Esc cancelar"
        assert app.query_one("#directorio").region.right == 100
        assert not app.query("#medidas")
        await piloto.resize_terminal(46, 20)
        await piloto.pause()
        assert estado(app) == "perfil estandar · /exit salir · Esc cancelar"
        assert not app.query_one("#directorio").display  # no cabe
        await piloto.resize_terminal(30, 20)
        await piloto.pause()
        assert estado(app) == "/exit salir · Esc cancelar"
    abrir(app, prueba)


@pytest.mark.parametrize("otros, marca, ancho", [
    ({}, "V▮ ", 70), ({"codificacion": "cp1252"}, "V_ ", 70),
    ({"interfaz": ConfigInterfaz(logo="ascii")}, "V_ ", 70), ({}, "V▮ ", 50),
])
def test_marca_en_texto_solo_en_la_primera_linea(otros, marca, ancho):
    """También con la ventana estrecha, donde el logo va en una línea."""
    app = crear("Vale.", columnas=ancho, **otros)

    async def prueba(piloto):
        await ordenar(piloto, "palabra " * 20)
        por_linea = (ancho - 1 - 3 + 1) // 8  # sin la barra de desplazamiento ni la marca
        lineas = textos(app)[2:-2]
        assert lineas[0] == marca + " ".join(["palabra"] * por_linea)
        assert all(linea.startswith("   palabra") for linea in lineas[1:]) and len(lineas) > 2
        assert textos(app)[-2:] == ["Vale.", ""]
    abrir(app, prueba, tamano=(ancho, 20))


def test_las_respuestas_se_parten_por_palabras():
    app = crear("Plan:\n  1. Abrir la carpeta de las facturas\nabcdefghijklmnopqrstuvwxyz0123456789")

    async def prueba(piloto):
        await ordenar(piloto, "x")
        assert textos(app)[3:] == ["Plan:", "  1. Abrir la carpeta de las", "facturas",
                                   "abcdefghijklmnopqrstuvwxyz012", "3456789", ""]
        await piloto.resize_terminal(60, 20)
        await piloto.pause()
        assert textos(app)[4:6] == ["  1. Abrir la carpeta de las facturas",
                                    "abcdefghijklmnopqrstuvwxyz0123456789"]
    abrir(app, prueba, tamano=(30, 20))


def test_un_texto_con_secuencias_de_escape_no_llega_a_la_terminal():
    app = crear("rojo \x1b[31m y \x1b]0;título\x07 fin\tya")

    async def prueba(piloto):
        await ordenar(piloto, "x")
        assert not any(c in textos(app)[3] for c in "\x1b\x07\t")
        assert textos(app)[3].startswith("rojo [31m y ]0;título fin")
    abrir(app, prueba)


def test_los_avisos_del_motor_van_a_la_transcripcion():
    async def con_aviso():
        from voxdesk.motor import _aviso_en_consola
        _aviso_en_consola("reintento 2 de 8 en 2 s.")
        await asyncio.sleep(0.05)
        return "Hecho."
    app = crear(con_aviso)

    async def prueba(piloto):
        await ordenar(piloto, "x")
        assert textos(app)[2:] == ["V▮ x", "Aviso: reintento 2 de 8 en 2 s.", "Hecho.", ""]
    abrir(app, prueba)


# ---------------------------------------------------------------- marcas con imagen

def filas_pintadas(escrito: list[bytes], lado: int) -> list[list[int]]:
    """Por escritura de marcas, las filas de la pantalla donde se pintan."""
    raster = f'\x1bP0;0;0q"1;1;{lado};{lado}#'.encode()
    return [[int(f) for f in re.findall(rb"\x1b\[(\d+);1H" + re.escape(raster), datos)]
            for datos in escrito if raster in datos]


def test_marca_de_una_fila_con_imagen():
    escrito: list[bytes] = []
    app = crear("Vale.", "Bien.", respuestas=CON_SIXEL, escribir=escrito.append)

    async def prueba(piloto):
        await ordenar(piloto, "hola")
        await ordenar(piloto, "adiós a todos")
        assert textos(app)[2:] == ["   hola", "Vale.", "", "   adiós a todos", "Bien.", ""]
        # La cabecera ocupa las filas 1 a 4 y hay dos líneas de avisos.
        assert app.transcripcion.filas_de_ordenes() == [7, 10]
        assert filas_pintadas(escrito, 20)[-1] == [7, 10]
        marcas = next(d for d in reversed(escrito) if b'"1;1;20;20#' in d)
        assert marcas.startswith(b"\x1b[?2026h\x1b7") and marcas.endswith(b"\x1b8\x1b[?2026l")
        # Escribir en la caja no redibuja la transcripción: no se repiten.
        antes = len(filas_pintadas(escrito, 20))
        await piloto.press(*"abc")
        await piloto.pause(0.1)
        assert len(filas_pintadas(escrito, 20)) == antes
    abrir(app, prueba)


def test_marca_de_dos_filas():
    escrito: list[bytes] = []
    app = crear("Vale.", respuestas=CON_SIXEL, escribir=escrito.append,
                interfaz=ConfigInterfaz(marca=2))

    async def prueba(piloto):
        await ordenar(piloto, "hola")
        assert textos(app)[2:] == ["     hola", "", "Vale.", ""]  # la orden, en la columna 6
        assert filas_pintadas(escrito, 40)[-1] == [7]
    abrir(app, prueba)


@pytest.mark.parametrize("filas, celda, lado", [(1, (10, 20), 20), (2, (10, 20), 40),
                                                (1, (12, 24), 24), (2, (7, 17), 34)])
def test_tamano_de_la_marca(filas, celda, lado):
    """Cuadrada, de 1 o 2 filas de alto, y sin llegar a la columna de la orden."""
    datos = identidad.marca(filas, celda)
    assert f'q"1;1;{lado};{lado}#' in datos
    assert lado <= identidad.columnas_de_la_marca(filas) * celda[0]
    assert identidad.marca(filas, celda) is datos  # un solo fotograma, en caché
    assert identidad.marca(filas, celda, niveles=16) != datos


def test_el_recorte_amplia_el_dibujo():
    entero = identidad.primitivas("arranque", identidad.DURACION["arranque"])
    recortado = identidad.recortar(entero)
    assert (recortado[0].x1, recortado[0].y1) == pytest.approx((3 * 64 / 42, 3 * 64 / 42))
    assert recortado[0].grosor == pytest.approx(5 * 64 / 42)
    tinta = [sum(v > 0 for v in identidad.rasterizar(lista, 20)) for lista in (entero, recortado)]
    assert tinta[1] > 1.5 * tinta[0]


def test_el_recorte_no_corta_el_dibujo():
    """La ventana va de 11 a 53 en x y de 13 a 55 en y. El pie del cursor llega a 54,5."""
    lado = 420  # 10 píxeles por unidad de la ventana
    pixeles = identidad.rasterizar(
        identidad.recortar(identidad.primitivas("arranque", identidad.DURACION["arranque"])), lado)
    con_tinta = [n for n, v in enumerate(pixeles) if v]
    filas, columnas = [n // lado for n in con_tinta], [n % lado for n in con_tinta]
    assert (max(filas) + 1) / 10 + 13 == pytest.approx(54.5, abs=0.15)
    assert 0 < min(filas) and 0 < min(columnas) and max(columnas) < lado - 1


def test_al_desplazar_las_marcas_van_a_su_sitio_nuevo():
    """Cada vez que Textual dibuja la transcripción, se pinta en las filas de ahora y en ninguna
    otra: donde ya no hay una orden, lo último que se ha escrito es el texto."""
    escrito: list[bytes] = []
    app = crear(*[f"Respuesta {n}.\ndos\ntres" for n in range(8)], respuestas=CON_SIXEL,
                escribir=escrito.append)

    async def prueba(piloto):
        for n in range(8):
            await ordenar(piloto, f"orden {n}")
        lista = app.transcripcion
        assert len(textos(app)) == 2 + 8 * 5 and lista.region.height == 13

        def esperadas():
            arriba = lista.scroll_offset.y
            return [5 + n for n, t in enumerate(textos(app)[arriba:arriba + lista.region.height])
                    if t.startswith("   orden")]
        vistas = [esperadas()]
        assert vistas[0] and filas_pintadas(escrito, 20)[-1] == vistas[0]
        for tecla in ("up", "up", "down", "pageup", "pagedown", "end"):
            escrito.clear()
            await piloto.press(tecla)
            await piloto.pause(0.1)
            pintadas = filas_pintadas(escrito, 20)
            assert lista.filas_de_ordenes() == esperadas(), tecla
            assert pintadas and all(f == esperadas() for f in pintadas), tecla
            vistas.append(esperadas())
        # «up» baja las marcas una fila: la de antes ya no recibe imagen.
        assert vistas[1][-1] == vistas[0][-1] + 1 and vistas[0][-1] not in vistas[1]
        assert vistas[-1] == vistas[0]
        await piloto.resize_terminal(100, 30)
        await piloto.pause(0.1)
        assert filas_pintadas(escrito, 20)[-1] == esperadas() and len(esperadas()) > len(vistas[0])
        await piloto.resize_terminal(50, 30)  # el logo pasa a texto: ninguna imagen
        await piloto.pause(0.1)
        escrito.clear()
        await piloto.press("up")
        await piloto.pause(0.1)
        assert filas_pintadas(escrito, 20) == [] and "V▮ orden 7" in textos(app)
    abrir(app, prueba, tamano=(100, 21))


def test_una_marca_de_dos_filas_que_no_cabe_entera_no_se_pinta():
    app = crear(*["a\nb\nc"] * 4, respuestas=CON_SIXEL, escribir=lambda datos: None,
                interfaz=ConfigInterfaz(marca=2))

    async def prueba(piloto):
        for n in range(4):
            await ordenar(piloto, f"orden {n}")
        lista = app.transcripcion
        ultima = lista.region.bottom
        vistas = set()
        for _ in range(12):
            await piloto.press("up")
            await piloto.pause()
            vistas |= set(lista.filas_de_ordenes())
        assert ultima - 1 in vistas and ultima not in vistas  # la segunda fila pisaría la caja
    abrir(app, prueba, tamano=(100, 18))


# ---------------------------------------------------------------- desplazamiento y límite

def test_sigue_el_final_hasta_que_el_usuario_sube():
    app = crear(*["\n".join(f"línea {n}" for n in range(30))] * 3)

    async def prueba(piloto):
        lista = app.transcripcion
        await ordenar(piloto, "uno")
        assert lista.scroll_offset.y == lista.max_scroll_y > 0
        await piloto.press("pageup")
        arriba = lista.scroll_offset.y
        assert arriba < lista.max_scroll_y and not lista.siguiendo
        lista.aviso("un aviso")  # llega algo: la vista no se mueve
        await piloto.pause()
        assert lista.scroll_offset.y == arriba
        await piloto.press("end")
        assert lista.scroll_offset.y == lista.max_scroll_y and lista.siguiendo
        await piloto.press("pageup", "pagedown")  # bajar hasta el final también la reengancha
        assert lista.siguiendo
        await piloto.press("pageup")
        await ordenar(piloto, "dos")  # lo que escribe el usuario se ve siempre
        assert lista.scroll_offset.y == lista.max_scroll_y
    abrir(app, prueba)


def test_limite_de_lineas_en_memoria(monkeypatch):
    from voxdesk import transcripcion
    assert transcripcion.MAXIMO_DE_LINEAS == 5000
    monkeypatch.setattr(transcripcion, "MAXIMO_DE_LINEAS", 50)
    app = crear()

    async def prueba(piloto):
        lista = app.transcripcion
        for n in range(60):
            lista.respuesta(f"línea {n}")
        assert textos(app) == [f"línea {n}" for n in range(10, 60)]
        lista.desplazar(-15)
        await piloto.pause()
        primera = textos(app)[lista.scroll_offset.y]
        lista.respuesta("a\nb\nc")  # se descartan 3 de arriba: se sigue viendo lo mismo
        await piloto.pause()
        assert textos(app)[lista.scroll_offset.y] == primera and len(textos(app)) == 50
    abrir(app, prueba)


# ---------------------------------------------------------------- Plan y confirmaciones

def test_plan_y_si(tmp_path):
    app = crear([carpeta(tmp_path, "fotos")], "Entendí: crear «fotos».", "Resultado: creada.")

    async def prueba(piloto):
        await ordenar(piloto, "crea fotos")
        assert app.estados == ["pensando", "ejecutando", "pensando", "esperando"]
        assert any(t.startswith("1. Crea una carpeta → ") for t in textos(app))
        assert estado(app) == "perfil estandar · esperando «sí» · Esc cancelar"
        app.estados.clear()
        await escribir(piloto, "sí")
        await hasta(piloto, lambda: app._pregunta is not None)
        # La pregunta de la puerta, tal cual, y la caja lista para contestar.
        assert textos(app)[-5:] == ["V▮ sí", "VOX Desk va a hacer esto:", "Crear la carpeta:",
                                    f"  {tmp_path / 'fotos'}", "¿Confirmas? (sí/no):"]
        caja = app.query_one(Input)
        assert caja.placeholder == "sí / no" and not caja.disabled and app.focused is caja
        assert app.estados == ["ejecutando", "esperando"] and not (tmp_path / "fotos").exists()
        await ordenar(piloto, "sí")
        assert (tmp_path / "fotos").is_dir()
        assert app.estados == ["ejecutando", "esperando", "ejecutando", "pensando", "reposo"]
        assert textos(app)[-3:] == ["V▮ sí", "Resultado: creada.", ""]
        assert caja.placeholder == "" and "/exit" in estado(app)
        assert [e["accion"] for e in app.acciones.registro.entradas()] == ["crear_carpeta"] * 2
    abrir(app, prueba, tamano=(300, 30))


def en_la_accion(funcion):
    """Acciones simuladas: la única llama a `funcion(acciones)` desde el hilo de la acción."""
    def preparar(acciones):
        def ejecutar(nombre, argumentos):
            funcion(acciones)
            return Resultado("hecho: eso")
        acciones.ejecutar = ejecutar
    return preparar


@pytest.mark.parametrize("mensaje, pista, teclas, recibida", [
    ("VOX Desk va a ejecutar:\n  x\n¿Confirmas? (sí/no): ", "sí / no", "sí", "sí"),
    ("VOX Desk va a hacer esto:\n(sí/no)\nEscribe «confirmo» para continuar: ", "confirmo",
     " Confirmo ", " Confirmo "),
    ("¿Confirmas? (sí/no): ", "sí / no", None, ""),
])
def test_confirmacion_desde_el_hilo_de_la_accion(mensaje, pista, teclas, recibida):
    recibido: list = []
    app = crear([("cache_dns", {})], "Listo.", preparar=en_la_accion(
        lambda acciones: recibido.append((threading.current_thread() is threading.main_thread(),
                                          acciones.puerta._preguntar(mensaje)))))

    async def prueba(piloto):
        await escribir(piloto, "limpia eso")
        await hasta(piloto, lambda: app._pregunta is not None)
        assert app.query_one(Input).placeholder == pista
        assert app.reproductor.estado == "esperando"
        if teclas is None:
            app.query_one(Input).value = "a medias"
            await piloto.press("escape")
        else:
            await escribir(piloto, teclas)
        await hasta(piloto, lambda: app._envio is None)
        assert recibido == [(False, recibida)]  # la línea tal cual; con Esc, vacía
        assert textos(app)[-2:] == ["Listo.", ""] and app.query_one(Input).value == ""
        assert CANCELADO not in textos(app)  # Esc contesta a la pregunta: el turno sigue
    abrir(app, prueba)


def test_si_la_interfaz_se_cierra_no_se_confirma_nada():
    recibido: list = []
    app = crear([("cache_dns", {})], "Listo.", preparar=en_la_accion(
        lambda acciones: recibido.append(acciones.puerta._preguntar("¿Confirmas? (sí/no): "))))

    async def prueba(piloto):
        await escribir(piloto, "limpia eso")
        await hasta(piloto, lambda: app._pregunta is not None)
        app.exit()
    abrir(app, prueba)
    assert app.confirmar("¿Confirmas? (sí/no): ") == ""  # ya cerrada
    assert app.cuenta_atras(30, "Apagar el equipo") is False
    final = time.monotonic() + 5
    while not recibido and time.monotonic() < final:
        time.sleep(0.02)
    assert recibido == [""]


# ---------------------------------------------------------------- cuenta atrás

@pytest.mark.parametrize("tecla", ["x", "escape", "enter", "ctrl+c", None])
def test_cuenta_atras(tecla):
    reloj, resultado = Reloj(), []
    app = crear([("apagar", {})], "Listo.", reloj=reloj, preparar=en_la_accion(
        lambda acciones: resultado.append(acciones._cuenta_atras(30, "Apagar el equipo"))))

    async def prueba(piloto):
        await escribir(piloto, "apaga")
        for pasan, quedan in ((0, 30), (1, 29), (2, 27)):
            reloj.ahora += pasan
            await hasta(piloto, lambda: estado(app) == (
                f"Apagar el equipo en {quedan} s · cualquier tecla cancela"))
        assert resultado == []
        if tecla:
            await piloto.press(tecla)
        else:
            reloj.ahora += 27
        await hasta(piloto, lambda: app._envio is None)
        assert resultado == [tecla is None]
        # La tecla solo para la cuenta: el turno sigue y la línea de estado vuelve.
        assert textos(app)[-2:] == ["Listo.", ""] and "/exit" in estado(app)
    abrir(app, prueba)


# ---------------------------------------------------------------- cancelar

@pytest.mark.parametrize("tecla", ["escape", "ctrl+c"])
def test_cancelar_mientras_piensa(tecla):
    app = crear(sin_fin, "Aquí sigo.")

    async def prueba(piloto):
        await escribir(piloto, "busca algo")
        await hasta(piloto, lambda: app.reproductor.estado == "pensando")
        await piloto.press(tecla)
        await hasta(piloto, lambda: app._envio is None)
        assert textos(app)[2:] == ["V▮ busca algo", CANCELADO, ""]
        assert app.reproductor.estado == "reposo" and not app.query_one(Input).disabled
        assert app.agente._mensajes == [
            {"rol": "usuario", "texto": "busca algo"},
            {"rol": "asistente", "textos": [NOTA_CANCELADO], "llamadas": [], "nativo": None,
             "cancelado": True}]
        assert [(e["accion"], e["resultado"]) for e in app.acciones.registro.entradas()] == [
            ("sin acción", CANCELADO)]
        await ordenar(piloto, "¿sigues?")  # la siguiente orden funciona
        assert textos(app)[-2:] == ["Aquí sigo.", ""]
        assert app.agente.motor.pedidos[-1][1]["textos"] == [NOTA_CANCELADO]
        await piloto.press(tecla)  # en reposo no hace nada
        assert not app._exit and textos(app)[-2:] == ["Aquí sigo.", ""]
    abrir(app, prueba)


def test_cancelar_con_una_accion_en_marcha(tmp_path):
    """La que corre termina; la otra que confirmó el mismo «sí» ya no empieza, ni se llama al
    modelo. El «sí» gastado no vale para nada después."""
    seguir, empezada = threading.Event(), threading.Event()

    def preparar(acciones):
        acciones.puerta._preguntar = lambda mensaje: (empezada.set(), seguir.wait(5), "sí")[-1]
    app = crear([carpeta(tmp_path, "una"), carpeta(tmp_path, "dos")], "Entendí: dos carpetas.",
                preparar=preparar)

    async def prueba(piloto):
        await ordenar(piloto, "crea dos carpetas")
        pedidos = len(app.agente.motor.pedidos)
        await escribir(piloto, "sí")
        await hasta(piloto, empezada.is_set)
        await piloto.press("escape", "escape")
        await piloto.pause(0.1)
        assert textos(app)[-1].startswith("…cancelando") and app._envio is not None
        seguir.set()
        await hasta(piloto, lambda: app._envio is None)
        assert (tmp_path / "una").is_dir() and not (tmp_path / "dos").exists()
        creada = f'crear_carpeta: creada la carpeta "{tmp_path / "una"}".'
        assert textos(app)[-4:] == ["V▮ sí", CANCELADO, f"Se hizo: {creada}", ""]
        assert len(app.agente.motor.pedidos) == pedidos
        usuario, nota = app.agente._mensajes[-2:]
        assert usuario == {"rol": "usuario", "texto": "sí"}
        assert nota["textos"][0].startswith(NOTA_CANCELADO) and creada in nota["textos"][0]
        hechas = [e for e in app.acciones.registro.entradas() if e["resultado"].startswith("hecho")]
        assert len(hechas) == 1 and hechas[0]["parametros"]["nombre"] == "una"
        await ordenar(piloto, "sí")
        assert textos(app)[-2] == SIN_PENDIENTE and not (tmp_path / "dos").exists()
    abrir(app, prueba, tamano=(300, 30))


def test_cancelar_tras_una_herramienta_deja_el_historial_valido():
    """Lo que se hizo queda en la nota; ninguna llamada queda sin su resultado."""
    app = crear([("ayuda", {})], sin_fin)

    async def prueba(piloto):
        await escribir(piloto, "¿qué haces?")
        await hasta(piloto, lambda: len(app.agente.motor.pedidos) == 2)
        await piloto.press("escape")
        await hasta(piloto, lambda: app._envio is None)
        assert textos(app)[-3] == CANCELADO and textos(app)[-2].startswith("Se hizo: ayuda: ")
        assert [m["rol"] for m in app.agente._mensajes] == ["usuario", "asistente"]
        assert not app.agente._mensajes[-1]["llamadas"]
    abrir(app, prueba, tamano=(200, 30))


def test_esc_con_un_plan_pendiente_lo_descarta(tmp_path):
    app = crear([carpeta(tmp_path, "fotos")], "Entendí: crear «fotos».")

    async def prueba(piloto):
        await ordenar(piloto, "crea fotos")
        app.query_one(Input).value = "sí"
        await piloto.press("escape")  # primero, lo escrito
        assert app.query_one(Input).value == "" and "esperando «sí»" in estado(app)
        assert app.reproductor.estado == "esperando" and PLAN_DESCARTADO not in textos(app)
        await piloto.press("escape")
        await piloto.pause()
        assert textos(app)[-2:] == [PLAN_DESCARTADO, ""] and "/exit" in estado(app)
        assert app.reproductor.estado == "reposo" and CANCELADO not in textos(app)
        # En gris, como los avisos del arranque y no como las respuestas.
        lista = app.transcripcion
        colores = {t: next(s.style.color for s in lista.render_line(n - lista.scroll_offset.y)
                           if s.text.strip())
                   for n, t in enumerate(textos(app)) if t in (DATOS.avisos[0], PLAN_DESCARTADO,
                                                               "Entendí: crear «fotos».")}
        assert colores[PLAN_DESCARTADO] == colores[DATOS.avisos[0]]
        assert colores[PLAN_DESCARTADO] != colores["Entendí: crear «fotos»."]
        await ordenar(piloto, "sí")
        assert textos(app)[-2] == SIN_PENDIENTE and not (tmp_path / "fotos").exists()
    abrir(app, prueba)


def test_lo_que_se_hizo_solo_cuenta_lo_ejecutado():
    assert lo_que_se_hizo([
        ("ejecutar_accion(accion='abrir_carpeta', parametros={'ruta': 'C:/a'})",
         "hecho: explorer C:/a\nPara deshacerla: no se puede."),
        ("ejecutar_accion(id='mover', parametros={})", "falló: acceso denegado"),
        ("ejecutar_accion(accion='apagar')", "en espera: la aplicación mostró…\nPlan:"),
        ("ejecutar_accion(accion='x')", "no se ejecutó: no está en el catálogo."),
        ("ejecutar_accion(accion='apagar')", "cancelado por el usuario: no se ejecutó nada."),
        ("listar_acciones()", "Acciones del catálogo…"),
    ]) == ["abrir_carpeta: explorer C:/a", "mover: falló: acceso denegado"]


# ---------------------------------------------------------------- comandos con «/»

def cabecera(app: Interfaz) -> str:
    return str(app.query_one("#motor", Static).render())


async def mandar(piloto, linea: str) -> None:
    """Escribe un comando y espera a que la caja vuelva a estar lista."""
    await escribir(piloto, linea)
    await hasta(piloto, lambda: not piloto.app.query_one(Input).disabled)
    await piloto.pause()


def test_un_comando_no_llega_al_agente():
    app = crear("Hola.")

    async def prueba(piloto):
        await mandar(piloto, "/ayuda")
        assert "V▮ /ayuda" in textos(app) and any("/perfil <nombre>" in t for t in textos(app))
        await mandar(piloto, "/otro")
        assert textos(app)[-3:] == ["V▮ /otro", "Comando desconocido. Escribe /ayuda", ""]
        assert app.agente.motor.pedidos == [] and app.agente._mensajes == []
        assert app.acciones.registro.entradas() == [] and app.estados == ["reposo"]
        await ordenar(piloto, "hola")
        [pedido] = app.agente.motor.pedidos
        assert [m["texto"] for m in pedido] == ["hola"]
    abrir(app, prueba)


def test_subir_de_perfil_con_confirmo_y_bajar_sin_el():
    app = crear()

    async def prueba(piloto):
        assert cabecera(app) == "modelo-x · estandar · remoto"
        await escribir(piloto, "/perfil completo")
        await hasta(piloto, lambda: app._pregunta is not None)
        assert estado(app) == "perfil estandar · esperando «confirmo» · Esc cancelar"
        assert app.query_one(Input).placeholder == "confirmo"
        await escribir(piloto, "confirmo")
        await hasta(piloto, lambda: app.datos.perfil == "completo")
        await piloto.pause()
        assert cabecera(app) == "modelo-x · completo · remoto"
        assert estado(app).startswith("perfil completo · ") and app.reproductor.estado == "reposo"
        assert app.acciones.puerta.perfil == "completo" and PENSANDO not in textos(app)
        await mandar(piloto, "/perfil lectura")
        assert cabecera(app) == "modelo-x · lectura · remoto"
        assert "perfil lectura" in estado(app) and app.acciones.puerta.nivel_maximo == 0
    abrir(app, prueba)


def test_esc_no_sube_de_perfil():
    app = crear()

    async def prueba(piloto):
        await escribir(piloto, "/perfil completo")
        await hasta(piloto, lambda: app._pregunta is not None)
        await piloto.press("escape")
        await hasta(piloto, lambda: not app.query_one(Input).disabled)
        await piloto.pause()
        assert textos(app)[-2] == "Cancelado: tu perfil sigue siendo estandar."
        assert "estandar" in cabecera(app) and app.acciones.puerta.perfil == "estandar"
    abrir(app, prueba)


def test_un_plan_sigue_pendiente_salvo_si_cambia_el_perfil(tmp_path):
    app = crear([carpeta(tmp_path, "fotos")], "Entendí: crear «fotos».")

    async def prueba(piloto):
        await ordenar(piloto, "crea fotos")
        await mandar(piloto, "/ayuda")
        assert "esperando «sí»" in estado(app) and app.reproductor.estado == "esperando"
        await mandar(piloto, "/perfil lectura")
        assert any("ya no vale: repite la orden" in t for t in textos(app))
        assert "esperando" not in estado(app) and app.reproductor.estado == "reposo"
        await ordenar(piloto, "sí")
        assert textos(app)[-2] == SIN_PENDIENTE and not (tmp_path / "fotos").exists()
    abrir(app, prueba)


def test_con_un_motor_que_fija_el_perfil_se_vuelve_a_abrir():
    app = crear("Hola.")
    motor, pasos = app.agente.motor, []
    abrir_motor, cerrar_motor = motor.abrir, motor.cerrar

    async def con_nota(nombre, hacer):
        pasos.append(nombre)
        await hacer()
    motor.abrir = lambda: con_nota("abre", abrir_motor)
    motor.cerrar = lambda: con_nota("cierra", cerrar_motor)
    motor.recomponer = lambda system, herramientas: pasos.append("recompone")

    async def prueba(piloto):
        await mandar(piloto, "/perfil lectura")
        await ordenar(piloto, "hola")  # espera a que esté abierto otra vez
        assert pasos == ["abre", "recompone", "cierra", "abre"] and textos(app)[-2] == "Hola."
        await escribir(piloto, "/exit")
        await hasta(piloto, lambda: app._exit)
        assert pasos[-1] == "cierra" and motor.abierto is False
    abrir(app, prueba)


# ---------------------------------------------------------------- salir

@pytest.mark.parametrize("orden", ["/exit", "salir", "EXIT", "quit"])
def test_salir(orden):
    app = crear()

    async def prueba(piloto):
        await escribir(piloto, orden)
        await hasta(piloto, lambda: app._exit)
        assert app.agente.motor.abierto is False  # el motor, antes que la pantalla
    abrir(app, prueba)
    assert not app.return_code and app.error is None


def test_salir_con_una_orden_en_curso_la_cancela_antes():
    app = crear(sin_fin)

    async def prueba(piloto):
        await escribir(piloto, "algo")
        await piloto.press("ctrl+q")
        await hasta(piloto, lambda: app._exit)
        assert app.agente._mensajes[-1]["cancelado"] and app.agente.motor.abierto is False
    abrir(app, prueba)


def test_salir_mientras_se_abre_el_motor():
    app = crear()
    app.agente.motor.abrir = sin_fin

    async def prueba(piloto):
        await escribir(piloto, "/exit")
        await hasta(piloto, lambda: app._exit)
    abrir(app, prueba)


def test_si_el_motor_no_se_abre_se_sabe_al_cerrar():
    async def fallar():
        raise ErrorMotor("Error: no hay motor.")
    app = crear()
    app.agente.motor.abrir = fallar

    async def prueba(piloto):
        await hasta(piloto, lambda: app._exit)
    abrir(app, prueba)
    assert str(app.error) == "Error: no hay motor."


def test_la_terminal_queda_restaurada(monkeypatch):
    """El desplazamiento alternativo se activa dentro de la pantalla alternativa y se quita antes de
    dejarla, con el logo ya parado."""
    pasos: list[str] = []

    class DriverFalso:
        def __init__(self, *args):
            self._file = type("F", (), {"fileno": lambda s: 1, "flush": lambda s: None})()
            self.write = pasos.append

        def start_application_mode(self):
            pasos.append("pantalla alternativa")

        def stop_application_mode(self):
            pasos.append("pantalla principal")
    monkeypatch.setattr(App, "get_driver_class", lambda self: DriverFalso)
    app = crear()
    monkeypatch.setattr(app._compas, "parar", lambda: pasos.append("logo parado"))
    driver = app.driver_class()
    driver.start_application_mode()
    driver.stop_application_mode()
    assert pasos == ["pantalla alternativa", RUEDA_COMO_FLECHAS, "logo parado", RUEDA_NORMAL,
                     "pantalla principal"]


# ---------------------------------------------------------------- vox: completa o clásica

@pytest.fixture
def arranque(monkeypatch):
    """main() sin motor ni primer arranque; anota qué se abre."""
    abiertas: list = []
    config = [Configuracion()]

    async def bucle(config_):
        abiertas.append("clásica")
    monkeypatch.setattr(modulo_main, "bucle", bucle)
    monkeypatch.setattr(modulo_main, "preparar_configuracion", lambda interactivo: config[0])
    monkeypatch.setattr(modulo_main, "comprobar_motor", lambda config_: None)
    monkeypatch.setattr(modulo_main, "es_interactivo", lambda: True)
    monkeypatch.setattr(modulo_interfaz, "ejecutar",
                        lambda crear_, datos, *resto: abiertas.append(datos) or 0)
    return abiertas, config


def test_vox_abre_la_interfaz(arranque, monkeypatch, tmp_path, capsys):
    abiertas, config = arranque
    monkeypatch.setattr(modulo_main, "DIR_APP", tmp_path)
    monkeypatch.setattr(modulo_main, "resultado_guardado",
                        lambda ajustes: {"aprobadas": 2, "total": 4})
    config[0] = Configuracion(avisos=("campo raro.",))
    modulo_main.main([])
    (datos,) = abiertas
    # Los avisos del banner de la consola, enteros y en el mismo orden.
    banner = modulo_main.lineas_del_banner(
        type("A", (), {"descripcion": "", "modelo": "m", "proveedor": "sdk", "local": False}),
        config[0], {"aprobadas": 2, "total": 4})
    assert datos.avisos == ("Aviso de configuración: campo raro.", *banner[3:])
    assert len(datos.avisos) == 4
    salida = capsys.readouterr().out.splitlines()
    assert salida[0] == "Aviso de configuración: campo raro." and salida[-1] == "Hasta luego."


@pytest.mark.parametrize("argumentos, modo, terminal", [
    (["--clasico"], "completa", True), ([], "clasica", True), ([], "completa", False),
])
def test_cuando_se_usa_la_consola_clasica(arranque, monkeypatch, argumentos, modo, terminal):
    abiertas, config = arranque
    config[0] = Configuracion(interfaz=ConfigInterfaz(modo=modo))
    monkeypatch.setattr(modulo_main, "es_interactivo", lambda: terminal)
    modulo_main.main(argumentos)
    assert abiertas == ["clásica"]


def test_sin_el_paquete_de_la_interfaz_la_clasica(arranque, monkeypatch, capsys):
    import builtins
    real = builtins.__import__

    def sin_textual(nombre, globales=None, locales=None, desde=(), nivel=0):
        if nombre == "interfaz" and nivel:
            raise ModuleNotFoundError("No module named 'textual'", name="textual")
        return real(nombre, globales, locales, desde, nivel)
    monkeypatch.setattr(builtins, "__import__", sin_textual)
    modulo_main.main([])
    assert arranque[0] == ["clásica"]
    assert "falta el paquete textual" in capsys.readouterr().err


def test_ejecutar_sin_capturar_el_raton(monkeypatch, tmp_path):
    from contextlib import nullcontext
    opciones = {}
    monkeypatch.setattr(modulo_interfaz, "conocer_terminal",
                        lambda *args: (DatosTerminal(True, 100), Respuestas(), None))
    monkeypatch.setattr(modulo_interfaz, "terminal_restaurada",
                        lambda ademas: opciones.update(al_fallar=ademas) or nullcontext())
    monkeypatch.setattr(Interfaz, "run", lambda self, **kwargs: opciones.update(kwargs))

    def piezas(interfaz):
        acciones = Acciones(confirmar=interfaz.confirmar, config=Configuracion())
        return acciones, Agente(MotorGuion(), "prompt", acciones, eventos=interfaz)
    assert modulo_interfaz.ejecutar(piezas, DATOS, ConfigInterfaz(), identidad.Opciones(),
                                    tmp_path) == 0
    assert opciones == {"mouse": False, "al_fallar": RUEDA_NORMAL}
