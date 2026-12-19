"""Fase 6, bloque B: instalar_programa, instalar_paquetes y desinstalar_programa.

Nada real ni con red: winget, Python, pip y npm se simulan por inyección (`WingetSimulado` e
`InstaladorSimulado`), igual que git, GitHub y la Papelera (`Equipo`, de test_fase6_bloque_a.py).
Solo test_si_se_agota_el_tiempo_termina_tambien_los_hijos lanza un programa: un Python de la propia
prueba."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

from test_fase6_bloque_a import Equipo
from voxdesk import acciones as modulo_acciones
from voxdesk import paquetes, winget
from voxdesk.acciones import (Acciones, AccionRechazada, InstaladorDelEquipo, _actualizar_path,
                              _correr, _winget)
from voxdesk.config import Configuracion
from voxdesk.papelera import ErrorPapelera
from voxdesk.paquetes import InstaladorSimulado, NoSeInstala, planear
from voxdesk.registro import RegistroInstalados
from voxdesk.repositorios import ARCHIVOS_SIMULADOS
from voxdesk.winget import CATALOGO_SIMULADO, Programa, WingetSimulado

PYTHON = "Python.Python.3.12"
ORDEN_INSTALAR = (f"winget install --id {PYTHON} --exact --source winget "
                  "--accept-package-agreements --accept-source-agreements --disable-interactivity")
ORDEN_DESINSTALAR = f"winget uninstall --id {PYTHON} --exact --disable-interactivity"
CON_NPM = {"package.json": json.dumps({
    "name": "web", "dependencies": {"react": "^18.2.0"}, "devDependencies": {"vite": "~5.4"},
    "scripts": {"postinstall": "node malo.js", "build": "vite build"}})}


@pytest.fixture
def crear_equipo(tmp_path):
    """El equipo del bloque A con el perfil completo y winget, Python, pip y npm simulados."""
    def crear(**otros):
        opciones = {"perfil": "completo", "winget": WingetSimulado(),
                    "instalador": InstaladorSimulado(), **otros}
        equipo = Equipo(tmp_path, **opciones)
        equipo.winget, equipo.instalador = opciones["winget"], opciones["instalador"]
        return equipo
    return crear


@pytest.fixture
def clonado(crear_equipo):
    """El equipo con saludo-vox ya clonado por VOX Desk en Documentos."""
    def crear(archivos=None, **otros):
        equipo = crear_equipo(archivos={**ARCHIVOS_SIMULADOS, **(archivos or {})}, **otros)
        equipo.clonar()
        assert equipo.si()[0].texto.startswith("hecho: clonado")
        equipo.preguntas.clear()
        return equipo
    return crear


def _instalar(equipo, id_=PYTHON):
    return equipo.pedir("instala ese programa", ("instalar_programa", {"id_winget": id_}))[0]


def _desinstalar(equipo, id_=PYTHON):
    return equipo.pedir("desinstálalo", ("desinstalar_programa", {"id_winget": id_}))[0]


def _paquetes(equipo, ruta=None, **otros):
    return equipo.pedir("instala sus paquetes", ("instalar_paquetes", {
        "ruta": (ruta or equipo.final).as_posix(), **otros}))[0]


def _deshacer(equipo):
    [espera] = equipo.pedir("deshaz lo último", ("deshacer", {}))
    return equipo.si()[0] if espera.plan_de_la_app else espera


def _ordenes(equipo):
    """Lo que se pidió a winget, sin las consultas."""
    return [ll for ll in equipo.winget.llamadas if ll[0] not in ("show", "search", "list")]


# ================================================================ winget: ids, órdenes y respuestas

@pytest.mark.parametrize("texto, si", [
    (PYTHON, True), ("Git.Git", True), ("Notepad++.Notepad++", True), ("7zip.7zip", True),
    ("python", False), ("", False), ("--help", False), ("-e.x", False), ("a..b", False),
    (f"{PYTHON} --override x", False), (f"{PYTHON}\n--force", False), (f"{PYTHON}\n", False),
    ("https://x.example/a.exe", False), ("C:\\a\\b.exe", False), ("..\\a.b", False),
    ("9NKSQGP7F2NH", False),  # un id de Microsoft Store
])
def test_la_forma_de_un_id(texto, si):
    assert winget.es_id(texto) is si


def test_las_ordenes_de_winget():
    assert " ".join(["winget", *winget.para_mostrar(PYTHON)]).startswith(
        f"winget show --id {PYTHON} --exact --source winget")
    assert " ".join(["winget", *winget.para_instalar(PYTHON)]) == ORDEN_INSTALAR
    assert " ".join(["winget", *winget.para_desinstalar(PYTHON)]) == ORDEN_DESINSTALAR
    assert winget.TIEMPO_INSTALAR_S == 600


@pytest.mark.parametrize("texto", ["--help", "-x --source msstore", "https://x.example/a.exe",
                                   "a\nb", "C:\\x.exe /S"])
def test_lo_que_se_busca_nunca_es_una_opcion(texto):
    for buscado in winget.busquedas(texto):
        assert not buscado.startswith("-") and not set(buscado) & set('/\\:"\n')


@pytest.mark.parametrize("cabecera, version, editor, licencia, instalador", [
    ("Encontrado", "Versión", "Editor", "Licencia", "Dirección URL del instalador"),
    ("Found", "Version", "Publisher", "License", "Installer Url"),
])
def test_leer_la_ficha(cabecera, version, editor, licencia, instalador):
    """El formato de `winget show`, con una descripción que imita los datos."""
    salida = (f"{cabecera} Python 3.12 [{PYTHON}]\n{version}: 3.12.10\n"
              f"{editor}: Python Software Foundation\n{editor} URL: https://www.python.org/\n"
              f"Descripción:\n  {editor}: Otro\n  {licencia}: MIT\n{licencia}: PSF-2.0\x1b[2J\n"
              f"{licencia}: otra\nInstalador:\n  Tipo: exe\n"
              f"  {instalador}: https://www.python.org/a.exe\n")
    ficha = winget.leer_ficha(salida, PYTHON)
    assert (ficha.id, ficha.nombre, ficha.version) == (PYTHON, "Python 3.12", "3.12.10")
    assert ficha.editor == "Python Software Foundation"
    assert ficha.licencia.startswith("PSF-2.0") and "\x1b" not in ficha.licencia
    assert ficha.instalador == "https://www.python.org/a.exe"
    assert winget.leer_ficha(salida, "Python.Python.3.13") is None
    assert winget.leer_ficha("No se encontró ningún paquete.\n", PYTHON) is None


def test_leer_las_tablas():
    salida = ("Nombre          Id                         Versión   Coincidencia\n"
              "------------------------------------------------------------------\n"
              "Python 3.12     Python.Python.3.12         3.12.10   Command: python\n"
              "微信開發        Tencent.WeChat             4.0.1     Command: python\n"
              "Uno muy largo … Python.PythonMuyLargoQue…  1.0       Command: python\n"
              "<se omitieron otras entradas por el límite de resultados>\n")
    assert [(p.id, p.version) for p in winget.leer_filas(salida)] == [
        (PYTHON, "3.12.10"), ("Tencent.WeChat", "4.0.1")]
    assert winget.leer_filas("No se encontró ningún paquete.\n") == []


def test_por_que_fallo():
    def con(codigo, salida=""):
        return subprocess.CompletedProcess(["winget"], codigo, salida, "")
    # winget termina con el código con signo.
    assert winget.codigo_de(con(0x8A150014 - 2 ** 32)) == winget.NO_ENCONTRADO
    assert "no terminó bien" in winget.motivo_de_fallo(con(0x8A150006 - 2 ** 32))
    assert winget.motivo_de_fallo(con(5, "una cosa\n\nalgo\x1b raro\n")).endswith("(código 0x5)")


def test_winget_ausente(monkeypatch):
    monkeypatch.setattr(modulo_acciones, "_del_path", lambda nombre: None)
    with pytest.raises(AccionRechazada, match="Microsoft Store.*VOX Desk no lo hace"):
        _winget(["show", "--id", PYTHON], 1)


def test_winget_se_ejecuta_por_su_ruta_y_actualiza_el_path(monkeypatch):
    hechos = []
    monkeypatch.setattr(modulo_acciones, "_del_path", lambda nombre: f"C:/apps/{nombre}.exe")
    monkeypatch.setattr(modulo_acciones, "_correr",
                        lambda argv, limite: hechos.append((argv, limite)))
    monkeypatch.setattr(modulo_acciones, "_actualizar_path", lambda: hechos.append("PATH"))
    _winget(["show", "x"], 60)
    _winget(["install", "x"], 600)
    assert hechos == [(["C:/apps/winget.exe", "show", "x"], 60),
                      (["C:/apps/winget.exe", "install", "x"], 600), "PATH"]


def test_el_path_suma_lo_que_dejo_el_instalador(monkeypatch):
    class Clave:
        def __init__(self, valor):
            self.valor = valor

        def __enter__(self):
            return self.valor

        def __exit__(self, *exc):
            return None
    valores = {"equipo": os.pathsep.join(["/a", "/nueva", ""]), "usuario": None}

    def abrir(raiz, clave):
        if valores[raiz] is None:
            raise OSError
        return Clave(valores[raiz])
    monkeypatch.setitem(sys.modules, "winreg", SimpleNamespace(
        HKEY_LOCAL_MACHINE="equipo", HKEY_CURRENT_USER="usuario", OpenKey=abrir,
        QueryValueEx=lambda valor, nombre: (valor, 1)))
    monkeypatch.setenv("PATH", os.pathsep.join(["/mía", "/a"]))
    _actualizar_path()
    assert os.environ["PATH"].split(os.pathsep) == ["/mía", "/a", "/nueva"]


# ================================================================ instalar_programa

def test_un_id_exacto_con_plan_vista_previa_y_confirmo(crear_equipo):
    equipo = crear_equipo()
    espera = _instalar(equipo)
    assert espera.plan_de_la_app and equipo.preguntas == [] and _ordenes(equipo) == []
    assert f"1. Instala un programa con winget → {PYTHON}\n" in espera.texto

    [hecho] = equipo.si()
    assert equipo.preguntas == [
        "VOX Desk va a hacer esto:\n"
        "Instalar un programa con winget:\n"
        f"  Python 3.12 ({PYTHON})\n"
        "  Versión: 3.12.10\n"
        "  Editor: Python Software Foundation\n"
        "  Licencia: PSF-2.0\n"
        "  Origen: winget, el repositorio de programas de Microsoft\n"
        "  Se descarga de: https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe\n"
        f"  Orden: {ORDEN_INSTALAR}\n"
        "Al confirmar, aceptas su licencia. Su instalador puede pedir permiso de administrador en "
        "una ventana de Windows. Tarda 10 minutos como máximo.\n"
        "Escribe «confirmo» para continuar (cualquier otra respuesta cancela): "]
    assert [" ".join(["winget", *ll]) for ll in _ordenes(equipo)] == [ORDEN_INSTALAR]
    assert hecho.texto == (f"hecho: instalado Python 3.12 ({PYTHON}, versión 3.12.10) con winget.\n"
                           f"Para deshacerla: desinstalar Python 3.12 ({PYTHON}) con winget.")
    # Consta lo instalado, para poder desinstalarlo, y el comando en el registro de acciones.
    instalado = equipo.acciones.instalados.vigentes()[PYTHON]
    assert (instalado["id"], instalado["version"]) == (PYTHON, "3.12.10")
    entrada = equipo.acciones.registro.entradas()[-1]
    assert (entrada["accion"], entrada["nivel"], entrada["comando"]) == (
        "instalar_programa", 3, ORDEN_INSTALAR)


@pytest.mark.parametrize("respuesta", ["sí", "no", "", "confirmo todo"])
def test_sin_confirmo_no_se_instala(crear_equipo, respuesta):
    equipo = crear_equipo(respuestas=[respuesta])
    _instalar(equipo)
    assert equipo.si()[0].texto.startswith("cancelado por el usuario")
    assert _ordenes(equipo) == [] and equipo.acciones.instalados.vigentes() == {}


@pytest.mark.parametrize("id_, posibles", [
    ("Python.Python.3.99", ["Python.Python.3.13 (Python 3.13, 3.13.5)", PYTHON]),
    ("python.python.3.12", [PYTHON]),  # winget distingue mayúsculas con --exact
    ("nodejs", ["OpenJS.NodeJS.LTS (Node.js (LTS), 24.11.0)"]),
])
def test_un_id_que_no_existe_da_los_posibles(crear_equipo, id_, posibles):
    equipo = crear_equipo()
    resultado = _instalar(equipo, id_)
    assert resultado.es_error and not resultado.plan_de_la_app
    assert f"«{id_}» no es el id exacto de un programa de winget. Ids posibles: " in resultado.texto
    assert all(p in resultado.texto for p in posibles)
    assert resultado.texto.endswith("Muéstralos y pregunta cuál. No se instaló nada.")
    assert _ordenes(equipo) == [] and equipo.preguntas == []


def test_varios_candidatos_no_instalan_nada(crear_equipo):
    class ConVarios(WingetSimulado):
        def __call__(self, argumentos, limite):
            if argumentos[0] == "show":
                self.llamadas.append(argumentos)
                return subprocess.CompletedProcess(["winget"], winget.VARIOS - 2 ** 32,
                                                   "Se encontraron varios paquetes\n", "")
            return super().__call__(argumentos, limite)
    equipo = crear_equipo(winget=ConVarios())
    resultado = _instalar(equipo)
    assert resultado.es_error and f"Ids posibles: {PYTHON} (Python 3.12" in resultado.texto
    assert _ordenes(equipo) == []


def test_ninguno_parecido(crear_equipo):
    resultado = _instalar(crear_equipo(), "Nadie.Nada")
    assert resultado.texto.endswith("Tampoco encuentra ninguno parecido. No se instaló nada.")


@pytest.mark.parametrize("id_", ["https://x.example/instalar.exe", "C:\\Descargas\\instalar.msi",
                                 f"{PYTHON} --override /S", "--manifest malo.yaml", "install.bat"])
def test_nunca_una_direccion_ni_un_instalador(crear_equipo, id_):
    equipo = crear_equipo()
    resultado = _instalar(equipo, id_)
    assert resultado.es_error and resultado.texto.endswith("No se instaló nada.")
    for llamada in equipo.winget.llamadas:
        assert llamada[0] in ("search", "show") and llamada[3:5] in (
            ["--source", "winget"], ["--exact", "--source"])
        assert not llamada[2].startswith("-") and "://" not in llamada[2]


def test_winget_que_no_esta_lo_dice_antes_del_plan(crear_equipo, monkeypatch):
    """Con el `_winget` de verdad: dice cómo instalarlo y no lo hace."""
    monkeypatch.setattr(modulo_acciones, "_del_path", lambda nombre: None)
    equipo = crear_equipo(winget=_winget)
    resultado = _instalar(equipo)
    assert resultado.es_error
    assert "instálalo o actualízalo tú desde Microsoft Store" in resultado.texto
    assert equipo.acciones.plan_generado() is None and equipo.preguntas == []


def test_winget_que_no_responde(crear_equipo):
    def colgado(argumentos, limite):
        assert limite == 60
        raise subprocess.TimeoutExpired("winget", limite)
    resultado = _instalar(crear_equipo(winget=colgado))
    assert resultado.es_error and resultado.texto == ("no se ejecutó: winget no respondió. No se "
                                                      "hizo nada.")


def test_lo_ya_instalado_no_se_instala_ni_pasa_a_ser_de_vox(crear_equipo):
    equipo = crear_equipo()
    resultado = _instalar(equipo, "Git.Git")
    assert resultado.es_error and "«Git» ya está instalado (versión 2.51.0)" in resultado.texto
    assert equipo.acciones.instalados.vigentes() == {}


class _ConFallo(WingetSimulado):
    """Termina con `codigo` al instalar o desinstalar; `hace` dice si aun así lo hizo."""

    def __init__(self, codigo, hace=False, orden="install"):
        super().__init__()
        self.codigo, self.hace, self.orden = codigo, hace, orden

    def __call__(self, argumentos, limite):
        if argumentos[0] != self.orden:
            return super().__call__(argumentos, limite)
        if self.hace:
            super().__call__(argumentos, limite)
        if self.codigo is None:
            assert limite == 600
            raise subprocess.TimeoutExpired("winget", limite)
        return subprocess.CompletedProcess(["winget"], self.codigo - 2 ** 32, "", "")


@pytest.mark.parametrize("codigo, hace, texto", [
    (0x8A150006, False, "falló: winget no instaló Python 3.12"),
    (0x8A150011, False, "la huella del instalador no coincide"),
    (None, False, "pasó de 10 minutos y se paró; si queda abierta una ventana"),
    # Hay instaladores que terminan con un aviso: manda lo que quedó en el equipo.
    (0x8A150109, True, "Atención: Windows tiene que reiniciarse para terminar."),
    (None, True, "hecho: instalado Python 3.12"),
])
def test_si_winget_falla_o_se_agota_el_tiempo(crear_equipo, codigo, hace, texto):
    equipo = crear_equipo(winget=_ConFallo(codigo, hace))
    _instalar(equipo)
    [resultado] = equipo.si()
    assert texto in resultado.texto and resultado.es_error is not hace
    assert (PYTHON in equipo.acciones.instalados.vigentes()) is hace


def test_con_estandar_las_tres_estan_desactivadas(clonado):
    equipo = clonado(perfil="estandar")
    for resultado in (_instalar(equipo), _paquetes(equipo), _desinstalar(equipo)):
        assert "Esa acción está desactivada en tu perfil" in resultado.texto
        assert "Con /perfil completo, el usuario podría hacerla." in resultado.texto
    assert equipo.winget.llamadas == [] and equipo.instalador.llamadas == []


# ================================================================ desinstalar_programa

def _con_python(crear_equipo, **otros):
    equipo = crear_equipo(**otros)
    _instalar(equipo)
    assert equipo.si()[0].texto.startswith("hecho")
    equipo.preguntas.clear()
    equipo.winget.llamadas.clear()
    return equipo


def test_desinstalar_lo_que_instalo_vox(crear_equipo):
    equipo = _con_python(crear_equipo)
    fecha = equipo.acciones.instalados.vigentes()[PYTHON]["fecha"][:16].replace("T", " ")
    espera = _desinstalar(equipo, PYTHON.lower())
    assert f"1. Desinstala un programa que instaló VOX Desk → {PYTHON}\n" in espera.texto
    [hecho] = equipo.si()
    assert equipo.preguntas == [
        "VOX Desk va a hacer esto:\n"
        "Desinstalar un programa con winget:\n"
        f"  Python 3.12 ({PYTHON})\n"
        "  Versión: 3.12.10\n"
        f"  Lo instaló VOX Desk el {fecha}\n"
        f"  Orden: {ORDEN_DESINSTALAR}\n"
        "Su desinstalador puede pedir permiso de administrador en una ventana de Windows y borrar "
        "los datos del programa. VOX Desk no lo deshace: habría que instalarlo otra vez.\n"
        "Escribe «confirmo» para continuar (cualquier otra respuesta cancela): "]
    assert [" ".join(["winget", *ll]) for ll in _ordenes(equipo)] == [ORDEN_DESINSTALAR]
    assert hecho.texto.startswith(f"hecho: desinstalado Python 3.12 ({PYTHON}) con winget.")
    assert equipo.acciones.instalados.vigentes() == {}
    assert "no lo instaló VOX Desk" in _desinstalar(equipo).texto


def test_lo_que_no_instalo_vox_no_se_desinstala(crear_equipo):
    equipo = crear_equipo()
    resultado = _desinstalar(equipo, "Git.Git")
    assert resultado.es_error and not resultado.plan_de_la_app
    assert ("«Git.Git» no lo instaló VOX Desk, que solo desinstala lo que instaló él (ahora mismo, "
            "nada). No se desinstaló nada.") in resultado.texto
    assert equipo.winget.llamadas == [] and "Git.Git" in equipo.winget.instalados
    # Con algo instalado, dice qué: así el modelo no tiene que adivinar el id.
    equipo.acciones.instalados.anotar("instalado", PYTHON, "Python 3.12", "3.12.10")
    assert f"solo desinstala lo que instaló él ({PYTHON} (Python 3.12, " in \
        _desinstalar(equipo, "Git.Git").texto


def test_lo_instalado_consta_de_una_sesion_a_otra(tmp_path):
    archivo = tmp_path / ".voxdesk" / "instalados.jsonl"
    RegistroInstalados(archivo).anotar("instalado", PYTHON, "Python 3.12", "3.12.10")
    RegistroInstalados(archivo).anotar("instalado", "Git.Git", "Git", "2.51.0")
    archivo.write_text(archivo.read_text(encoding="utf-8") + "{a medias\n", encoding="utf-8")
    otra = RegistroInstalados(archivo)
    assert list(otra.vigentes()) == [PYTHON, "Git.Git"]
    otra.anotar("desinstalado", "Git.Git", "Git", "2.51.0")
    assert list(RegistroInstalados(archivo).vigentes()) == [PYTHON]


def test_un_registro_editado_a_mano_no_mete_opciones_en_la_orden(crear_equipo, tmp_path):
    archivo = tmp_path / "instalados.jsonl"
    archivo.write_text('{"evento": "instalado", "id": "--all"}\n'
                       f'{{"evento": "instalado", "id": "{PYTHON}"}}\n', encoding="utf-8")
    equipo = crear_equipo(instalados=RegistroInstalados(archivo))
    assert "no lo instaló VOX Desk" in _desinstalar(equipo, "--all").texto
    assert equipo.winget.llamadas == []
    equipo.winget.instalados[PYTHON] = "3.12.10"
    assert _desinstalar(equipo).plan_de_la_app  # aunque le falten datos
    assert equipo.si()[0].texto.startswith(f"hecho: desinstalado {PYTHON}")


def test_desinstalar_algo_que_ya_no_esta(crear_equipo):
    equipo = _con_python(crear_equipo)
    del equipo.winget.instalados[PYTHON]
    resultado = _desinstalar(equipo)
    assert resultado.es_error
    assert "winget ya no encuentra «Python 3.12» en este equipo" in resultado.texto
    assert equipo.acciones.instalados.vigentes() == {} and _ordenes(equipo) == []


def test_si_no_se_desinstala_sigue_constando(crear_equipo):
    equipo = _con_python(crear_equipo, winget=_ConFallo(0x8A150030, orden="uninstall"))
    _desinstalar(equipo)
    [resultado] = equipo.si()
    assert resultado.es_error and "el desinstalador no terminó bien" in resultado.texto
    assert PYTHON in equipo.acciones.instalados.vigentes()


def test_deshacer_instalar_programa_lo_desinstala(crear_equipo):
    equipo = _con_python(crear_equipo)
    [espera] = equipo.pedir("deshaz lo último", ("deshacer", {}))
    # El Plan nombra el programa: sin él, el «sí» no valdría.
    assert f"→ {PYTHON}\n" in espera.texto
    assert equipo.si()[0].texto.startswith(f"hecho: desinstalado Python 3.12 ({PYTHON})")
    assert f"Orden: {ORDEN_DESINSTALAR}\n" in equipo.preguntas[0]
    assert "Escribe «confirmo»" in equipo.preguntas[0]
    assert equipo.acciones.instalados.vigentes() == {}
    assert "no hay ninguna acción de esta sesión que deshacer" in _deshacer(equipo).texto


# ================================================================ instalar_paquetes: pip

def test_pip_en_un_venv_del_repositorio(clonado):
    equipo = clonado()
    ruta = equipo.final
    espera = _paquetes(equipo)
    assert espera.plan_de_la_app and equipo.instalador.llamadas == []
    assert ("1. Instala los paquetes de un repositorio que clonó VOX Desk, sin ejecutar sus scripts"
            f" → {ruta.as_posix()}\n") in espera.texto
    [hecho] = equipo.si()
    assert equipo.preguntas == [
        "VOX Desk va a hacer esto:\n"
        "Instalar los paquetes de un repositorio que clonó VOX Desk:\n"
        f"  {ruta}\n"
        "  Con pip, en su entorno virtual .venv (se crea ahora); nada fuera del repositorio\n"
        "  Paquetes (1): rich\n"
        "  Origen: PyPI (pypi.org); también los que necesiten esos paquetes\n"
        "  Órdenes, en esa carpeta:\n"
        "    py -3 -I -m venv .venv\n"
        "    .venv\\Scripts\\python -I -m pip install -r requirements.txt\n"
        "Un paquete de PyPI puede ejecutar código suyo al instalarse; del repositorio no se "
        "ejecuta nada. Tarda 15 minutos como máximo.\n"
        "Escribe «confirmo» para continuar (cualquier otra respuesta cancela): "]
    python = str(paquetes.python_de(ruta / ".venv"))
    assert equipo.instalador.llamadas == [
        ["C:/Windows/py.exe", "-3", "-I", "-m", "venv", str(ruta / ".venv")],
        [python, "-I", "-m", "pip", "install", "-r", str(ruta / "requirements.txt")]]
    assert hecho.texto.startswith(f'hecho: instalados los paquetes de «saludo-vox» con pip en '
                                  f'"{ruta / ".venv"}". No se ejecutó nada del repositorio.')
    assert "Para deshacerla: enviar a la Papelera" in hecho.texto
    creado = equipo.acciones.creados.creado(ruta / ".venv")
    assert (creado["tipo"], creado["accion"]) == ("paquetes", "instalar_paquetes")
    # Otra vez: el .venv es de VOX Desk y se aprovecha.
    equipo.instalador.llamadas.clear()
    _paquetes(equipo)
    assert equipo.si()[0].texto.startswith("hecho")
    assert len(equipo.instalador.llamadas) == 1 and "-m venv" not in equipo.preguntas[-1]


def test_fuera_de_un_clon_de_vox_no_se_instala(crear_equipo):
    equipo = crear_equipo()
    mio = equipo.docs / "mi-proyecto"
    mio.mkdir()
    (mio / "requirements.txt").write_text("rich\n", encoding="utf-8")
    resultado = _paquetes(equipo, mio)
    assert resultado.es_error and not resultado.plan_de_la_app
    assert ("«mi-proyecto» no es un repositorio que clonara VOX Desk: solo instala paquetes en los "
            "que clonó él. No se instaló nada.") in resultado.texto
    assert equipo.instalador.llamadas == []


def test_una_carpeta_dentro_del_clon(clonado):
    equipo = clonado({"api/requirements.txt": "flask\n-r ../comunes.txt\n",
                      "comunes.txt": "attrs\n"})
    _paquetes(equipo, equipo.final / "api")
    assert equipo.si()[0].texto.startswith("hecho")
    assert "Paquetes (2): flask, attrs\n" in equipo.preguntas[0]
    assert (equipo.final / "api" / ".venv").is_dir() and not (equipo.final / ".venv").exists()


def test_sin_el_programa_o_sin_paquetes(clonado):
    equipo = clonado(instalador=InstaladorSimulado(hay=()))
    assert "Python no está instalado en este equipo" in _paquetes(equipo).texto
    (equipo.final / "package.json").write_text('{"dependencies": {"a": "1"}}', encoding="utf-8")
    assert "Node.js, que trae npm, no está instalado" in _paquetes(equipo, gestor="npm").texto
    (equipo.final / "package.json").unlink()
    resultado = _paquetes(equipo, gestor="npm")
    assert "no tiene paquetes de npm, solo de pip" in resultado.texto
    (equipo.final / "requirements.txt").unlink()
    assert "VOX Desk solo instala paquetes con pip y npm" in _paquetes(equipo).texto
    assert 'gestor "yarn" no es válido' in _paquetes(equipo, gestor="yarn").texto


def test_la_vista_previa_dice_con_que_python(clonado):
    class SinLanzador(InstaladorSimulado):
        def python(self):
            return ["C:/Python312/python.exe"]
    equipo = clonado(instalador=SinLanzador())
    _paquetes(equipo)
    equipo.si()
    assert "\n    python -I -m venv .venv\n" in equipo.preguntas[0]
    assert equipo.instalador.llamadas[0][:4] == ["C:/Python312/python.exe", "-I", "-m", "venv"]
    comando = equipo.acciones.registro.entradas()[-1]["comando"]
    assert comando.startswith("python -I -m venv .venv && .venv\\Scripts\\python -I -m pip install")


def test_un_venv_que_no_creo_vox_no_se_toca(clonado):
    equipo = clonado()
    (equipo.final / ".venv").mkdir()
    resultado = _paquetes(equipo)
    assert resultado.es_error
    assert "ya hay un «.venv» que no creó VOX Desk, y no lo toca" in resultado.texto


def test_si_cambia_tras_la_vista_previa_no_se_instala(clonado):
    equipo = clonado()

    def cambiar_y_confirmar(mensaje):
        (equipo.final / "requirements.txt").write_text("otro\n", encoding="utf-8")
        return "confirmo"
    equipo.acciones.puerta._preguntar = cambiar_y_confirmar
    _paquetes(equipo)
    [resultado] = equipo.si()
    assert resultado.es_error
    assert "«requirements.txt» cambió desde la vista previa" in resultado.texto
    assert equipo.instalador.llamadas == [] and not (equipo.final / ".venv").exists()


def _proyecto(carpeta, archivos):
    for nombre, texto in archivos.items():
        archivo = carpeta / nombre
        archivo.parent.mkdir(parents=True, exist_ok=True)
        archivo.write_text(texto, encoding="utf-8", newline="")
    return carpeta


NO_ES_UN_PAQUETE = "no es un paquete de PyPI por su nombre"
CAMBIA_PIP = "cambia de dónde o cómo instala pip"


@pytest.mark.parametrize("texto, motivo", [
    ("https://x.example/y.whl", NO_ES_UN_PAQUETE),
    ("git+https://x.example/y.git", NO_ES_UN_PAQUETE),
    ("y @ https://x.example/y.whl", NO_ES_UN_PAQUETE),
    ("y@git+ssh://x.example/y", NO_ES_UN_PAQUETE),
    ("file:///C:/y.whl", NO_ES_UN_PAQUETE),
    ("./y", NO_ES_UN_PAQUETE), ("..\\y", NO_ES_UN_PAQUETE), ("C:\\y", NO_ES_UN_PAQUETE),
    ("sub/y", NO_ES_UN_PAQUETE), ("y-1.0-py3-none-any.whl", NO_ES_UN_PAQUETE),
    ("y.tar.gz", NO_ES_UN_PAQUETE), ("y.zip ; python_version > '3'", NO_ES_UN_PAQUETE),
    ("rich --config-settings=x=y", NO_ES_UN_PAQUETE), ("rich --global-option=x", NO_ES_UN_PAQUETE),
    ("-e .", CAMBIA_PIP), ("--editable=.", CAMBIA_PIP), ("-i https://x.example/simple", CAMBIA_PIP),
    ("--index-url https://x.example/simple\nrich", CAMBIA_PIP),
    ("--extra-index-url=https://x.example/simple\nrich", CAMBIA_PIP),
    ("--find-links ./ruedas\nrich", CAMBIA_PIP), ("--no-binary :all:\nrich", CAMBIA_PIP),
    ("--trusted-host x.example\nrich", CAMBIA_PIP), ("--pre --index-url x\nrich", CAMBIA_PIP),
    ("-r https://x.example/r.txt", CAMBIA_PIP), ("-r a.txt b.txt", CAMBIA_PIP),
    ("-r ../fuera.txt", "incluye un archivo de fuera del repositorio"),
    ("-rno-esta.txt", "no puedo leer «no-esta.txt»"),
    # Una línea partida es una sola para pip...
    ("y\\\n @ https://x.example/y.whl", NO_ES_UN_PAQUETE),
    ("--index\\\n-url https://x.example/simple\nrich", CAMBIA_PIP),
    # ...pero un comentario que acaba en «\» no sigue en la siguiente.
    ("rich\n# nota \\\n--index-url https://x.example/simple", CAMBIA_PIP),
    ("rich\r--index-url https://x.example/simple", CAMBIA_PIP),
    ("rich\x0c--index-url https://x.example/simple", CAMBIA_PIP),
    ("rich\u2028--index-url https://x.example/simple", CAMBIA_PIP),
    ("# -*- coding: utf-7 -*-\nrich", "dice estar en otra codificación (utf-7)"),
    ("rich\0", "no es texto UTF-8"),
    ("# nada\n\n", "no pide ningún paquete"),
])
def test_requisitos_que_no_se_instalan(tmp_path, texto, motivo):
    """Ni direcciones, ni rutas, ni otro índice: en la duda, no."""
    _proyecto(tmp_path, {"fuera.txt": "rich\n", "repo/requirements.txt": texto})
    with pytest.raises(NoSeInstala) as error:
        planear(tmp_path / "repo", tmp_path / "repo", "pip")
    assert motivo in str(error.value)


def test_una_direccion_en_los_requisitos_se_rechaza_sin_plan(clonado):
    equipo = clonado({"requirements.txt": "rich\ngit+https://x.example/malo.git\n"})
    resultado = _paquetes(equipo)
    assert resultado.es_error and not resultado.plan_de_la_app
    assert ("VOX Desk no puede instalar los paquetes de «saludo-vox»: «requirements.txt» pide algo "
            "que no es un paquete de PyPI por su nombre («git+https://x.example/malo.git»): VOX "
            "Desk no instala desde direcciones ni rutas. No se instaló nada.") in resultado.texto
    assert equipo.instalador.llamadas == []


def test_requisitos_que_si_se_instalan(tmp_path):
    _proyecto(tmp_path, {
        "requirements.txt": "# coding: utf-8\nrich>=13,<15  # consola\n--pre\n\n"
                            "httpx[http2] == 0.27.0 ; python_version >= '3.11'\n"
                            "click \\\n  ==8.1.7 --hash=sha256:ab --hash=sha256:cd\n"
                            "-r otros/dev.txt\n--constraint limites.txt\nrich>=13,<15\n",
        "otros/dev.txt": "pytest\n--requirement=../requirements.txt\n",
        "limites.txt": "attrs==1\n"})
    plan = planear(tmp_path, tmp_path, "pip")
    assert plan.paquetes == ("rich>=13,<15", "httpx[http2]==0.27.0", "click==8.1.7", "pytest")
    assert {r.name for r in plan.leidos} == {"requirements.txt", "dev.txt", "limites.txt"}
    assert plan.cambiado() is None
    (tmp_path / "limites.txt").write_text("attrs==2\n", encoding="utf-8")
    assert plan.cambiado() == "limites.txt"


def test_la_vista_previa_lista_50_paquetes_y_dice_cuantos_mas(tmp_path):
    _proyecto(tmp_path, {"requirements.txt": "".join(f"paquete{i}\n" for i in range(73))})
    vista = paquetes.vista_previa(planear(tmp_path, tmp_path, "pip"), False, [])
    [linea] = [l for l in vista.splitlines() if l.startswith("  Paquetes (73): ")]
    assert "paquete49" in linea and "paquete50" not in linea and linea.endswith("y 23 más")


PYPROJECT = ('[build-system]\nrequires = ["hatchling"]\nbuild-backend = "hatchling.build"\n'
             '[project]\nname = "x"\nversion = "1"\ndependencies = ["rich>=13"]\n')


def test_un_proyecto_sin_requirements_se_instala_con_e(clonado):
    equipo = clonado({"pyproject.toml": PYPROJECT})
    (equipo.final / "requirements.txt").unlink()
    _paquetes(equipo)
    assert equipo.si()[0].texto.startswith("hecho")
    assert "Paquetes (2): rich>=13, hatchling\n" in equipo.preguntas[0]
    assert ".venv\\Scripts\\python -I -m pip install -e .\n" in equipo.preguntas[0]
    assert equipo.instalador.llamadas[-1][-2:] == ["-e", str(equipo.final)]
    # Lo que deja pip junto al proyecto también consta, y se retira con lo demás.
    assert _deshacer(equipo).texto.endswith(
        "Enviado a la Papelera lo que dejó: .venv, proyecto.egg-info.")
    assert not (equipo.final / "proyecto.egg-info").exists()


@pytest.mark.parametrize("archivos, motivo", [
    ({"pyproject.toml": PYPROJECT, "setup.py": "x"}, "código suyo (setup.py)"),
    ({"pyproject.toml": PYPROJECT, "hatch_build.py": "x"}, "código suyo (hatch_build.py)"),
    ({"setup.py": "x"}, "código suyo (setup.py)"),
    ({"pyproject.toml": PYPROJECT.replace("hatchling.build", "propio")}, "los constructores"),
    ({"pyproject.toml": PYPROJECT.replace('build-backend = "hatchling.build"\n', "")},
     "los constructores"),
    ({"pyproject.toml": PYPROJECT.replace("[project]", 'backend-path = ["."]\n[project]')},
     "los constructores"),
    ({"pyproject.toml": PYPROJECT + 'dynamic = ["readme"]\n'}, "dynamic"),
    ({"pyproject.toml": PYPROJECT + "[tool.hatch.build.hooks.custom]\n"}, "ganchos"),
    ({"pyproject.toml": PYPROJECT + '[tool.setuptools.cmdclass]\ninstall = "x.Y"\n'}, "ganchos"),
    ({"pyproject.toml": PYPROJECT + '[tool.poetry]\nbuild = "x.py"\n'}, "ganchos"),
    ({"pyproject.toml": PYPROJECT.replace("rich>=13", "y @ https://x.example/y")},
     NO_ES_UN_PAQUETE),
    ({"pyproject.toml": PYPROJECT.replace('"hatchling"', '"y @ file:///y"')}, NO_ES_UN_PAQUETE),
    ({"pyproject.toml": PYPROJECT.partition("[project]")[0]}, "no tiene la tabla [project]"),
    ({"pyproject.toml": "[["}, "errores de formato"),
    ({"requirements.txt": "rich\n", "sub/sitecustomize.py": "x"}, "que Python ejecuta al arrancar"),
])
def test_lo_que_ejecutaria_codigo_del_repositorio_no_se_instala(tmp_path, archivos, motivo):
    with pytest.raises(NoSeInstala) as error:
        planear(_proyecto(tmp_path, archivos), tmp_path, "pip")
    assert motivo in str(error.value)


# ================================================================ instalar_paquetes: npm

def test_npm_sin_scripts_y_con_su_lista(clonado):
    equipo = clonado(CON_NPM)
    (equipo.final / "requirements.txt").unlink()
    _paquetes(equipo)
    [hecho] = equipo.si()
    assert equipo.preguntas == [
        "VOX Desk va a hacer esto:\n"
        "Instalar los paquetes de un repositorio que clonó VOX Desk:\n"
        f"  {equipo.final}\n"
        "  Con npm, en su carpeta node_modules (se crea ahora); nada fuera del repositorio\n"
        "  Paquetes (2): react ^18.2.0, vite ~5.4\n"
        "  Origen: npm (registry.npmjs.org); también los que necesiten esos paquetes\n"
        "  Órdenes, en esa carpeta:\n"
        "    npm install --ignore-scripts\n"
        "No se ejecuta ningún script. Tarda 15 minutos como máximo.\n"
        "Escribe «confirmo» para continuar (cualquier otra respuesta cancela): "]
    assert equipo.instalador.llamadas == [
        ["C:/nodejs/node.exe", "C:/nodejs/npm-cli.js", "install", "--ignore-scripts"]]
    assert ("Scripts de package.json (VOX Desk no ejecutó ninguno; puedes autorizarlos aparte, "
            "ejecutándolos tú):\n- postinstall: node malo.js\n- build: vite build\n") in hecho.texto
    assert (equipo.final / "node_modules").is_dir()


def test_un_proyecto_con_los_dos_gestores_pregunta_cual(clonado):
    equipo = clonado(CON_NPM)
    resultado = _paquetes(equipo)
    assert resultado.es_error and "tiene paquetes de pip y de npm: di cuál" in resultado.texto
    ruta = equipo.final.as_posix()
    pip, npm = equipo.pedir("instala sus paquetes", *(
        ("instalar_paquetes", {"ruta": ruta, "gestor": g}) for g in ("pip", "npm")))
    assert pip.plan_de_la_app and npm.plan_de_la_app
    assert "(gestor: pip)" in npm.texto and "(gestor: npm)" in npm.texto
    assert [r.texto.split(" con ")[1][:3] for r in equipo.si()] == ["pip", "npm"]


@pytest.mark.parametrize("version", ["^18.2.0", "~5.4", ">=1 <2 || 3.x", "*", "", "latest",
                                     "npm:otro@^1", "npm:@ambito/otro@2"])
def test_versiones_de_npm_que_valen(tmp_path, version):
    _proyecto(tmp_path, {"package.json": json.dumps({"dependencies": {"@a/b": version}})})
    assert planear(tmp_path, tmp_path, "npm").paquetes == (f"@a/b {version}".strip(),)


@pytest.mark.parametrize("version", [
    "https://x.example/y.tgz", "http://x.example/y", "git+https://x.example/y.git", "github:a/b",
    "a/b", "a/b#main", "git@x.example:a/b.git", "file:../y", "../y", "./y", "~/y", "/y", "C:\\y",
    "link:../y", "workspace:*", "y.tgz", ".", "npm:a/b@1", 'npm:y@file:../z',
])
@pytest.mark.parametrize("campo", ["dependencies", "optionalDependencies", "overrides"])
def test_npm_solo_del_registro_por_nombre_y_version(tmp_path, campo, version):
    tabla = {"y": version} if campo != "overrides" else {"z": {"y": version}}
    _proyecto(tmp_path, {"package.json": json.dumps({"dependencies": {"a": "1"}, campo: tabla})})
    with pytest.raises(NoSeInstala, match="VOX Desk solo instala del registro de npm"):
        planear(tmp_path, tmp_path, "npm")


@pytest.mark.parametrize("archivos, motivo", [
    ({".npmrc": "registry=https://x.example/\n"}, "su .npmrc cambia de dónde o cómo instala npm"),
    ({".npmrc": "@a:registry=https://x.example/\n"}, "su .npmrc"),
    ({".npmrc": "# nota\nignore-scripts=false\n"}, "«ignore-scripts»"),
    ({".npmrc": "node-options=--require ./malo.js\n"}, "«node-options»"),
    ({"package-lock.json": '{"packages": {"node_modules/a": {"resolved": "https://x.example/a"}}}'},
     "package-lock.json descarga de otro sitio"),
    ({"package-lock.json": '{"dependencies": {"a": {"version": "github:a/b#1"}}}'},
     "package-lock.json descarga de otro sitio"),
    ({"npm-shrinkwrap.json": '{"packages": {"x": {"resolved": "../x", "link": true}}}'},
     "npm-shrinkwrap.json descarga de otro sitio"),
    ({"package-lock.json": "{"}, "package-lock.json tiene errores de formato"),
    ({"package.json": '{"workspaces": ["p/*"], "dependencies": {"a": "1"}}'}, "workspaces"),
    ({"package.json": '{"scripts": {"x": "y"}}'}, "package.json no pide ningún paquete"),
    ({"package.json": "[]"}, "package.json tiene errores de formato"),
])
def test_un_proyecto_de_npm_que_no_se_instala(tmp_path, archivos, motivo):
    base = {"package.json": '{"dependencies": {"a": "1"}}'}
    with pytest.raises(NoSeInstala) as error:
        planear(_proyecto(tmp_path, {**base, **archivos}), tmp_path, "npm")
    assert motivo in str(error.value)


def test_un_workspace_de_la_carpeta_de_arriba_tampoco(tmp_path):
    _proyecto(tmp_path, {"package.json": '{"workspaces": ["p"]}',
                         "p/package.json": '{"dependencies": {"a": "1"}}'})
    with pytest.raises(NoSeInstala, match="workspaces"):
        planear(tmp_path / "p", tmp_path, "npm")


def test_npm_con_su_lock_y_un_npmrc_inocuo(tmp_path):
    _proyecto(tmp_path, {
        "package.json": '{"dependencies": {"a": "1"}}',
        ".npmrc": "; nota\nsave-exact=true\nregistry = https://registry.npmjs.org/\n",
        "package-lock.json": json.dumps({"lockfileVersion": 3, "packages": {"node_modules/a": {
            "version": "1.0.0", "resolved": "https://registry.npmjs.org/a/-/a-1.0.0.tgz"}}})})
    assert planear(tmp_path, tmp_path, "npm").paquetes == ("a 1",)


# ================================================================ el entorno de los instaladores

def test_pip_sin_la_configuracion_del_usuario():
    entorno = paquetes.entorno_de_pip({"PATH": "x", "PIP_INDEX_URL": "https://x.example",
                                       "PYTHONPATH": "y", "PythonStartup": "z", "VIRTUAL_ENV": "v"})
    assert entorno["PATH"] == "x" and entorno["PIP_CONFIG_FILE"] == os.devnull
    assert entorno["PIP_REQUIRE_VIRTUALENV"] == "1"
    assert not {"PIP_INDEX_URL", "PYTHONPATH", "PythonStartup", "VIRTUAL_ENV"} & set(entorno)


def test_npm_solo_con_su_registro_y_sin_scripts():
    entorno = paquetes.entorno_de_npm({"PATH": "x", "NPM_CONFIG_REGISTRY": "https://x.example",
                                       "npm_config_ignore_scripts": "false",
                                       "NODE_OPTIONS": "--require malo.js"})
    assert entorno["npm_config_registry"] == "https://registry.npmjs.org/"
    assert entorno["npm_config_ignore_scripts"] == "true"
    assert entorno["npm_config_save"] == "false"  # no escribe package-lock.json
    assert not os.path.exists(entorno["npm_config_git"])
    assert not {"NPM_CONFIG_REGISTRY", "NODE_OPTIONS"} & set(entorno)


def test_python_y_npm_del_equipo(monkeypatch, tmp_path):
    npm = tmp_path / "nodejs" / "npm.cmd"
    programa = npm.parent / "node_modules" / "npm" / "bin" / "npm-cli.js"
    hay = {"python": str(tmp_path / "WindowsApps" / "python.exe"),
           "python3": str(tmp_path / "Python312" / "python3.exe"), "npm": str(npm),
           "node": str(npm.parent / "node.exe"), "py": "C:/Windows/py.exe"}
    monkeypatch.setattr(modulo_acciones, "_del_path", hay.get)
    versiones = {"Python": "3.12.4"}
    monkeypatch.setattr(modulo_acciones, "_version_instalada", versiones.get)
    equipo = InstaladorDelEquipo()
    assert equipo.python() == ["C:/Windows/py.exe", "-3"]
    del hay["py"]
    assert equipo.python() == [hay["python3"]]  # el de WindowsApps, el último
    assert equipo.npm() is None
    programa.parent.mkdir(parents=True)
    programa.write_text("", encoding="utf-8")
    assert equipo.npm() == [hay["node"], str(programa)]  # nunca npm.cmd
    versiones.clear()
    assert equipo.python() is None


# ================================================================ fallos y tiempo agotado

class _ConProblema(InstaladorSimulado):
    """Deja a medias lo que instala y se cuelga (`codigo` None) o termina con un error."""

    def __init__(self, codigo=None, donde="install"):
        super().__init__()
        self.codigo, self.donde, self.limites = codigo, donde, []

    def correr(self, argv, carpeta, limite, entorno):
        self.limites.append(limite)
        proceso = super().correr(argv, carpeta, limite, entorno)
        if self.donde not in argv:
            return proceso
        if self.codigo is None:
            raise subprocess.TimeoutExpired(argv, limite)
        return subprocess.CompletedProcess(argv, self.codigo, "bajando\n",
                                           "ERROR: No matching distribution found for rich\n"
                                           "[notice] otra cosa\n")


@pytest.mark.parametrize("codigo, donde, texto", [
    (None, "install", "falló: la instalación pasó de 15 minutos y se paró, con todo lo que había "
                      "abierto. Enviado a la Papelera lo que dejó: .venv."),
    (None, "venv", "falló: la instalación pasó de 15 minutos y se paró"),
    (1, "install", "falló: pip no pudo instalar los paquetes (ERROR: No matching distribution "
                   "found for rich). Enviado a la Papelera lo que dejó: .venv."),
    (1, "venv", "falló: no se pudo crear .venv ("),
])
def test_si_falla_o_se_agota_el_tiempo_no_queda_nada(clonado, codigo, donde, texto):
    equipo = clonado(instalador=_ConProblema(codigo, donde))
    _paquetes(equipo)
    [resultado] = equipo.si()
    assert resultado.es_error and resultado.texto.startswith(texto)
    assert not (equipo.final / ".venv").exists()
    assert equipo.papelera.enviados == [equipo.final / ".venv"]
    assert equipo.acciones.creados.creado(equipo.final / ".venv") is None
    # El tiempo es uno para todas las órdenes.
    assert all(0 < limite <= 900 for limite in equipo.instalador.limites)
    assert sorted(equipo.instalador.limites, reverse=True) == equipo.instalador.limites
    # El clon sigue como estaba.
    assert _deshacer(equipo).texto.startswith("hecho: enviado a la Papelera")


def test_un_fallo_al_repetir_no_se_lleva_el_venv_que_ya_estaba(clonado):
    equipo = clonado()
    _paquetes(equipo)
    equipo.si()
    equipo.acciones._instalador = _ConProblema(1)
    _paquetes(equipo)
    [resultado] = equipo.si()
    assert resultado.es_error and "No hay ninguna carpeta nueva que retirar." in resultado.texto
    assert (equipo.final / ".venv").is_dir() and equipo.papelera.enviados == []


def test_deshacer_dos_instalaciones_en_el_mismo_venv(clonado):
    equipo = clonado()
    for _ in range(2):
        _paquetes(equipo)
        equipo.si()
    assert _deshacer(equipo).texto.endswith("Enviado a la Papelera lo que dejó: .venv.")
    assert "ya no estaban. No se tocó nada." in _deshacer(equipo).texto
    assert _deshacer(equipo).texto.startswith("hecho: enviado a la Papelera")  # y el clon


def test_si_se_agota_el_tiempo_termina_tambien_los_hijos(tmp_path):
    """Con programas de verdad: un Python que abre otro, que no para de escribir."""
    latido = tmp_path / "latido"
    nieto = f"import time\nwhile True: open({str(latido)!r}, 'a').write('x'); time.sleep(0.02)"
    hijo = ("import subprocess, sys, time\n"
            f"subprocess.Popen([sys.executable, '-c', {nieto!r}])\ntime.sleep(60)")
    inicio = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        _correr([sys.executable, "-c", hijo], 2)
    assert time.monotonic() - inicio < 20
    escrito = latido.stat().st_size
    time.sleep(0.5)
    assert escrito and latido.stat().st_size == escrito


def test_correr_devuelve_lo_que_escribio_el_programa(tmp_path):
    codigo = ("import os, sys; print(os.getcwd(), os.environ['X'])\n"
              "print('mal', file=sys.stderr); sys.exit(3)")
    proceso = _correr([sys.executable, "-c", codigo], 60, {**os.environ, "X": "1"}, tmp_path)
    assert (proceso.returncode, proceso.stderr.strip()) == (3, "mal")
    carpeta, valor = proceso.stdout.strip().rsplit(" ", 1)
    assert os.path.samefile(carpeta, tmp_path) and valor == "1"


# ================================================================ deshacer

def test_deshacer_paquetes_programa_y_clon_en_orden(clonado):
    equipo = clonado()
    _instalar(equipo)
    equipo.si()
    _paquetes(equipo)
    equipo.si()
    equipo.preguntas.clear()
    assert _deshacer(equipo).texto == (
        "hecho: retirados los paquetes de «saludo-vox». Enviado a la Papelera lo que dejó: .venv.")
    assert "Escribe «confirmo»" in equipo.preguntas[0]
    assert _deshacer(equipo).texto.startswith("hecho: desinstalado Python 3.12")
    assert _deshacer(equipo).texto.startswith(f'hecho: enviado a la Papelera "{equipo.final}"')
    assert not equipo.final.exists() and equipo.acciones.creados.vigentes() == {}


def _con_venv_dentro(clonado):
    """Un clon en el que sigue el .venv de VOX Desk: la instalación falló y no se pudo retirar."""
    equipo = clonado(instalador=_ConProblema(1))
    enviar = equipo.papelera.enviar

    def fallar(ruta):
        raise ErrorPapelera("está en uso")
    equipo.papelera.enviar = fallar
    _paquetes(equipo)
    [resultado] = equipo.si()
    assert resultado.es_error and "No pude enviar a la Papelera" in resultado.texto
    assert paquetes.python_de(equipo.final / ".venv").is_file()
    equipo.papelera.enviar = enviar
    return equipo


def test_deshacer_el_clon_tolera_lo_que_creo_vox(clonado):
    equipo = _con_venv_dentro(clonado)
    assert _deshacer(equipo).texto == (
        f'hecho: enviado a la Papelera "{equipo.final}", que clonó VOX Desk y seguía sin cambios '
        "tuyos.")
    assert not equipo.final.exists()


@pytest.mark.parametrize("cambiar, motivo", [
    (lambda c: (c / "mío.txt").write_text("x", encoding="utf-8"), "cambios locales (mío.txt)"),
    (lambda c: (c / "saludo.py").write_text("x", encoding="utf-8"), "cambios locales (saludo.py)"),
    (lambda c: (c / ".git" / "commits_propios").write_text("", encoding="utf-8"), "commits nuevos"),
    (lambda c: _proyecto(c, {"node_modules/mío": "x"}), "cambios locales (node_modules/mío)"),
    # Otro .venv con el mismo nombre ya no es el de VOX Desk.
    (lambda c: ((c / ".venv").rename(c.parent / "fuera"), _proyecto(c, {".venv/mío": "x"})),
     "cambios locales (.venv/mío)"),
])
def test_con_otro_cambio_el_clon_no_se_deshace(clonado, cambiar, motivo):
    equipo = _con_venv_dentro(clonado)
    cambiar(equipo.final)
    resultado = _deshacer(equipo)
    assert resultado.es_error and "ya es un proyecto activo" in resultado.texto
    assert motivo in resultado.texto and equipo.final.exists()
    assert equipo.papelera.enviados == []


def test_enviar_a_la_papelera_no_vale_para_los_paquetes(clonado):
    equipo = clonado()
    _paquetes(equipo)
    equipo.si()
    [resultado] = equipo.pedir("borra el .venv", ("enviar_a_papelera", {
        "ruta": (equipo.final / ".venv").as_posix()}))
    assert resultado.es_error and (equipo.final / ".venv").is_dir()


# ================================================================ lo que ve el modelo

def test_el_modelo_conoce_el_flujo_solo_si_puede_instalar():
    def descripcion(perfil):
        return Acciones(lambda m: "", config=Configuracion(),
                        perfil=perfil).herramientas()[1]["description"]
    completo = descripcion("completo")
    assert ("«Instala lo que necesita X», un Plan por paso: clonar si falta, "
            "analizar_dependencias, cada programa que falte y los paquetes.") in completo
    assert "Uno por Plan, con su id." in completo
    for perfil in ("lectura", "estandar"):
        assert "un Plan por paso" not in descripcion(perfil)
        assert "instalar_programa, instalar_paquetes, desinstalar_programa." in descripcion(perfil)


def test_las_notas_para_el_modelo_no_se_le_ensenan_al_usuario(crear_equipo):
    equipo = crear_equipo()
    assert "Uno por Plan" not in _instalar(equipo).texto
    equipo.acciones.nuevo_turno("qué puedes hacer")
    ayuda = equipo.acciones.ejecutar("ejecutar_accion", {"accion": "ayuda"}).texto
    assert "Instala un programa con winget" in ayuda and "un Plan por paso" not in ayuda


def test_el_catalogo_simulado_contesta_como_winget():
    simulado = WingetSimulado()
    for programa in CATALOGO_SIMULADO:
        ficha = winget.leer_ficha(simulado(winget.para_mostrar(programa.id), 1).stdout, programa.id)
        assert ficha == programa
    assert winget.leer_filas(simulado(winget.para_listar("Git.Git"), 1).stdout) == [
        Programa("Git.Git", "Git", "2.51.0")]
