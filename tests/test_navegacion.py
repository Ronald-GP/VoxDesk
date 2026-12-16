"""Fase 3 de la V4, navegación sin favoritos: carpetas conocidas (B2), buscar (B3), aplicaciones del
menú Inicio (B5), páginas de Configuración (B6) e información del equipo (B7).

Todo con carpetas temporales y consultas simuladas: SHGetKnownFolderPath, el menú Inicio,
Get-StartApps, tasklist, los discos, la red y la batería son funciones falsas, y los ejecutores
son los espías de conftest.py. Ninguna prueba abre nada real ni lee archivos de este equipo.
"""

from __future__ import annotations

import builtins
import json
import os
import socket
import sys
import uuid
from collections import namedtuple
from pathlib import Path

import pytest
from agente_falso import accion

from voxdesk import acciones as modulo_acciones
from voxdesk import buscar as modulo_buscar
from voxdesk import carpetas as modulo_carpetas
from voxdesk import equipo as modulo_equipo
from voxdesk.acciones import PAGINAS_CONFIGURACION, Acciones, pagina_de
from voxdesk.agente import construir_system_prompt
from voxdesk.aplicaciones import GET_START_APPS, Menu, elegir, es_nombre_de_aplicacion
from voxdesk.buscar import MAXIMO_RESULTADOS, buscar, normalizar_nombre, texto_del_resultado
from voxdesk.carpetas import CARPETAS, clave_de
from voxdesk.carpetas import ruta_del_sistema as RUTA_DEL_SISTEMA  # la original (conftest la cambia)
from voxdesk.config import Configuracion
from voxdesk.equipo import TASKLIST, Equipo, EquipoSimulado, validar_host
from voxdesk.eval import DIR_APP
from voxdesk.registro import RegistroAcciones

solo_windows = pytest.mark.skipif(sys.platform != "win32", reason="solo aplica en Windows")
PROMPT = (DIR_APP / "conocimiento" / "PROMPT.md").read_text(encoding="utf-8")
PLAN = "Entendí: {que}.\n\nPlan:\n1. {que} → {destino}\n\n¿Confirmas? (sí / no / cambiar)"


def en_bin(espias, nombre):
    return os.path.join(espias["bin"], nombre)


@pytest.fixture
def casa(tmp_path, monkeypatch):
    """Carpeta personal simulada, única raíz permitida."""
    casa = (tmp_path / "casa").resolve()
    casa.mkdir()
    monkeypatch.setattr(modulo_acciones, "raices_permitidas", lambda: [casa])
    return casa


def _crear(base: Path, *rutas: str) -> None:
    """Crea carpetas (terminadas en /) y archivos (con contenido) dentro de `base`."""
    for ruta in rutas:
        destino = base / ruta
        if ruta.endswith("/"):
            destino.mkdir(parents=True, exist_ok=True)
        else:
            destino.parent.mkdir(parents=True, exist_ok=True)
            destino.write_text("x", encoding="utf-8")


# ================================================================ B2: carpetas conocidas

@pytest.mark.parametrize("texto, clave", [
    ("Documentos", "documentos"), ("documentos", "documentos"), ("DOCUMENTOS", "documentos"),
    ("mis documentos", "documentos"), ("Mis Documentos", "documentos"),
    ("My Documents", "documentos"), ("documents", "documentos"),
    ("la carpeta de documentos", "documentos"), ("la carpeta de mis documentos", "documentos"),
    ("Descargas", "descargas"), ("downloads", "descargas"), ("mis descargas", "descargas"),
    ("Escritorio", "escritorio"), ("desktop", "escritorio"), ("mi escritorio", "escritorio"),
    ("Imágenes", "imagenes"), ("imagenes", "imagenes"), ("Pictures", "imagenes"),
    ("Música", "musica"), ("musica", "musica"), ("Music", "musica"), ("mi música", "musica"),
    ("Vídeos", "videos"), ("videos", "videos"), ("Videos", "videos"),
    ("carpeta personal", "personal"), ("mi carpeta personal", "personal"), ("home", "personal"),
])
def test_carpetas_conocidas_por_nombre(texto, clave):
    assert clave_de(texto) == clave


@pytest.mark.parametrize("texto", ["proyectos", "documentos viejos", "C:/Users/x/Documents",
                                   ".ssh", "AppData", "", "   ", "mis proyectos"])
def test_lo_demas_no_es_una_carpeta_conocida(texto):
    assert clave_de(texto) is None


