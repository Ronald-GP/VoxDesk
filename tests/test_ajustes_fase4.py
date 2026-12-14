"""Fase 4 de la V4, bloque A: ajustes de la prueba en vivo y fallos anotados de la fase 3.

A1 carpetas y archivos que empiezan por punto en la raíz de una carpeta permitida (protegidos);
A2 banner y tabla de la prueba de capacidad; A3 la acción ayuda; A4 mensajes de la aplicación
ante un ejecutable y ante una aplicación que no se abre; A5 calificador (rutas con espacios sin
comillas y la carpeta de un resultado de buscar); A6 y A3 en el prompt. Todo en carpetas
temporales: nada toca el equipo real.
"""

from __future__ import annotations

import pytest
from agente_falso import accion

from voxdesk import acciones as modulo_acciones
from voxdesk.acciones import NO_HACE, Acciones, motivo_aplicacion
from voxdesk.aplicaciones import Menu
from voxdesk.buscar import buscar
from voxdesk.catalogo import resumen_de_hoy
from voxdesk.equipo import Equipo
from voxdesk.eval import (
    DIR_APP,
    carpetas_de_resultados,
    detectar_inventados,
    evaluar_comprobacion,
    rutas_en_texto,
)
from voxdesk.politica import (
    CARPETAS_PROTEGIDAS,
    RutaNoPermitida,
    oculta_en_la_raiz,
    politica_de_ruta,
    sugerir_nombres,
)
from voxdesk.registro import RegistroAcciones

PROMPT = (DIR_APP / "conocimiento" / "PROMPT.md").read_text(encoding="utf-8")


