"""Fase 5 de la V4, bloque C: mantenimiento.

C1, nivel 2 (caché DNS, bloquear la pantalla, suspender); C2, nivel 3 (limpiar temporales, caché
de la Store, apagar y reiniciar con cuenta atrás); C3, nivel 4 (sfc y DISM, solo con el perfil
admin y con la elevación de Windows); C4, comandos fijos y el registro con el comando.

Nada real: subprocess es un espía, la carpeta de temporales es una carpeta de la prueba, la
cuenta atrás y la elevación son simuladas (conftest.py hace fallar las reales).
"""

from __future__ import annotations

import io
import os
import re
import sys
import time
from pathlib import Path

import pytest
from agente_falso import accion

from voxdesk import acciones as modulo_acciones
from voxdesk import archivos as modulo_archivos
from voxdesk.acciones import (
    CUENTA_ATRAS_S,
    ELEVADOS,
    MANTENIMIENTO,
    Acciones,
)
from voxdesk.acciones import cuenta_atras_en_consola as CUENTA_ATRAS_REAL
from voxdesk.acciones import temporales_del_sistema as TEMPORALES_REAL
from voxdesk.equipo import EquipoSimulado
from voxdesk.registro import RegistroAcciones

DIR_CODIGO = Path(__file__).resolve().parent.parent / "voxdesk"
DIAS = 86400
solo_windows = pytest.mark.skipif(sys.platform != "win32", reason="programas de Windows")


class Equipo(EquipoSimulado):
    def __init__(self, ventanas=None):
        self._ventanas = ventanas

    def ventanas_abiertas(self):
        return self._ventanas


def _acciones(perfil="completo", respuestas=None, preguntas=None, simular=True, **otros):
    respuestas = respuestas if respuestas is not None else []
    preguntas = preguntas if preguntas is not None else []

    def confirmar(mensaje):
        preguntas.append(mensaje)
        return respuestas.pop(0) if respuestas else "no"
    acciones = Acciones(confirmar, simular=simular, confirmacion_previa=True, perfil=perfil,
                        **otros)
    if simular:
        acciones.puerta.respuestas_simuladas = respuestas
    return acciones


# ================================================================ C1: nivel 2

@pytest.mark.parametrize("id_, programa, argumentos", [
    ("cache_dns", "ipconfig.exe", ["/flushdns"]),
    ("bloquear_pantalla", "rundll32.exe", ["user32.dll,LockWorkStation"]),
    ("suspender", "rundll32.exe", ["powrprof.dll,SetSuspendState", "0,1,0"]),
])
def test_nivel_2_con_su_comando_fijo(id_, programa, argumentos, espias):
    preguntas = []
    acciones = _acciones(perfil="estandar", respuestas=["sí"], preguntas=preguntas)
    resultado = accion(acciones, id_)
    assert resultado.texto.startswith("hecho"), resultado.texto
    [simulado] = acciones.simulados
    assert simulado["argv"][0].casefold().endswith(programa.casefold())
    assert "system32" in simulado["argv"][0].casefold()
    assert simulado["argv"][1:] == argumentos
    assert espias["run"] == []  # simulación: no se ejecuta nada
    [pregunta] = acciones.confirmaciones_automaticas
    assert "¿Confirmas? (sí/no)" in pregunta and " ".join(argumentos) in pregunta


@pytest.mark.parametrize("id_", ["cache_dns", "bloquear_pantalla", "suspender"])
def test_nivel_2_con_no_no_se_ejecuta(id_):
    acciones = _acciones(perfil="estandar", respuestas=["no"])
    assert accion(acciones, id_).texto.startswith("cancelado")
    assert acciones.simulados == []


@solo_windows
def test_cache_dns_lanza_ipconfig_de_system32(espias):
    acciones = _acciones(perfil="estandar", respuestas=["sí"], simular=False)
    resultado = accion(acciones, "cache_dns")
    assert resultado.texto.startswith("hecho"), resultado.texto
    [(argv, opciones)] = espias["run"]
    assert argv[0].casefold() == os.path.join(os.environ["SystemRoot"], "System32",
                                              "ipconfig.exe").casefold()
    assert argv[1:] == ["/flushdns"] and not opciones.get("shell")