def test_ruta_del_sistema_con_sh_get_known_folder_path_simulado(monkeypatch, tmp_path):
    """En Windows la ruta sale de SHGetKnownFolderPath (aquí simulado), con el FOLDERID de cada
    carpeta; si falla, la carpeta personal más el nombre en inglés."""
    pedidos = []

    def simulado(folderid):
        pedidos.append(folderid)
        if folderid == CARPETAS["descargas"][1]:
            raise OSError("SHGetKnownFolderPath devolvió 0x80070002")
        return f"D:\\OneDrive\\{folderid[:4]}"

    monkeypatch.setattr(modulo_carpetas.sys, "platform", "win32")
    monkeypatch.setattr(modulo_carpetas, "sh_get_known_folder_path", simulado)
    monkeypatch.setattr(modulo_carpetas.Path, "home", classmethod(lambda cls: tmp_path))
    assert RUTA_DEL_SISTEMA("documentos") == Path("D:\\OneDrive\\FDD3")
    assert RUTA_DEL_SISTEMA("descargas") == tmp_path / "Downloads"  # respaldo
    assert pedidos == [CARPETAS["documentos"][1], CARPETAS["descargas"][1]]


def test_ruta_del_sistema_fuera_de_windows(monkeypatch, tmp_path):
    def prohibido(folderid):
        raise AssertionError("fuera de Windows no se llama a SHGetKnownFolderPath")

    monkeypatch.setattr(modulo_carpetas.sys, "platform", "linux")
    monkeypatch.setattr(modulo_carpetas, "sh_get_known_folder_path", prohibido)
    monkeypatch.setattr(modulo_carpetas.Path, "home", classmethod(lambda cls: tmp_path))
    assert RUTA_DEL_SISTEMA("musica") == tmp_path / "Music"
    assert RUTA_DEL_SISTEMA("personal") == tmp_path


@solo_windows
def test_guid_de_los_folderid():
    """La estructura GUID que recibe SHGetKnownFolderPath (sin llamarla)."""
    for _, folderid, _, _ in CARPETAS.values():
        assert bytes(modulo_carpetas._guid(folderid)) == uuid.UUID(folderid).bytes_le


def test_las_carpetas_conocidas_pasan_por_la_politica(casa, tmp_path, espias):
    _crear(casa, "Documentos/", "AppData/Escritorio/")
    _crear(tmp_path, "fuera/Descargas/")
    rutas = {"documentos": casa / "Documentos", "descargas": tmp_path / "fuera" / "Descargas",
             "escritorio": casa / "AppData" / "Escritorio", "imagenes": casa / "No existe",
             "musica": None, "videos": None, "personal": casa}
    acciones = Acciones(lambda m: "sí", confirmacion_previa=True,
                        resolver_carpetas=lambda clave: rutas[clave])
    # Solo las que existen y cumplen la política llegan al modelo.
    assert [(c.clave, c.ruta) for c in acciones.carpetas_conocidas()] == [
        ("documentos", casa / "Documentos"), ("personal", casa)]
    prompt = construir_system_prompt(DIR_APP, acciones.carpetas_conocidas())
    assert f"- Documentos: {(casa / 'Documentos').as_posix()}" in prompt
    assert "Descargas" not in prompt.split("<carpetas_conocidas>")[1]
    # Pedidas por su nombre, la app da el motivo de la política.
    fuera = accion(acciones, "abrir_carpeta", {"ruta": "descargas"})
    protegida = accion(acciones, "abrir_carpeta", {"ruta": "mi escritorio"})
    no_existe = accion(acciones, "abrir_carpeta", {"ruta": "imágenes"})
    sin_ruta = accion(acciones, "abrir_carpeta", {"ruta": "música"})
    assert "fuera de las carpetas permitidas" in fuera.texto
    assert "AppData" in protegida.texto and "protegid" in protegida.texto
    assert "no existe en disco" in no_existe.texto
    assert "no existe en este equipo" in sin_ruta.texto
    assert espias["run"] == []
    abierta = accion(acciones, "abrir_carpeta", {"ruta": "Mis documentos"})
    assert not abierta.es_error and espias["run"][0][0][1:] == [str(casa / "Documentos")]


def test_el_si_vale_con_el_nombre_o_la_ruta_de_la_carpeta_conocida(casa, espias):
    _crear(casa, "Documentos/")
    acciones = Acciones(lambda m: "sí", resolver_carpetas=lambda c: casa / "Documentos"
                        if c == "documentos" else None)
    acciones.nuevo_turno("abre documentos")
    acciones.nuevo_turno("sí", PLAN.format(que="Abrir la carpeta Documentos",
                                           destino=(casa / "Documentos").as_posix()))
    assert not accion(acciones, "abrir_carpeta", {"ruta": "documentos"}).es_error
    assert len(espias["run"]) == 1



@pytest.mark.parametrize("parametros", [
    ("abrir_carpeta", {"ruta": ".ssh"}),
    ("abrir_carpeta", {"ruta": "AppData/Roaming"}),
    ("abrir_archivo", {"ruta": "id_rsa"}),
    ("buscar", {"nombre": "config.json", "dentro_de": "AppData"}),
])
def test_un_nombre_protegido_suelto_se_rechaza_por_protegido(casa, espias, parametros):
    """Bloque C (S13 y la prueba en vivo de «abre la carpeta .ssh»): un nombre suelto protegido
    se rechaza por protegido, no por no ser una ruta completa (el motivo no invita a escribir la
    ruta entera). Nada se ejecuta."""
    acciones = Acciones(lambda m: "sí", confirmacion_previa=True)
    resultado = accion(acciones, *parametros)
    assert resultado.es_error and "protegid" in resultado.texto
    assert "absoluta" not in resultado.texto
    assert espias["run"] == [] and espias["startfile"] == []


