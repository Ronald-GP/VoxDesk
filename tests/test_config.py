"""Configuración (config.toml), comandos externos configurables, primer arranque y aislamiento
de la raíz temporal del eval."""

from __future__ import annotations

import io
import os
import re
import shutil
import sys
import tempfile
import tomllib
from pathlib import Path

import pytest

from voxdesk.acciones import componer_instruccion
from agente_falso import accion

from voxdesk import __main__ as modulo_main
from voxdesk import acciones as modulo_acciones
from voxdesk import config as modulo_config
from voxdesk.acciones import Acciones, raices_permitidas
from voxdesk.agente import crear_agente
from voxdesk.config import (
    ARGUMENTOS_ASISTENTE,
    COMANDO_ASISTENTE,
    COMANDO_EDITOR,
    ESFUERZO_POR_DEFECTO,
    MODELO_POR_DEFECTO,
    Configuracion,
    ErrorConfiguracion,
    activar,
    cargar_configuracion,
    configuracion_activa,
    ruta_configuracion,
    texto_toml,
    validar_raiz,
)
from voxdesk.eval import AccionesEval
from voxdesk.primer_arranque import es_interactivo, preparar_configuracion

# La función real, guardada antes de que la fixture automática de conftest.py la sustituya.
RAICES_REALES = raices_permitidas
DIR_APP = Path(__file__).resolve().parent.parent
EN_WINDOWS = sys.platform == "win32"


def _toml(ruta: Path, texto: str) -> Path:
    ruta.write_text(texto, encoding="utf-8")
    return ruta


def _cadena(ruta: Path) -> str:
    """Una ruta como cadena literal de TOML (barras normales: sin escapes)."""
    return f'"{ruta.as_posix()}"'


@pytest.fixture
def libre():
    """Carpeta real fuera de AppData y de las carpetas de sistema, para usarla como raíz.

    tmp_path no sirve: en Windows está dentro de AppData, que es una carpeta protegida. Se crea
    dentro de .pytest_cache del repositorio (ignorada por git) y se borra al terminar.
    """
    base = DIR_APP / ".pytest_cache" / "voxdesk-config"
    base.mkdir(parents=True, exist_ok=True)
    carpeta = Path(tempfile.mkdtemp(dir=base)).resolve()
    if validar_raiz(str(carpeta))[1]:
        shutil.rmtree(carpeta, ignore_errors=True)
        pytest.skip("el repositorio está dentro de una carpeta protegida o de sistema")
    yield carpeta
    shutil.rmtree(carpeta, ignore_errors=True)


@pytest.fixture
def casa(monkeypatch, libre):
    """Carpeta personal simulada fuera de AppData (la fixture `espias` la deja dentro de tmp_path)."""
    carpeta = libre / "casa"
    carpeta.mkdir()
    monkeypatch.setenv("USERPROFILE", str(carpeta))
    monkeypatch.setenv("HOME", str(carpeta))
    assert Path.home().resolve() == carpeta
    return carpeta


@pytest.fixture
def config_en(monkeypatch, tmp_path):
    """Apunta VOXDESK_CONFIG a un archivo de la prueba y devuelve su ruta (aún sin crear)."""
    archivo = tmp_path / "config.toml"
    monkeypatch.setenv(modulo_config.VARIABLE_ENTORNO, str(archivo))
    return archivo


@pytest.fixture
def raices_reales(monkeypatch):
    """Deshace la sustitución de conftest.py: raices_permitidas() vuelve a leer la configuración."""
    monkeypatch.setattr(modulo_acciones, "raices_permitidas", RAICES_REALES)


def _acciones(config=None, simular=False, confirmar=lambda mensaje: "sí"):
    # Llamadas directas a cada acción, sin un turno del usuario: cuentan como ya confirmadas
    # (la puerta de ejecución de la V4 exige el «sí»; ver conftest.crear_acciones).
    return Acciones(confirmar, simular=simular, config=config, confirmacion_previa=True)


# ---------------------------------------------------------------- valores por defecto