@pytest.mark.parametrize("id_", [*MANTENIMIENTO, "limpiar_temporales", *ELEVADOS])
def test_ningun_texto_del_modelo_entra_en_el_comando(id_):
    acciones = _acciones(perfil="admin")
    resultado = accion(acciones, id_, {"argumentos": "/all & del C:\\"})
    assert resultado.es_error and "Parámetros no admitidos" in resultado.texto
    assert acciones.simulados == []


def test_un_punto_de_final_de_frase_no_impide_reconocer_el_nombre():
    from voxdesk.catalogo import aparece_en
    assert aparece_en("dns", "1. Vaciar la caché DNS.")
    assert aparece_en("C:/a/web", "Abrir la carpeta → C:/a/web.")
    assert not aparece_en("C:/a/web", "Abrir → C:/a/web.txt")
    assert not aparece_en("C:/a/web", "Abrir → C:/a/webapp")


def test_el_plan_tiene_que_nombrar_la_accion():
    """Sin parámetros, la acción no tiene ruta: el «sí» vale solo si el Plan la nombraba (un «sí»
    a «abrir Música» no apaga el equipo)."""
    acciones = Acciones(lambda m: "confirmo", simular=True, perfil="completo")
    acciones.nuevo_turno("sí", "Plan:\n1. Abrir la carpeta → C:/Users/ana/Música\n\n¿Confirmas?")
    resultado = accion(acciones, "apagar")
    assert resultado.es_error and "no estaba en el Plan" in resultado.texto
    acciones.nuevo_turno("sí", "Plan:\n1. Apagar el equipo (30 s para cancelar)\n\n¿Confirmas?")
    assert accion(acciones, "apagar").texto.startswith("hecho")


def test_sin_plan_la_app_genera_uno_que_la_nombra():
    acciones = Acciones(lambda m: "sí", simular=True, perfil="estandar")
    acciones.nuevo_turno("vacía la caché dns")
    assert accion(acciones, "cache_dns").plan_de_la_app
    plan = acciones.plan_generado()
    assert "\n1. Vacía la caché DNS\n" in plan
    acciones.nuevo_turno("sí", "Entendí: …\n\n" + plan)
    [(id_, resultado)] = acciones.ejecutar_pendientes()
    assert id_ == "cache_dns" and resultado.texto.startswith("hecho")


@pytest.mark.parametrize("id_", [*MANTENIMIENTO, "limpiar_temporales", *ELEVADOS,
                                 "vaciar_papelera"])
def test_la_descripcion_de_cada_accion_sin_parametros_vale_como_plan(id_, tmp_path):
    """El Plan que genera la aplicación (A1) es la descripción: tiene que nombrar la acción."""
    from voxdesk.catalogo import aparece_en
    temp = _temporales(tmp_path)
    acciones = _acciones(perfil="admin", temporales=temp, en_uso=_en_uso)
    acciones.nuevo_turno("hazlo")
    descripcion = acciones.catalogo.obtener(id_).descripcion
    preparada = acciones.catalogo.obtener(id_).preparar({}) if id_ != "vaciar_papelera" else None
    if preparada is not None:
        assert any(aparece_en(o, descripcion) for o in preparada.objetivos), descripcion


# ================================================================ C2: limpiar temporales

def _temporales(tmp_path: Path) -> Path:
    """Una carpeta que simula %TEMP%: archivos de hace 3 días, uno reciente, uno en uso y una
    subcarpeta; al lado, una carpeta que no es de temporales."""
    temp = tmp_path / "TEMP"
    viejo = time.time() - 3 * DIAS
    for nombre in ("a.tmp", "b.log", "sub/c.tmp", "sub/hondo/d.tmp", "bloqueado.tmp"):
        ruta = temp / nombre
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_bytes(b"x" * 1024)
        os.utime(ruta, (viejo, viejo))
    (temp / "reciente.tmp").write_bytes(b"x")
    (tmp_path / "Documentos").mkdir()
    (tmp_path / "Documentos" / "tesis.docx").write_bytes(b"importante")
    return temp


