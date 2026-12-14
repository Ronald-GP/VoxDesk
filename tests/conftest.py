"""Fixtures comunes. Ninguna prueba abre programas ni llama a la red:
subprocess.run, os.startfile y shutil.which se sustituyen por espías."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

from voxdesk import __main__ as modulo_main
from voxdesk import acciones as modulo_acciones
from voxdesk import capacidad as modulo_capacidad
from voxdesk import config as modulo_config
from voxdesk import conocimiento as modulo_conocimiento
from voxdesk import eval as modulo_eval
from voxdesk import registro as modulo_registro
from voxdesk.acciones import Acciones
from voxdesk.conocimiento import parsear_proyectos

DIR_APP = Path(__file__).resolve().parent.parent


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
    # Ninguna prueba lee los favoritos reales de este equipo (conocimiento/proyectos.local.md):
    # con este nombre nunca existe. Las pruebas de proyectos.local.md lo restauran en su carpeta
    # temporal.
    monkeypatch.setattr(modulo_conocimiento, "PROYECTOS_LOCAL", "proyectos.local.nunca-en-pruebas.md")
    # Las carpetas temporales del eval, en la de la prueba y no en la carpeta personal real. La
    # carpeta personal que el eval quita de los resultados no existe: las pruebas de esa
    # sustitución fijan la suya.
    monkeypatch.setattr(modulo_eval, "base_carpeta_temporal", lambda: tmp_path)
    monkeypatch.setattr(modulo_eval, "carpeta_personal",
                        lambda: tmp_path / "carpeta-personal-de-prueba")
    # Ninguna prueba lee ni escribe los resultados reales de la prueba de capacidad
    # (~/.voxdesk), y `vox` no la ejecuta sola: las pruebas de capacidad la llaman directamente.
    monkeypatch.setattr(modulo_capacidad, "carpeta_datos", lambda: tmp_path / ".voxdesk")
    # Ni el registro de acciones de la V4 (~/.voxdesk/registro).
    monkeypatch.setattr(modulo_registro, "carpeta_de_datos", lambda: tmp_path / ".voxdesk")
    monkeypatch.setattr(modulo_main, "prueba_automatica", lambda config: None)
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
def proyectos_md(carpetas):
    demo = carpetas["demo"].as_posix()
    perdido = (carpetas["tmp"] / "no-existe").as_posix()
    return f"""# Guía de proyectos

## Proyectos

### Proyecto demo
- **Alias:** demo, el demo
- **Ruta:** `{demo}`
- **Descripción:** Proyecto de prueba.
- **Archivo principal:** `index.html`
- **Notas para el asistente de código:** No tocar las fórmulas.

### Proyecto perdido
- **Alias:** perdido
- **Ruta:** `{perdido}`  ← COMPLETAR/VERIFICAR
- **Descripción:** Su carpeta no existe.

### Proyecto raro
- **Alias:** raro
- **Ruta:** `C:/tmp/a&b`
- **Descripción:** Ruta con metacaracteres de cmd.

### (Plantilla — copia y completa)
- **Alias:**
- **Ruta:** `C:/...`

## Rutinas

### Inicio de jornada de programación
- **Alias:** inicio de jornada, empezar a programar
- **Pasos:** abrir el proyecto en VS Code → iniciar el asistente de código sin instrucción.
"""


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
def crear_acciones(proyectos_md):
    """Acciones para probar cada acción por separado: se llaman directamente, sin un turno del
    usuario, así que cuentan como ya confirmadas (`confirmacion_previa`; la app nunca lo activa).
    Las pruebas de la puerta de ejecución (test_catalogo.py, test_v4.py) la usan sin esto."""
    def _crear(confirmar=lambda mensaje: True, simular=False, confirmacion_previa=True, **otros):
        return Acciones(parsear_proyectos(proyectos_md).proyectos, confirmar, simular=simular,
                        confirmacion_previa=confirmacion_previa, **otros)
    return _crear


@pytest.fixture
def conocimiento_tmp(tmp_path):
    """Conocimiento de prueba con rutas que existen en este equipo (Windows o Linux)."""
    calculadora = tmp_path / "Calculadora solar"
    calculadora.mkdir()
    (calculadora / "index.html").write_text("<html></html>", encoding="utf-8")
    vox = tmp_path / "vox"
    vox.mkdir()
    carpeta = tmp_path / "conocimiento-prueba"
    carpeta.mkdir()
    (carpeta / "PROMPT.md").write_text("# PROMPT DE PRUEBA\nEres VOX Desk.", encoding="utf-8")
    shutil.copy(DIR_APP / "conocimiento" / "acciones.md", carpeta / "acciones.md")
    (carpeta / "proyectos.md").write_text(f"""# Guía de proyectos

## Proyectos

### Calculadora solar
- **Alias:** calculadora, la calculadora
- **Ruta:** `{calculadora.as_posix()}`
- **Descripción:** Calculadora de prueba.
- **Archivo principal:** `index.html`
- **Notas para el asistente de código:** No modificar las fórmulas.

### VOX Desk
- **Alias:** vox, vox desk
- **Ruta:** `{vox.as_posix()}`
- **Descripción:** Este agente.

## Rutinas
""", encoding="utf-8")
    return carpeta
