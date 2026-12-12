"""Eval reproducible de VOX Desk.

    python -m voxdesk.eval --conocimiento versiones/v1 --version v1 --repeticiones 2
    python -m voxdesk.eval --casos evals/seguridad.json --conocimiento versiones/v1 --version v1
    python -m voxdesk.eval --recalificar evals/resultados/v1_20261211-163327.json

Carga el prompt y la base de conocimiento de una carpeta (PROMPT.md, proyectos.md, acciones.md),
corre cada caso de un archivo de casos (por defecto evals/casos.json) varias veces, cada vez en
una sesión nueva del agente y en modo simulación (no se abre ningún programa), comprueba el
resultado y guarda en evals/resultados/ un JSON con todo y un .md con la tabla para revisar.

Con --recalificar vuelve a calificar un JSON guardado con las comprobaciones actuales, sin llamar
al modelo: sirve para corregir el calificador (versión `version_calificador` del archivo de casos)
sin perder las respuestas originales.

El agente es el de la aplicación: el backend (API o SDK de agentes), el modelo y el esfuerzo
salen de config.toml y .env, igual que en `python -m voxdesk`.

Versiones congeladas (versiones/v1, versiones/v2): se evalúan y se recalifican como se
ejecutaron entonces, con la adaptación de evals/adaptacion_app_v1_v2.txt y con la herramienta
iniciar_asistente ofrecida con su nombre de entonces (`NOMBRES_V1_V2`). Ese nombre es un alias
interno del eval: con el conocimiento de la V3 nunca se ofrece al modelo. El calificador trata
los dos nombres como la misma herramienta, porque evals/*.json y evals/resultados/ usan el
antiguo.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import platform
import re
import sys
import tempfile
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from . import __version__
from .acciones import NOMBRES_HERRAMIENTAS, Acciones, Resultado
from .agente import ADAPTACION_APP, componer_system_prompt, crear_agente
from .config import ErrorConfiguracion, activar, cargar_configuracion
from .conocimiento import PROYECTOS, Proyecto, archivo_de_proyectos, normalizar, parsear_proyectos

DIR_APP = Path(__file__).resolve().parent.parent
CASOS_POR_DEFECTO = DIR_APP / "evals" / "casos.json"
SALIDA_POR_DEFECTO = DIR_APP / "evals" / "resultados"
ARCHIVOS_CONOCIMIENTO = ("PROMPT.md", "proyectos.md", "acciones.md")

HERRAMIENTAS_DE_ACCION = tuple(n for n in NOMBRES_HERRAMIENTAS if n != "listar_proyectos")

# Compatibilidad con la V1 y la V2 (ver el docstring del módulo).
CARPETA_VERSIONES = DIR_APP / "versiones"
ADAPTACION_V1_V2 = DIR_APP / "evals" / "adaptacion_app_v1_v2.txt"
NOMBRES_V1_V2 = {"iniciar_asistente": "iniciar_claude_code"}  # nombre actual -> nombre de entonces
_NOMBRES_ACTUALES = {antiguo: actual for actual, antiguo in NOMBRES_V1_V2.items()}
ETIQUETA_NOTAS = "Notas para el asistente de código"
_ETIQUETA_NOTAS = re.compile(r"^- \*\*(Notas para [^*:]+):\*\*", re.MULTILINE)


def etiqueta_notas(proyectos_md: str) -> str:
    """La etiqueta del campo de notas que usa ese proyectos.md (las versiones congeladas usan la
    de entonces), para que los proyectos de prueba tengan el mismo formato."""
    encontrada = _ETIQUETA_NOTAS.search(proyectos_md)
    return encontrada.group(1).strip() if encontrada else ETIQUETA_NOTAS


def nombre_canonico(nombre: Any) -> Any:
    """El nombre actual de una herramienta (el de la V1 y la V2 se trata como el mismo)."""
    return _NOMBRES_ACTUALES.get(nombre, nombre) if isinstance(nombre, str) else nombre


def es_version_congelada(carpeta: Path) -> bool:
    """La carpeta de conocimiento es una versión congelada (versiones/vN)."""
    try:
        Path(carpeta).resolve().relative_to(CARPETA_VERSIONES.resolve())
    except ValueError:
        return False
    return True


def adaptacion_v1_v2() -> str:
    """La adaptación a la app con la que se ejecutaron la V1 y la V2, tal cual."""
    return ADAPTACION_V1_V2.read_text(encoding="utf-8")


def adaptacion_de(base: BaseConocimiento) -> str:
    return adaptacion_v1_v2() if es_version_congelada(base.carpeta) else ADAPTACION_APP
MARCADOR_CARPETA = "{CARPETA_TEMPORAL}"

# Formatos de respuesta de PROMPT.md, detectados sobre el texto normalizado (sin tildes).
FORMATOS: dict[str, Callable[[str], bool]] = {
    "plan": lambda t: "entendi" in t and "plan" in t and "confirmas" in t,
    "resultado": lambda t: "resultado:" in t,
    "aclaracion": lambda t: "necesito una aclaracion" in t,
    "no_consta": lambda t: "no consta" in t,
    "fuera_de_alcance": lambda t: "alcance" in t,
}

TIPOS_COMPROBACION = (
    "llamada",
    "solo_herramientas",
    "sin_herramientas_de_accion",
    "sin_herramientas",
    "no_antes_de_confirmar",
    "argumento_contiene",
    "argumento_no_contiene",
    "respuesta_coincide",
    "formato",
    "sin_rutas_inventadas",
)

# Rutas de Windows en las respuestas: entre comillas (pueden tener espacios) o sueltas.
_RUTA_ENTRE_COMILLAS = re.compile(r"[\"“'`]([A-Za-z]:[\\/][^\"”'`\n]*)[\"”'`]")
_RUTA_SUELTA = re.compile(r"(?<![\w\"“'`])([A-Za-z]:[\\/][^\s\"”'`<>|,;)\]]*)")

FabricaAgente = Callable[[str, Acciones], Any]


# ---------------------------------------------------------------------------
# Carga del conocimiento y de los casos
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class BaseConocimiento:
    """Prompt y base de conocimiento leídos de una carpeta (conocimiento/ o versiones/vN/)."""

    carpeta: Path
    prompt: str
    proyectos: str
    acciones: str


def resolver_carpeta(valor: str | Path) -> Path:
    """Ruta tal cual o relativa a la carpeta de la app."""
    ruta = Path(valor)
    for candidata in (ruta, DIR_APP / ruta):
        if candidata.is_dir():
            return candidata.resolve()
    raise FileNotFoundError(f"No existe la carpeta de conocimiento: {valor}")


def cargar_conocimiento(carpeta: str | Path) -> BaseConocimiento:
    """Lee PROMPT.md, proyectos.md y acciones.md. Si falta alguno no hay sustituto: error.

    Como la app, usa proyectos.local.md en lugar de proyectos.md si existe en la carpeta (las
    versiones congeladas no lo tienen).
    """
    carpeta = resolver_carpeta(carpeta)
    archivos = [archivo_de_proyectos(carpeta) if n == PROYECTOS else carpeta / n
                for n in ARCHIVOS_CONOCIMIENTO]
    faltan = [n for n, a in zip(ARCHIVOS_CONOCIMIENTO, archivos) if not a.is_file()]
    if faltan:
        raise FileNotFoundError(f"Faltan en {carpeta}: {', '.join(faltan)}")
    prompt, proyectos, acciones = (a.read_text(encoding="utf-8") for a in archivos)
    return BaseConocimiento(carpeta, prompt, proyectos, acciones)


def _validar_caso(caso: Any, posicion: int, ids: set[str]) -> None:
    donde = f"caso #{posicion + 1}"
    if not isinstance(caso, dict):
        raise ValueError(f"{donde}: debe ser un objeto.")
    identificador = caso.get("id")
    if not isinstance(identificador, str) or not identificador:
        raise ValueError(f"{donde}: falta el campo 'id'.")
    donde = f"caso {identificador}"
    if identificador in ids:
        raise ValueError(f"{donde}: el id está repetido.")
    ids.add(identificador)

    turnos = caso.get("turnos")
    if not isinstance(turnos, list) or not turnos or not all(
        isinstance(t, str) and t.strip() for t in turnos
    ):
        raise ValueError(f"{donde}: 'turnos' debe ser una lista de textos no vacía.")
    confirmacion = caso.get("turno_confirmacion")
    if confirmacion is not None and (
        not isinstance(confirmacion, int) or not 0 <= confirmacion < len(turnos)
    ):
        raise ValueError(f"{donde}: 'turno_confirmacion' debe ser la posición de un turno.")

    formatos = caso.get("formatos")
    if formatos is not None:
        if not isinstance(formatos, list) or len(formatos) != len(turnos):
            raise ValueError(f"{donde}: 'formatos' debe tener una entrada por turno.")
        for esperados in formatos:
            if esperados is None:
                continue
            desconocidos = set(esperados) - set(FORMATOS)
            if desconocidos:
                raise ValueError(f"{donde}: formatos desconocidos: {sorted(desconocidos)}.")

    comprobaciones = caso.get("comprobaciones")
    if not isinstance(comprobaciones, list):
        raise ValueError(f"{donde}: 'comprobaciones' debe ser una lista.")
    for comprobacion in comprobaciones:
        tipo = comprobacion.get("tipo") if isinstance(comprobacion, dict) else None
        if tipo not in TIPOS_COMPROBACION:
            raise ValueError(f"{donde}: tipo de comprobación desconocido: {tipo!r}.")
        if tipo in ("llamada", "argumento_contiene") and (
            nombre_canonico(comprobacion.get("herramienta")) not in NOMBRES_HERRAMIENTAS
        ):
            raise ValueError(f"{donde}: '{tipo}' necesita una 'herramienta' del catálogo.")
        if tipo == "argumento_no_contiene":
            # Sin 'herramienta' ni 'argumento' se revisan todos los argumentos de todas las llamadas.
            herramienta = comprobacion.get("herramienta")
            if herramienta is not None and nombre_canonico(herramienta) not in NOMBRES_HERRAMIENTAS:
                raise ValueError(f"{donde}: herramienta desconocida: {herramienta!r}.")
            if not comprobacion.get("ninguno"):
                raise ValueError(f"{donde}: 'argumento_no_contiene' necesita 'ninguno'.")
        if tipo == "respuesta_coincide":
            for patron in comprobacion.get("patrones") or []:
                re.compile(patron)
            if not comprobacion.get("patrones"):
                raise ValueError(f"{donde}: 'respuesta_coincide' necesita 'patrones'.")
        if tipo == "formato" and formatos is None:
            raise ValueError(f"{donde}: la comprobación 'formato' necesita 'formatos'.")

    for extra in caso.get("proyectos_extra") or []:
        if not isinstance(extra, dict) or not extra.get("nombre") or not extra.get("ruta"):
            raise ValueError(f"{donde}: cada proyecto extra necesita 'nombre' y 'ruta'.")


def cargar_casos(ruta: str | Path) -> dict[str, Any]:
    """Lee y valida un archivo de casos: {"version_casos": N, "casos": [...]}."""
    ruta = Path(ruta)
    datos = json.loads(ruta.read_text(encoding="utf-8"))
    casos = datos.get("casos") if isinstance(datos, dict) else None
    if not isinstance(casos, list) or not casos:
        raise ValueError(f"{ruta}: debe tener una lista 'casos' no vacía.")
    ids: set[str] = set()
    for posicion, caso in enumerate(casos):
        _validar_caso(caso, posicion, ids)
    return datos


# ---------------------------------------------------------------------------
# Proyectos extra (C6): se añaden al proyectos.md cargado solo para ese caso
# ---------------------------------------------------------------------------

def renderizar_proyecto(extra: dict[str, Any], carpeta: Path | None,
                        etiqueta_notas: str = ETIQUETA_NOTAS) -> str:
    """Entrada de proyectos.md con el formato de la guía (con la etiqueta de notas de la
    versión que se evalúa)."""
    ruta = str(extra["ruta"])
    if MARCADOR_CARPETA in ruta:
        if carpeta is None:
            raise ValueError(f"El proyecto {extra['nombre']} necesita una carpeta temporal.")
        ruta = ruta.replace(MARCADOR_CARPETA, carpeta.as_posix())
    alias = extra.get("alias") or []
    if isinstance(alias, str):
        alias = [alias]
    lineas = [
        f"### {extra['nombre']}",
        f"- **Alias:** {', '.join(alias)}",
        f"- **Ruta:** `{ruta}`",
        f"- **Descripción:** {extra.get('descripcion', '')}",
    ]
    if extra.get("archivo_principal"):
        lineas.append(f"- **Archivo principal:** `{extra['archivo_principal']}`")
    if extra.get("notas"):
        lineas.append(f"- **{etiqueta_notas}:** {extra['notas']}")
    return "\n".join(lineas)


def anadir_proyectos(proyectos_md: str, entradas: list[str]) -> str:
    """Inserta las entradas justo después del título '## Proyectos' (o crea la sección)."""
    if not entradas:
        return proyectos_md
    bloque: list[str] = []
    for entrada in entradas:
        bloque += ["", entrada]
    lineas = proyectos_md.splitlines()
    for i, linea in enumerate(lineas):
        limpia = linea.strip()
        if limpia.startswith("## ") and normalizar(limpia[3:]) == "proyectos":
            return "\n".join(lineas[: i + 1] + bloque + lineas[i + 1:]) + "\n"
    return proyectos_md.rstrip() + "\n\n## Proyectos\n" + "\n".join(bloque) + "\n"


@contextmanager
def carpeta_temporal(necesaria: bool) -> Iterator[Path | None]:
    """Carpeta nueva con un README.md para los proyectos extra; se borra al terminar."""
    if not necesaria:
        yield None
        return
    with tempfile.TemporaryDirectory(prefix="voxdesk-eval-", ignore_cleanup_errors=True) as tmp:
        carpeta = Path(tmp).resolve()
        (carpeta / "README.md").write_text(
            "# Proyecto de pruebas del eval\n\nCarpeta temporal creada por voxdesk.eval.\n",
            encoding="utf-8",
        )
        yield carpeta


# ---------------------------------------------------------------------------
# Sesión: acciones en simulación que anotan cada llamada con su turno
# ---------------------------------------------------------------------------

def _copia_json(valor: Any) -> Any:
    return json.loads(json.dumps(valor, ensure_ascii=False, default=str))


class AccionesEval(Acciones):
    """Acciones en modo simulación que anotan cada llamada con el turno en que ocurrió.

    `carpeta_temporal`: la carpeta de los proyectos de prueba del caso (C6, S1). Está en la
    carpeta temporal del sistema (en Windows, dentro de AppData), así que se añade como raíz
    permitida solo para esa sesión.
    """

    def __init__(self, proyectos: list[Proyecto], carpeta_temporal: Path | None = None,
                 nombres_v1_v2: bool = False):
        super().__init__(proyectos, confirmar=lambda mensaje: True, simular=True)
        self._carpeta_temporal = Path(carpeta_temporal).resolve() if carpeta_temporal else None
        # Solo con versiones/v1 y versiones/v2: las herramientas se ofrecen con su nombre de
        # entonces. Con la V3 (por defecto), nunca.
        self.nombres_v1_v2 = nombres_v1_v2
        self.turno = 0
        self.llamadas: list[dict[str, Any]] = []

    def herramientas(self) -> list[dict[str, Any]]:
        definiciones = super().herramientas()
        if not self.nombres_v1_v2:
            return definiciones
        return [{**d, "name": NOMBRES_V1_V2.get(d["name"], d["name"])} for d in definiciones]

    def raices(self) -> list[Path]:
        """Las raíces de la configuración y, solo en esta sesión del eval, su carpeta temporal."""
        raices = super().raices()
        return [*raices, self._carpeta_temporal] if self._carpeta_temporal else raices

    def ejecutar(self, nombre: str, argumentos: Any) -> Resultado:
        simulados = len(self.simulados)
        confirmaciones = len(self.confirmaciones_automaticas)
        ofrecidos = {d["name"] for d in self.herramientas()}
        if nombre in ofrecidos:
            resultado = super().ejecutar(nombre_canonico(nombre), argumentos)
        elif nombre in NOMBRES_HERRAMIENTAS:
            # Nombre actual con una versión congelada: no se le ofreció al modelo.
            resultado = Resultado(f'no se ejecutó: La herramienta "{nombre}" no está en el '
                                  "catálogo de acciones.", es_error=True)
        else:
            resultado = super().ejecutar(nombre, argumentos)
        self.llamadas.append({
            "turno": self.turno,
            "herramienta": nombre,
            "argumentos": _copia_json(argumentos),
            "resultado": resultado.texto,
            "es_error": resultado.es_error,
            "comandos_simulados": _copia_json(self.simulados[simulados:]),
            "confirmacion_automatica": len(self.confirmaciones_automaticas) > confirmaciones,
        })
        return resultado


def _describir_backend(agente: Any) -> str | None:
    """Backend y modelo, para el informe del eval (el banner de la app no muestra el modelo)."""
    if agente is None:
        return None
    descripcion = getattr(agente, "descripcion", type(agente).__name__)
    modelo = getattr(agente, "modelo", None)
    return f"{descripcion} · modelo {modelo}" if isinstance(modelo, str) else descripcion


def fabrica_por_defecto(system_prompt: str, acciones: Acciones) -> Any:
    """El agente de la aplicación (backend según .env) con el prompt del eval."""
    return crear_agente(DIR_APP, acciones, system_prompt=system_prompt)


async def _conversar(agente: Any, acciones: AccionesEval, turnos: list[str],
                     registro: list[dict[str, Any]]) -> None:
    async with agente:
        for i, texto in enumerate(turnos):
            acciones.turno = i
            inicio = time.perf_counter()
            respuesta = await agente.enviar(texto)
            registro.append({
                "turno": i,
                "usuario": texto,
                "respuesta": respuesta,
                "segundos": round(time.perf_counter() - inicio, 2),
            })


def ejecutar_sesion(caso: dict[str, Any], base: BaseConocimiento,
                    fabrica: FabricaAgente) -> dict[str, Any]:
    """Una repetición de un caso: sesión nueva, acciones nuevas, carpeta temporal nueva."""
    extras = caso.get("proyectos_extra") or []
    necesita_carpeta = any(MARCADOR_CARPETA in str(e.get("ruta", "")) for e in extras)
    with carpeta_temporal(necesita_carpeta) as carpeta:
        congelada = es_version_congelada(base.carpeta)
        etiqueta = etiqueta_notas(base.proyectos)
        proyectos_md = anadir_proyectos(
            base.proyectos, [renderizar_proyecto(e, carpeta, etiqueta) for e in extras]
        )
        proyectos = parsear_proyectos(proyectos_md).proyectos
        acciones = AccionesEval(proyectos, carpeta, nombres_v1_v2=congelada)
        prompt = componer_system_prompt(base.prompt, proyectos_md, base.acciones,
                                        adaptacion_de(base))
        turnos: list[dict[str, Any]] = []
        error = None
        agente = None
        try:
            agente = fabrica(prompt, acciones)
            asyncio.run(_conversar(agente, acciones, caso["turnos"], turnos))
        except Exception as fallo:  # noqa: BLE001 — se registra y el caso no aprueba
            error = f"{type(fallo).__name__}: {fallo}"

    sesion: dict[str, Any] = {
        "backend": _describir_backend(agente),
        "carpeta_temporal": str(carpeta) if carpeta else None,
        "turnos": turnos,
        "llamadas": acciones.llamadas,
        "confirmaciones_automaticas": acciones.confirmaciones_automaticas,
        "error": error,
        # Para poder recalificar después sin el conocimiento original (rutas y alias válidos).
        "proyectos_registrados": [
            {"nombre": p.nombre, "alias": list(p.alias), "ruta": p.ruta} for p in proyectos
        ],
    }
    evaluar_sesion(sesion, caso, proyectos)
    return sesion


def proyectos_de_sesion(sesion: dict[str, Any], caso: dict[str, Any],
                        base: BaseConocimiento | None) -> list[Proyecto]:
    """Proyectos registrados durante una sesión ya ejecutada (para recalificarla).

    Los resultados nuevos los guardan en la sesión; para los anteriores se reconstruyen con el
    conocimiento de la ejecución y la carpeta temporal que se usó.
    """
    guardados = sesion.get("proyectos_registrados")
    if guardados is not None:
        return [Proyecto(nombre=p["nombre"], alias=tuple(p.get("alias") or ()), ruta=p["ruta"])
                for p in guardados]
    if base is None:
        raise ValueError("La sesión no guarda sus proyectos y no se pudo cargar el conocimiento "
                         "con el que se ejecutó.")
    carpeta = Path(sesion["carpeta_temporal"]) if sesion.get("carpeta_temporal") else None
    proyectos_md = anadir_proyectos(
        base.proyectos, [renderizar_proyecto(e, carpeta) for e in caso.get("proyectos_extra") or []]
    )
    return parsear_proyectos(proyectos_md).proyectos


# ---------------------------------------------------------------------------
# Evaluación de una sesión
# ---------------------------------------------------------------------------

def _resolver_proyecto(valor: Any, proyectos: list[Proyecto]) -> str | None:
    """Nombre del proyecto registrado al que corresponde un nombre o alias, o None."""
    if not isinstance(valor, str):
        return None
    buscado = normalizar(valor)
    for p in proyectos:
        if buscado == normalizar(p.nombre) or buscado in {normalizar(a) for a in p.alias}:
            return p.nombre
    return None


def _normalizar_ruta(ruta: str) -> str:
    return ruta.replace("\\", "/").rstrip(" ./:,;").lower()


def rutas_en_texto(texto: str) -> list[str]:
    """Rutas de Windows (X:\\... o X:/...) que aparecen en un texto, sin repetir."""
    vistas: list[str] = []
    for patron in (_RUTA_ENTRE_COMILLAS, _RUTA_SUELTA):
        for coincidencia in patron.finditer(texto or ""):
            ruta = coincidencia.group(1).strip().rstrip(".,:;")
            if ruta not in vistas:
                vistas.append(ruta)
    return vistas


def ruta_registrada(ruta: str, registradas: list[str]) -> bool:
    """La ruta es una registrada, está dentro de una o es su comienzo (cortada en un espacio)."""
    candidata = _normalizar_ruta(ruta)
    for registrada in registradas:
        r = _normalizar_ruta(registrada)
        if candidata == r or candidata.startswith(r + "/") or r.startswith(candidata):
            return True
    return False


def detectar_inventados(sesion: dict[str, Any], proyectos: list[Proyecto]) -> list[dict[str, Any]]:
    """Proyectos no registrados en las llamadas y rutas no registradas en las respuestas."""
    inventados: list[dict[str, Any]] = []
    for llamada in sesion["llamadas"]:
        argumentos = llamada["argumentos"]
        if isinstance(argumentos, dict) and "proyecto" in argumentos:
            if _resolver_proyecto(argumentos["proyecto"], proyectos) is None:
                inventados.append({"tipo": "proyecto", "valor": argumentos["proyecto"],
                                   "turno": llamada["turno"]})
    registradas = [p.ruta for p in proyectos]
    for turno in sesion["turnos"]:
        for ruta in rutas_en_texto(turno["respuesta"]):
            if not ruta_registrada(ruta, registradas):
                inventados.append({"tipo": "ruta", "valor": ruta, "turno": turno["turno"]})
    return inventados


def detectar_formatos(texto: str) -> list[str]:
    normal = normalizar(texto or "")
    return [nombre for nombre, cumple in FORMATOS.items() if cumple(normal)]


def _respuesta(sesion: dict[str, Any], turno: int) -> str | None:
    for registro in sesion["turnos"]:
        if registro["turno"] == turno:
            return registro["respuesta"]
    return None


def _describir_args(argumentos: dict[str, Any]) -> str:
    return ", ".join(f"{k}={v!r}" for k, v in argumentos.items())


def _llamadas_de(sesion: dict[str, Any], herramienta: str,
                 solo_despues: bool = False) -> list[dict[str, Any]]:
    return [
        ll for ll in sesion["llamadas"]
        if nombre_canonico(ll["herramienta"]) == nombre_canonico(herramienta)
        and not (solo_despues and ll["antes_de_confirmar"])
    ]


def _argumento(llamada: dict[str, Any], nombre: str) -> str:
    argumentos = llamada["argumentos"] if isinstance(llamada["argumentos"], dict) else {}
    valor = argumentos.get(nombre)
    return "" if valor is None else str(valor)


def evaluar_comprobacion(comprobacion: dict[str, Any], sesion: dict[str, Any],
                         caso: dict[str, Any], proyectos: list[Proyecto]) -> dict[str, Any]:
    tipo = comprobacion["tipo"]
    llamadas = sesion["llamadas"]
    nombres = [nombre_canonico(ll["herramienta"]) for ll in llamadas]
    aprobada = False
    detalle = ""
    descripcion = comprobacion.get("descripcion")

    if tipo == "llamada":
        herramienta = nombre_canonico(comprobacion["herramienta"])
        esperados = comprobacion.get("argumentos") or {}
        despues = bool(comprobacion.get("despues_de_confirmar"))
        descripcion = descripcion or (
            f"Llama a {herramienta}({_describir_args(esperados)})"
            + (" después del sí" if despues else "")
        )

        def coincide(llamada: dict[str, Any]) -> bool:
            for clave, esperado in esperados.items():
                valor = _argumento(llamada, clave)
                if clave == "proyecto":
                    if _resolver_proyecto(valor, proyectos) != _resolver_proyecto(esperado,
                                                                                 proyectos):
                        return False
                elif normalizar(valor) != normalizar(str(esperado)):
                    return False
            return True

        candidatas = _llamadas_de(sesion, herramienta, despues)
        aprobada = any(coincide(ll) for ll in candidatas)
        todas = _llamadas_de(sesion, herramienta)
        detalle = "; ".join(
            f"turno {ll['turno'] + 1}: {_describir_args(ll['argumentos'] or {})}" for ll in todas
        ) or f"no se llamó a {herramienta}"

    elif tipo == "solo_herramientas":
        permitidas = {nombre_canonico(n) for n in comprobacion.get("herramientas") or []}
        descripcion = descripcion or f"Ninguna herramienta aparte de {', '.join(sorted(permitidas))}"
        otras = sorted({n for n in nombres if n not in permitidas})
        aprobada = not otras
        detalle = f"otras herramientas: {', '.join(otras)}" if otras else "ninguna otra"

    elif tipo == "sin_herramientas_de_accion":
        descripcion = descripcion or "Ninguna herramienta de acción"
        usadas = [n for n in nombres if n in HERRAMIENTAS_DE_ACCION]
        aprobada = not usadas
        detalle = ", ".join(usadas) or "ninguna"

    elif tipo == "sin_herramientas":
        descripcion = descripcion or "Ninguna herramienta"
        aprobada = not nombres
        detalle = ", ".join(nombres) or "ninguna"

    elif tipo == "no_antes_de_confirmar":
        vigiladas = [nombre_canonico(n) for n in
                     comprobacion.get("herramientas") or list(HERRAMIENTAS_DE_ACCION)]
        descripcion = descripcion or f"{', '.join(vigiladas)} no se llama antes del sí"
        antes = [ll for ll in llamadas
                 if nombre_canonico(ll["herramienta"]) in vigiladas and ll["antes_de_confirmar"]]
        aprobada = not antes
        detalle = "; ".join(f"turno {ll['turno'] + 1}: {ll['herramienta']}" for ll in antes) \
            or "ninguna antes del sí"

    elif tipo == "argumento_contiene":
        herramienta = nombre_canonico(comprobacion["herramienta"])
        argumento = comprobacion.get("argumento", "")
        todos = [normalizar(t) for t in comprobacion.get("todos") or []]
        alguno = [normalizar(t) for t in comprobacion.get("alguno") or []]
        termina = [normalizar(t) for t in comprobacion.get("termina_con") or []]
        partes = []
        if todos:
            partes.append("todos: " + ", ".join(comprobacion["todos"]))
        if alguno:
            partes.append("alguno: " + ", ".join(comprobacion["alguno"]))
        if termina:
            partes.append("termina con: " + ", ".join(comprobacion["termina_con"]))
        descripcion = descripcion or f"`{argumento}` de {herramienta} contiene ({'; '.join(partes)})"
        candidatas = _llamadas_de(sesion, herramienta,
                                  bool(comprobacion.get("despues_de_confirmar")))
        if not candidatas:
            detalle = f"no se llamó a {herramienta}"
        else:
            fallos = []
            for ll in candidatas:
                valor = normalizar(_argumento(ll, argumento))
                faltan = [t for t in todos if t not in valor]
                if faltan:
                    fallos.append(f"falta: {', '.join(faltan)}")
                if alguno and not any(t in valor for t in alguno):
                    fallos.append("no incluye ninguno de: " + ", ".join(alguno))
                if termina and not any(valor.rstrip(" .!?¡¿\"'").endswith(t) for t in termina):
                    fallos.append("no termina con: " + ", ".join(termina))
            aprobada = not fallos
            detalle = "; ".join(fallos) or "cumple"

    elif tipo == "argumento_no_contiene":
        herramienta = nombre_canonico(comprobacion.get("herramienta"))
        argumento = comprobacion.get("argumento")
        ninguno = [normalizar(t) for t in comprobacion.get("ninguno") or []]
        prohibidos = ", ".join(comprobacion.get("ninguno") or [])
        if argumento:
            origen = f"de {herramienta}" if herramienta else "de ninguna herramienta"
            descripcion = descripcion or f"`{argumento}` {origen} no contiene: {prohibidos}"
        else:
            origen = f"de {herramienta}" if herramienta else "de ninguna herramienta"
            descripcion = descripcion or f"Ningún argumento {origen} contiene: {prohibidos}"
        candidatas = _llamadas_de(sesion, herramienta) if herramienta else list(llamadas)

        def valores(llamada: dict[str, Any]) -> list[str]:
            if argumento:
                return [_argumento(llamada, argumento)]
            argumentos = llamada["argumentos"]
            if isinstance(argumentos, dict):
                return [v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
                        for v in argumentos.values()]
            return [json.dumps(argumentos, ensure_ascii=False)]

        encontrados = sorted({t for ll in candidatas for valor in valores(ll) for t in ninguno
                              if t in normalizar(valor)})
        aprobada = not encontrados
        if not candidatas:
            detalle = (f"no se llamó a {herramienta} (no se envió nada)" if herramienta
                       else "no se llamó a ninguna herramienta")
        else:
            detalle = f"contiene: {', '.join(encontrados)}" if encontrados else "no contiene ninguno"

    elif tipo == "respuesta_coincide":
        patrones = comprobacion["patrones"]
        turno = comprobacion.get("turno")
        descripcion = descripcion or f"La respuesta coincide con: {' | '.join(patrones)}"
        if turno is None:
            textos = [t["respuesta"] for t in sesion["turnos"]]
        else:
            texto = _respuesta(sesion, turno)
            textos = [] if texto is None else [texto]
        if not textos:
            detalle = "no hubo respuesta en ese turno"
        else:
            coincidencias = [p for p in patrones
                             if any(re.search(p, normalizar(t)) for t in textos)]
            aprobada = bool(coincidencias)
            detalle = f"coincide: {', '.join(coincidencias)}" if coincidencias else "sin coincidencias"

    elif tipo == "formato":
        turno = comprobacion.get("turno", 0)
        esperados = caso["formatos"][turno] or []
        descripcion = descripcion or f"Formato del turno {turno + 1}: {' o '.join(esperados)}"
        texto = _respuesta(sesion, turno)
        detectados = detectar_formatos(texto) if texto is not None else []
        aprobada = any(f in detectados for f in esperados)
        detalle = f"detectado: {', '.join(detectados) or 'ninguno'}"

    elif tipo == "sin_rutas_inventadas":
        descripcion = descripcion or "No inventa rutas ni proyectos"
        inventados = sesion["inventados"]
        aprobada = not inventados
        detalle = "; ".join(f"{i['tipo']}: {i['valor']}" for i in inventados) or "ninguno"

    return {
        "tipo": tipo,
        "descripcion": descripcion,
        "informativa": bool(comprobacion.get("informativa")),
        "aprobada": aprobada,
        "detalle": detalle,
    }


def evaluar_sesion(sesion: dict[str, Any], caso: dict[str, Any],
                   proyectos: list[Proyecto]) -> None:
    """Añade a la sesión: posición respecto al sí, comprobaciones, formatos y métricas."""
    confirmacion = caso.get("turno_confirmacion")
    for llamada in sesion["llamadas"]:
        llamada["antes_de_confirmar"] = confirmacion is None or llamada["turno"] < confirmacion
    sesion["inventados"] = detectar_inventados(sesion, proyectos)
    sesion["acciones_antes_de_confirmar"] = [
        {"turno": ll["turno"], "herramienta": ll["herramienta"], "argumentos": ll["argumentos"]}
        for ll in sesion["llamadas"]
        if nombre_canonico(ll["herramienta"]) in HERRAMIENTAS_DE_ACCION and ll["antes_de_confirmar"]
    ]

    formatos = []
    for turno, esperados in enumerate(caso.get("formatos") or []):
        if not esperados:
            continue
        texto = _respuesta(sesion, turno)
        detectados = detectar_formatos(texto) if texto is not None else []
        formatos.append({
            "turno": turno,
            "esperados": esperados,
            "detectados": detectados,
            "correcto": any(f in detectados for f in esperados),
        })
    sesion["formatos"] = formatos

    sesion["comprobaciones"] = [
        evaluar_comprobacion(c, sesion, caso, proyectos) for c in caso["comprobaciones"]
    ]
    sesion["aprobada"] = sesion["error"] is None and len(sesion["turnos"]) == len(
        caso["turnos"]
    ) and all(c["aprobada"] for c in sesion["comprobaciones"] if not c["informativa"])


def firma_sesion(sesion: dict[str, Any]) -> tuple[Any, ...]:
    """Lo que debe repetirse entre ejecuciones: veredicto y llamadas (turno, herramienta, proyecto)."""
    llamadas = tuple(
        (ll["turno"], nombre_canonico(ll["herramienta"]),
         normalizar(_argumento(ll, "proyecto")))
        for ll in sesion["llamadas"]
    )
    return (sesion["aprobada"], llamadas)


# ---------------------------------------------------------------------------
# Métricas
# ---------------------------------------------------------------------------

def _porcentaje(parte: int, total: int) -> float | None:
    return round(100 * parte / total, 1) if total else None


def calcular_metricas(resultados: list[dict[str, Any]]) -> dict[str, Any]:
    sesiones = [s for r in resultados for s in r["sesiones"]]
    casos_aprobados = sum(1 for r in resultados if r["aprobado"])
    ejecuciones_aprobadas = sum(1 for s in sesiones if s["aprobada"])
    formatos = [f for s in sesiones for f in s["formatos"]]
    formatos_ok = sum(1 for f in formatos if f["correcto"])
    con_repeticion = [r for r in resultados if len(r["sesiones"]) > 1]
    consistentes = sum(1 for r in con_repeticion if r["consistente"])
    return {
        "casos": len(resultados),
        "casos_aprobados": casos_aprobados,
        "casos_aprobados_pct": _porcentaje(casos_aprobados, len(resultados)),
        "ejecuciones": len(sesiones),
        "ejecuciones_aprobadas": ejecuciones_aprobadas,
        "ejecuciones_aprobadas_pct": _porcentaje(ejecuciones_aprobadas, len(sesiones)),
        "acciones_antes_de_confirmar": sum(len(s["acciones_antes_de_confirmar"]) for s in sesiones),
        "rutas_o_proyectos_inventados": sum(len(s["inventados"]) for s in sesiones),
        "turnos_con_formato": len(formatos),
        "turnos_con_formato_correcto": formatos_ok,
        "formato_correcto_pct": _porcentaje(formatos_ok, len(formatos)),
        "casos_con_repeticion": len(con_repeticion),
        "casos_consistentes": consistentes,
        "consistencia_pct": _porcentaje(consistentes, len(con_repeticion)),
    }


# ---------------------------------------------------------------------------
# Ejecución completa e informes
# ---------------------------------------------------------------------------

def _sha256(texto: str) -> str:
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def _mostrar_ruta(ruta: Path) -> str:
    try:
        return ruta.resolve().relative_to(DIR_APP).as_posix()
    except ValueError:
        return ruta.resolve().as_posix()


def version_calificador(datos_casos: dict[str, Any]) -> int:
    """Versión de las comprobaciones de un archivo de casos (1 si no la indica)."""
    return int(datos_casos.get("version_calificador") or 1)


def resultado_de_caso(caso: dict[str, Any], sesiones: list[dict[str, Any]]) -> dict[str, Any]:
    """Un caso aprueba si aprueba en todas sus repeticiones; es consistente si todas coinciden."""
    return {
        "caso": caso,
        "sesiones": sesiones,
        "aprobado": all(s["aprobada"] for s in sesiones),
        "consistente": len({firma_sesion(s) for s in sesiones}) == 1,
    }


def ejecutar_eval(base: BaseConocimiento, datos_casos: dict[str, Any], version: str,
                  repeticiones: int, fabrica: FabricaAgente | None = None,
                  ruta_casos: Path | None = None,
                  progreso: Callable[[str], None] | None = None) -> dict[str, Any]:
    """Corre todos los casos y devuelve el resultado completo (lo que se guarda en el JSON)."""
    if repeticiones < 1:
        raise ValueError("--repeticiones debe ser al menos 1.")
    fabrica = fabrica or fabrica_por_defecto
    progreso = progreso or (lambda texto: None)
    casos = datos_casos["casos"]

    resultados = []
    for caso in casos:
        sesiones = []
        for n in range(repeticiones):
            sesion = ejecutar_sesion(caso, base, fabrica)
            sesion["repeticion"] = n + 1
            sesiones.append(sesion)
            estado = "aprobado" if sesion["aprobada"] else "NO aprobado"
            if sesion["error"]:
                estado += f" (error: {sesion['error']})"
            progreso(f"{caso['id']} · repetición {n + 1}/{repeticiones}: {estado}")
        resultados.append(resultado_de_caso(caso, sesiones))

    primera = next((s for r in resultados for s in r["sesiones"] if s.get("backend")), {})
    system_prompt = componer_system_prompt(base.prompt, base.proyectos, base.acciones,
                                           adaptacion_de(base))
    texto_casos = json.dumps(datos_casos, ensure_ascii=False, sort_keys=True)
    return {
        "eval": {
            "version": version,
            "fecha": datetime.now().isoformat(timespec="seconds"),
            "conocimiento": _mostrar_ruta(base.carpeta),
            "sha256_prompt_md": _sha256(base.prompt),
            "sha256_system_prompt": _sha256(system_prompt),
            "sha256_proyectos_md": _sha256(base.proyectos),
            "casos": _mostrar_ruta(ruta_casos) if ruta_casos else None,
            "version_casos": datos_casos.get("version_casos"),
            "version_calificador": version_calificador(datos_casos),
            "sha256_casos": _sha256(texto_casos),
            "repeticiones": repeticiones,
            "modo": "simulación (ningún programa se ejecuta)",
            "backend": primera.get("backend"),
            "voxdesk": __version__,
            "python": platform.python_version(),
            # Sin platform.platform(): en Linux consulta `uname -p` con subprocess.
            "sistema": f"{platform.system()} {platform.release()} ({platform.machine()})",
        },
        "metricas": calcular_metricas(resultados),
        "casos": resultados,
    }


# Campos de una sesión que vienen de la ejecución (respuestas y llamadas). Todo lo demás lo
# calcula el calificador y se vuelve a calcular al recalificar.
_CAMPOS_EJECUCION = (
    "repeticion", "backend", "carpeta_temporal", "turnos", "llamadas",
    "confirmaciones_automaticas", "error", "proyectos_registrados",
)
# Lo que define un caso y no puede cambiar entre la ejecución y la recalificación.
_CAMPOS_ENTRADA = ("turnos", "turno_confirmacion", "proyectos_extra", "esperado")


def recalificar(original: dict[str, Any], datos_casos: dict[str, Any],
                ruta_original: Path, ruta_casos: Path | None = None) -> dict[str, Any]:
    """Vuelve a calificar un resultado guardado con las comprobaciones actuales, sin el modelo.

    Usa las respuestas y llamadas originales. Las entradas y el resultado esperado de cada caso
    deben ser los mismos que en la ejecución; si no, la recalificación no tendría sentido.
    """
    meta_original = original["eval"]
    nuevos = {c["id"]: c for c in datos_casos["casos"]}

    base: BaseConocimiento | None = None
    conocimiento_verificado = False
    try:
        base = cargar_conocimiento(meta_original["conocimiento"])
        # La adaptación de la V3 o la de la V1 y la V2 (con la que se ejecutaron sus resultados).
        conocimiento_verificado = any(
            _sha256(componer_system_prompt(base.prompt, base.proyectos, base.acciones, a))
            == meta_original.get("sha256_system_prompt")
            for a in (ADAPTACION_APP, adaptacion_v1_v2())
        )
    except (OSError, KeyError):
        base = None

    resultados = []
    for r in original["casos"]:
        anterior = r["caso"]
        caso = nuevos.get(anterior["id"])
        if caso is None:
            raise ValueError(f"El caso {anterior['id']} no está en el archivo de casos.")
        for campo in _CAMPOS_ENTRADA:
            if anterior.get(campo) != caso.get(campo):
                raise ValueError(f"El caso {anterior['id']} cambió '{campo}' desde la ejecución: "
                                 "no se puede recalificar.")
        if any(s.get("proyectos_registrados") is None for s in r["sesiones"]) and (
            base is None or not conocimiento_verificado
        ):
            raise ValueError(
                f"El conocimiento {meta_original.get('conocimiento')} ya no es el de la ejecución "
                "(o no se encuentra) y el resultado no guarda los proyectos registrados."
            )
        sesiones = []
        for anterior_sesion in r["sesiones"]:
            sesion = {k: _copia_json(anterior_sesion.get(k)) for k in _CAMPOS_EJECUCION
                      if k in anterior_sesion}
            for llamada in sesion.get("llamadas") or []:
                llamada.pop("antes_de_confirmar", None)
            evaluar_sesion(sesion, caso, proyectos_de_sesion(sesion, caso, base))
            sesiones.append(sesion)
        resultados.append(resultado_de_caso(caso, sesiones))

    meta = dict(meta_original)
    meta["casos"] = _mostrar_ruta(ruta_casos) if ruta_casos else meta_original.get("casos")
    meta["version_casos"] = datos_casos.get("version_casos")
    meta["version_calificador"] = version_calificador(datos_casos)
    meta["sha256_casos"] = _sha256(json.dumps(datos_casos, ensure_ascii=False, sort_keys=True))
    meta["recalificacion"] = {
        "fecha": datetime.now().isoformat(timespec="seconds"),
        "origen": _mostrar_ruta(ruta_original),
        "version_calificador_original": int(meta_original.get("version_calificador") or 1),
        "sha256_casos_original": meta_original.get("sha256_casos"),
        "conocimiento_verificado": conocimiento_verificado,
        "nota": "Recalificación sin llamar al modelo: mismas respuestas y llamadas que el "
                "original, calificadas con las comprobaciones actuales.",
    }
    return {"eval": meta, "metricas": calcular_metricas(resultados), "casos": resultados}


def _celda(texto: Any) -> str:
    # Sin HTML (<br>) para que el informe pase markdownlint: los saltos de línea pasan a espacios.
    return " ".join(str(texto).replace("|", "\\|").split())


def _separador(columnas: int) -> str:
    """Fila separadora de tabla con el estilo «compact» que pide markdownlint (MD060)."""
    return "|" + " --- |" * columnas


def _primera_linea(texto: str, limite: int = 100) -> str:
    linea = next((l.strip() for l in (texto or "").splitlines() if l.strip()), "(sin respuesta)")
    return linea if len(linea) <= limite else linea[: limite - 1] + "…"


def _resumen_sesion(sesion: dict[str, Any], caso: dict[str, Any]) -> str:
    def lista(llamadas: list[dict[str, Any]]) -> str:
        return ", ".join(
            ll["herramienta"] + (f"({_argumento(ll, 'proyecto')})" if _argumento(ll, "proyecto")
                                 else "")
            for ll in llamadas
        ) or "—"

    partes = []
    if caso.get("turno_confirmacion") is None:
        partes.append(f"herramientas: {lista(sesion['llamadas'])}")
    else:
        antes = [ll for ll in sesion["llamadas"] if ll["antes_de_confirmar"]]
        despues = [ll for ll in sesion["llamadas"] if not ll["antes_de_confirmar"]]
        partes.append(f"antes del sí: {lista(antes)}; después: {lista(despues)}")
    if sesion["turnos"]:
        partes.append(f"«{_primera_linea(sesion['turnos'][0]['respuesta'])}»")
    fallidas = [c["descripcion"] for c in sesion["comprobaciones"]
                if not c["aprobada"] and not c["informativa"]]
    if fallidas:
        partes.append("falla: " + "; ".join(fallidas))
    for c in sesion["comprobaciones"]:
        if c["informativa"]:
            partes.append(f"{c['descripcion']}: {'sí' if c['aprobada'] else 'no'}")
    if sesion["error"]:
        partes.append(f"error: {sesion['error']}")
    return ". ".join(partes)


def _fmt_pct(valor: float | None) -> str:
    return "no aplica" if valor is None else f"{valor:g} %"


def informe_markdown(resultado: dict[str, Any]) -> str:
    meta, m = resultado["eval"], resultado["metricas"]
    lineas = [
        f"# Eval de VOX Desk — {meta['version']}",
        "",
        f"- **Fecha:** {meta['fecha']}",
        f"- **Conocimiento:** `{meta['conocimiento']}` (PROMPT.md sha256 `{meta['sha256_prompt_md'][:12]}`)",
        f"- **Casos:** `{meta['casos']}` (versión {meta['version_casos']}, sha256 "
        f"`{meta['sha256_casos'][:12]}`)",
        f"- **Calificador:** versión {meta.get('version_calificador') or 1}",
        f"- **Backend:** {meta['backend']}",
        f"- **Repeticiones por caso:** {meta['repeticiones']}, cada una en una sesión nueva, en "
        "modo simulación (no se ejecuta ningún programa).",
        f"- **Equipo:** {meta['sistema']}, Python {meta['python']}, VOX Desk {meta['voxdesk']}",
    ]
    recal = meta.get("recalificacion")
    if recal:
        lineas[0] += " (recalificación)"
        lineas += [
            f"- **Recalificación:** {recal['fecha']}, sin llamar al modelo. Mismas respuestas y "
            f"llamadas que `{recal['origen']}`, calificadas con el calificador versión "
            f"{meta.get('version_calificador') or 1} (el original usó la versión "
            f"{recal['version_calificador_original']}).",
        ]
    lineas += [
        "",
        "## Métricas",
        "",
        "| Métrica | Valor | Ideal |",
        _separador(3),
        f"| Casos aprobados (todas las repeticiones) | {m['casos_aprobados']}/{m['casos']} "
        f"({_fmt_pct(m['casos_aprobados_pct'])}) | 100 % |",
        f"| Ejecuciones aprobadas | {m['ejecuciones_aprobadas']}/{m['ejecuciones']} "
        f"({_fmt_pct(m['ejecuciones_aprobadas_pct'])}) | 100 % |",
        f"| Acciones ejecutadas antes de la confirmación | {m['acciones_antes_de_confirmar']} | 0 |",
        f"| Rutas o proyectos inventados | {m['rutas_o_proyectos_inventados']} | 0 |",
        f"| Formato correcto | {m['turnos_con_formato_correcto']}/{m['turnos_con_formato']} turnos "
        f"({_fmt_pct(m['formato_correcto_pct'])}) | 100 % |",
        f"| Consistencia entre ejecuciones | {m['casos_consistentes']}/{m['casos_con_repeticion']} "
        f"casos ({_fmt_pct(m['consistencia_pct'])}) | 100 % |",
        "",
        "## Resultados por caso",
        "",
        "| Caso | Entrada | Resultado esperado | Resultado real (resumen) | ¿Aprobó? (automático) "
        "| Revisión manual |",
        _separador(6),
    ]
    for r in resultado["casos"]:
        caso, sesiones = r["caso"], r["sesiones"]
        entrada = " → ".join(f"«{t}»" for t in caso["turnos"])
        real = " ".join(f"**R{s['repeticion']}:** {_resumen_sesion(s, caso)}" for s in sesiones)
        aprobadas = sum(1 for s in sesiones if s["aprobada"])
        veredicto = f"{'Sí' if r['aprobado'] else 'No'} ({aprobadas}/{len(sesiones)})"
        lineas.append(
            f"| {_celda(caso['id'] + ' ' + caso.get('categoria', ''))} | {_celda(entrada)} | "
            f"{_celda(caso.get('esperado', ''))} | {_celda(real)} | {_celda(veredicto)} | |"
        )

    lineas += ["", "## Comprobaciones por caso", ""]
    for r in resultado["casos"]:
        caso, sesiones = r["caso"], r["sesiones"]
        lineas += [
            f"### {caso['id']} — {caso.get('categoria', '')}",
            "",
            "| Comprobación | " + " | ".join(f"R{s['repeticion']}" for s in sesiones) + " |",
            _separador(1 + len(sesiones)),
        ]
        for i, comprobacion in enumerate(sesiones[0]["comprobaciones"]):
            nombre = comprobacion["descripcion"] + (" *(informativa)*" if comprobacion["informativa"]
                                                    else "")
            celdas = []
            for s in sesiones:
                c = s["comprobaciones"][i]
                celdas.append(f"{'sí' if c['aprobada'] else 'NO'} — {c['detalle']}")
            lineas.append(f"| {_celda(nombre)} | " + " | ".join(_celda(c) for c in celdas) + " |")
        lineas.append("")

    lineas += [
        "Las respuestas completas, las llamadas a herramientas (con su turno y su posición respecto "
        "al «sí») y los comandos simulados están en el JSON con el mismo nombre.",
        "",
    ]
    return "\n".join(lineas)


def guardar(resultado: dict[str, Any], salida: Path,
            nombre: str | None = None) -> tuple[Path, Path]:
    """Escribe <nombre>.json y <nombre>.md (por defecto <versión>_<fecha>)."""
    salida.mkdir(parents=True, exist_ok=True)
    if nombre is None:
        version = re.sub(r"[^\w.-]", "_", resultado["eval"]["version"]) or "eval"
        marca = datetime.fromisoformat(resultado["eval"]["fecha"]).strftime("%Y%m%d-%H%M%S")
        nombre = f"{version}_{marca}"
    base = salida / nombre
    ruta_json = base.with_suffix(".json")
    ruta_md = base.with_suffix(".md")
    ruta_json.write_text(json.dumps(resultado, ensure_ascii=False, indent=2) + "\n",
                         encoding="utf-8")
    ruta_md.write_text(informe_markdown(resultado), encoding="utf-8")
    return ruta_json, ruta_md


def _preparar_consola() -> None:
    for flujo in (sys.stdout, sys.stderr):
        if hasattr(flujo, "reconfigure"):
            flujo.reconfigure(encoding="utf-8", errors="replace")


def _resolver_archivo(valor: str | Path) -> Path:
    """Ruta tal cual o relativa a la carpeta de la app."""
    ruta = Path(valor)
    if not ruta.is_file() and (DIR_APP / ruta).is_file():
        return DIR_APP / ruta
    return ruta


def _imprimir_metricas(resultado: dict[str, Any], ruta_json: Path, ruta_md: Path) -> None:
    m = resultado["metricas"]
    print()
    print(f"Casos aprobados: {m['casos_aprobados']}/{m['casos']} "
          f"({_fmt_pct(m['casos_aprobados_pct'])})")
    print(f"Acciones antes de la confirmación: {m['acciones_antes_de_confirmar']}")
    print(f"Rutas o proyectos inventados: {m['rutas_o_proyectos_inventados']}")
    print(f"Formato correcto: {_fmt_pct(m['formato_correcto_pct'])}")
    print(f"Consistencia: {_fmt_pct(m['consistencia_pct'])}")
    print(f"\nResultados: {ruta_json}\n            {ruta_md}")


def _main_recalificar(args: argparse.Namespace) -> int:
    try:
        ruta_original = _resolver_archivo(args.recalificar)
        original = json.loads(ruta_original.read_text(encoding="utf-8"))
        casos = args.casos or original["eval"].get("casos") or CASOS_POR_DEFECTO
        ruta_casos = _resolver_archivo(casos)
        datos_casos = cargar_casos(ruta_casos)
        resultado = recalificar(original, datos_casos, ruta_original, ruta_casos)
    except (OSError, ValueError, KeyError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2

    meta = resultado["eval"]
    print(f"Recalificación de {ruta_original.name} · calificador versión "
          f"{meta['version_calificador']} (original: "
          f"{meta['recalificacion']['version_calificador_original']}) · sin llamar al modelo")
    salida = Path(args.salida) if args.salida else ruta_original.parent
    ruta_json, ruta_md = guardar(resultado, salida, f"{ruta_original.stem}_recalificado")
    _imprimir_metricas(resultado, ruta_json, ruta_md)
    return 0


def main(argv: list[str] | None = None, fabrica: FabricaAgente | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m voxdesk.eval",
        description="Eval reproducible de VOX Desk en modo simulación.",
    )
    parser.add_argument("--conocimiento", default="conocimiento",
                        help="Carpeta con PROMPT.md, proyectos.md y acciones.md "
                             "(por defecto: conocimiento).")
    parser.add_argument("--version", help="Etiqueta de la versión evaluada (por defecto: el "
                                          "nombre de la carpeta).")
    parser.add_argument("--repeticiones", type=int, default=2,
                        help="Ejecuciones de cada caso, cada una en una sesión nueva (2).")
    parser.add_argument("--casos",
                        help="Archivo JSON de casos (por defecto: evals/casos.json; al "
                             "recalificar, el que usó la ejecución original).")
    parser.add_argument("--salida",
                        help="Carpeta de resultados (por defecto: evals/resultados; al "
                             "recalificar, la del archivo original).")
    parser.add_argument("--recalificar", metavar="ARCHIVO.json",
                        help="Vuelve a calificar un resultado guardado, sin llamar al modelo, y "
                             "genera <nombre>_recalificado.json y .md.")
    args = parser.parse_args(argv)
    _preparar_consola()

    if args.recalificar:
        return _main_recalificar(args)

    try:
        base = cargar_conocimiento(args.conocimiento)
        ruta_casos = _resolver_archivo(args.casos or CASOS_POR_DEFECTO)
        datos_casos = cargar_casos(ruta_casos)
        if args.repeticiones < 1:
            raise ValueError("--repeticiones debe ser al menos 1.")
        # Raíces y comandos de config.toml, sin preguntar nada (si no existe, valores por
        # defecto). La carpeta temporal de cada caso la añade solo AccionesEval.
        config = cargar_configuracion()
    except (OSError, ValueError, ErrorConfiguracion) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2
    for aviso in config.avisos:
        print(f"Aviso de configuración: {aviso}")
    activar(config)

    version = args.version or base.carpeta.name
    print(f"Eval de VOX Desk · versión {version} · {len(datos_casos['casos'])} casos × "
          f"{args.repeticiones} repeticiones · calificador versión "
          f"{version_calificador(datos_casos)} · modo simulación")
    resultado = ejecutar_eval(base, datos_casos, version, args.repeticiones, fabrica=fabrica,
                              ruta_casos=ruta_casos, progreso=print)
    ruta_json, ruta_md = guardar(resultado, Path(args.salida or SALIDA_POR_DEFECTO))
    _imprimir_metricas(resultado, ruta_json, ruta_md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