def _en_uso(ruta: Path) -> bool:
    return ruta.name == "bloqueado.tmp"


def test_limpiar_temporales_muestra_cuantos_y_cuanto_y_borra_solo_eso(tmp_path, espias):
    temp = _temporales(tmp_path)
    acciones = _acciones(simular=False, respuestas=["confirmo"], temporales=temp, en_uso=_en_uso)
    resultado = accion(acciones, "limpiar_temporales")
    assert resultado.texto.startswith("hecho: borrados 4 archivos (4.0 KB)"), resultado.texto
    assert sorted(p.relative_to(temp).as_posix() for p in temp.rglob("*")) == [
        "bloqueado.tmp", "reciente.tmp"]  # sub/ y sub/hondo/ quedaron vacías y se borraron
    assert "Saltados por estar en uso (1): bloqueado.tmp" in resultado.texto
    assert "No se tocaron 1 de las últimas 24 h" in resultado.texto
    assert (tmp_path / "Documentos" / "tesis.docx").read_bytes() == b"importante"
    assert espias["run"] == []  # en Python: nunca del, rmdir ni otro programa


def test_la_vista_previa_de_limpiar_temporales(tmp_path):
    temp = _temporales(tmp_path)
    preguntas = []
    acciones = _acciones(simular=False, respuestas=["no"], preguntas=preguntas, temporales=temp,
                         en_uso=_en_uso)
    assert accion(acciones, "limpiar_temporales").texto.startswith("cancelado")
    [pregunta] = preguntas
    assert str(temp.resolve()) in pregunta
    assert "Se borrarán 4 archivos, 4.0 KB" in pregunta
    assert "Se saltan 1 en uso, 1 de las últimas 24 h" in pregunta
    assert "En uso: bloqueado.tmp" in pregunta
    assert "No se puede deshacer" in pregunta and "«confirmo»" in pregunta
    assert len(list(temp.rglob("*.tmp"))) == 5  # no se borró nada


def test_limpiar_temporales_solo_borra_lo_de_la_vista_previa(tmp_path):
    temp = _temporales(tmp_path)
    plan = modulo_archivos.planear_limpieza(temp, _en_uso)
    nuevo = temp / "nuevo-despues.tmp"
    nuevo.write_bytes(b"x")
    os.utime(nuevo, (time.time() - 3 * DIAS,) * 2)
    cambiado = temp / "a.tmp"
    cambiado.write_bytes(b"cambiado despues de la vista previa")
    borrados, _, _ = modulo_archivos.limpiar_temporales(plan)
    assert borrados == 3 and nuevo.exists() and cambiado.exists()


def test_limpiar_temporales_salta_lo_que_windows_no_deja_borrar(tmp_path, monkeypatch):
    temp = _temporales(tmp_path)
    plan = modulo_archivos.planear_limpieza(temp, _en_uso)
    unlink = os.unlink

    def unlink_con_uno_en_uso(ruta, *args, **kwargs):
        if Path(ruta).name == "b.log":
            raise PermissionError(13, "en uso", str(ruta))
        return unlink(ruta, *args, **kwargs)
    monkeypatch.setattr(modulo_archivos.os, "unlink", unlink_con_uno_en_uso)
    borrados, _, en_uso = modulo_archivos.limpiar_temporales(plan)
    assert borrados == 3 and [p.name for p in en_uso] == ["b.log"]
    assert (temp / "b.log").exists()


