"""Fixtures comunes. Ninguna prueba abre programas, llama a la red ni lee el equipo real:
subprocess.run, os.startfile y shutil.which se sustituyen por espías, y las carpetas conocidas,
el menú Inicio y las consultas del equipo, por carpetas temporales y datos simulados."""

from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

import pytest

from voxdesk import __main__ as modulo_main
from voxdesk import acciones as modulo_acciones
from voxdesk import aplicaciones as modulo_aplicaciones
from voxdesk import capacidad as modulo_capacidad
from voxdesk import carpetas as modulo_carpetas
from voxdesk import config as modulo_config
from voxdesk import eval as modulo_eval
from voxdesk import identidad as modulo_identidad
from voxdesk import papelera as modulo_papelera
from voxdesk import registro as modulo_registro
from voxdesk.acciones import Acciones

@pytest.fixture(autouse=True)
def raices_de_prueba(monkeypatch, tmp_path):
    """Raíces permitidas de las pruebas: sus carpetas temporales, no la carpeta personal.

    Las pruebas crean sus proyectos en tmp_path, y el eval también (en lugar de en la carpeta
    personal, ver más abajo). En Windows tmp_path está dentro de AppData (protegida) y en Linux
    fuera de la carpeta personal,
    así que con las raíces reales se rechazarían. Las pruebas de la política de rutas
    (test_rutas.py) fijan su propia raíz.
    """
    raices = [Path(tempfile.gettempdir()).resolve(), tmp_path.resolve()]
    monkeypatch.setattr(modulo_acciones, "raices_permitidas", lambda: list(raices))
    # Ninguna prueba lee el config.toml real del equipo ni hereda una configuración activada.
    monkeypatch.setenv(modulo_config.VARIABLE_ENTORNO, str(tmp_path / "sin-config.toml"))
    monkeypatch.setattr(modulo_config, "_activa", None)
    # Ninguna prueba consulta las carpetas conocidas reales (SHGetKnownFolderPath), el menú Inicio
    # real ni los comandos de consulta (Get-StartApps, tasklist): las carpetas conocidas están en
    # una carpeta personal de prueba que no existe salvo que la prueba la cree.
    casa = tmp_path / "casa-de-prueba"
    monkeypatch.setattr(modulo_carpetas, "ruta_del_sistema",
                        lambda clave: casa / modulo_carpetas.CARPETAS[clave][2])
    monkeypatch.setattr(modulo_aplicaciones, "carpetas_del_menu_inicio", lambda: [])

    def consulta_prohibida(argv):
        raise OSError(f"las pruebas no ejecutan comandos de consulta ({argv[0]})")
    monkeypatch.setattr(modulo_acciones, "_consultar", consulta_prohibida)
    # Ni git, ni la API de GitHub, ni las versiones instaladas, ni winget, pip o npm (fase 6): las
    # pruebas los simulan.
    def repositorios_prohibidos(*args, **kwargs):
        raise AssertionError("las pruebas no ejecutan git, winget, pip ni npm, ni consultan GitHub")
    for nombre in ("_git", "_correr", "consultar_github", "_version_instalada", "_winget",
                   "_actualizar_path"):
        monkeypatch.setattr(modulo_acciones, nombre, repositorios_prohibidos)
    # Las carpetas temporales del eval, en la de la prueba y no en la carpeta personal real. La
    # carpeta personal que el eval quita de los resultados no existe: las pruebas de esa
    # sustitución fijan la suya.
    monkeypatch.setattr(modulo_eval, "base_carpeta_temporal", lambda: tmp_path)
    monkeypatch.setattr(modulo_eval, "carpeta_personal",
                        lambda: tmp_path / "carpeta-personal-de-prueba")
    # Ninguna prueba lee ni escribe los resultados reales de la prueba de capacidad
    # (~/.voxdesk), y `vox` no la ejecuta sola: las pruebas de capacidad la llaman directamente.
    monkeypatch.setattr(modulo_capacidad, "carpeta_datos", lambda: tmp_path / ".voxdesk")
    # Ni el registro de acciones (~/.voxdesk/registro).
    monkeypatch.setattr(modulo_registro, "carpeta_de_datos", lambda: tmp_path / ".voxdesk")
    monkeypatch.setattr(modulo_main, "prueba_automatica", lambda config: None)
    # Ni la Papelera de reciclaje real (fase 5): sus funciones de Windows fallan si se llaman;
    # las pruebas usan PapeleraSimulada.
    def papelera_prohibida(*args, **kwargs):
        raise AssertionError("las pruebas no tocan la Papelera de reciclaje real")
    for nombre in ("_shfileop_enviar", "_shquery_contenido", "_shempty_vaciar"):
        monkeypatch.setattr(modulo_papelera, nombre, papelera_prohibida)
    # Ni el mantenimiento real (fase 5): la carpeta de temporales del sistema (la de las pruebas
    # está dentro de ella), la elevación de Windows ni la cuenta atrás de la consola. Las pruebas
    # de mantenimiento pasan su carpeta de temporales y su cuenta atrás.
    def mantenimiento_prohibido(*args, **kwargs):
        raise AssertionError("las pruebas no usan %TEMP%, la elevación ni la cuenta atrás reales")
    for nombre in ("temporales_del_sistema", "_lanzar_elevado", "cuenta_atras_en_consola"):
        monkeypatch.setattr(modulo_acciones, nombre, mantenimiento_prohibido)
    # Ni la terminal real (fase 6b): ni sus modos ni preguntarle nada.
    def terminal_prohibida(*args, **kwargs):
        raise AssertionError("las pruebas no tocan la terminal real")
    for nombre in ("_leer_modo", "_fijar_modo", "_leer_windows", "_leer_posix", "_ConsolaReal"):
        monkeypatch.setattr(modulo_identidad, nombre, terminal_prohibida)
    return raices