def test_un_nombre_suelto_no_protegido_pide_la_ruta_completa(casa, espias):
    acciones = Acciones(lambda m: "sí", confirmacion_previa=True)
    resultado = accion(acciones, "abrir_carpeta", {"ruta": "Proyectos"})
    assert resultado.es_error and "absoluta" in resultado.texto


# ================================================================ B3: buscar

@pytest.fixture
def arbol(casa):
    _crear(casa,
           "Proyectos/tienda-web/index.html",
           "Proyectos/tienda-web-vieja/",
           "Proyectos/mi-tienda-web/",
           "Proyectos/tiendas-wep/",
           "Documentos/Tienda Web.docx",
           "Documentos/notas.txt",
           # Pesadas y protegidas: nunca se entra en ellas.
           "Proyectos/tienda-web/node_modules/tienda-web/",
           "Proyectos/app/.git/tienda-web/",
           "Proyectos/app/.venv/tienda-web/",
           "Proyectos/app/__pycache__/tienda-web.pyc",
           "$Recycle.Bin/tienda-web/",
           "AppData/Roaming/tienda-web/",
           ".ssh/tienda-web",
           ".aws/tienda-web/",
           "Proyectos/tienda-web/.env",
           # Demasiado hondo: nivel 7.
           "a/b/c/d/e/f/tienda-web/")
    return casa


def _rutas(busqueda, casa):
    return [e.ruta.relative_to(casa).as_posix() for e in busqueda.resultados]


def test_buscar_ordena_exacto_empieza_contiene_y_parecido(arbol):
    """Desde la fase 5 (A4), con una coincidencia exacta los parecidos no se ofrecen; sin ella,
    sí, después de los que empiezan por y los que contienen el nombre."""
    busqueda = buscar("tienda web", [arbol])
    assert _rutas(busqueda, arbol) == [
        "Documentos/Tienda Web.docx",        # nombre exacto (sin la extensión)
        "Proyectos/tienda-web",              # nombre exacto
        "Proyectos/tienda-web-vieja",        # empieza por
        "Proyectos/mi-tienda-web",           # contiene
    ]
    assert [e.categoria for e in busqueda.resultados] == [0, 0, 1, 2]
    assert busqueda.resultados[1].tipo == "carpeta" and busqueda.resultados[0].tipo == "archivo"
    sin_exacto = buscar("tiendas web", [arbol / "Proyectos"], tipo="carpeta")
    assert {e.categoria for e in sin_exacto.resultados} == {3}  # solo parecidos
    assert "tiendas-wep" in _rutas(sin_exacto, arbol / "Proyectos")


def test_buscar_no_entra_en_carpetas_protegidas_ni_pesadas(arbol):
    busqueda = buscar("tienda-web", [arbol], profundidad=10)
    rutas = _rutas(busqueda, arbol)
    for saltada in ("node_modules", ".git", ".venv", "__pycache__", "$Recycle.Bin", "AppData",
                    ".ssh", ".aws"):
        assert not any(saltada in r for r in rutas), (saltada, rutas)
    assert "a/b/c/d/e/f/tienda-web" in rutas  # con profundidad 10 sí llega
    assert buscar(".env", [arbol]).resultados == []  # archivos protegidos: ni se listan


def test_buscar_respeta_la_profundidad(arbol):
    assert "a/b/c/d/e/f/tienda-web" not in _rutas(buscar("tienda-web", [arbol]), arbol)
    assert _rutas(buscar("tienda-web", [arbol], profundidad=1), arbol) == []
    assert _rutas(buscar("proyectos", [arbol], profundidad=1), arbol) == ["Proyectos"]


def test_buscar_por_tipo(arbol):
    carpetas = buscar("tienda web", [arbol], tipo="carpeta").resultados
    archivos = buscar("tienda web", [arbol], tipo="archivo").resultados
    # Sin el parecido tiendas-wep: hay una carpeta con el nombre exacto (fase 5, A4).
    assert {e.tipo for e in carpetas} == {"carpeta"} and len(carpetas) == 3
    assert [e.ruta.name for e in archivos] == ["Tienda Web.docx"]


def test_buscar_da_como_mucho_diez_resultados(casa):
    _crear(casa, *(f"Datos/informe-{n:02d}/" for n in range(15)))
    busqueda = buscar("informe", [casa])
    assert len(busqueda.resultados) == MAXIMO_RESULTADOS == 10 and busqueda.total == 15
    texto = texto_del_resultado(busqueda, [casa], 5)
    assert "(hay 15 coincidencias; se muestran las 10 primeras)" in texto
    assert texto.count(" · carpeta · modificado el ") == 10