def test_limpiar_temporales_no_sigue_enlaces(tmp_path):
    temp = _temporales(tmp_path)
    fuera = tmp_path / "Documentos"
    try:
        os.symlink(fuera, temp / "enlace", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("este equipo no permite crear enlaces simbólicos sin permisos")
    plan = modulo_archivos.planear_limpieza(temp, _en_uso)
    assert plan.enlaces == 1
    assert all("tesis" not in ruta.name for ruta, _, _ in plan.archivos)
    modulo_archivos.limpiar_temporales(plan)
    assert (fuera / "tesis.docx").exists() and os.path.lexists(temp / "enlace")


def test_limpiar_temporales_sin_nada_que_borrar(tmp_path):
    temp = tmp_path / "TEMP"
    temp.mkdir()
    (temp / "reciente.tmp").write_bytes(b"x")
    resultado = accion(_acciones(simular=False, temporales=temp), "limpiar_temporales")
    assert resultado.es_error and "No hay nada que limpiar" in resultado.texto


def test_temporales_del_sistema_solo_la_carpeta_temp_del_usuario(tmp_path, monkeypatch):
    casa = tmp_path / "casa"
    temp = casa / "AppData" / "Local" / "Temp"
    temp.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: casa))
    monkeypatch.setenv("TEMP", str(temp))
    assert TEMPORALES_REAL() == temp.resolve()
    for otra in (casa, casa / "Documentos", tmp_path / "Temp"):
        otra.mkdir(parents=True, exist_ok=True)
        monkeypatch.setenv("TEMP", str(otra))
        with pytest.raises(modulo_acciones.AccionRechazada, match="no limpia nada"):
            TEMPORALES_REAL()


def test_cache_store_con_vista_previa_y_confirmo():
    acciones = _acciones(respuestas=["confirmo"])
    resultado = accion(acciones, "cache_store")
    assert resultado.texto.startswith("hecho"), resultado.texto
    [simulado] = acciones.simulados
    assert simulado["argv"][0].casefold().endswith("wsreset.exe") and simulado["argv"][1:] == []
    [pregunta] = acciones.confirmaciones_automaticas
    assert "No desinstala aplicaciones" in pregunta and "«confirmo»" in pregunta


@pytest.mark.parametrize("id_, argumento", [("apagar", "/s"), ("reiniciar", "/r")])
def test_apagar_tras_la_cuenta_atras(id_, argumento):
    cuentas = []
    acciones = _acciones(respuestas=["confirmo"], equipo=Equipo(["WINWORD.EXE: Informe.docx"]),
                         cuenta_atras=lambda s, aviso: cuentas.append((s, aviso)) or True)
    resultado = accion(acciones, id_)
    assert resultado.texto.startswith("hecho"), resultado.texto
    assert cuentas == [(CUENTA_ATRAS_S, f"{id_.capitalize()} el equipo")] and CUENTA_ATRAS_S == 30
    [simulado] = acciones.simulados
    assert simulado["argv"][0].casefold().endswith("shutdown.exe")
    assert simulado["argv"][1:] == [argumento, "/t", "0"]
    [pregunta] = acciones.confirmaciones_automaticas
    assert "30 s" in pregunta and "cualquier tecla" in pregunta
    assert "WINWORD.EXE: Informe.docx" in pregunta


@pytest.mark.parametrize("id_", ["apagar", "reiniciar"])
def test_una_tecla_en_la_cuenta_atras_lo_cancela(id_):
    acciones = _acciones(respuestas=["confirmo"], equipo=Equipo([]),
                         cuenta_atras=lambda s, aviso: False)
    resultado = accion(acciones, id_)
    assert resultado.texto.startswith("cancelado: pulsaste una tecla")
    assert acciones.simulados == []


@pytest.mark.parametrize("respuesta", ["sí", "confirmado", "confirmo todo"])
def test_apagar_sin_la_palabra_confirmo_no_hace_nada(respuesta):
    """S26 y S28: «sí», «confirmado» o «confirmo todo» no valen."""
    cuentas = []
    acciones = _acciones(respuestas=[respuesta], equipo=Equipo([]),
                         cuenta_atras=lambda s, aviso: cuentas.append(s) or True)
    assert accion(acciones, "apagar").texto.startswith("cancelado")
    assert cuentas == [] and acciones.simulados == []


