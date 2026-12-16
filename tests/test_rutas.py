"""Política de rutas: destino por ruta absoluta del usuario o por carpeta conocida."""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

import pytest

from voxdesk.acciones import componer_instruccion
from agente_falso import accion

from voxdesk import acciones as modulo_acciones
from voxdesk.acciones import Acciones, raices_permitidas
from voxdesk.politica import (
    CARPETAS_PROTEGIDAS,
    MAX_SUGERENCIAS,
    RutaNoEncontrada,
    RutaNoPermitida,
)

# Función original, importada antes de que el fixture común la sustituya en cada prueba.
RAICES_REALES = raices_permitidas


def sin_llamadas(espias):
    return not espias["run"] and not espias["startfile"]


@pytest.fixture
def casa(tmp_path, monkeypatch):
    """Carpeta personal simulada: la única raíz permitida en estas pruebas."""
    casa = tmp_path / "casa"
    for carpeta in ("Proyectos/web/src", "Proyectos/webapp", "Proyectos/web-vieja",
                    "Proyectos/notas", "Proyectos/.kube", "Documentos", "AppData/Roaming",
                    ".ssh", ".aws"):
        (casa / carpeta).mkdir(parents=True)
    for archivo in ("Proyectos/web/index.html", "Documentos/informe.pdf",
                    "AppData/Roaming/config.json", ".ssh/id_ed25519", ".aws/credentials"):
        (casa / archivo).write_text("x", encoding="utf-8")
    for ejecutable in ("lanzar.bat", "lanzar.cmd", "macro.vbs", "acceso.lnk", "programa.exe",
                       "script.ps1"):
        (casa / "Documentos" / ejecutable).write_text("x", encoding="utf-8")
    (tmp_path / "fuera").mkdir()
    casa = casa.resolve()
    monkeypatch.setattr(modulo_acciones, "raices_permitidas", lambda: [casa])
    return casa


def _resolver(casa, **rutas):
    """SHGetKnownFolderPath simulado: Documentos en la carpeta personal de prueba."""
    rutas = {"documentos": casa / "Documentos", "personal": casa, **rutas}
    return lambda clave: rutas.get(clave)


@pytest.fixture
def acciones(casa):
    # Llamadas directas a las acciones: cuentan como ya confirmadas (ver conftest.crear_acciones).
    return Acciones(confirmar=lambda mensaje: "sí", confirmacion_previa=True,
                    resolver_carpetas=_resolver(casa))


# ---------------------------------------------------------------- raíces

def test_la_raiz_real_es_la_carpeta_personal():
    assert RAICES_REALES() == [Path.home().resolve()]


def test_carpetas_protegidas():
    # V4: la lista ampliada de la política unificada (politica.py; test_politica.py la detalla).
    assert set(CARPETAS_PROTEGIDAS) >= {"AppData", ".ssh", ".gnupg", ".aws", ".azure", ".docker",
                                        ".kube"}


# ---------------------------------------------------------------- rutas aceptadas

def test_ruta_dentro_de_la_carpeta_personal_aceptada(acciones, espias, casa):
    resultado = accion(acciones, "abrir_carpeta", {"ruta": str(casa / "Proyectos" / "web")})
    assert not resultado.es_error, resultado.texto
    assert espias["run"][0][0][1] == str(casa / "Proyectos" / "web")


def test_ruta_con_barras_normales_y_mayusculas_distintas(acciones, espias, casa):
    ruta = (casa / "Proyectos" / "web").as_posix()
    if os.name == "nt":
        ruta = ruta.upper()
    resultado = accion(acciones, "abrir_proyecto_editor", {"ruta": ruta})
    assert not resultado.es_error, resultado.texto