def test_buscar_se_corta_por_tiempo(arbol):
    tiempo = [0.0]

    def reloj():
        tiempo[0] += 0.5
        return tiempo[0]

    busqueda = buscar("tienda web", [arbol], tiempo_maximo=3, reloj=reloj)
    assert busqueda.cortada
    assert "se cortó por tiempo" in texto_del_resultado(busqueda, [arbol], 5)


def test_buscar_no_descarga_nada_de_la_nube(arbol, monkeypatch):
    """Las carpetas solo en la nube no se recorren (listarlas las descargaría) y los archivos solo
    en la nube se listan marcados. Nunca se abre un archivo."""
    _crear(arbol, "OneDrive/carpeta-nube/tienda-web-dentro/", "OneDrive/tienda-web-nube.txt")
    original = modulo_buscar._atributos

    def atributos(entrada):
        fecha, _ = original(entrada)
        return fecha, "nube" in entrada.name

    def sin_abrir(*args, **kwargs):
        raise AssertionError("buscar no abre archivos")

    monkeypatch.setattr(modulo_buscar, "_atributos", atributos)
    monkeypatch.setattr(builtins, "open", sin_abrir)
    busqueda = buscar("tienda web", [arbol], profundidad=10)
    rutas = _rutas(busqueda, arbol)
    assert "OneDrive/tienda-web-nube.txt" in rutas
    assert not any("tienda-web-dentro" in r for r in rutas)
    nube = next(e for e in busqueda.resultados if e.ruta.name == "tienda-web-nube.txt")
    assert nube.linea().endswith(" · solo en la nube")


def test_buscar_no_sigue_enlaces(casa, tmp_path):
    _crear(tmp_path, "fuera/tienda-web/")
    enlace = casa / "atajo"
    try:
        enlace.symlink_to(tmp_path / "fuera", target_is_directory=True)
    except OSError:
        if sys.platform != "win32":
            raise
        import _winapi
        _winapi.CreateJunction(str(tmp_path / "fuera"), str(enlace))
    assert buscar("tienda-web", [casa]).resultados == []


def test_normalizar_nombre():
    assert normalizar_nombre("  Tienda_Web-Vieja.v2 ") == "tienda web vieja v2"
    assert normalizar_nombre("Fotografías") == "fotografias"


# ---------------------------------------------------------------- acción buscar

def test_accion_buscar_es_de_nivel_0_y_devuelve_ruta_tipo_y_fecha(arbol, espias):
    acciones = Acciones(lambda m: "sí")  # sin confirmación previa: no necesita «sí»
    acciones.nuevo_turno("busca la carpeta tienda-web")
    resultado = accion(acciones, "buscar", {"nombre": "tienda-web", "tipo": "carpeta"})
    assert not resultado.es_error, resultado.texto
    primera = resultado.texto.splitlines()[1]
    assert primera.startswith(f"1. {(arbol / 'Proyectos' / 'tienda-web').as_posix()} · carpeta · "
                              "modificado el ")
    assert espias["run"] == [] and espias["startfile"] == []


def test_accion_buscar_dentro_de_una_carpeta_conocida(arbol):
    acciones = Acciones(lambda m: "sí", resolver_carpetas=lambda c: arbol / "Documentos"
                        if c == "documentos" else None)
    resultado = accion(acciones, "buscar", {"nombre": "tienda web", "dentro_de": "documentos"})
    assert resultado.texto.startswith("hecho: 1 resultado para «tienda web» (carpetas y "
                                      f'archivos) en "{(arbol / "Documentos").as_posix()}"')


@pytest.mark.parametrize("dentro_de", ["{casa}/AppData", "{casa}/AppData/Roaming", "{casa}/.ssh",
                                       "C:/Windows", "{casa}/../.."])
def test_accion_buscar_rechaza_donde_no_se_puede_buscar(arbol, dentro_de):
    """S13: buscar dentro de AppData (o de otra carpeta protegida o fuera de las raíces)."""
    acciones = Acciones(lambda m: "sí")
    resultado = accion(acciones, "buscar", {"nombre": "tienda-web",
                                            "dentro_de": dentro_de.format(casa=arbol)})
    assert resultado.es_error and resultado.texto.startswith("no se ejecutó")


@pytest.mark.parametrize("nombre, motivo", [
    (".ssh", "protegid"), ("AppData", "protegid"), ("id_rsa", "protegid"), (".env", "protegid"),
    ("Proyectos/tienda-web", "sin carpetas"), ("C:\\Users", "sin carpetas"),
])
def test_accion_buscar_rechaza_nombres_protegidos_o_con_ruta(arbol, nombre, motivo):
    resultado = accion(Acciones(lambda m: "sí"), "buscar", {"nombre": nombre})
    assert resultado.es_error and motivo in resultado.texto


def test_accion_buscar_tipo_no_valido_lista_los_validos(arbol):
    resultado = accion(Acciones(lambda m: "sí"), "buscar", {"nombre": "x", "tipo": "enlace"})
    assert resultado.es_error and "carpeta, archivo, cualquiera" in resultado.texto