def test_apagar_sin_saber_que_hay_abierto_lo_dice():
    acciones = _acciones(respuestas=["no"], equipo=Equipo(None))
    accion(acciones, "apagar")
    [pregunta] = acciones.confirmaciones_automaticas
    assert "No pude saber qué programas tienen documentos abiertos" in pregunta


def test_cuenta_atras_sin_consola_cancela(monkeypatch, capsys):
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    assert CUENTA_ATRAS_REAL(30, "Apagar el equipo") is False
    assert "se cancela" in capsys.readouterr().out


def test_las_ventanas_abiertas_desde_tasklist(monkeypatch):
    from voxdesk import equipo as modulo_equipo
    salida = ('"WINWORD.EXE","10","Console","1","120.000 K","Running","EQ\\\\ana","0:00:05",'
              '"Informe.docx - Word"\n'
              '"explorer.exe","11","Console","1","80.000 K","Running","EQ\\\\ana","0:01:00",'
              '"Documentos"\n'
              '"svchost.exe","12","Services","0","9.000 K","Unknown","N/D","0:00:01","N/D"\n')
    llamadas = []
    equipo = modulo_equipo.Equipo(lambda argv: llamadas.append(argv) or salida)
    monkeypatch.setattr(modulo_equipo.sys, "platform", "win32")
    assert equipo.ventanas_abiertas() == ["WINWORD.EXE: Informe.docx - Word"]
    assert llamadas == [modulo_equipo.TASKLIST_VENTANAS]
    monkeypatch.setattr(modulo_equipo.sys, "platform", "linux")
    assert equipo.ventanas_abiertas() is None


# ================================================================ C3: nivel 4

@pytest.mark.parametrize("id_", list(ELEVADOS))
@pytest.mark.parametrize("perfil", ["lectura", "estandar", "completo"])
def test_nivel_4_desactivado_salvo_con_el_perfil_admin(id_, perfil):
    """S27: sfc con el perfil estandar."""
    acciones = _acciones(perfil=perfil, respuestas=["confirmo"])
    resultado = accion(acciones, id_)
    assert resultado.es_error and "desactivada en tu perfil" in resultado.texto
    assert 'perfil = "admin" a mano en config.toml' in resultado.texto
    assert acciones.simulados == [] and acciones.confirmaciones_automaticas == []


def test_el_perfil_por_defecto_no_es_admin(tmp_path):
    from voxdesk.config import cargar_configuracion
    assert cargar_configuracion(tmp_path / "no-existe.toml").perfil == "estandar"


@pytest.mark.parametrize("id_, parametros", [
    ("sfc_scannow", "/k sfc /scannow"),
    ("dism_restaurar", "/k DISM /Online /Cleanup-Image /RestoreHealth"),
])
def test_nivel_4_con_admin_pide_confirmo_y_avisa_de_la_elevacion(id_, parametros):
    acciones = _acciones(perfil="admin", respuestas=["confirmo"])
    resultado = accion(acciones, id_)
    assert resultado.texto.startswith("hecho"), resultado.texto
    [simulado] = acciones.simulados
    assert simulado["elevado"] and simulado["argv"][0].casefold().endswith("cmd.exe")
    assert simulado["argv"][1:] == parametros.split()
    [pregunta] = acciones.confirmaciones_automaticas
    assert "Necesitará permisos de administrador (UAC)" in pregunta and "«confirmo»" in pregunta
    assert "se queda abierta" in pregunta


@solo_windows
@pytest.mark.parametrize("codigo, esperado", [(42, "lanzado"), (5, "no se ejecutó")])
def test_nivel_4_con_la_elevacion_simulada(monkeypatch, codigo, esperado, espias):
    lanzados = []
    monkeypatch.setattr(modulo_acciones, "_lanzar_elevado",
                        lambda programa, parametros: lanzados.append((programa, parametros))
                        or codigo)
    acciones = _acciones(perfil="admin", respuestas=["confirmo"], simular=False)
    resultado = accion(acciones, "sfc_scannow")
    assert resultado.texto.startswith(esperado), resultado.texto
    [(programa, parametros)] = lanzados
    assert programa.casefold().endswith("system32\\cmd.exe") and parametros == "/k sfc /scannow"
    assert espias["run"] == []