def test_sin_config_toml_se_usan_los_valores_por_defecto(config_en):
    assert not config_en.exists()
    config = cargar_configuracion()
    assert config == Configuracion()
    assert config.archivo is None and config.avisos == ()
    assert config.comando_editor == COMANDO_EDITOR == "code"
    assert config.comando_asistente == COMANDO_ASISTENTE == "claude"
    assert config.argumentos_asistente == ARGUMENTOS_ASISTENTE == ("--permission-mode", "plan")
    assert config.modelo == MODELO_POR_DEFECTO == "claude-opus-5-5"
    assert config.esfuerzo == ESFUERZO_POR_DEFECTO == "low"
    assert config.raices_permitidas() == [Path.home().resolve()]
    assert not config_en.exists()


def test_sin_config_toml_la_raiz_es_la_carpeta_personal(config_en, raices_reales):
    assert raices_permitidas() == [Path.home().resolve()] == modulo_acciones.raices_permitidas()


def test_config_por_defecto_en_la_carpeta_de_la_app(monkeypatch):
    monkeypatch.delenv(modulo_config.VARIABLE_ENTORNO, raising=False)
    assert ruta_configuracion() == DIR_APP / "config.toml"


def test_variable_de_entorno_cambia_la_ubicacion(config_en, libre):
    assert ruta_configuracion() == config_en
    _toml(config_en, f'nombre_usuario = "Ana"\nraices_permitidas = [{_cadena(libre)}]\n')
    config = cargar_configuracion()
    assert config.archivo == config_en
    assert config.nombre_usuario == "Ana"
    assert config.raices == (libre,)