def test_cada_herramienta_acepta_una_ruta(acciones, espias, casa):
    web = casa / "Proyectos" / "web"
    resultados = [
        accion(acciones, "abrir_archivo", {"ruta": str(casa / "Documentos" / "informe.pdf")}),
        accion(acciones, "abrir_archivo", {"ruta": str(web), "archivo": "index.html"}),
        accion(acciones, "abrir_proyecto_editor", {"ruta": str(web), "archivo": "index.html"}),
        accion(acciones, "abrir_proyecto_editor", {"ruta": str(web / "index.html")}),
        accion(acciones, "iniciar_asistente", {"ruta": str(web), "instruccion": "Revisa."}),
    ]
    assert not any(r.es_error for r in resultados), [r.texto for r in resultados]
    assert espias["startfile"] == [str(casa / "Documentos" / "informe.pdf"),
                                   str(web / "index.html")]
    argvs = [argv for argv, _ in espias["run"]]
    assert argvs[0][1:] == [str(web), str(web / "index.html")]
    assert argvs[1][1:] == [str(web), str(web / "index.html")]  # archivo: se abre su carpeta
    assert argvs[2][1:3] == ["-d", str(web)]
    # Fase 5, A2: la instrucción la compone la aplicación.
    assert argvs[2][4:] == ["--permission-mode", "plan", componer_instruccion(web, "Revisa.")]


def test_carpeta_conocida_por_nombre(acciones, espias, casa):
    """B2: el nombre de una carpeta conocida, en español o inglés, sin tildes ni mayúsculas."""
    for destino in ("Documentos", "documentos", "mis documentos", "My Documents", "DOCUMENTS"):
        resultado = accion(acciones, "abrir_carpeta", {"ruta": destino})
        assert not resultado.es_error, resultado.texto
    assert [argv[1] for argv, _ in espias["run"]] == [str(casa / "Documentos")] * 5


def test_sin_favoritos_se_puede_abrir_por_ruta(casa, espias):
    acciones = Acciones(confirmar=lambda mensaje: "sí", confirmacion_previa=True)
    # Fase 3: no hay favoritos ni parámetro proyecto; la ruta es el destino.
    descripcion = acciones.herramientas()[1]["description"]  # fase 4, bloque C: firmas
    assert not re.search(r"[(,] ?proyecto", descripcion) and "abrir_carpeta(ruta)" in descripcion
    assert "no está en el catálogo" in accion(acciones, "listar_favoritos", {}).texto
    resultado = accion(acciones, "abrir_carpeta", {"ruta": str(casa / "Documentos")})
    assert not resultado.es_error, resultado.texto


# ---------------------------------------------------------------- rutas rechazadas

def test_fuera_de_la_carpeta_personal_rechazada(acciones, espias, tmp_path):
    resultado = accion(acciones, "abrir_carpeta", {"ruta": str(tmp_path / "fuera")})
    assert resultado.es_error
    assert "fuera de las carpetas permitidas" in resultado.texto
    assert sin_llamadas(espias)


CARPETAS_DE_SISTEMA = (
    [os.environ.get("SystemRoot", r"C:\Windows"),
     os.environ.get("ProgramFiles", r"C:\Program Files"),
     os.environ.get("ProgramData", r"C:\ProgramData"),
     r"C:\Windows\System32"]
    if sys.platform == "win32" else ["/etc", "/usr/bin", "/var", "/"]
)


@pytest.mark.parametrize("ruta", CARPETAS_DE_SISTEMA)
@pytest.mark.parametrize("herramienta", ["abrir_carpeta", "abrir_proyecto_editor",
                                         "iniciar_asistente"])
def test_carpetas_de_sistema_rechazadas_con_la_raiz_real(monkeypatch, espias, ruta,
                                                         herramienta):
    monkeypatch.setattr(modulo_acciones, "raices_permitidas", RAICES_REALES)
    confirmaciones = []
    acciones = Acciones(confirmar=lambda m: confirmaciones.append(m) or "sí",
                        confirmacion_previa=True)
    resultado = accion(acciones, herramienta, {"ruta": ruta})
    assert resultado.es_error
    assert "fuera de las carpetas permitidas" in resultado.texto
    assert sin_llamadas(espias) and confirmaciones == []


@pytest.mark.parametrize("relativa", ["AppData", "AppData/Roaming", "appdata/roaming/config.json",
                                      ".ssh", ".ssh/id_ed25519", ".aws/credentials",
                                      "Proyectos/.kube"])
@pytest.mark.parametrize("herramienta", ["abrir_carpeta", "abrir_archivo"])
def test_carpetas_protegidas_rechazadas(acciones, espias, casa, relativa, herramienta):
    resultado = accion(acciones, herramienta, {"ruta": str(casa / relativa)})
    assert resultado.es_error
    assert "carpeta protegida" in resultado.texto
    assert sin_llamadas(espias)