@pytest.fixture
def carpetas(tmp_path):
    demo = tmp_path / "Proyecto demo"
    (demo / "sub").mkdir(parents=True)
    (demo / "index.html").write_text("<html></html>", encoding="utf-8")
    (demo / "lanzar.bat").write_text("echo hola", encoding="utf-8")
    (demo / "acceso.lnk").write_bytes(b"")
    (demo / "sub" / "notas.txt").write_text("notas", encoding="utf-8")
    fuera = tmp_path / "secreto.txt"
    fuera.write_text("no tocar", encoding="utf-8")
    return {"tmp": tmp_path, "demo": demo, "fuera": fuera}


@pytest.fixture
def demo(carpetas):
    """La ruta de «Proyecto demo» tal como la daría el usuario (con «/»)."""
    return carpetas["demo"].as_posix()


# Carpeta del PATH simulado: una ruta absoluta en el sistema donde corren las pruebas.
BIN = "C:\\bin" if os.name == "nt" else "/opt/bin-simulado"

# PATH simulado. Incluye el script `code` sin extensión que trae VS Code en su carpeta bin:
# si el código buscara "code" a secas, lo encontraría y fallaría con WinError 193.
PATH_SIMULADO = frozenset({"explorer.exe", "code", "code.cmd", "claude.cmd", "wt.exe"})


@pytest.fixture
def espias(monkeypatch, tmp_path):
    """Registra cada llamada a subprocess.run y os.startfile en lugar de ejecutarla.

    shutil.which busca en `llamadas["path"]` (nombres de archivo presentes en BIN) y
    anota cada nombre consultado en `llamadas["which"]`. %APPDATA% y %USERPROFILE% apuntan a
    carpetas vacías de la prueba, para que los respaldos de búsqueda no encuentren los
    programas reales del equipo.
    """
    entorno = tmp_path / "entorno"
    appdata = entorno / "AppData" / "Roaming"
    perfil = entorno / "perfil"
    appdata.mkdir(parents=True)
    perfil.mkdir(parents=True)
    monkeypatch.setenv("APPDATA", str(appdata))
    monkeypatch.setenv("USERPROFILE", str(perfil))
    llamadas = {
        "run": [], "startfile": [], "codigo": 0, "stderr": "",
        "which": [], "path": set(PATH_SIMULADO),
        "appdata": appdata, "perfil": perfil, "bin": BIN,
    }

    def run(argv, **kwargs):
        llamadas["run"].append((argv, kwargs))
        return subprocess.CompletedProcess(argv, llamadas["codigo"], None, llamadas["stderr"])

    def startfile(ruta):
        llamadas["startfile"].append(ruta)

    def which(nombre):
        llamadas["which"].append(nombre)
        return os.path.join(BIN, nombre) if nombre in llamadas["path"] else None

    monkeypatch.setattr(modulo_acciones.subprocess, "run", run)
    monkeypatch.setattr(modulo_acciones.os, "startfile", startfile, raising=False)
    monkeypatch.setattr(modulo_acciones.shutil, "which", which)
    return llamadas


@pytest.fixture
def crear_acciones(carpetas):
    """Acciones para probar cada acción por separado: se llaman directamente, sin un turno del
    usuario, así que cuentan como ya confirmadas (`confirmacion_previa`; la app nunca lo activa).
    Las pruebas de la puerta de ejecución (test_catalogo.py, test_v4.py) la usan sin esto."""
    def _crear(confirmar=lambda mensaje: "sí", simular=False, confirmacion_previa=True, **otros):
        return Acciones(confirmar, simular=simular, confirmacion_previa=confirmacion_previa,
                        **otros)
    return _crear