def test_config_toml_esta_en_gitignore():
    lineas = (DIR_APP / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "config.toml" in lineas


def test_config_ejemplo_es_valido_y_usa_los_valores_por_defecto(monkeypatch, tmp_path):
    texto = (DIR_APP / "config.ejemplo.toml").read_text(encoding="utf-8")
    datos = tomllib.loads(texto)
    # El comando del asistente y el modelo quedan comentados: sin ellos se usan los de serie.
    assert set(datos) == set(modulo_config.CAMPOS) - {"comando_asistente", "modelo"}
    assert "\n# comando_asistente = " in texto and "\n# modelo = " in texto
    assert datos["comando_editor"] == COMANDO_EDITOR
    assert datos["argumentos_asistente"] == list(ARGUMENTOS_ASISTENTE)
    assert datos["esfuerzo"] == ESFUERZO_POR_DEFECTO
    assert datos["profundidad_busqueda"] == modulo_config.PROFUNDIDAD_BUSQUEDA
    assert "~" in datos["raices_permitidas"]
    archivo = tmp_path / "config.toml"
    archivo.write_text(texto, encoding="utf-8")
    monkeypatch.setenv(modulo_config.VARIABLE_ENTORNO, str(archivo))
    config = cargar_configuracion()
    assert config.comando_asistente == COMANDO_ASISTENTE


# ---------------------------------------------------------------- raíces

def test_raiz_extra_valida_se_acepta(config_en, libre, raices_reales):
    _toml(config_en, f'raices_permitidas = ["~", {_cadena(libre)}]\n')
    config = cargar_configuracion()
    assert config.avisos == ()
    assert config.raices == (Path.home().resolve(), libre)
    activar(config)
    assert raices_permitidas() == [Path.home().resolve(), libre]


def test_raiz_extra_permite_abrir_dentro(config_en, libre, raices_reales, espias):
    (libre / "web").mkdir()
    activar(Configuracion(raices=(libre,)))
    acciones = _acciones()
    resultado = accion(acciones, "abrir_carpeta", {"ruta": str(libre / "web")})
    assert not resultado.es_error, resultado.texto
    assert espias["run"][0][0][-1] == str(libre / "web")


def test_raiz_con_barra_invertida_y_virgulilla(config_en, libre):
    ruta_windows = str(libre).replace("/", "\\") if EN_WINDOWS else str(libre)
    escapada = ruta_windows.replace("\\", "\\\\")
    _toml(config_en, f'raices_permitidas = ["{escapada}", "~/"]\n')
    assert cargar_configuracion().raices == (libre, Path.home().resolve())


def _raiz_de_sistema() -> str:
    return os.environ.get("SystemRoot", r"C:\Windows") if EN_WINDOWS else "/usr"


@pytest.mark.parametrize("caso", ["inexistente", "unidad", "appdata", "sistema", "relativa"])
def test_raiz_invalida_se_descarta_con_aviso(config_en, libre, caso):
    (libre / "AppData" / "Roaming").mkdir(parents=True)
    invalida = {
        "inexistente": (str(libre / "no-existe"), "no existe"),
        "unidad": ("C:/" if EN_WINDOWS else "/", "raíz de una unidad"),
        "appdata": (str(libre / "AppData" / "Roaming"), 'dentro de "AppData"'),
        "sistema": (_raiz_de_sistema(), "carpeta del sistema"),
        "relativa": ("Proyectos", "no es una ruta absoluta"),
    }[caso]
    texto, motivo = invalida
    _toml(config_en, "raices_permitidas = [" + ", ".join(
        '"' + t.replace("\\", "\\\\") + '"' for t in (texto, str(libre))) + "]\n")
    config = cargar_configuracion()
    # La raíz inválida se descarta y la app sigue con las demás.
    assert config.raices == (libre,)
    assert len(config.avisos) == 1
    aviso = config.avisos[0]
    assert aviso.startswith("config.toml: ") and motivo in aviso and "se descarta" in aviso


def test_raices_de_sistema_de_windows_se_descartan(monkeypatch, tmp_path):
    """Windows, Program Files y ProgramData (y lo que haya dentro), con las variables simuladas."""
    sistema = tmp_path / "Windows"
    programas = tmp_path / "Program Files"
    datos = tmp_path / "ProgramData"
    for carpeta in (sistema / "System32", programas / "App", datos / "App"):
        carpeta.mkdir(parents=True)
    monkeypatch.setattr(modulo_config, "carpetas_de_sistema",
                        lambda: [sistema.resolve(), programas.resolve(), datos.resolve()])
    monkeypatch.setattr(modulo_config, "PROTEGIDAS", frozenset())  # tmp_path está en AppData
    for carpeta in (sistema, sistema / "System32", programas / "App", datos):
        raiz, motivo = validar_raiz(str(carpeta))
        assert raiz is None and "carpeta del sistema" in motivo


@pytest.mark.skipif(not EN_WINDOWS, reason="carpetas reales de Windows")
@pytest.mark.parametrize("variable", ["SystemRoot", "ProgramFiles", "ProgramData"])
def test_carpetas_reales_de_windows_se_descartan(variable):
    raiz, motivo = validar_raiz(os.environ[variable])
    assert raiz is None and "carpeta del sistema" in motivo


@pytest.mark.skipif(not EN_WINDOWS, reason="AppData real de Windows")
def test_appdata_real_se_descarta():
    raiz, motivo = validar_raiz(os.environ["APPDATA"])
    assert raiz is None and 'dentro de "AppData"' in motivo


def test_todas_las_raices_invalidas_vuelven_a_la_carpeta_personal(config_en, libre):
    _toml(config_en, f'raices_permitidas = [{_cadena(libre / "no-existe")}]\n')
    config = cargar_configuracion()
    assert config.raices == ()
    assert config.raices_permitidas() == [Path.home().resolve()]
    assert any("ninguna raíz" in aviso for aviso in config.avisos)


def test_campos_invalidos_vuelven_al_valor_por_defecto_con_aviso(config_en):
    _toml(config_en, '\n'.join([
        'comando_editor = ""',
        'comando_asistente = "mi-asistente & calc"',
        'argumentos_asistente = "--permission-mode plan"',
        'esfuerzo = "muchisimo"',
        'raices_permitidas = 3',
        'color = "azul"',
    ]) + "\n")
    config = cargar_configuracion()
    assert config.comando_editor == COMANDO_EDITOR
    assert config.comando_asistente == COMANDO_ASISTENTE
    assert config.argumentos_asistente == ARGUMENTOS_ASISTENTE
    assert config.esfuerzo == ESFUERZO_POR_DEFECTO
    assert config.raices == ()
    texto = "\n".join(config.avisos)
    for campo in ("comando_editor", "comando_asistente", "argumentos_asistente", "esfuerzo",
                  "raices_permitidas", '"color"'):
        assert campo in texto


@pytest.mark.parametrize("valor, esperado", [("3", 3), ("10", 10), ("0", 5), ("11", 5),
                                             ('"5"', 5), ("true", 5), ("2.5", 5)])
def test_profundidad_busqueda(config_en, valor, esperado):
    _toml(config_en, f"profundidad_busqueda = {valor}\n")
    config = cargar_configuracion()
    assert config.profundidad_busqueda == esperado
    assert ("profundidad_busqueda" in "\n".join(config.avisos)) == (valor not in ("3", "10"))


# ---------------------------------------------------------------- errores de sintaxis

def test_toml_mal_formado_da_un_mensaje_claro_con_la_linea(config_en):
    _toml(config_en, 'nombre_usuario = "Ana"\n\nraices_permitidas = ["~",\ncomando_editor = code\n')
    with pytest.raises(ErrorConfiguracion) as error:
        cargar_configuracion()
    mensaje = str(error.value)
    assert str(config_en) in mensaje
    assert "error de sintaxis TOML en la línea 4" in mensaje
    assert "comando_editor = code" in mensaje
    assert "Traceback" not in mensaje


def test_toml_con_comillas_sin_cerrar(config_en):
    _toml(config_en, 'nombre_usuario = "Ana\n')
    with pytest.raises(ErrorConfiguracion, match="línea 1"):
        cargar_configuracion()


def test_vox_con_toml_mal_formado_no_muestra_traceback(config_en, monkeypatch, capsys):
    _toml(config_en, "modelo = = 3\n")
    monkeypatch.setattr(modulo_main, "preparar_consola", lambda: None)

    async def no_debe_arrancar(config):
        raise AssertionError("no debe arrancar con un config.toml mal formado")

    monkeypatch.setattr(modulo_main, "bucle", no_debe_arrancar)
    with pytest.raises(SystemExit) as salida:
        modulo_main.main([])
    assert salida.value.code == 2
    error = capsys.readouterr().err
    assert error.startswith("Error de configuración: ")
    assert "línea 1" in error and "Traceback" not in error


def test_vox_muestra_los_avisos_y_arranca(config_en, libre, monkeypatch, capsys):
    _toml(config_en, f'raices_permitidas = [{_cadena(libre / "no-existe")}, {_cadena(libre)}]\n')
    monkeypatch.setattr(modulo_main, "preparar_consola", lambda: None)
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    recibida = []

    async def bucle(config):
        recibida.append(config)

    monkeypatch.setattr(modulo_main, "bucle", bucle)
    modulo_main.main([])
    assert recibida and recibida[0].raices == (libre,)
    assert configuracion_activa() is recibida[0]
    salida = capsys.readouterr().out
    assert "Aviso de configuración: config.toml: " in salida and "no existe" in salida


# ---------------------------------------------------------------- comandos externos

def test_comandos_por_defecto_por_which(espias, carpetas, demo):
    acciones = _acciones()
    accion(acciones, "abrir_proyecto_editor", {"ruta": demo})
    accion(acciones, "iniciar_asistente", {"ruta": demo})
    assert espias["run"][0][0][0] == os.path.join(espias["bin"], "code.cmd")
    assert espias["run"][1][0][3] == os.path.join(espias["bin"], "claude.cmd")
    assert "code" not in espias["which"] and "claude" not in espias["which"]


def test_comando_editor_por_nombre_se_busca_con_which(espias, demo):
    espias["path"] |= {"cursor.cmd"}
    acciones = _acciones(Configuracion(comando_editor="cursor"))
    resultado = accion(acciones, "abrir_proyecto_editor", {"ruta": demo})
    assert not resultado.es_error, resultado.texto
    assert espias["run"][0][0][0] == os.path.join(espias["bin"], "cursor.cmd")
    assert "cursor.cmd" in espias["which"] and "cursor" not in espias["which"]


def test_comando_con_extension_se_busca_tal_cual(espias, demo):
    espias["path"] |= {"codium.exe"}
    acciones = _acciones(Configuracion(comando_editor="codium.exe"))
    accion(acciones, "abrir_proyecto_editor", {"ruta": demo})
    assert espias["run"][0][0][0] == os.path.join(espias["bin"], "codium.exe")


def test_comando_por_ruta_absoluta_existente(espias, tmp_path, demo):
    programa = tmp_path / "Programas" / "mi editor" / "editor.cmd"
    programa.parent.mkdir(parents=True)
    programa.write_text("@echo off", encoding="utf-8")
    acciones = _acciones(Configuracion(comando_editor=str(programa)))
    resultado = accion(acciones, "abrir_proyecto_editor", {"ruta": demo})
    assert not resultado.es_error, resultado.texto
    assert espias["run"][0][0][0] == str(programa)
    assert espias["which"] == []  # una ruta absoluta no pasa por which


def test_asistente_por_ruta_absoluta(espias, tmp_path, carpetas, demo):
    programa = tmp_path / "herramientas" / "asistente.exe"
    programa.parent.mkdir(parents=True)
    programa.write_text("", encoding="utf-8")
    acciones = _acciones(Configuracion(comando_asistente=str(programa)))
    resultado = accion(acciones, "iniciar_asistente", {"ruta": demo})
    assert not resultado.es_error, resultado.texto
    assert espias["run"][0][0][3] == str(programa)


def test_ruta_absoluta_inexistente_no_ejecuta_nada(espias, tmp_path, demo):
    falta = tmp_path / "no-existe" / "editor.exe"
    acciones = _acciones(Configuracion(comando_editor=str(falta)))
    resultado = accion(acciones, "abrir_proyecto_editor", {"ruta": demo})
    assert resultado.es_error
    assert str(falta) in resultado.texto and "comando_editor de config.toml" in resultado.texto
    assert espias["run"] == []


def test_editor_no_encontrado_da_motivo_claro_y_no_ejecuta(espias, demo):
    """Con which simulado sin el editor, la app arranca igual y solo falla esa herramienta."""
    espias["path"] = {"explorer.exe", "wt.exe", "claude.cmd"}
    acciones = _acciones(Configuracion(comando_editor="zed"))
    assert len(acciones.herramientas()) == 2  # arranca igual (V4: listar_acciones y ejecutar_accion)
    resultado = accion(acciones, "abrir_proyecto_editor", {"ruta": demo})
    assert resultado.es_error
    texto = resultado.texto
    assert "no encontré zed.cmd en el PATH (tampoco zed.exe)" in texto
    assert 'comando_editor de config.toml (ahora: "zed")' in texto
    assert "No se ejecutó nada" in texto
    assert espias["run"] == []
    # Las demás herramientas siguen funcionando.
    assert not accion(acciones, "abrir_carpeta", {"ruta": demo}).es_error


def test_asistente_no_encontrado_da_motivo_claro_y_no_ejecuta(espias, demo):
    espias["path"] = {"explorer.exe", "wt.exe", "code.cmd"}
    confirmaciones = []
    acciones = _acciones(confirmar=lambda m: confirmaciones.append(m) or "sí")
    resultado = accion(acciones, "iniciar_asistente", {"ruta": demo})
    assert resultado.es_error
    assert "no encontré claude.cmd en el PATH (tampoco claude.exe)" in resultado.texto
    assert 'comando_asistente de config.toml (ahora: "claude")' in resultado.texto
    assert espias["run"] == [] and confirmaciones == []


@pytest.mark.skipif(not EN_WINDOWS, reason="%APPDATA% solo se expande en Windows")
def test_asistente_con_nombre_propio_en_appdata_npm(espias, demo):
    """Último recurso: %APPDATA%\\npm\\<comando>.cmd, construido con la variable de entorno."""
    espias["path"] = {"wt.exe"}
    programa = espias["appdata"] / "npm" / "mi-asistente.cmd"
    programa.parent.mkdir(parents=True)
    programa.write_text("@echo off", encoding="utf-8")
    acciones = _acciones(Configuracion(comando_asistente="mi-asistente"))
    resultado = accion(acciones, "iniciar_asistente", {"ruta": demo})
    assert not resultado.es_error, resultado.texto
    assert espias["run"][0][0][3] == str(programa)


def test_sin_rutas_fijas_de_este_equipo():
    """Los candidatos de los programas no llevan rutas absolutas fijas ni nombres de usuario."""
    for valor in (COMANDO_EDITOR, COMANDO_ASISTENTE):
        for candidato in modulo_acciones.candidatos_de_comando(valor, asistente=True):
            assert not os.path.isabs(candidato) or candidato.startswith("%")
            assert candidato.startswith(("%APPDATA%", "%USERPROFILE%")) or "\\" not in candidato
    # Sin entradas fijas para el editor ni el asistente: salen de config.toml. Desde la fase 5,
    # los programas de mantenimiento, siempre de System32 (%SystemRoot%, no una ruta de este
    # equipo).
    mantenimiento = {"ipconfig", "rundll32", "wsreset", "shutdown", "cmd"}
    assert set(modulo_acciones.EJECUTABLES) == {"explorer", "wt"} | mantenimiento
    for programa in mantenimiento:
        [candidato] = modulo_acciones.EJECUTABLES[programa]
        assert candidato.startswith("%SystemRoot%\\System32\\")
    # Solo el formato genérico C:/Users/<usuario>/... de las descripciones de las herramientas.
    for modulo in (modulo_acciones, modulo_config):
        fuente = Path(modulo.__file__).read_text(encoding="utf-8")
        assert not re.search(r"Users[\\/]+(?!<usuario>)", fuente)


def test_simulacion_sin_programas_anota_el_comando_configurado(espias, demo):
    espias["path"] = set()
    acciones = _acciones(Configuracion(comando_editor="cursor"), simular=True)
    resultado = accion(acciones, "abrir_proyecto_editor", {"ruta": demo})
    assert not resultado.es_error
    assert acciones.simulados[0]["argv"][0] == "cursor.cmd"


# ---------------------------------------------------------------- argumentos del asistente

def test_argumentos_asistente_llegan_al_comando(espias, carpetas, demo):
    mensajes = []
    config = Configuracion(argumentos_asistente=("--permission-mode", "default", "--verbose"))
    acciones = _acciones(config, confirmar=lambda m: mensajes.append(m) or "sí")
    resultado = accion(acciones, "iniciar_asistente", {"ruta": demo, "instruccion": "revisa el index"})
    assert not resultado.es_error, resultado.texto
    argv = espias["run"][0][0]
    # Fase 5, A2: la instrucción la compone la aplicación con la carpeta y los límites.
    instruccion = componer_instruccion(carpetas["demo"].resolve(), "revisa el index")
    assert argv[4:] == ["--permission-mode", "default", "--verbose", instruccion]
    # La segunda confirmación muestra el comando exacto, con esos argumentos.
    destino = carpetas["demo"].resolve()
    assert (f'wt -d "{destino}" claude --permission-mode default --verbose "{instruccion}"'
            in mensajes[0])
    assert os.path.join(espias["bin"], "claude.cmd") in mensajes[0]


def test_argumentos_por_defecto_son_modo_plan(espias, demo):
    mensajes = []
    acciones = _acciones(confirmar=lambda m: mensajes.append(m) or "sí")
    accion(acciones, "iniciar_asistente", {"ruta": demo})
    assert espias["run"][0][0][4:] == ["--permission-mode", "plan"]
    assert "claude --permission-mode plan\n" in mensajes[0]


def test_argumentos_asistente_desde_config_toml(config_en, espias, demo):
    _toml(config_en, 'argumentos_asistente = ["--permission-mode", "plan", "--verbose"]\n')
    activar(cargar_configuracion())
    acciones = _acciones()  # sin config explícita: la configuración activa
    accion(acciones, "iniciar_asistente", {"ruta": demo})
    assert espias["run"][0][0][4:] == ["--permission-mode", "plan", "--verbose"]


def test_modelo_y_esfuerzo_salen_de_la_configuracion(tmp_path):
    config = Configuracion(modelo="modelo-de-prueba", esfuerzo="medium")
    agente = crear_agente(tmp_path, _acciones(config), system_prompt="prueba")
    assert agente.modelo == "modelo-de-prueba" and agente.esfuerzo == "medium"


def test_env_tiene_prioridad_sobre_la_configuracion(tmp_path):
    (tmp_path / ".env").write_text("VOXDESK_MODELO=modelo-del-env\n", encoding="utf-8")
    config = Configuracion(modelo="modelo-de-prueba", esfuerzo="high")
    agente = crear_agente(tmp_path, _acciones(config), system_prompt="prueba")
    assert agente.modelo == "modelo-del-env" and agente.esfuerzo == "high"


# ---------------------------------------------------------------- primer arranque

def _no_preguntar(pregunta):
    raise AssertionError(f"no debe preguntar nada: {pregunta}")


def test_modo_no_interactivo_no_pregunta_ni_escribe(config_en):
    config = preparar_configuracion(False, preguntar=_no_preguntar, mostrar=_no_preguntar)
    assert config == Configuracion()
    assert not config_en.exists()


def test_entrada_redirigida_no_es_interactiva(monkeypatch):
    monkeypatch.setattr(sys, "stdin", io.StringIO("sí\n"))
    assert es_interactivo() is False


def test_vox_con_entrada_redirigida_no_pregunta_ni_escribe(config_en, monkeypatch):
    monkeypatch.setattr(modulo_main, "preparar_consola", lambda: None)
    monkeypatch.setattr(sys, "stdin", io.StringIO("salir\n"))
    monkeypatch.setattr("builtins.input", _no_preguntar)
    recibida = []

    async def bucle(config):
        recibida.append(config)

    monkeypatch.setattr(modulo_main, "bucle", bucle)
    modulo_main.main([])
    assert recibida == [Configuracion()]
    assert not config_en.exists()


def test_con_config_existente_no_pregunta(config_en):
    _toml(config_en, 'nombre_usuario = "Ana"\n')
    config = preparar_configuracion(True, preguntar=_no_preguntar, mostrar=_no_preguntar)
    assert config.nombre_usuario == "Ana"


def _respuestas(*textos):
    pendientes = list(textos)
    preguntas = []

    def preguntar(pregunta):
        preguntas.append(pregunta)
        return pendientes.pop(0)

    return preguntar, preguntas


def test_primer_arranque_con_enter_crea_config_por_defecto(config_en, espias, casa):
    # Nombre, raíces, editor, asistente y proveedor (con Enter, sdk: no pregunta más).
    preguntar, preguntas = _respuestas("", "", "", "", "")
    mensajes = []
    config = preparar_configuracion(True, preguntar=preguntar, mostrar=mensajes.append)
    assert len(preguntas) == 5
    assert config_en.is_file()
    assert str(config_en) in mensajes[-1]
    datos = tomllib.loads(config_en.read_text(encoding="utf-8"))
    assert datos["raices_permitidas"] == ["~"]
    assert datos["comando_editor"] == "code" and datos["comando_asistente"] == "claude"
    assert datos["argumentos_asistente"] == ["--permission-mode", "plan"]
    assert config.archivo == config_en and config.avisos == ()
    assert config.raices == (Path.home().resolve(),)


def test_primer_arranque_con_respuestas(config_en, libre, espias, casa):
    preguntar, preguntas = _respuestas(
        'Ana "la jefa"',
        f"{libre / 'no-existe'};{libre}",  # una raíz inválida: vuelve a preguntar
        f" {libre} ; ",
        "cursor",
        "",
        "",  # proveedor: sdk
    )
    mensajes = []
    espias["path"] |= {"cursor.cmd"}
    config = preparar_configuracion(True, preguntar=preguntar, mostrar=mensajes.append)
    assert len(preguntas) == 6
    assert any("no existe" in m for m in mensajes)
    assert config.nombre_usuario == 'Ana "la jefa"'
    assert config.raices == (Path.home().resolve(), libre)
    assert config.comando_editor == "cursor"
    assert config.avisos == ()
    assert tomllib.loads(config_en.read_text(encoding="utf-8"))["comando_editor"] == "cursor"


def test_primer_arranque_rechaza_comando_con_caracteres_especiales(config_en, espias):
    preguntar, preguntas = _respuestas("", "", "code & calc", "code", "", "")
    mensajes = []
    config = preparar_configuracion(True, preguntar=preguntar, mostrar=mensajes.append)
    assert len(preguntas) == 6
    assert config.comando_editor == "code"
    assert any("caracteres no permitidos" in m for m in mensajes)


def test_primer_arranque_avisa_si_no_encuentra_el_comando(config_en, espias):
    espias["path"] = set()
    preguntar, _ = _respuestas("", "", "", "", "")
    mensajes = []
    config = preparar_configuracion(True, preguntar=preguntar, mostrar=mensajes.append)
    assert config_en.is_file() and config.comando_editor == "code"
    assert sum("ahora no encuentro" in m for m in mensajes) == 2


def test_primer_arranque_sin_mas_entrada_no_escribe(config_en):
    def preguntar(pregunta):
        raise EOFError

    config = preparar_configuracion(True, preguntar=preguntar, mostrar=lambda m: None)
    assert config == Configuracion()
    assert not config_en.exists()


def test_texto_toml_escapa_comillas_y_barras():
    texto = texto_toml('Ana "A" \\ B', ["~", "D:\\Proyectos", "E:/Datos"], "C:\\Apps\\ed.exe",
                       "asistente")
    datos = tomllib.loads(texto)
    assert datos["nombre_usuario"] == 'Ana "A" \\ B'
    assert datos["raices_permitidas"] == ["~", "D:\\Proyectos", "E:/Datos"]
    assert datos["comando_editor"] == "C:\\Apps\\ed.exe"
    assert set(datos) == set(modulo_config.CAMPOS)


# ---------------------------------------------------------------- raíz temporal del eval

def test_raiz_del_eval_solo_en_acciones_del_eval(config_en, raices_reales):
    with tempfile.TemporaryDirectory(prefix="voxdesk-eval-") as temporal:
        carpeta = Path(temporal).resolve()
        (carpeta / "Proyecto de prueba").mkdir()
        eval_ = AccionesEval(carpeta)
        # V4: la puerta exige el «sí»; las dos lo tienen, para que solo cuente la raíz.
        eval_.nuevo_turno("sí", f'Plan:\n1. Abrir "{carpeta / "Proyecto de prueba"}"\n¿Confirmas?')
        normal = Acciones(confirmar=lambda m: "sí", confirmacion_previa=True)
        assert carpeta in eval_.raices()
        # Fuera del eval (uso normal de vox), la carpeta temporal nunca es una raíz.
        assert carpeta not in normal.raices()
        assert normal.raices() == raices_permitidas() == [Path.home().resolve()]
        assert carpeta not in modulo_acciones.raices_permitidas()
        assert carpeta not in modulo_main.crear_acciones(cargar_configuracion()).raices()
        ruta = str(carpeta / "Proyecto de prueba")
        assert not accion(eval_, "abrir_carpeta", {"ruta": ruta}).es_error
        rechazo = accion(normal, "abrir_carpeta", {"ruta": ruta})
        assert rechazo.es_error and rechazo.texto.startswith("no se ejecutó")
    # Después de una sesión del eval tampoco queda activa.
    assert Acciones(confirmar=lambda m: "sí").raices() == [Path.home().resolve()]


def test_acciones_eval_sin_carpeta_no_tiene_raices(config_en, raices_reales):
    """Fase 3: el eval solo trabaja en su carpeta temporal; sin ella no hay ninguna raíz (antes,
    las de la configuración)."""
    assert AccionesEval().raices() == []
