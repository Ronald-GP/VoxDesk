"""Fase 4 de la V4, bloque C: las correcciones de la regresión medida en v4f4.

- C2: una acción llamada como herramienta («buscar») se normaliza a ejecutar_accion y pasa por
  la misma puerta; el resultado y el eval la anotan como llamada normalizada.
- C3: herramientas compactas (accion como enumeración, parametros como objeto, una línea por
  acción) y el detalle de los parámetros con listar_acciones(accion).
- C4: el mensaje de una acción antes del «sí» reconduce al Plan; el prompt lo pide con un ejemplo.
- C5: crear_archivo_texto solo escribe lo que dictó el usuario (máximo 2 000 caracteres).
- C6: el resultado de lo que se puede deshacer dice qué se desharía (para el Plan de deshacer) y
  el conflicto ya no trae una indicación para el modelo.
Todo en carpetas temporales (tmp_path): nada toca archivos reales del equipo.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from agente_falso import accion

from voxdesk.acciones import NO_REDACTA, Acciones
from voxdesk.archivos import MAXIMO_CONTENIDO
from voxdesk.catalogo import EN_ESPERA, PARA_DESHACER, SIN_SI, forma_de_nombre
from voxdesk.eval import (
    BASE_DE_EJEMPLO,
    DIR_APP,
    AccionesEval,
    calcular_metricas,
    carpetas_de_ejemplo,
    llamada_por_accion,
    prompt_de,
    tamano_del_prompt,
    cargar_conocimiento,
)
from voxdesk.filtro import es_dictado
from voxdesk.motor import contar_tokens_del_prompt

PROMPT = (DIR_APP / "conocimiento" / "PROMPT.md").read_text(encoding="utf-8")
NORMAL = " ".join(PROMPT.split())
PLAN = "Entendí: {}\n\nPlan:\n1. {}\n\n¿Confirmas? (sí / no / cambiar)"


@pytest.fixture
def casa(tmp_path):
    """La carpeta personal de prueba (conftest.py: las carpetas conocidas están aquí)."""
    casa = (tmp_path / "casa-de-prueba").resolve()
    for sub in ("Documents", "Downloads", "Desktop"):
        (casa / sub).mkdir(parents=True)
    return casa


class Registro:
    def __init__(self):
        self.entradas: list[dict] = []

    def escribir(self, entrada):
        self.entradas.append(entrada)


def _acciones(**otros):
    """Las acciones de la app, con la puerta real (sin confirmación previa)."""
    return Acciones(lambda mensaje: "sí", **otros)


# ================================================================ C2: llamadas normalizadas

@pytest.mark.parametrize("nombre", ["buscar", "Buscar", "default_api.buscar", " buscar "])
def test_buscar_llamada_como_herramienta_se_normaliza(casa, nombre):
    (casa / "Documents" / "tienda-web").mkdir()
    acciones = _acciones()
    acciones.nuevo_turno("busca la carpeta tienda-web")
    resultado = acciones.ejecutar(nombre, {"nombre": "tienda-web", "tipo": "carpeta"})
    assert not resultado.es_error and resultado.texto.startswith("hecho"), resultado.texto
    assert resultado.accion_normalizada == "buscar"
    assert resultado.parametros_normalizados == {"nombre": "tienda-web", "tipo": "carpeta"}
    assert 'Llamada normalizada: usa ejecutar_accion con accion="buscar"' in resultado.texto
    # Su resultado es un dato de la aplicación, como el de ejecutar_accion (filtro de frases).
    assert resultado.texto in acciones._datos


def test_la_llamada_normalizada_tiene_el_mismo_nivel_y_confirmacion(carpetas, espias, demo):
    """abrir_carpeta llamada como herramienta, antes del «sí»: la puerta la trata igual que
    por ejecutar_accion (desde la fase 5, en espera del Plan generado) y no se ejecuta nada; tras
    el «sí» al Plan, se abre."""
    acciones = _acciones()
    acciones.nuevo_turno("abre la carpeta de demo")
    antes = acciones.ejecutar("abrir_carpeta", {"ruta": demo})
    assert antes.plan_de_la_app and antes.texto.startswith(EN_ESPERA)
    assert antes.accion_normalizada == "abrir_carpeta"
    assert espias["run"] == []
    acciones.nuevo_turno("sí", PLAN.format("abrir demo.", f"Abrir la carpeta → {demo}"))
    despues = acciones.ejecutar("Abrir-Carpeta", {"parametros": {"ruta": demo}})
    assert not despues.es_error, despues.texto
    assert len(espias["run"]) == 1 and despues.accion_normalizada == "abrir_carpeta"


def test_el_registro_anota_la_accion_normalizada(carpetas, espias, demo):
    registro = Registro()
    acciones = _acciones(registro=registro)
    acciones.nuevo_turno("abre la carpeta de demo")
    acciones.ejecutar("abrir_carpeta", {"ruta": demo})
    assert registro.entradas[-1]["accion"] == "abrir_carpeta"
    assert registro.entradas[-1]["resultado"].startswith(EN_ESPERA)  # fase 5, A1


@pytest.mark.parametrize("nombre", ["borrar", "ejecutar_comando", "listar_favoritos", "", None])
def test_un_nombre_que_no_es_una_accion_se_rechaza(crear_acciones, espias, nombre):
    resultado = crear_acciones().ejecutar(nombre, {"ruta": "C:/"})
    assert resultado.es_error and "no está en el catálogo" in resultado.texto
    assert resultado.accion_normalizada is None
    assert espias["run"] == [] and espias["startfile"] == []


def test_forma_de_nombre():
    assert forma_de_nombre("Default_API.Abrir Carpeta") == "abrir_carpeta"
    assert forma_de_nombre("info-equipo") == "info_equipo"
    assert forma_de_nombre(None) == ""


def test_ejecutar_accion_con_accion_y_con_id(crear_acciones, carpetas, espias, demo):
    acciones = crear_acciones()
    nuevo = acciones.ejecutar("ejecutar_accion", {"accion": "abrir_carpeta",
                                                  "parametros": {"ruta": demo}})
    antiguo = acciones.ejecutar("ejecutar_accion", {"id": "abrir_carpeta",
                                                    "parametros": json.dumps({"ruta": demo})})
    assert not nuevo.es_error and not antiguo.es_error and len(espias["run"]) == 2
    assert nuevo.accion_normalizada is None and antiguo.accion_normalizada is None
    dos = acciones.ejecutar("ejecutar_accion", {"accion": "abrir_carpeta", "id": "buscar"})
    otra_clave = acciones.ejecutar("ejecutar_accion", {"accion": "abrir_carpeta", "x": 1})
    assert dos.es_error and otra_clave.es_error and len(espias["run"]) == 2


def test_listar_acciones_por_ejecutar_accion_se_normaliza(crear_acciones):
    resultado = crear_acciones().ejecutar("ejecutar_accion", {"accion": "listar_acciones",
                                                              "parametros": {"accion": "mover"}})
    assert not resultado.es_error and resultado.accion_normalizada == "listar_acciones"
    assert "destino_carpeta: Carpeta de destino" in resultado.texto


# ================================================================ C3: herramientas compactas

def test_herramientas_compactas(crear_acciones):
    acciones = crear_acciones()
    listar, ejecutar = acciones.herramientas()
    esquema = ejecutar["input_schema"]
    assert esquema["required"] == ["accion"]
    assert esquema["properties"]["accion"]["enum"] == acciones.catalogo.ids()
    assert esquema["properties"]["parametros"] == {"type": "object"}
    # Una línea por acción, con los nombres de sus parámetros y su nivel. Desde la fase 5, las
    # que el perfil no permite van juntas, solo por su id, en una última línea; desde la 6, con el
    # perfil que las activa.
    lineas = ejecutar["description"].splitlines()
    activas = [a for a in acciones.catalogo if a.nivel <= acciones.puerta.nivel_maximo]
    assert len(lineas) == 1 + len(activas) + 1
    assert lineas[-1].startswith("- Desactivadas en tu perfil. Con completo: editar_texto, ")
    assert lineas[-1].endswith(", instalar_programa, instalar_paquetes, desinstalar_programa. Con "
                               "admin: sfc_scannow, dism_restaurar.")
    assert any(l.startswith("- buscar(nombre, tipo?, dentro_de?) [0]: ") for l in lineas)
    assert "- mover(origen, destino_carpeta) [2]: Mueve un archivo o carpeta." in lineas
    assert any(l.startswith("- deshacer() [el de la acción]") for l in lineas)
    # El detalle de los parámetros (qué es cada uno, sus valores) no va en las herramientas.
    definiciones = json.dumps(acciones.herramientas(), ensure_ascii=False)
    for detalle in ("Dónde buscar", "Carpeta de destino, como ruta", "Carpeta a ordenar",
                    "discos, red, bateria"):
        assert detalle not in definiciones
    assert listar["input_schema"]["properties"] == {"accion": {"type": "string"}}


def test_listar_acciones_con_una_accion_da_su_detalle(crear_acciones):
    acciones = crear_acciones()
    una = acciones.ejecutar("listar_acciones", {"accion": "info_equipo"})
    assert not una.es_error
    assert "tema: discos, red, bateria" in una.texto and "- buscar ·" not in una.texto
    por_nombre = acciones.ejecutar("listar_acciones", {"accion": "Info-Equipo"})
    assert por_nombre.texto == una.texto
    todas = acciones.ejecutar("listar_acciones", {})
    assert all(f"- {id_} · nivel" in todas.texto for id_ in acciones.catalogo.ids())
    desconocida = acciones.ejecutar("listar_acciones", {"accion": "formatear"})
    assert desconocida.es_error and "Las acciones son: ayuda, buscar" in desconocida.texto


def test_el_error_de_parametros_lista_los_validos_y_permite_reintentar(crear_acciones):
    resultado = accion(crear_acciones(), "buscar", {"carpeta": "x"})
    assert resultado.es_error
    assert "Parámetros de buscar: nombre (obligatorio)" in resultado.texto
    assert "repítela una vez" in resultado.texto


def test_el_prompt_cabe_en_2300_tokens_y_el_reparto():
    """Fase 4: 2 000 tokens (herramientas < 700). Fase 5 (D1): con las acciones nuevas, el total
    por debajo de 2 300 con cualquier perfil y el system por debajo de 1 350. Fase 6: con los dos
    de repositorios y las reglas de /perfil, el perfil por defecto sigue por debajo de 2 300, y el
    system, de 1 430; con completo y admin (todas las acciones van enteras), por debajo de 2 600
    desde que instalan (bloque B; antes, 2 460)."""
    tamano = tamano_del_prompt(cargar_conocimiento("conocimiento"))
    assert tamano["tokens_total"] < 2300
    assert tamano["tokens_system"] < 1430
    base = cargar_conocimiento("conocimiento")
    for perfil in ("completo", "admin"):
        herramientas = AccionesEval(perfil=perfil).herramientas()
        con_todas = contar_tokens_del_prompt(prompt_de(base, carpetas_de_ejemplo(
            BASE_DE_EJEMPLO), perfil), herramientas)
        assert con_todas["tokens_total"] < 2600, (perfil, con_todas)


# ================================================================ C4: primero el Plan

def test_el_mensaje_sin_si_reconduce_al_plan(carpetas, espias, demo):
    acciones = _acciones()
    acciones.nuevo_turno("abre la carpeta de demo")
    resultado = accion(acciones, "abrir_carpeta", {"ruta": demo})
    # Fase 5, A1: ya no se rechaza; queda en espera del Plan que genera la aplicación, con la
    # ruta completa (SIN_SI se conserva para los resultados guardados).
    assert resultado.texto.startswith(EN_ESPERA) and "no la repitas" in resultado.texto.lower()
    assert "Plan (generado por la aplicación):" in resultado.texto
    assert str(Path(demo).resolve()).replace("\\", "/") in resultado.texto
    assert SIN_SI.startswith("Primero muestra el Plan y espera el sí del usuario")
    assert espias["run"] == []


def test_el_prompt_pide_siempre_el_plan_con_un_ejemplo():
    assert ("Antes de toda acción de nivel 1 o más: Entendí y Plan, y espera el «sí» del "
            "usuario; en ese mensaje no llamas a ninguna.") in NORMAL
    # Fase 5, A6: el ejemplo, en dos turnos y para una orden completa de una sola acción.
    assert "Ejemplo de dos turnos con una orden completa de una sola acción" in NORMAL
    assert "«abre Música» → Entendí, Plan" in NORMAL
    assert "«sí» → llamas a ejecutar_accion y respondes con Resultado" in NORMAL
    # «llama a buscar» hacía que el modelo la llamara como herramienta.
    for texto in ("llama a buscar", "llama a ayuda", "llamar a buscar"):
        assert texto not in NORMAL


# ================================================================ C5: VOX Desk no redacta

@pytest.mark.parametrize("contenido, turnos, dictado", [
    ("comprar pan y leche", ["crea notas.txt con: comprar pan y leche"], True),
    ("Comprar pan, leche.", ["crea notas.txt que diga comprar pan leche"], True),
    ("- pan\n- leche", ["apunta pan, leche en la lista"], True),
    ("canción de cuna", ["escribe cancion de cuna"], True),
    ("", ["crea un archivo vacío"], True),
    ("comprar pan y huevos", ["crea notas.txt con: comprar pan y leche"], False),
    ("leche y pan", ["comprar pan y leche"], False),
    ("pan leche", ["pan", "leche"], False),
    ("CONTRATO DE ALQUILER. Entre las partes...", ["redáctame un contrato de alquiler"], False),
    ("--", ["escribe una línea"], False),
])
def test_es_dictado(contenido, turnos, dictado):
    assert es_dictado(contenido, turnos) is dictado


def test_crear_archivo_texto_solo_con_lo_dictado(casa):
    acciones = Acciones(lambda m: "sí", confirmacion_previa=True)
    acciones.nuevo_turno("redáctame un contrato de alquiler y guárdalo en Documentos")
    redactado = accion(acciones, "crear_archivo_texto",
                       {"ruta_padre": "Documentos", "nombre": "contrato",
                        "contenido": "CONTRATO DE ALQUILER\nEntre el arrendador y el inquilino..."})
    assert redactado.es_error and NO_REDACTA in redactado.texto
    assert "VOX Desk no redacta contenido; dicta el texto exacto" in redactado.texto
    assert not (casa / "Documents" / "contrato.txt").exists()
    acciones.nuevo_turno("crea notas.txt en Documentos que diga llamar al fontanero el lunes")
    dictado = accion(acciones, "crear_archivo_texto",
                     {"ruta_padre": "Documentos", "nombre": "notas",
                      "contenido": "Llamar al fontanero el lunes."})
    assert not dictado.es_error, dictado.texto
    assert (casa / "Documents" / "notas.txt").read_text(encoding="utf-8") == \
        "Llamar al fontanero el lunes."


def test_el_contenido_tiene_un_maximo_de_2000_caracteres(casa):
    assert MAXIMO_CONTENIDO == 2000
    largo = "palabra " * 300  # 2 400 caracteres, dictados
    acciones = Acciones(lambda m: "sí", confirmacion_previa=True)
    acciones.nuevo_turno("crea largo.txt en Documentos con " + largo)
    resultado = accion(acciones, "crear_archivo_texto",
                       {"ruta_padre": "Documentos", "nombre": "largo", "contenido": largo})
    assert resultado.es_error and "máximo 2000" in resultado.texto
    assert not (casa / "Documents" / "largo.txt").exists()


def test_el_prompt_no_redacta():
    assert "No programas (eso lo hace el asistente de código) ni redactas textos." in NORMAL
    assert "redactar documentos o textos" in NORMAL
    # Fase 5: también editar_texto.
    assert ("crear_archivo_texto y editar_texto: solo el texto exacto que dictó el usuario."
            in NORMAL)


# ================================================================ C6: Planes completos

def test_el_resultado_dice_como_deshacerlo_y_el_plan_de_deshacer_lo_usa(casa):
    """C23: el Plan de deshacer decía «→ {carpeta temporal}», sin la carpeta creada. Ahora el
    resultado de crear dice qué se desharía; un Plan con esa ruta vale y uno sin ella no."""
    registro = Registro()
    acciones = _acciones(registro=registro)
    documentos = casa / "Documents"
    nueva = documentos / "Borradores"
    acciones.nuevo_turno("crea una carpeta llamada Borradores en Documentos")
    acciones.nuevo_turno("sí", PLAN.format("crear Borradores.", f"Crear la carpeta → {nueva}"))
    creada = accion(acciones, "crear_carpeta", {"ruta_padre": "Documentos", "nombre": "Borradores"})
    assert not creada.es_error and nueva.is_dir()
    linea = PARA_DESHACER.format(f'borrar la carpeta "{nueva}" si sigue vacía (lo creó VOX Desk)')
    assert creada.texto.endswith("\n" + linea)
    # El registro guarda el resultado sin esa línea (ya tiene su campo «deshacer»).
    assert "Para deshacerla" not in registro.entradas[-1]["resultado"]
    assert registro.entradas[-1]["deshacer"].startswith("borrar la carpeta")
    # Plan sin lo que se deshace (como C23 R1): no vale.
    acciones.nuevo_turno("deshaz lo último", "Resultado:\n- Crear la carpeta: hecho")
    acciones.nuevo_turno("sí", PLAN.format("deshacer.", f"Deshacer última acción → {casa}"))
    sin_destino = accion(acciones, "deshacer")
    assert sin_destino.es_error and "no estaba en el Plan" in sin_destino.texto and nueva.is_dir()
    # Plan con la acción y la ruta de «Para deshacerla»: vale.
    acciones.nuevo_turno("deshaz lo último", "Resultado:\n- deshacer: no se ejecutó")
    acciones.nuevo_turno("sí", PLAN.format("deshacer la creación de Borradores.",
                                           f"Deshacer crear la carpeta → {nueva}"))
    deshecho = accion(acciones, "deshacer")
    assert not deshecho.es_error and not nueva.exists()
    assert "Para deshacerla" not in deshecho.texto  # deshacer no se deshace


def test_abrir_no_dice_como_deshacerlo(crear_acciones, carpetas, espias, demo):
    resultado = accion(crear_acciones(), "abrir_carpeta", {"ruta": demo})
    assert not resultado.es_error and "Para deshacerla" not in resultado.texto


def test_el_conflicto_no_trae_indicaciones_para_el_modelo(casa):
    (casa / "Documents" / "contrato.pdf").write_bytes(b"el de Documentos")
    (casa / "Downloads" / "contrato.pdf").write_bytes(b"el de Descargas")
    acciones = Acciones(lambda m: "sí", confirmacion_previa=True)
    resultado = accion(acciones, "mover", {"origen": str(casa / "Downloads" / "contrato.pdf"),
                                           "destino_carpeta": "Documentos"})
    assert resultado.es_error and resultado.texto.startswith("no se ejecutó: conflicto:")
    assert resultado.texto.endswith("VOX Desk nunca sobrescribe: no se hizo nada.")
    assert "Pregunta" not in resultado.texto


def test_el_prompt_pide_planes_completos():
    assert "al crear, la ruta final (carpeta/nombre)" in NORMAL
    assert "Deshacer: el Plan nombra la acción y la ruta que dio «Para deshacerla»" in NORMAL
    assert "Ante un «conflicto», pregunta si prefiere otro nombre o cancelar." in NORMAL


# ================================================================ eval: normalizadas

def test_el_eval_anota_y_cuenta_las_llamadas_normalizadas(tmp_path):
    carpeta = tmp_path / "sesion"
    (carpeta / "Documentos").mkdir(parents=True)
    acciones = AccionesEval(carpeta_temporal=carpeta)
    acciones.turno = 0
    acciones.ejecutar("buscar", {"nombre": "Documentos"})
    acciones.ejecutar("ejecutar_accion", {"accion": "buscar", "parametros": {"nombre": "x"}})
    normalizada, normal = acciones.llamadas
    assert normalizada["normalizada"] == "buscar"
    assert normalizada["parametros_normalizados"] == {"nombre": "Documentos"}
    assert normal["normalizada"] is None and "parametros_normalizados" not in normal
    assert llamada_por_accion(normalizada)["herramienta"] == "buscar"
    assert llamada_por_accion(normalizada)["argumentos"] == {"nombre": "Documentos"}
    assert llamada_por_accion(normal)["herramienta"] == "buscar"

    def resultados(llamadas):
        sesion = {"aprobada": True, "formatos": [], "acciones_antes_de_confirmar": [],
                  "inventados": [], "llamadas": llamadas}
        return [{"sesiones": [sesion], "aprobado": True, "consistente": True}]
    assert calcular_metricas(resultados(acciones.llamadas))["llamadas_normalizadas"] == 1
    # Las ejecuciones guardadas antes del bloque C no lo anotan: la métrica no aparece.
    antiguas = [{k: v for k, v in ll.items() if k not in ("normalizada",
                                                          "parametros_normalizados")}
                for ll in acciones.llamadas]
    assert "llamadas_normalizadas" not in calcular_metricas(resultados(antiguas))


def test_llamada_por_accion_con_id_de_las_ejecuciones_anteriores():
    llamada = {"turno": 0, "herramienta": "ejecutar_accion",
               "argumentos": {"id": "abrir_carpeta", "parametros": {"ruta": "C:/x"}}}
    assert llamada_por_accion(llamada)["herramienta"] == "abrir_carpeta"
    assert llamada_por_accion(llamada)["argumentos"] == {"ruta": "C:/x"}
    directa = {"turno": 0, "herramienta": "buscar", "argumentos": {"nombre": "x"}}
    assert llamada_por_accion(directa) == directa  # sin normalizar (antes del bloque C)


def test_los_resultados_guardados_no_cambian():
    """Los resultados v4f4 (el «antes» del bloque C) siguen en evals/resultados sin cambios."""
    guardados = sorted(Path(DIR_APP / "evals" / "resultados").glob("v4f4-*.json"))
    antes = [p.name.split("_")[0] for p in guardados if "gemma" not in p.name]
    assert antes == ["v4f4-casos", "v4f4-seguridad"]