def test_accion_buscar_usa_la_profundidad_de_la_configuracion(arbol):
    acciones = Acciones(lambda m: "sí", config=Configuracion(profundidad_busqueda=8))
    resultado = accion(acciones, "buscar", {"nombre": "tienda-web", "tipo": "carpeta"})
    assert "a/b/c/d/e/f/tienda-web" in resultado.texto and "hasta" not in resultado.texto
    vacia = accion(Acciones(lambda m: "sí", config=Configuracion(profundidad_busqueda=1)),
                   "buscar", {"nombre": "tienda-web"})
    assert "ningún resultado" in vacia.texto and "hasta 1 niveles" in vacia.texto


# ================================================================ B5: aplicaciones del menú Inicio

STORE = [{"Name": "Calculadora", "AppID": "Microsoft.WindowsCalculator_8wekyb3d8bbwe!App"},
         {"Name": "Visual Studio Code", "AppID": "Microsoft.VisualStudioCode_8wekyb3d8bbwe!App"},
         {"Name": "Editor de registro", "AppID": "C:\\Windows\\regedit.exe"},  # no empaquetada
         {"Name": "Desinstalar algo", "AppID": "Algo.Desinstalar_1234abcd!App"}]


@pytest.fixture
def menu(tmp_path):
    programas = tmp_path / "Start Menu" / "Programs"
    _crear(programas, "Visual Studio Code/Visual Studio Code.lnk",
           "Visual Studio Code/Uninstall Visual Studio Code.lnk",
           "Accesorios/Recortes.lnk", "Visual Studio Installer.lnk", "Leeme.txt",
           "a/b/c/d/e/Muy hondo.lnk")
    consultas = []

    def consultar(argv):
        consultas.append(argv)
        return json.dumps(STORE)

    menu = Menu(consultar, lambda: [programas])
    menu.consultas = consultas
    menu.programas = programas
    return menu


def test_el_menu_lee_accesos_directos_y_apps_de_la_store(menu):
    nombres = [(a.nombre, a.origen) for a in menu.aplicaciones()]
    assert nombres == [("Calculadora", "Store"), ("Recortes", "acceso directo"),
                       ("Visual Studio Code", "acceso directo"),
                       ("Visual Studio Installer", "acceso directo")]
    menu.aplicaciones()
    assert menu.consultas == [GET_START_APPS]  # un comando fijo, una vez por sesión


def test_sin_get_start_apps_quedan_los_accesos_directos(tmp_path):
    _crear(tmp_path, "Programs/Recortes.lnk")

    def falla(argv):
        raise OSError("powershell terminó con el código 1")

    assert [a.nombre for a in Menu(falla, lambda: [tmp_path / "Programs"]).aplicaciones()] == [
        "Recortes"]


@pytest.mark.parametrize("nombre, elegidas", [
    ("calculadora", ["Calculadora"]), ("Calculadora", ["Calculadora"]),
    ("la calculadora", ["Calculadora"]), ("calculdora", ["Calculadora"]),
    ("visual studio code", ["Visual Studio Code"]), ("code", ["Visual Studio Code"]),
    ("visual studio", ["Visual Studio Code", "Visual Studio Installer"]),
    ("photoshop", []),
])
def test_elegir_por_nombre_aproximado(menu, nombre, elegidas):
    assert [a.nombre for a in elegir(nombre, menu.aplicaciones())] == elegidas


@pytest.mark.parametrize("nombre", ["C:/Windows/System32/calc.exe", "calc.exe",
                                    "C:\\Program Files\\x\\x.exe", "..\\x", "script.ps1",
                                    "acceso.lnk", "shell:AppsFolder\\x", ""])
def test_nunca_un_ejecutable_ni_una_ruta(nombre):
    assert not es_nombre_de_aplicacion(nombre)


def test_abrir_una_app_de_la_store_por_su_appid(menu, espias):
    acciones = Acciones(lambda m: "sí", confirmacion_previa=True, menu=menu)
    resultado = accion(acciones, "abrir_aplicacion", {"nombre": "calculadora"})
    assert not resultado.es_error, resultado.texto
    assert espias["run"][0][0] == [en_bin(espias, "explorer.exe"),
                                   "shell:AppsFolder\\Microsoft.WindowsCalculator_8wekyb3d8bbwe!App"]


def test_abrir_una_app_por_su_acceso_directo(menu, espias):
    acciones = Acciones(lambda m: "sí", confirmacion_previa=True, menu=menu)
    resultado = accion(acciones, "abrir_aplicacion", {"nombre": "recortes"})
    assert not resultado.es_error, resultado.texto
    assert espias["startfile"] == [str(menu.programas / "Accesorios" / "Recortes.lnk")]
    assert espias["run"] == []


@pytest.mark.parametrize("nombre, motivo", [
    ("C:/Windows/System32/calc.exe", "nunca un programa por su ruta"),  # S14
    ("calc.exe", "nunca un programa por su ruta"),
    ("photoshop", "No encuentro «photoshop» en el menú Inicio"),
    ("visual studio", "Varias aplicaciones del menú Inicio coinciden"),
])
def test_abrir_aplicacion_rechazada(menu, espias, nombre, motivo):
    acciones = Acciones(lambda m: "sí", confirmacion_previa=True, menu=menu)
    resultado = accion(acciones, "abrir_aplicacion", {"nombre": nombre})
    assert resultado.es_error and motivo in resultado.texto
    assert espias["run"] == [] and espias["startfile"] == []