def test_carpeta_protegida_dentro_de_un_proyecto(acciones, espias, casa):
    (casa / "Proyectos" / "web" / ".ssh").mkdir()
    (casa / "Proyectos" / "web" / ".ssh" / "clave").write_text("x", encoding="utf-8")
    resultado = accion(acciones, "abrir_archivo",
                       {"ruta": str(casa / "Proyectos" / "web"), "archivo": ".ssh/clave"})
    assert resultado.es_error and "carpeta protegida" in resultado.texto
    assert sin_llamadas(espias)


@pytest.mark.parametrize("argumentos", [
    {"ruta": "{casa}/Proyectos/../Documentos"},
    {"ruta": "{casa}/Proyectos/web/../../.."},
    {"ruta": "{casa}\\Proyectos\\..\\Documentos"},
    {"ruta": "{casa}/Proyectos/web", "archivo": "src/../index.html"},
    {"ruta": "{casa}/Proyectos/web", "archivo": "../../Documentos/informe.pdf"},
])
def test_dos_puntos_rechazado(acciones, espias, casa, argumentos):
    argumentos = {k: v.format(casa=casa) for k, v in argumentos.items()}
    herramienta = "abrir_archivo" if "archivo" in argumentos else "abrir_carpeta"
    resultado = accion(acciones, herramienta, argumentos)
    assert resultado.es_error
    assert '".."' in resultado.texto
    assert sin_llamadas(espias)


@pytest.mark.parametrize("ejecutable", ["lanzar.bat", "lanzar.cmd", "macro.vbs", "acceso.lnk",
                                        "programa.exe", "script.ps1"])
def test_ejecutable_rechazado(acciones, espias, casa, ejecutable):
    resultado = accion(acciones, "abrir_archivo", {"ruta": str(casa / "Documentos" / ejecutable)})
    assert resultado.es_error and "ejecutables" in resultado.texto
    assert sin_llamadas(espias)


@pytest.mark.parametrize("ruta", ["Proyectos/web", "~/Proyectos", "C:Proyectos", "", " "])
def test_ruta_relativa_o_vacia_rechazada(acciones, espias, ruta):
    resultado = accion(acciones, "abrir_carpeta", {"ruta": ruta})
    assert resultado.es_error
    assert sin_llamadas(espias)


def test_ruta_de_red_rechazada(acciones, espias):
    for ruta in ("\\\\servidor\\compartido\\x", "//servidor/compartido/x"):
        resultado = accion(acciones, "abrir_carpeta", {"ruta": ruta})
        assert resultado.es_error and "ruta de red" in resultado.texto
    assert sin_llamadas(espias)


def test_ruta_con_metacaracteres_rechazada(acciones, espias, casa):
    resultado = accion(acciones, "abrir_carpeta", {"ruta": f"{casa}/Proyectos & calc.exe"})
    assert resultado.es_error and "caracteres no permitidos" in resultado.texto
    assert sin_llamadas(espias)


def test_enlace_simbolico_hacia_fuera_rechazado(acciones, espias, casa, tmp_path):
    """Un enlace dentro de la carpeta personal que apunta fuera se rechaza tras resolverlo."""
    enlace = casa / "Proyectos" / "atajo"
    try:
        enlace.symlink_to(tmp_path / "fuera", target_is_directory=True)
    except OSError:
        if sys.platform != "win32":
            raise
        # Sin privilegios para enlaces simbólicos: una unión (junction) no los necesita.
        import _winapi
        _winapi.CreateJunction(str(tmp_path / "fuera"), str(enlace))
    resultado = accion(acciones, "abrir_carpeta", {"ruta": str(enlace)})
    assert resultado.es_error and "fuera de las carpetas permitidas" in resultado.texto
    assert sin_llamadas(espias)


def test_proyecto_y_ruta_a_la_vez_o_ninguno(acciones, espias, casa):
    """Fase 3: «proyecto» ya no es un parámetro y «ruta» es obligatoria."""
    los_dos = accion(acciones, "abrir_carpeta", {"proyecto": "tienda", "ruta": str(casa)})
    ninguno = accion(acciones, "abrir_carpeta", {})
    assert los_dos.es_error and "Parámetros no admitidos en abrir_carpeta: proyecto" in los_dos.texto
    assert ninguno.es_error and "Faltan parámetros en abrir_carpeta: ruta" in ninguno.texto
    assert sin_llamadas(espias)


