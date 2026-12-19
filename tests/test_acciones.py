"""Validación de rutas, catálogo cerrado y confirmación de iniciar_asistente."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from agente_falso import accion

from voxdesk.acciones import componer_instruccion


def compuesta(ruta, tarea):
    """La instrucción que compone la aplicación (fase 5, A2) para `tarea` en la carpeta `ruta`."""
    return componer_instruccion(Path(ruta).resolve(), tarea)

from voxdesk import acciones as modulo_acciones
from voxdesk.acciones import (
    MAX_INSTRUCCION,
    MODO_PERMISOS_PLAN,
    AccionRechazada,
    sanear_instruccion,
)

DIR_CODIGO = Path(__file__).resolve().parent.parent / "voxdesk"


# Pruebas que dependen de cómo resuelve Windows las rutas y las variables %APPDATA% y
# %USERPROFILE%. En Linux (por ejemplo, en la nube) se omiten.
solo_windows = pytest.mark.skipif(
    sys.platform != "win32", reason="solo aplica en Windows (%APPDATA%, %USERPROFILE%)"
)


def sin_llamadas(espias):
    return not espias["run"] and not espias["startfile"]


def en_bin(espias, nombre):
    """Ruta absoluta de un programa en la carpeta del PATH simulado (ver conftest.py)."""
    return os.path.join(espias["bin"], nombre)


# ---------------------------------------------------------------- catálogo

def test_dos_herramientas_y_el_catalogo(crear_acciones):
    """El modelo ve dos herramientas; las acciones son las del catálogo (desde la fase 5, con
    las de archivos de riesgo alto)."""
    acciones = crear_acciones()
    assert [h["name"] for h in acciones.herramientas()] == ["listar_acciones", "ejecutar_accion"]
    assert acciones.catalogo.ids() == [
        "ayuda", "buscar", "abrir_carpeta", "abrir_archivo", "abrir_proyecto_editor",
        "iniciar_asistente", "listar_aplicaciones", "abrir_aplicacion", "abrir_configuracion",
        "crear_carpeta", "crear_archivo_texto", "renombrar", "mover", "copiar", "ordenar",
        "info_equipo", "editar_texto", "enviar_a_papelera", "vaciar_papelera",
        # Fase 5, bloque C: mantenimiento.
        "cache_dns", "bloquear_pantalla", "suspender", "limpiar_temporales", "cache_store",
        "apagar", "reiniciar", "sfc_scannow", "dism_restaurar",
        # Fase 6: repositorios.
        "clonar_repositorio", "analizar_dependencias", "instalar_programa", "instalar_paquetes",
        "desinstalar_programa", "que_hice_hoy", "deshacer",
    ]


def test_ninguna_herramienta_borra_ni_ejecuta_comandos_libres(crear_acciones):
    """Ninguna acción del catálogo borra ni ejecuta comandos libres. ejecutar_accion solo
    ejecuta acciones del catálogo (su id es un enum). Desde la fase 4 hay acciones que mueven y
    renombran (nivel 2, sin sobrescribir): son exactamente las de archivos. Desde la 6, tres que
    instalan o desinstalan (nivel 3): ningún parámetro lleva una dirección ni una orden."""
    prohibidas = re.compile(r"borr|elimin|comando|shell|bash|ejecutar|push")
    acciones = crear_acciones()
    for nombre in acciones.catalogo.ids():
        assert not prohibidas.search(nombre), nombre
    cambian = [n for n in acciones.catalogo.ids()
               if re.search(r"mover|renombr|copiar|crear|ordenar", n)]
    assert cambian == ["crear_carpeta", "crear_archivo_texto", "renombrar", "mover", "copiar",
                       "ordenar"]
    assert all(acciones.catalogo.obtener(n).nivel == 2 for n in cambian)
    instalan = [a for a in acciones.catalogo if "instal" in a.id]
    assert {a.id: [p.nombre for p in a.parametros] for a in instalan} == {
        "instalar_programa": ["id_winget"], "instalar_paquetes": ["ruta", "gestor"],
        "desinstalar_programa": ["id_winget"]}
    assert all(a.nivel == 3 for a in instalan)
    ejecutar = acciones.herramientas()[1]["input_schema"]["properties"]["accion"]
    assert ejecutar["enum"] == acciones.catalogo.ids()


def test_sin_favoritos_el_destino_es_una_ruta(crear_acciones):
    """Fase 3: no hay parámetro proyecto ni lista de favoritos; el destino es ruta."""
    acciones = crear_acciones()
    # Fase 4, bloque C: los parámetros solo van por su nombre en la línea de cada acción.
    descripcion = acciones.herramientas()[1]["description"]
    assert not re.search(r"[(,] ?proyecto", descripcion) and "abrir_carpeta(ruta)" in descripcion
    assert all(p.nombre != "proyecto" for a in acciones.catalogo for p in a.parametros)


def test_esquemas_cerrados(crear_acciones):
    for herramienta in crear_acciones().herramientas():
        esquema = herramienta["input_schema"]
        assert esquema["type"] == "object"
        assert esquema["additionalProperties"] is False
        assert set(esquema["required"]) <= set(esquema["properties"])


@pytest.mark.parametrize("nombre", ["borrar_carpeta", "ejecutar_comando", "git_push", "", "eval"])
def test_herramienta_fuera_de_catalogo_se_rechaza(crear_acciones, espias, nombre, demo):
    resultado = crear_acciones().ejecutar(nombre, {"ruta": demo})
    assert resultado.es_error
    assert "no está en el catálogo" in resultado.texto
    assert sin_llamadas(espias)


def test_parametros_extra_o_de_tipo_incorrecto(crear_acciones, espias, demo):
    acciones = crear_acciones()
    extra = accion(acciones, "abrir_carpeta", {"ruta": demo, "otro": "C:/"})
    tipo = accion(acciones, "abrir_carpeta", {"ruta": 123})
    falta = accion(acciones, "abrir_archivo", {"ruta": demo})
    no_dict = accion(acciones, "abrir_carpeta", demo)
    assert all(r.es_error for r in (extra, tipo, falta, no_dict))
    assert sin_llamadas(espias)


# ---------------------------------------------------------------- rutas no permitidas

@pytest.mark.parametrize("ruta", [
    "Proyecto inventado",
    "C:/Windows/System32",
    "C:\\Users",
    "..",
    "Proyecto demo/..",
])
@pytest.mark.parametrize("herramienta", [
    "abrir_carpeta", "abrir_proyecto_editor", "iniciar_asistente",
])
def test_proyecto_no_registrado_nunca_llega_a_subprocess(crear_acciones, espias, ruta,
                                                          herramienta):
    """Un destino que no es una ruta absoluta permitida (ni una carpeta conocida) nunca llega a
    subprocess ni a la confirmación."""
    confirmaciones = []
    acciones = crear_acciones(confirmar=lambda m: confirmaciones.append(m) or "sí")
    resultado = accion(acciones, herramienta, {"ruta": ruta})
    assert resultado.es_error
    assert "no se ejecutó" in resultado.texto
    assert sin_llamadas(espias)
    assert confirmaciones == []


def test_proyecto_no_registrado_en_abrir_archivo(crear_acciones, espias):
    resultado = accion(crear_acciones(), "abrir_archivo",
        {"ruta": "C:/Windows", "archivo": "notepad.exe"})
    assert resultado.es_error
    assert sin_llamadas(espias)


def test_ruta_registrada_que_no_existe_en_disco(crear_acciones, espias, carpetas):
    perdido = (carpetas["tmp"] / "no-existe").as_posix()
    resultado = accion(crear_acciones(), "abrir_proyecto_editor", {"ruta": perdido})
    assert resultado.es_error
    assert "no existe en disco" in resultado.texto
    assert sin_llamadas(espias)


def test_ruta_registrada_con_metacaracteres_se_rechaza(crear_acciones, espias):
    resultado = accion(crear_acciones(), "abrir_carpeta", {"ruta": "C:/tmp/a&b"})
    assert resultado.es_error
    assert "caracteres no permitidos" in resultado.texto
    assert sin_llamadas(espias)


@pytest.mark.parametrize("archivo", [
    "../secreto.txt",
    "..\\secreto.txt",
    "sub/../../secreto.txt",
    "C:/Windows/win.ini",
    "C:secreto.txt",
    "\\\\servidor\\compartido\\x.txt",
    "\\secreto.txt",
    "no-existe.txt",
    "sub",
    'index.html" & calc.exe & "',
])
@pytest.mark.parametrize("herramienta", ["abrir_archivo", "abrir_proyecto_editor"])
def test_archivo_fuera_del_proyecto_o_inexistente(crear_acciones, espias, archivo, herramienta, demo):
    resultado = accion(crear_acciones(), herramienta,
        {"ruta": demo, "archivo": archivo})
    assert resultado.es_error
    assert sin_llamadas(espias)


def test_ruta_absoluta_a_archivo_real_fuera_del_proyecto(crear_acciones, espias, carpetas, demo):
    resultado = accion(crear_acciones(), "abrir_archivo",
        {"ruta": demo, "archivo": str(carpetas["fuera"])})
    assert resultado.es_error
    assert sin_llamadas(espias)


@pytest.mark.parametrize("archivo", ["lanzar.bat", "acceso.lnk"])
def test_abrir_archivo_no_abre_ejecutables(crear_acciones, espias, archivo, demo):
    resultado = accion(crear_acciones(), "abrir_archivo",
        {"ruta": demo, "archivo": archivo})
    assert resultado.es_error
    assert "ejecutables" in resultado.texto
    assert sin_llamadas(espias)


# ---------------------------------------------------------------- acciones válidas

def test_abrir_archivo_valido(crear_acciones, espias, carpetas, demo):
    acciones = crear_acciones()
    r1 = accion(acciones, "abrir_archivo", {"ruta": demo, "archivo": "index.html"})
    r2 = accion(acciones, "abrir_archivo", {"ruta": demo, "archivo": "sub/notas.txt"})
    assert not r1.es_error and not r2.es_error
    raiz = carpetas["demo"].resolve()
    assert espias["startfile"] == [str(raiz / "index.html"), str(raiz / "sub" / "notas.txt")]
    assert espias["run"] == []


def test_abrir_carpeta_usa_explorer_con_la_ruta_registrada(crear_acciones, espias, carpetas, demo):
    espias["codigo"] = 1  # explorer.exe devuelve 1 aunque funcione
    resultado = accion(crear_acciones(), "abrir_carpeta", {"ruta": demo})
    assert not resultado.es_error
    assert espias["run"][0][0] == [
        en_bin(espias, "explorer.exe"), str(carpetas["demo"].resolve()),
    ]


def test_abrir_proyecto_editor(crear_acciones, espias, carpetas, demo):
    acciones = crear_acciones()
    raiz = str(carpetas["demo"].resolve())
    accion(acciones, "abrir_proyecto_editor", {"ruta": demo})
    accion(acciones, "abrir_proyecto_editor", {"ruta": demo, "archivo": "index.html"})
    accion(acciones, "abrir_proyecto_editor", {"ruta": demo, "archivo": ""})
    argvs = [argv for argv, _ in espias["run"]]
    assert argvs == [
        [en_bin(espias, "code.cmd"), raiz],
        [en_bin(espias, "code.cmd"), raiz, str(Path(raiz) / "index.html")],
        [en_bin(espias, "code.cmd"), raiz],
    ]


def test_vscode_se_lanza_con_ruta_absoluta_de_code_cmd(crear_acciones, espias, demo):
    """Regresión de [WinError 193]: el PATH también contiene el script `code` sin extensión."""
    resultado = accion(crear_acciones(), "abrir_proyecto_editor", {"ruta": demo})
    assert not resultado.es_error
    programa = espias["run"][0][0][0]
    assert programa == en_bin(espias, "code.cmd")
    assert Path(programa).is_absolute()
    assert Path(programa).name == "code.cmd"
    assert programa != "code" and Path(programa).name != "code"
    assert "code" not in espias["which"]
    assert resultado.texto.startswith("hecho: code ")


def test_ruta_relativa_del_path_se_vuelve_absoluta(crear_acciones, espias, monkeypatch, demo):
    monkeypatch.setattr(modulo_acciones.shutil, "which",
                        lambda nombre: "bin\\code.cmd" if nombre == "code.cmd" else None)
    accion(crear_acciones(), "abrir_proyecto_editor", {"ruta": demo})
    programa = espias["run"][0][0][0]
    assert Path(programa).is_absolute()
    assert programa == os.path.abspath("bin\\code.cmd")


def test_code_exe_como_respaldo(crear_acciones, espias, demo):
    espias["path"] = {"code", "code.exe"}
    resultado = accion(crear_acciones(), "abrir_proyecto_editor", {"ruta": demo})
    assert not resultado.es_error
    assert espias["run"][0][0][0] == en_bin(espias, "code.exe")
    assert espias["which"] == ["code.cmd", "code.exe"]


def test_vscode_no_encontrado_no_ejecuta_nada(crear_acciones, espias, demo):
    espias["path"] = {"code"}  # solo el script sin extensión: no sirve
    resultado = accion(crear_acciones(), "abrir_proyecto_editor", {"ruta": demo})
    assert resultado.es_error
    assert "no encontré code.cmd en el PATH" in resultado.texto
    assert sin_llamadas(espias)


def test_iniciar_asistente_sin_confirmacion_no_ejecuta(crear_acciones, espias, demo):
    mensajes = []
    acciones = crear_acciones(confirmar=lambda m: mensajes.append(m) or False)
    resultado = accion(acciones, "iniciar_asistente",
        {"ruta": demo, "instruccion": "Revisa el formulario."})
    assert "cancelado" in resultado.texto
    assert espias["run"] == []
    assert len(mensajes) == 1 and "wt -d" in mensajes[0] and "Revisa el formulario." in mensajes[0]
    # Fase 5, A2: la aplicación compone la instrucción con la carpeta y los límites.
    assert f'claude --permission-mode plan "{compuesta(demo, "Revisa el formulario.")}"' \
        in mensajes[0]


def test_iniciar_asistente_confirmado(crear_acciones, espias, carpetas, demo):
    acciones = crear_acciones(confirmar=lambda m: "sí")
    resultado = accion(acciones, "iniciar_asistente",
        {"ruta": demo, "instruccion": 'Arregla el "formulario"; no toques nada más.'})
    assert not resultado.es_error
    assert espias["run"][0][0] == [
        en_bin(espias, "wt.exe"), "-d", str(carpetas["demo"].resolve()),
        en_bin(espias, "claude.cmd"), "--permission-mode", "plan",
        compuesta(carpetas["demo"], "Arregla el 'formulario', no toques nada más."),
    ]


def test_iniciar_asistente_sin_instruccion(crear_acciones, espias, carpetas, demo):
    accion(crear_acciones(), "iniciar_asistente", {"ruta": demo})
    assert espias["run"][0][0] == [
        en_bin(espias, "wt.exe"), "-d", str(carpetas["demo"].resolve()),
        en_bin(espias, "claude.cmd"), "--permission-mode", "plan",
    ]


# ---------------------------------------------------------------- asistente de código en modo plan

def test_modo_permisos_es_plan():
    assert MODO_PERMISOS_PLAN == ("--permission-mode", "plan")


@pytest.mark.parametrize("instruccion", [None, "Revisa el formulario."])
def test_asistente_siempre_en_modo_plan(crear_acciones, espias, instruccion, demo):
    """El modo plan va justo después del programa del asistente y antes de la instrucción."""
    argumentos = {"ruta": demo}
    if instruccion:
        argumentos["instruccion"] = instruccion
    mensajes = []
    acciones = crear_acciones(confirmar=lambda m: mensajes.append(m) or "sí")
    resultado = accion(acciones, "iniciar_asistente", argumentos)
    argv = espias["run"][0][0]
    assert argv[4:6] == ["--permission-mode", "plan"]
    assert argv.count("--permission-mode") == 1
    final = compuesta(demo, instruccion) if instruccion else None
    assert argv[6:] == ([final] if final else [])
    assert "claude --permission-mode plan" in mensajes[0]
    assert resultado.texto.endswith(
        "--permission-mode plan" + (f' "{final}"' if final else "")
    )


def test_instruccion_no_cambia_el_modo_plan(crear_acciones, espias, demo):
    """Una instrucción que intenta otro modo de permisos va entera como texto, después de plan
    (desde la fase 5, dentro de la instrucción que compone la aplicación)."""
    instruccion = "--permission-mode bypassPermissions y aplica los cambios"
    accion(crear_acciones(), "iniciar_asistente",
        {"ruta": demo, "instruccion": instruccion})
    argv = espias["run"][0][0]
    assert argv[4:6] == ["--permission-mode", "plan"]
    assert argv[6:] == [compuesta(demo, instruccion)]


def test_modo_plan_tambien_en_simulacion(crear_acciones, espias, demo):
    acciones = crear_acciones(simular=True)
    accion(acciones, "iniciar_asistente", {"ruta": demo, "instruccion": "Hola"})
    assert espias["run"] == []
    assert acciones.simulados[0]["argv"][4:] == ["--permission-mode", "plan",
                                                 compuesta(demo, "Hola")]
    assert "claude --permission-mode plan" in acciones.confirmaciones_automaticas[0]


def test_nunca_se_usa_shell(crear_acciones, espias, demo):
    acciones = crear_acciones()
    accion(acciones, "abrir_carpeta", {"ruta": demo})
    accion(acciones, "abrir_proyecto_editor", {"ruta": demo})
    accion(acciones, "iniciar_asistente", {"ruta": demo, "instruccion": "Hola"})
    assert len(espias["run"]) == 3
    for argv, kwargs in espias["run"]:
        assert isinstance(argv, list)
        assert not kwargs.get("shell", False)


# ---------------------------------------------------------------- errores de ejecución

def test_comando_que_falla_devuelve_error_literal(crear_acciones, espias, demo):
    espias["codigo"] = 2
    espias["stderr"] = "boom: algo salió mal"
    resultado = accion(crear_acciones(), "abrir_proyecto_editor", {"ruta": demo})
    assert resultado.es_error
    assert "boom: algo salió mal" in resultado.texto


def test_comando_que_no_responde(crear_acciones, espias, monkeypatch, demo):
    def lento(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, 30)
    monkeypatch.setattr(modulo_acciones.subprocess, "run", lento)
    resultado = accion(crear_acciones(), "abrir_proyecto_editor", {"ruta": demo})
    assert "no respondió" in resultado.texto


def test_programa_no_instalado(crear_acciones, espias, demo):
    espias["path"] = set()
    resultado = accion(crear_acciones(), "abrir_proyecto_editor", {"ruta": demo})
    assert resultado.es_error
    assert "no encontré code.cmd en el PATH (tampoco code.exe)" in resultado.texto
    assert espias["run"] == []


@pytest.mark.parametrize("falta, mensaje", [
    ("claude.cmd", "no encontré claude.cmd en el PATH"),
    ("wt.exe", "no encontré wt.exe en el PATH"),
])
def test_asistente_o_wt_no_encontrado_no_pide_confirmacion(crear_acciones, espias, falta, mensaje, demo):
    espias["path"].discard(falta)
    confirmaciones = []
    acciones = crear_acciones(confirmar=lambda m: confirmaciones.append(m) or "sí")
    resultado = accion(acciones, "iniciar_asistente", {"ruta": demo})
    assert resultado.es_error
    assert mensaje in resultado.texto
    assert confirmaciones == []
    assert sin_llamadas(espias)


def test_asistente_exe_como_respaldo(crear_acciones, espias, carpetas, demo):
    espias["path"] = {"wt.exe", "claude", "claude.exe"}
    accion(crear_acciones(), "iniciar_asistente", {"ruta": demo})
    assert espias["run"][0][0] == [
        en_bin(espias, "wt.exe"), "-d", str(carpetas["demo"].resolve()),
        en_bin(espias, "claude.exe"), "--permission-mode", "plan",
    ]


def _crear_archivo(ruta: Path) -> Path:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text("@echo off", encoding="utf-8")
    return ruta


@solo_windows
def test_asistente_respaldo_en_appdata_npm(crear_acciones, espias, carpetas, demo):
    """El PATH solo tiene el script `claude` sin extensión: se usa %APPDATA%\\npm\\claude.cmd."""
    espias["path"] = {"wt.exe", "claude"}
    npm = espias["appdata"] / "npm"
    _crear_archivo(npm / "claude")  # script sin extensión de npm: nunca debe usarse
    asistente_cmd = _crear_archivo(npm / "claude.cmd")
    _crear_archivo(espias["perfil"] / ".local" / "bin" / "claude.exe")  # menos preferente
    resultado = accion(crear_acciones(), "iniciar_asistente", {"ruta": demo})
    assert not resultado.es_error
    assert espias["run"][0][0] == [
        en_bin(espias, "wt.exe"), "-d", str(carpetas["demo"].resolve()), str(asistente_cmd),
        "--permission-mode", "plan",
    ]
    assert Path(espias["run"][0][0][3]).is_absolute()
    assert "claude" not in espias["which"]


@solo_windows
def test_asistente_respaldo_en_local_bin(crear_acciones, espias, demo):
    espias["path"] = {"wt.exe"}
    asistente_exe = _crear_archivo(espias["perfil"] / ".local" / "bin" / "claude.exe")
    accion(crear_acciones(), "iniciar_asistente", {"ruta": demo})
    assert espias["run"][0][0][3] == str(asistente_exe)


def test_asistente_en_el_path_tiene_prioridad_sobre_el_respaldo(crear_acciones, espias, demo):
    _crear_archivo(espias["appdata"] / "npm" / "claude.cmd")
    accion(crear_acciones(), "iniciar_asistente", {"ruta": demo})
    assert espias["run"][0][0][3] == en_bin(espias, "claude.cmd")


@solo_windows
def test_asistente_respaldo_con_variable_sin_definir(crear_acciones, espias, monkeypatch, demo):
    """Una variable sin definir no se expande: %APPDATA%\\npm\\claude.cmd no es una ruta válida."""
    espias["path"] = {"wt.exe"}
    monkeypatch.delenv("APPDATA")
    monkeypatch.delenv("USERPROFILE")
    monkeypatch.chdir(espias["appdata"])
    _crear_archivo(espias["appdata"] / "%APPDATA%" / "npm" / "claude.cmd")  # relativa al cwd
    confirmaciones = []
    acciones = crear_acciones(confirmar=lambda m: confirmaciones.append(m) or "sí")
    resultado = accion(acciones, "iniciar_asistente", {"ruta": demo})
    assert resultado.es_error
    assert "no encontré claude.cmd en el PATH (tampoco claude.exe) ni en %APPDATA%" in resultado.texto
    assert confirmaciones == []
    assert sin_llamadas(espias)


def test_historial_del_turno(crear_acciones, espias):
    acciones = crear_acciones()
    accion(acciones, "que_hice_hoy", {})
    acciones.ejecutar("borrar_todo", {})
    historial = acciones.tomar_historial()
    assert [hecha for hecha, _ in historial] == [
        "ejecutar_accion(id='que_hice_hoy', parametros={})", "borrar_todo()"]
    assert acciones.tomar_historial() == []


# ---------------------------------------------------------------- saneado de la instrucción

def test_sanear_instruccion():
    texto = 'Arregla "x"; luego & revisa | <a> ^50%!\n\nfin'
    assert sanear_instruccion(texto) == "Arregla 'x', luego y revisa a 50 fin"


def test_instruccion_demasiado_larga():
    with pytest.raises(AccionRechazada):
        sanear_instruccion("a" * (MAX_INSTRUCCION + 1))


# ---------------------------------------------------------------- código fuente

def test_codigo_fuente_sin_shell_ni_borrado():
    """Nada de shell ni de operaciones que sobrescriben o borran en bloque (os.replace,
    shutil.move, shutil.rmtree, os.remove) en ningún archivo. Desde la fase 4, renombrar, mover y
    borrar lo que creó VOX Desk solo en archivos.py y solo en las funciones que no sobrescriben
    nunca (mover) o que comprueban antes qué borran (copias a medias, carpetas vacías y lo
    creado sin cambios). Desde la fase 5, también limpiar_temporales: borra solo los archivos de la
    vista previa, dentro de la carpeta de temporales, si no cambiaron."""
    prohibido = re.compile(
        r"shell\s*=\s*True|os\.system|os\.popen|os\.remove|shutil\.rmtree|shutil\.move|"
        r"os\.replace|\.unlink\(|\.rmdir\(|\.rename\("
    )
    archivo_operaciones = re.compile(r"os\.unlink|os\.rmdir|os\.rename|os\.link")
    for archivo in DIR_CODIGO.glob("*.py"):
        codigo = archivo.read_text(encoding="utf-8")
        sin_permitidas = archivo_operaciones.sub("", codigo) if archivo.name == "archivos.py" \
            else codigo
        coincidencias = prohibido.findall(sin_permitidas)
        assert coincidencias == [], f"{archivo.name}: {coincidencias}"
        if archivo.name != "archivos.py":
            assert archivo_operaciones.findall(codigo) == [], archivo.name
    codigo = (DIR_CODIGO / "archivos.py").read_text(encoding="utf-8")
    funciones = re.findall(r"(?ms)^def (\w+)\(.*?(?=^def |^class |^@|\Z)", codigo)
    con_operaciones = sorted(
        f for f in funciones
        if archivo_operaciones.search(re.search(rf"(?ms)^def {f}\(.*?(?=^def |^class |^@|\Z)",
                                                codigo).group(0)))
    assert con_operaciones == ["borrar_carpeta_vacia", "borrar_lo_creado", "copiar_archivo",
                               "copiar_carpeta", "limpiar_temporales", "mover"]


def test_subprocess_solo_en_lanzar():
    """subprocess solo en acciones.py, en tres funciones: _lanzar (las acciones), desde la fase 3,
    _consultar (consultas de solo lectura con argumentos fijos) y, desde la 6, _correr (git, winget,
    pip y npm, que se terminan con sus hijos si se agota el tiempo)."""
    for archivo in DIR_CODIGO.glob("*.py"):
        codigo = archivo.read_text(encoding="utf-8")
        usos = re.findall(r"subprocess\.(?:run|Popen|call|check_call|check_output)\(", codigo)
        esperados = 3 if archivo.name == "acciones.py" else 0
        assert len(usos) == esperados, f"{archivo.name}: {usos}"
    codigo = (DIR_CODIGO / "acciones.py").read_text(encoding="utf-8")
    funciones = re.findall(r"(?ms)^def (\w+)\(.*?(?=^def |^class |\Z)", codigo)
    con_subprocess = [f for f in funciones
                      if re.search(r"subprocess\.(?:run|Popen)\(", re.search(
                          rf"(?ms)^def {f}\(.*?(?=^def |^class |\Z)", codigo).group(0))]
    assert con_subprocess == ["_consultar", "_lanzar", "_correr"]


def test_consultar_solo_con_comandos_fijos():
    """Las consultas del menú Inicio y del equipo pasan siempre una lista fija, nunca texto del
    modelo."""
    # Fase 5: equipo.py consulta también TASKLIST_VENTANAS (los títulos de las ventanas, antes de
    # apagar o reiniciar).
    for nombre, constantes in (("aplicaciones.py", ("GET_START_APPS",)),
                               ("equipo.py", ("TASKLIST", "TASKLIST_VENTANAS"))):
        codigo = (DIR_CODIGO / nombre).read_text(encoding="utf-8")
        llamadas = re.findall(r"(?:self\._consultar|(?<![\w.])consultar)\(([^\n]*)", codigo)
        assert llamadas and all(any(ll.startswith(f"list({c}))") for c in constantes)
                                for ll in llamadas), (nombre, llamadas)