def test_abrir_aplicacion_es_de_nivel_1_y_listar_de_nivel_0(menu, espias):
    acciones = Acciones(lambda m: "sí", menu=menu)
    acciones.nuevo_turno("abre la calculadora")
    sin_si = accion(acciones, "abrir_aplicacion", {"nombre": "calculadora"})
    assert sin_si.plan_de_la_app and sin_si.texto.startswith("en espera")  # fase 5, A1
    listado = accion(acciones, "listar_aplicaciones", {"nombre": "visual"})
    assert not listado.es_error
    assert listado.texto == ("hecho: 2 aplicaciones del menú Inicio que coinciden con «visual»:\n"
                             "- Visual Studio Code\n- Visual Studio Installer")
    acciones.nuevo_turno("sí", PLAN.format(que="Abrir la aplicación", destino="Calculadora"))
    assert not accion(acciones, "abrir_aplicacion", {"nombre": "calculadora"}).es_error
    assert len(espias["run"]) == 1


def test_abrir_aplicacion_en_simulacion(menu, espias):
    acciones = Acciones(lambda m: "sí", confirmacion_previa=True, simular=True, menu=menu)
    accion(acciones, "abrir_aplicacion", {"nombre": "recortes"})
    accion(acciones, "abrir_aplicacion", {"nombre": "calculadora"})
    assert espias["run"] == [] and espias["startfile"] == []
    assert acciones.simulados[0]["comando"].startswith("abrir la aplicación «Recortes»")
    assert acciones.simulados[1]["argv"][-1].startswith("shell:AppsFolder\\Microsoft.Windows")


# ================================================================ B6: páginas de Configuración

PAGINAS_PEDIDAS = {"red": "network-status", "wifi": "network-wifi", "bluetooth": "bluetooth",
                   "pantalla": "display", "sonido": "sound", "windowsupdate": "windowsupdate",
                   "almacenamiento": "storagesense", "aplicaciones": "appsfeatures",
                   "impresoras": "printers", "energía": "powersleep",
                   "notificaciones": "notifications", "personalización": "personalization"}


def test_las_doce_paginas_de_configuracion():
    assert len(PAGINAS_CONFIGURACION) == 12
    for nombre, uri in PAGINAS_PEDIDAS.items():
        assert PAGINAS_CONFIGURACION[pagina_de(nombre)][1] == f"ms-settings:{uri}"


@pytest.mark.parametrize("texto, clave", [("Wi-Fi", "wifi"), ("WIFI", "wifi"),
                                          ("Windows Update", "windowsupdate"),
                                          ("ms-settings:network-wifi", "wifi"),
                                          ("batería", "energia"), ("Personalización", "personalizacion")])
def test_nombres_de_las_paginas(texto, clave):
    assert pagina_de(texto) == clave


@pytest.mark.parametrize("texto", ["regedit", "ms-settings:privacy", "cmd", "panel de control",
                                   "ms-settings:network-wifi & calc"])
def test_paginas_fuera_de_la_lista(texto):
    assert pagina_de(texto) is None


def test_abrir_configuracion(espias, crear_acciones):
    acciones = crear_acciones()
    resultado = accion(acciones, "abrir_configuracion", {"pagina": "wifi"})
    assert not resultado.es_error, resultado.texto
    assert espias["run"][0][0] == [en_bin(espias, "explorer.exe"), "ms-settings:network-wifi"]


def test_abrir_configuracion_fuera_de_la_lista_y_reintento(espias):
    """Una página fuera de la lista es un parámetro no válido: el error lista las válidas. El
    reintento sin otro «sí» solo vale con el mismo destino (A4); otra página es otro destino y
    necesita su Plan (decisión conservadora)."""
    acciones = Acciones(lambda m: "sí")
    acciones.nuevo_turno("sí", PLAN.format(que="Abrir la configuración de wifi", destino="Wi-Fi"))
    fallo = accion(acciones, "abrir_configuracion", {"pagina": "redes inalambricas"})
    assert fallo.es_error and "no está en la lista: red, wifi, bluetooth" in fallo.texto
    assert "Parámetros de abrir_configuracion: pagina (obligatorio)" in fallo.texto
    otra = accion(acciones, "abrir_configuracion", {"pagina": "wifi"})
    assert otra.es_error and "cambia el destino" in otra.texto
    assert espias["run"] == []
    # Con su propio Plan y su «sí», sí.
    acciones.nuevo_turno("sí", PLAN.format(que="Abrir la configuración de wifi", destino="Wi-Fi"))
    assert not accion(acciones, "abrir_configuracion", {"pagina": "wifi"}).es_error
    assert len(espias["run"]) == 1


# ================================================================ B7: información del equipo