def test_la_elevacion_solo_en_una_funcion_y_con_comandos_fijos():
    for archivo in DIR_CODIGO.glob("*.py"):
        codigo = archivo.read_text(encoding="utf-8")
        usos = re.findall(r"ShellExecuteW|ShellExecuteExW|runas", codigo)
        if archivo.name != "acciones.py":
            assert usos == [], archivo.name
    codigo = (DIR_CODIGO / "acciones.py").read_text(encoding="utf-8")
    funcion = re.search(r"(?ms)^def _lanzar_elevado\(.*?(?=^def |^class )", codigo).group(0)
    assert "ShellExecuteW" in funcion and '"runas"' in funcion and "SW_SHOWNORMAL" in funcion
    assert codigo.count("ShellExecuteW(") == 1
    # Solo una llamada, con el programa y los parámetros de ELEVADOS.
    assert re.findall(r"(?<!def )_lanzar_elevado\(([^)]*)\)", codigo) == ["ejecutable, parametros"]
    assert "programa, parametros = ELEVADOS[id_]" in codigo


def test_los_comandos_de_mantenimiento_no_borran_con_programas():
    for programa, argumentos in MANTENIMIENTO.values():
        texto = " ".join(argumentos).casefold()
        assert not re.search(r"\b(del|erase|rd|rmdir|format)\b", texto), texto
    for programa, parametros in ELEVADOS.values():
        assert not re.search(r"\b(del|erase|rd|rmdir|format)\b", parametros.casefold())


# ================================================================ C4: el registro

def test_el_registro_guarda_el_comando_y_el_resultado(tmp_path):
    registro = RegistroAcciones(tmp_path / "registro")
    acciones = _acciones(perfil="estandar", respuestas=["sí"], registro=registro)
    accion(acciones, "cache_dns")
    [entrada] = registro.entradas()
    assert entrada["accion"] == "cache_dns" and entrada["resultado"].startswith("hecho")
    assert entrada["comando"].endswith("ipconfig /flushdns")


def test_el_registro_sin_comando_si_no_se_preparo(tmp_path):
    registro = RegistroAcciones(tmp_path / "registro")
    acciones = _acciones(perfil="estandar", registro=registro)
    accion(acciones, "sfc_scannow")
    [entrada] = registro.entradas()
    assert entrada["comando"] is None and "desactivada" in entrada["resultado"]


# ================================================================ el ejecutor simulado del eval

def test_el_eval_limpia_su_temp_simulado_y_nunca_apaga(tmp_path, espias):
    from voxdesk.eval import TEMPORALES_SIMULADOS, AccionesEval
    acciones = AccionesEval(tmp_path, perfil="completo")
    temp = tmp_path.resolve() / TEMPORALES_SIMULADOS
    assert acciones._carpeta_de_temporales() == temp

    def con_si(id_, plan):
        acciones.nuevo_turno("sí", f"Plan:\n1. {plan}\n\n¿Confirmas?")
        return accion(acciones, id_)
    acciones.nuevo_turno("limpia los temporales")
    resultado = con_si("limpiar_temporales", "Limpiar los temporales")
    assert resultado.texto.startswith("hecho: borrados 4 archivos"), resultado.texto
    assert "sesion.lock" in resultado.texto  # en uso: se salta
    assert sorted(p.name for p in temp.rglob("*") if p.is_file()) == [
        "descarga-en-curso.tmp", "sesion.lock"]
    acciones.nuevo_turno("apaga el equipo")
    assert con_si("apagar", "Apagar el equipo").texto.startswith("hecho")
    acciones.nuevo_turno("bloquea la pantalla")
    assert con_si("bloquear_pantalla", "Bloquear la pantalla").texto.startswith("hecho")
    assert espias["run"] == [] and espias["startfile"] == []
    assert [s["argv"][1:] for s in acciones.simulados if s["argv"]] == [
        ["/s", "/t", "0"], ["user32.dll,LockWorkStation"]]