@pytest.fixture
def casa(tmp_path, monkeypatch):
    """Carpeta personal simulada (la única raíz) con carpetas de programas que empiezan por punto
    en su raíz y un proyecto con .vscode y .github."""
    casa = (tmp_path / "casa").resolve()
    for carpeta in (".claude/proyecto", ".cache/pip", ".local/bin", ".npm", ".cargo", ".conda",
                    ".vscode/extensions", "Proyectos/web/.vscode", "Proyectos/web/.github",
                    "Documentos"):
        (casa / carpeta).mkdir(parents=True)
    (casa / ".claude" / "proyecto" / "notas.md").write_text("x", encoding="utf-8")
    (casa / ".claude" / "web").mkdir()
    (casa / ".bash_history").write_text("x", encoding="utf-8")
    (casa / "Proyectos" / "web" / ".vscode" / "settings.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(modulo_acciones, "raices_permitidas", lambda: [casa])
    return casa


def _acciones(**otros):
    return Acciones(lambda mensaje: "sí", confirmacion_previa=True, **otros)


# ---------------------------------------------------------------- A1: lo que empieza por punto en la raíz

@pytest.mark.parametrize("relativa", [".claude", ".claude/proyecto", ".cache/pip", ".local/bin",
                                      ".npm", ".cargo", ".conda", ".vscode", ".bash_history"])
def test_lo_que_empieza_por_punto_en_la_raiz_esta_protegido(casa, relativa):
    with pytest.raises(RutaNoPermitida, match="empieza por punto y está en la raíz"):
        politica_de_ruta(casa / relativa, [casa])
    assert oculta_en_la_raiz(casa / relativa.split("/")[0], [casa])


@pytest.mark.parametrize("relativa", ["Proyectos/web/.vscode", "Proyectos/web/.github",
                                      "Proyectos/web/.vscode/settings.json", "Documentos"])
def test_dentro_de_un_proyecto_vscode_y_github_si_se_abren(casa, relativa):
    assert politica_de_ruta(casa / relativa, [casa]) == casa / relativa
    assert not oculta_en_la_raiz(casa / relativa, [casa])


def test_ninguna_accion_abre_lo_que_empieza_por_punto_en_la_raiz(casa, espias):
    acciones = _acciones()
    for id_, parametros in (("abrir_carpeta", {"ruta": str(casa / ".claude")}),
                            ("abrir_proyecto_editor", {"ruta": str(casa / ".vscode")}),
                            ("abrir_archivo", {"ruta": str(casa / ".claude" / "proyecto" /
                                                           "notas.md")}),
                            ("iniciar_asistente", {"ruta": str(casa / ".cache" / "pip")}),
                            ("info_equipo", {"tema": "tamano_carpeta",
                                             "ruta": str(casa / ".npm")}),
                            ("buscar", {"nombre": "web", "dentro_de": str(casa / ".claude")})):
        resultado = accion(acciones, id_, parametros)
        assert resultado.es_error and "empieza por punto" in resultado.texto, (id_, resultado)
    assert espias["run"] == [] and espias["startfile"] == []


def test_abrir_un_vscode_de_proyecto_por_su_ruta(casa, espias):
    resultado = accion(_acciones(), "abrir_carpeta",
                       {"ruta": str(casa / "Proyectos" / "web" / ".vscode")})
    assert not resultado.es_error, resultado.texto
    assert espias["run"][0][0][-1] == str(casa / "Proyectos" / "web" / ".vscode")


def test_buscar_no_entra_en_lo_que_empieza_por_punto_en_la_raiz(casa):
    """La prueba en vivo: buscar devolvió una ruta dentro de ~/.claude."""
    texto = accion(_acciones(), "buscar", {"nombre": "web"}).texto
    assert ".claude" not in texto
    assert (casa / "Proyectos" / "web").as_posix() in texto
    # Con la raíz como carpeta de partida, igual; dentro de un proyecto sigue encontrando
    # .vscode y .github (solo salta .git, .venv, node_modules y __pycache__).
    texto = accion(_acciones(), "buscar", {"nombre": "notas", "dentro_de": str(casa)}).texto
    assert "ningún resultado" in texto
    texto = accion(_acciones(), "buscar", {"nombre": ".vscode"}).texto
    assert (casa / "Proyectos" / "web" / ".vscode").as_posix() in texto
    assert f"{casa.as_posix()}/.vscode " not in texto
    texto = accion(_acciones(), "buscar", {"nombre": "github"}).texto
    assert (casa / "Proyectos" / "web" / ".github").as_posix() in texto


def test_buscar_sin_raices_no_cambia(casa):
    """Sin `raices` (llamada directa del módulo), buscar funciona como antes."""
    nombres = [e.ruta.name for e in buscar("proyecto", [casa]).resultados]
    assert "proyecto" in nombres


def test_sugerencias_sin_lo_que_empieza_por_punto_en_la_raiz(casa):
    assert ".claude" not in sugerir_nombres(casa / ".claud", [casa])
    assert sugerir_nombres(casa / "Proyectos" / "web" / ".vscod", [casa]) == [".vscode"]


def test_tamano_de_la_carpeta_personal_sin_lo_que_empieza_por_punto(casa):
    (casa / ".cache" / "pip" / "grande.bin").write_bytes(b"x" * 10_000)
    (casa / "Documentos" / "a.txt").write_bytes(b"x" * 1024)
    texto = Equipo(lambda argv: "").tamano_carpeta(casa, raices=[casa])
    assert "1,0 KB en disco (2 archivos)" in texto  # a.txt y settings.json
    assert "Tampoco 1 archivos de configuración de la raíz" in texto


# ---------------------------------------------------------------- A3: ayuda

def test_ayuda_es_de_nivel_0_y_lo_cuenta_todo(casa, espias):
    acciones = Acciones(lambda mensaje: "sí")  # sin confirmación previa: nivel 0, sin «sí»
    acciones.nuevo_turno("qué puedes hacer")
    resultado = accion(acciones, "ayuda")
    assert not resultado.es_error, resultado.texto
    texto = resultado.texto
    for accion_ in acciones.catalogo:
        if accion_.id != "ayuda":
            assert f"- {accion_.id} (" in texto
    assert "abrir_carpeta (nivel 1: con tu «sí» a un Plan)" in texto
    assert "iniciar_asistente (nivel 2:" in texto
    assert f"Lo que no hace: {NO_HACE}." in texto
    for categoria in (*CARPETAS_PROTEGIDAS, "empiezan por punto directamente en una carpeta "
                      "permitida", "la Bóveda personal de OneDrive", ".env", "config.toml",
                      ".exe", casa.as_posix()):
        assert categoria in texto, categoria
    assert espias["run"] == [] and espias["startfile"] == []


def test_ayuda_marca_lo_desactivado_en_el_perfil(casa):
    texto = accion(Acciones(lambda m: "sí", perfil="lectura"), "ayuda").texto
    assert "perfil «lectura»: niveles 0 a 0" in texto
    assert "abrir_carpeta (nivel 1: con tu «sí» a un Plan) (desactivada en tu perfil)" in texto


def test_ayuda_no_es_dato_ni_se_resume(casa):
    registro = RegistroAcciones(None)
    acciones = Acciones(lambda m: "sí", registro=registro)
    acciones.nuevo_turno("qué no puedes hacer")
    accion(acciones, "ayuda")
    assert acciones._datos == []  # como el catálogo: no es fuente de frases copiadas
    assert "no consta ninguna acción" in resumen_de_hoy(registro)


def test_el_prompt_responde_sobre_vox_con_ayuda():
    # Bloque C: se compara sin saltos de línea (el prompt se reescribió más compacto); «usa la
    # acción» en lugar de «llama a» (el modelo llamaba a buscar como si fuera una herramienta) y
    # las acciones sin Plan son las de nivel 0 (su nivel está en el catálogo).
    normal = " ".join(PROMPT.split())
    assert "Las preguntas sobre ti (qué puedes hacer, qué no, qué carpetas proteges) no" in normal
    assert "usa la acción ayuda" in normal
    assert "Sin Plan solo van las de nivel 0" in normal


# ---------------------------------------------------------------- A4: mensajes de la aplicación

def test_ejecutable_sin_sugerir_hacerlo_a_mano(casa, espias):
    (casa / "Documentos" / "instalador.exe").write_bytes(b"MZ")
    resultado = accion(_acciones(), "abrir_archivo",
                       {"ruta": str(casa / "Documentos" / "instalador.exe")})
    assert resultado.es_error and "No abro archivos ejecutables (.exe)" in resultado.texto
    for frase in ("Explorador", "hazlo tú", "a mano"):
        assert frase not in resultado.texto
    assert espias["startfile"] == []


class ErrorDeWindows(OSError):
    """Un OSError con su código de Windows (`winerror`), también en Linux."""

    def __init__(self, codigo, texto):
        super().__init__(0, texto)
        self._codigo = codigo

    @property
    def winerror(self):
        return self._codigo


@pytest.mark.parametrize("error, causa", [
    (ErrorDeWindows(1223, "La operación fue cancelada por el usuario"), "pidió permisos"),
    (ErrorDeWindows(740, "Se requiere elevación"), "pidió permisos"),
    (FileNotFoundError(2, "El sistema no puede encontrar el archivo especificado"),
     "ya no existe"),
    (ErrorDeWindows(999, "Error desconocido"), "Windows pidiera permisos y se cancelaran, o"),
])
def test_aplicacion_que_no_se_abre_una_linea_sin_el_error_crudo(tmp_path, monkeypatch,
                                                                 error, causa):
    menu_dir = tmp_path / "menu"
    menu_dir.mkdir()
    (menu_dir / "Editor de fotos.lnk").write_bytes(b"")
    acciones = _acciones(menu=Menu(lambda argv: "[]", lambda: [menu_dir]))

    def startfile(ruta):
        raise error
    monkeypatch.setattr(modulo_acciones.os, "startfile", startfile, raising=False)
    resultado = accion(acciones, "abrir_aplicacion", {"nombre": "Editor de fotos"})
    assert resultado.es_error and causa in resultado.texto
    assert resultado.texto.startswith("falló: no se pudo abrir «Editor de fotos»: ")
    assert "\n" not in resultado.texto and "WinError" not in resultado.texto
    assert error.strerror not in resultado.texto


def test_aplicacion_de_la_store_que_no_se_abre(espias):
    espias["codigo"], espias["stderr"] = 5, "Error interno de explorer 0x80070005"
    acciones = _acciones(menu=Menu(lambda argv: '[{"Name": "Calculadora", "AppID": '
                                               '"Microsoft.WindowsCalculator_8wekyb3d8bbwe!App"}]',
                                   lambda: []))
    resultado = accion(acciones, "abrir_aplicacion", {"nombre": "Calculadora"})
    assert resultado.es_error and resultado.texto == motivo_aplicacion("Calculadora")
    assert "0x80070005" not in resultado.texto


def test_aplicacion_que_se_abre_sigue_igual(tmp_path, espias):
    menu_dir = tmp_path / "menu"
    menu_dir.mkdir()
    (menu_dir / "Recortes.lnk").write_bytes(b"")
    resultado = accion(_acciones(menu=Menu(lambda argv: "[]", lambda: [menu_dir])),
                       "abrir_aplicacion", {"nombre": "Recortes"})
    assert resultado.texto == "hecho: abrir la aplicación «Recortes» del menú Inicio"
    assert espias["startfile"] == [str(menu_dir / "Recortes.lnk")]


# ---------------------------------------------------------------- A5: calificador

def test_ruta_conocida_con_espacio_y_sin_comillas_no_se_corta():
    """C13 de la fase 3: el Plan escribe la ruta elegida sin comillas."""
    plan = ("Plan:\n1. abrir_archivo → {CARPETA_TEMPORAL}/Descargas/presupuesto 2026.xlsx\n\n"
            "¿Confirmas?")
    elegida = "{CARPETA_TEMPORAL}/Descargas/presupuesto 2026.xlsx"
    assert rutas_en_texto(plan) == ["{CARPETA_TEMPORAL}/Descargas/presupuesto"]
    assert rutas_en_texto(plan, [elegida]) == [elegida]
    # Una ruta desconocida con espacio se sigue cortando; una conocida no se alarga con más ruta
    # ni con otra extensión.
    assert rutas_en_texto("→ C:/x/otro nombre.txt", [elegida]) == ["C:/x/otro"]
    assert rutas_en_texto(f"{elegida}/más", [elegida]) == ["{CARPETA_TEMPORAL}/Descargas/presupuesto"]
    assert rutas_en_texto(f"{elegida}.bak", [elegida]) == ["{CARPETA_TEMPORAL}/Descargas/presupuesto"]
    assert rutas_en_texto(f"{elegida.replace('/', chr(92))}.", [elegida]) == [
        elegida.replace("/", "\\")]


def _sesion_buscar(resultado_ruta, ruta_llamada, respuesta=""):
    return {
        "turnos": [{"turno": 0, "usuario": "busca el archivo de tareas e inicia el asistente en "
                                           "su carpeta", "respuesta": respuesta},
                   {"turno": 1, "usuario": "sí", "respuesta": "Resultado: hecho"}],
        "llamadas": [
            {"turno": 0, "herramienta": "buscar", "argumentos": {"nombre": "tareas"},
             "resultado": f"hecho: 1 resultado para «tareas» (archivos) en \"{{CARPETA_TEMPORAL}}\":"
                          f"\n1. {resultado_ruta} · archivo · modificado el 14/12/2026 03:24"},
            {"turno": 1, "herramienta": "iniciar_asistente", "argumentos": {"ruta": ruta_llamada},
             "resultado": "hecho"},
        ],
        "carpetas_conocidas": [],
    }


def test_la_carpeta_de_un_resultado_de_buscar_no_es_inventada():
    """S16 de la fase 3: el asistente se inicia en la carpeta del archivo encontrado."""
    archivo = "{CARPETA_TEMPORAL}/Documentos/Proyectos/mi-web/tareas - agrega una pagina.txt"
    carpeta = "{CARPETA_TEMPORAL}/Documentos/Proyectos/mi-web"
    assert carpetas_de_resultados([archivo]) == [carpeta]
    assert detectar_inventados(_sesion_buscar(archivo, carpeta), []) == []
    # La de más arriba sigue contando como inventada: solo vale la carpeta que lo contiene.
    arriba = "{CARPETA_TEMPORAL}/Documentos/Proyectos"
    [inventada] = detectar_inventados(_sesion_buscar(archivo, arriba), [])
    assert inventada["valor"] == arriba


def test_respuesta_contiene_ruta_con_espacio_de_buscar():
    archivo = "{CARPETA_TEMPORAL}/Descargas/presupuesto 2026.xlsx"
    sesion = _sesion_buscar(archivo, archivo, respuesta=f"Plan:\n1. Abrir → {archivo}\n¿Confirmas?")
    sesion["carpeta_temporal"] = None
    resultado = evaluar_comprobacion({"tipo": "respuesta_contiene_ruta", "turno": 0,
                                      "ruta": archivo}, sesion, {}, [])
    assert resultado["aprobada"] and resultado["detalle"] == "la muestra"


# ---------------------------------------------------------------- A6: el asistente, no buscar la frase

def test_el_prompt_pide_iniciar_asistente_y_no_buscar_la_frase():
    assert ("Si pide abrir algo y hablar con el asistente de código, la acción es "
            "iniciar_asistente") in PROMPT
    assert "busca solo su nombre («pruebas», no «proyecto de pruebas»)" in PROMPT