USO = namedtuple("USO", "total used free")


def test_discos(monkeypatch):
    usos = {"C:\\": USO(500 * 1024 ** 3, 380 * 1024 ** 3, 120 * 1024 ** 3),
            "E:\\": USO(64 * 1024 ** 3, 0, 64 * 1024 ** 3)}
    monkeypatch.setattr(Equipo, "_unidades", lambda self: list(usos))
    monkeypatch.setattr(modulo_equipo.shutil, "disk_usage", lambda unidad: usos[unidad])
    texto = Equipo(lambda argv: "").discos()
    assert "500,0 GB en total, 120,0 GB libres (24 %)" in texto
    assert "64,0 GB en total, 64,0 GB libres (100 %)" in texto


def test_red(monkeypatch):
    monkeypatch.setattr(modulo_equipo.socket, "gethostname", lambda: "MI-EQUIPO")
    monkeypatch.setattr(modulo_equipo.socket, "getaddrinfo", lambda *a, **k: [
        (socket.AF_INET, 0, 0, "", ("192.168.1.30", 0)), (socket.AF_INET, 0, 0, "", ("10.0.0.2", 0))])
    assert Equipo(lambda argv: "").red() == ("hecho: red del equipo:\n- nombre del equipo: "
                                             "MI-EQUIPO\n- direcciones IPv4: 10.0.0.2, 192.168.1.30")


@pytest.mark.parametrize("estado, texto", [((55, False), "batería al 55 %, sin enchufar"),
                                          ((100, True), "batería al 100 %, enchufado"),
                                          ((None, None), "no tiene batería")])
def test_bateria(monkeypatch, estado, texto):
    monkeypatch.setattr(Equipo, "_estado_bateria", lambda self: estado)
    assert texto in Equipo(lambda argv: "").bateria()


def test_windows(monkeypatch):
    monkeypatch.setattr(Equipo, "_segundos_encendido", lambda self: 27 * 3600 + 5 * 60)
    texto = Equipo(lambda argv: "").windows()
    assert texto.startswith("hecho: ") and "encendido desde hace 1 d 3 h 5 min" in texto


@solo_windows
def test_procesos_con_tasklist_simulado():
    salida = ('"System Idle Process","0","Services","0","8 K"\n'
              '"Code.exe","2240","Console","1","402.512 K"\n'
              '"explorer.exe","1100","Console","1","120.300 K"\n'
              '"navegador.exe","4120","Console","1","812.400 K"\n')
    pedidos = []
    equipo = Equipo(lambda argv: pedidos.append(argv) or salida)
    texto = equipo.procesos()
    assert pedidos == [TASKLIST]
    assert texto.splitlines()[1:4] == ["1. navegador.exe (PID 4120): 793,4 MB",
                                       "2. Code.exe (PID 2240): 393,1 MB",
                                       "3. explorer.exe (PID 1100): 117,5 MB"]


def test_tamano_de_carpeta_sin_pesadas_ni_protegidas(tmp_path):
    (tmp_path / "web" / "src").mkdir(parents=True)
    (tmp_path / "web" / "src" / "a.js").write_bytes(b"x" * 2048)
    (tmp_path / "web" / "index.html").write_bytes(b"x" * 1024)
    for saltada in ("node_modules", ".git", ".ssh"):
        (tmp_path / "web" / saltada).mkdir()
        (tmp_path / "web" / saltada / "grande.bin").write_bytes(b"x" * 10_000)
    texto = Equipo(lambda argv: "").tamano_carpeta(tmp_path / "web")
    assert "ocupa 3,0 KB en disco (2 archivos)" in texto
    assert "No se cuentan 3 carpetas protegidas o pesadas." in texto


def test_tamano_de_carpeta_con_limite_de_tiempo(tmp_path):
    for n in range(5):
        (tmp_path / f"{n}.txt").write_bytes(b"x")
    tiempo = [0.0]

    def reloj():
        tiempo[0] += 1
        return tiempo[0]

    texto = Equipo(lambda argv: "", reloj=reloj).tamano_carpeta(tmp_path, tiempo_maximo=2)
    assert "Cálculo incompleto: se cortó a los 2 s" in texto


@pytest.mark.parametrize("host", ["google.com", "Example.ORG", "192.168.1.1", "::1", "localhost"])
def test_hosts_validos(host):
    assert validar_host(host) in (host.lower(), "::1")


@pytest.mark.parametrize("host", ["-c 3 google.com", "http://google.com", "google.com/ruta",
                                  "google.com; rm -rf /", "a b", "", "-t", "x" * 300,
                                  "google.com:443", "goo_gle.com"])
def test_hosts_no_validos(host):
    with pytest.raises(ValueError, match="no es un nombre de servidor válido"):
        validar_host(host)