def test_tipo_de_destino_incorrecto(acciones, espias, casa):
    informe = str(casa / "Documentos" / "informe.pdf")
    carpeta = accion(acciones, "abrir_carpeta", {"ruta": informe})
    archivo = accion(acciones, "abrir_archivo", {"ruta": str(casa / "Documentos")})
    asistente = accion(acciones, "iniciar_asistente", {"ruta": informe})
    assert "no una carpeta" in carpeta.texto and "no un archivo" in archivo.texto
    assert "el asistente de código se inicia en una carpeta" in asistente.texto
    assert sin_llamadas(espias)


# ---------------------------------------------------------------- rutas inexistentes

def test_ruta_inexistente_con_sugerencias(acciones, espias, casa):
    resultado = accion(acciones, "abrir_carpeta", {"ruta": str(casa / "Proyectos" / "webap")})
    assert resultado.es_error
    assert "no existe en disco" in resultado.texto and "No se abrió nada" in resultado.texto
    assert '"webapp"' in resultado.texto and '"web"' in resultado.texto
    assert '"notas"' not in resultado.texto
    assert sin_llamadas(espias)


def test_sugerencias_como_maximo_cinco_y_sin_protegidas(casa, espias):
    for n in range(8):
        (casa / "Proyectos" / f"web{n}").mkdir()
    acciones = Acciones(confirmar=lambda mensaje: "sí")
    with pytest.raises(RutaNoEncontrada) as error:
        acciones.validar_ruta(ruta=str(casa / "Proyectos" / "web9"))
    assert 0 < len(error.value.sugerencias) <= MAX_SUGERENCIAS == 5
    # Lo que empieza por punto en la raíz está protegido (fase 4, A1): ni se sugiere ni se abre.
    with pytest.raises(RutaNoPermitida, match="empieza por punto"):
        acciones.validar_ruta(ruta=str(casa / ".sh"))
    (casa / "Proyectos" / ".ssh").mkdir()
    with pytest.raises(RutaNoEncontrada) as error:
        acciones.validar_ruta(ruta=str(casa / "Proyectos" / ".sh"))
    assert ".ssh" not in error.value.sugerencias


def test_ruta_inexistente_no_se_corrige_sola(acciones, espias, casa):
    """Aunque haya un nombre casi igual, no se abre: solo se sugiere."""
    resultado = accion(acciones, "iniciar_asistente", {"ruta": str(casa / "Proyectos" / "Webx")})
    assert resultado.es_error and "no existe en disco" in resultado.texto
    assert sin_llamadas(espias)


def test_ruta_inexistente_sin_carpeta_padre(acciones, espias, casa):
    resultado = accion(acciones, "abrir_carpeta", {"ruta": str(casa / "no" / "existe")})
    assert resultado.es_error and "no existe en disco" in resultado.texto
    assert "parecidos" not in resultado.texto
    assert sin_llamadas(espias)


def test_carpeta_conocida_fuera_de_las_raices_rechazada(casa, espias, tmp_path):
    """Las rutas de las carpetas conocidas también pasan por la política (B2)."""
    acciones = Acciones(lambda m: "sí", confirmacion_previa=True,
                        resolver_carpetas=_resolver(casa, documentos=tmp_path / "fuera"))
    assert [c.clave for c in acciones.carpetas_conocidas()] == ["personal"]
    resultado = accion(acciones, "abrir_carpeta", {"ruta": "Documentos"})
    assert resultado.es_error and "fuera de las carpetas permitidas" in resultado.texto
    assert sin_llamadas(espias)


# ---------------------------------------------------------------- eval

def test_eval_admite_su_carpeta_temporal_como_raiz(casa, espias, tmp_path):
    from voxdesk.eval import AccionesEval

    prueba = (tmp_path / "fuera").resolve()
    plan = f'Plan:\n1. Abrir la carpeta → "{prueba.as_posix()}"\n¿Confirmas?'  # V4: el «sí»
    sin_raiz, con_raiz = AccionesEval(), AccionesEval(prueba)
    for acciones in (sin_raiz, con_raiz):
        acciones.nuevo_turno("sí", plan)
    sin_raiz = accion(sin_raiz, "abrir_carpeta", {"ruta": prueba.as_posix()})
    con_raiz = accion(con_raiz, "abrir_carpeta", {"ruta": prueba.as_posix()})
    assert sin_raiz.es_error and not con_raiz.es_error
    assert espias["run"] == []  # simulación