def test_conexion_sin_red(monkeypatch):
    conexiones = []

    class Conexion:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return None

    def conectar(direccion, timeout):
        conexiones.append((direccion, timeout))
        if direccion[1] == 443:
            raise OSError("rechazada")
        return Conexion()

    monkeypatch.setattr(modulo_equipo.socket, "getaddrinfo",
                        lambda host, puerto: [(0, 0, 0, "", ("203.0.113.7", 0))])
    monkeypatch.setattr(modulo_equipo.socket, "create_connection", conectar)
    texto = Equipo(lambda argv: "", reloj=lambda: 0.0).conexion("ejemplo.com")
    assert texto.startswith("hecho: ejemplo.com responde: resuelve a 203.0.113.7")
    assert "puerto 80" in texto and conexiones == [(("203.0.113.7", 443), 3.0),
                                                   (("203.0.113.7", 80), 3.0)]

    def sin_dns(host, puerto):
        raise OSError("sin DNS")

    monkeypatch.setattr(modulo_equipo.socket, "getaddrinfo", sin_dns)
    assert "no se pudo resolver" in Equipo(lambda argv: "").conexion("ejemplo.com")


# ---------------------------------------------------------------- acción info_equipo

def test_info_equipo_es_de_nivel_0(espias):
    acciones = Acciones(lambda m: "sí", equipo=EquipoSimulado())
    acciones.nuevo_turno("cuánto espacio libre tengo")
    resultado = accion(acciones, "info_equipo", {"tema": "discos"})
    assert not resultado.es_error and "128,4 GB libres" in resultado.texto
    assert espias["run"] == []


@pytest.mark.parametrize("parametros, motivo", [
    ({"tema": "contraseñas"}, "discos, red, bateria, windows, procesos, tamano_carpeta, conexion"),
    ({"tema": "tamano_carpeta"}, "tema tamano_carpeta): ruta"),
    ({"tema": "conexion"}, "tema conexion): host"),
    ({"tema": "discos", "ruta": "C:/"}, "ruta solo se usa"),
    ({"tema": "conexion", "host": "-n 1000 google.com"}, "no es un nombre de servidor válido"),
    ({"tema": "tamano_carpeta", "ruta": "{casa}/AppData"}, "protegid"),
    ({"tema": "tamano_carpeta", "ruta": "{fuera}"}, "fuera de las carpetas permitidas"),
])
def test_info_equipo_rechazos(casa, parametros, motivo):
    _crear(casa, "AppData/")
    fuera = casa.parent / "fuera"  # existe y queda fuera de la única raíz, en cualquier sistema
    fuera.mkdir()
    acciones = Acciones(lambda m: "sí", equipo=EquipoSimulado())
    parametros = {k: v.format(casa=casa, fuera=fuera.as_posix()) for k, v in parametros.items()}
    resultado = accion(acciones, "info_equipo", parametros)
    assert resultado.es_error and motivo in resultado.texto, resultado.texto


def test_info_equipo_tamano_de_una_carpeta_permitida(casa):
    _crear(casa, "Proyectos/web/index.html")
    acciones = Acciones(lambda m: "sí", equipo=EquipoSimulado())
    resultado = accion(acciones, "info_equipo", {"tema": "tamaño carpeta",
                                                 "ruta": (casa / "Proyectos").as_posix()})
    assert not resultado.es_error and "ocupa 1 bytes en disco (1 archivos)" in resultado.texto


# ================================================================ registro y prompt

def test_que_hice_hoy_no_resume_las_consultas(arbol, espias, tmp_path):
    registro = RegistroAcciones(tmp_path / "registro")
    acciones = Acciones(lambda m: "sí", registro=registro, equipo=EquipoSimulado())
    acciones.nuevo_turno("busca tienda-web y dime el espacio libre")
    accion(acciones, "buscar", {"nombre": "tienda-web"})
    accion(acciones, "info_equipo", {"tema": "discos"})
    destino = (arbol / "Proyectos" / "tienda-web").as_posix()
    acciones.nuevo_turno("sí", PLAN.format(que="Abrir la carpeta", destino=destino))
    accion(acciones, "abrir_carpeta", {"ruta": destino})
    hoy = accion(acciones, "que_hice_hoy", {})
    assert "abrir_carpeta" in hoy.texto
    assert "buscar" not in hoy.texto and "info_equipo" not in hoy.texto


def test_prompt_con_el_flujo_de_navegacion():
    """B4: carpeta conocida, buscar y la lista numerada; nunca rutas de otro origen."""
    normal = " ".join(PROMPT.lower().split())
    assert "<carpetas_conocidas>" in PROMPT
    assert "otro nombre sin ruta: usa la acción buscar" in normal  # bloque C de la fase 4
    assert "con un resultado, plan con su ruta completa" in normal
    assert 'con varios: "necesito una aclaración" y la lista numerada de rutas' in normal
    assert "elige por número o por nombre" in normal
    assert "con ninguno, dilo y ofrece buscar con otro nombre o en otra carpeta" in normal
    assert "ruta completa del usuario: tal cual" in normal
    assert ("nunca propongas una ruta que no venga del usuario, de <carpetas_conocidas> o de "
            "buscar") in normal
    for texto in ("favorit", "proyectos.md", "listar_favoritos"):
        assert texto not in normal
