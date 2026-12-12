"""Las únicas acciones que VOX Desk puede ejecutar.

Reglas de seguridad aplicadas aquí, no en el modelo:
- Destino de cada herramienta que abre algo: `proyecto` (nombre o alias de proyectos.md, la
  lista de favoritos; la ruta sale del archivo) o `ruta` (ruta absoluta que indicó el usuario).
- Política de rutas (`politica_de_ruta`), igual para las dos formas y antes de ejecutar nada:
  ruta absoluta, sin "..", sin rutas de red ni caracteres especiales de cmd.exe, normalizada y
  resuelta (enlaces simbólicos incluidos), dentro de una raíz de `raices_permitidas()` (las de
  config.toml; por defecto, la carpeta personal) y fuera de las carpetas protegidas (`CARPETAS_PROTEGIDAS`:
  AppData, .ssh, .gnupg, .aws, .azure, .docker, .kube). Si no existe, no se ejecuta nada y se
  proponen hasta 5 nombres parecidos de la carpeta padre (difflib); la ruta nunca se corrige
  sola. Cada rechazo devuelve el motivo para que el agente lo muestre.
- `validar_ruta` es la única puerta hacia `_lanzar` (subprocess) y `_abrir_con_predeterminado`
  (os.startfile). Una ruta que no cumple la política lanza `RutaNoPermitida` antes.
- `subprocess.run` recibe siempre una lista de argumentos, nunca una cadena para un shell.
- Cada programa se lanza por su ruta absoluta, buscada en el PATH con nombre y extensión
  exactos o, como respaldo, en ubicaciones construidas con variables de entorno. El editor y el
  asistente salen de config.toml (`candidatos_de_comando`). Si no está, no se ejecuta nada.
- No hay herramientas de borrar, mover, renombrar ni de comando libre.
- `iniciar_asistente` pide confirmación al usuario en código, siempre, con el comando exacto,
  y lanza el asistente de código con argumentos_asistente de config.toml (por defecto
  `--permission-mode plan`, `MODO_PERMISOS_PLAN`): propone los cambios antes de aplicarlos.
- Modo simulación (`simular=True`, para el eval): todas las validaciones se aplican igual, pero
  el comando final se anota en `simulados` en lugar de ejecutarse, y la confirmación de
  `iniciar_asistente` se responde "sí" automáticamente (queda en `confirmaciones_automaticas`).
"""

from __future__ import annotations

import difflib
import os
import shutil
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from typing import Any

from .config import (
    ARGUMENTOS_ASISTENTE,
    CARACTERES_PROHIBIDOS,
    CARPETAS_PROTEGIDAS,
    PROTEGIDAS as _PROTEGIDAS,
    Configuracion,
    configuracion_activa,
)
from .conocimiento import Proyecto, normalizar

NOMBRES_HERRAMIENTAS = (
    "listar_proyectos",
    "abrir_carpeta",
    "abrir_archivo",
    "abrir_proyecto_vscode",
    "iniciar_asistente",
)

# Parámetros (obligatorios, opcionales) de cada herramienta. En las que abren algo, el destino
# es `proyecto` o `ruta` (exactamente uno de los dos); se comprueba en `_despachar`.
_PARAMETROS: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    "listar_proyectos": (frozenset(), frozenset()),
    "abrir_carpeta": (frozenset(), frozenset({"proyecto", "ruta"})),
    "abrir_archivo": (frozenset(), frozenset({"proyecto", "ruta", "archivo"})),
    "abrir_proyecto_vscode": (frozenset(), frozenset({"proyecto", "ruta", "archivo"})),
    "iniciar_asistente": (frozenset(), frozenset({"proyecto", "ruta", "instruccion"})),
}

# CARACTERES_PROHIBIDOS (especiales de cmd.exe) y CARPETAS_PROTEGIDAS vienen de config.py.
MAX_SUGERENCIAS = 5

# Programas fijos de Windows. El editor y el asistente de código salen de config.toml
# (comando_editor y comando_asistente): ver `candidatos_de_comando`.
EJECUTABLES: dict[str, tuple[str, ...]] = {
    "explorer": ("explorer.exe",),
    "wt": ("wt.exe",),
}
CAMPO_DE_CONFIG = {"editor": "comando_editor", "asistente": "comando_asistente"}

# Extensiones que os.startfile ejecutaría en lugar de abrir.
EXTENSIONES_EJECUTABLES = frozenset({
    ".exe", ".bat", ".cmd", ".com", ".ps1", ".psm1", ".psd1", ".vbs", ".vbe", ".js", ".jse",
    ".wsf", ".wsh", ".ws", ".msi", ".msp", ".msix", ".appx", ".lnk", ".url", ".scr", ".pif",
    ".reg", ".hta", ".cpl", ".jar", ".application", ".gadget", ".inf", ".sct", ".scf",
})

# Argumentos por defecto del asistente (argumentos_asistente de config.toml): el asistente de
# código se inicia en modo plan, propone los cambios y el usuario los aprueba antes de aplicarlos.
MODO_PERMISOS_PLAN = ARGUMENTOS_ASISTENTE

MAX_INSTRUCCION = 2000
TIEMPO_LIMITE_S = 30

Confirmar = Callable[[str], bool]


class AccionRechazada(Exception):
    """La acción no se ejecuta; el mensaje se devuelve literal al modelo y al usuario."""


class RutaNoPermitida(AccionRechazada):
    """La ruta no cumple la política de rutas (o el proyecto no está en proyectos.md)."""


class RutaNoEncontrada(RutaNoPermitida):
    """La ruta cumple la política pero no existe. `sugerencias`: nombres parecidos del padre."""

    def __init__(self, mensaje: str, sugerencias: Sequence[str] = ()):
        super().__init__(mensaje)
        self.sugerencias = list(sugerencias)


@dataclass(frozen=True)
class Resultado:
    texto: str
    es_error: bool = False


def _sin_caracteres_prohibidos(texto: str) -> None:
    encontrados = sorted({c for c in texto if c in CARACTERES_PROHIBIDOS})
    if encontrados:
        visibles = " ".join(repr(c) for c in encontrados)
        raise RutaNoPermitida(f"La ruta contiene caracteres no permitidos ({visibles}): {texto!r}")


def _dentro_de(destino: Path, raiz: Path) -> bool:
    d = os.path.normcase(str(destino))
    r = os.path.normcase(str(raiz))
    try:
        return os.path.commonpath([d, r]) == r
    except ValueError:  # unidades distintas
        return False


# ---------------------------------------------------------------- política de rutas

def raices_permitidas() -> list[Path]:
    """Carpetas dentro de las cuales VOX Desk puede abrir algo.

    Salen de la configuración (raices_permitidas de config.toml, ya validadas); si no hay
    ninguna, la carpeta personal. Todo el código las pide a esta función. La carpeta temporal
    del eval no está aquí: solo la añade `voxdesk.eval.AccionesEval` a sus propias acciones.
    """
    return configuracion_activa().raices_permitidas()


def _es_ruta(comando: str) -> bool:
    return bool(os.path.dirname(comando)) or any(c in comando for c in "\\/") \
        or comando.startswith("~")


def candidatos_de_comando(valor: str, asistente: bool = False) -> tuple[str, ...]:
    """Candidatos de un comando de config.toml, en orden de preferencia.

    - Ruta absoluta (admite ~ y %VARIABLES%): solo esa ruta, si existe.
    - Nombre con extensión (cursor.exe): ese nombre en el PATH.
    - Nombre sin extensión (code): nombre.cmd y nombre.exe en el PATH, nunca el nombre a secas:
      en Windows, shutil.which("code") puede devolver el script `code` sin extensión de VS Code
      o de npm, que CreateProcess no puede ejecutar ([WinError 193]).
    - Solo para el asistente, como último recurso: %APPDATA%\\npm\\<nombre>.cmd y
      %USERPROFILE%\\.local\\bin\\<nombre>.exe, construidas con las variables de entorno.
    """
    valor = valor.strip()
    if _es_ruta(valor):
        return (valor,)
    base, extension = os.path.splitext(valor)
    nombres = (valor,) if extension else (f"{valor}.cmd", f"{valor}.exe")
    if not asistente:
        return nombres
    base = base if extension else valor
    return nombres + (rf"%APPDATA%\npm\{base}.cmd", rf"%USERPROFILE%\.local\bin\{base}.exe")


def _texto_raices(raices: Sequence[Path]) -> str:
    return ", ".join(f'"{r}"' for r in raices) or "ninguna"


def _comprobar_raices(ruta: Path, raices: Sequence[Path]) -> Path:
    """`ruta` (absoluta y normalizada) dentro de alguna raíz y fuera de las carpetas protegidas."""
    protegida = None
    for raiz in raices:
        if not _dentro_de(ruta, raiz):
            continue
        bajo_la_raiz = ruta.parts[len(raiz.parts):]
        encontrada = next((p for p in bajo_la_raiz if p.casefold() in _PROTEGIDAS), None)
        if encontrada is None:
            return ruta
        protegida = protegida or encontrada
    if protegida is not None:
        raise RutaNoPermitida(
            f'"{ruta}" está dentro de "{protegida}", una carpeta protegida (datos de programas '
            "o credenciales). VOX Desk no abre nada ahí."
        )
    raise RutaNoPermitida(
        f'"{ruta}" está fuera de las carpetas permitidas ({_texto_raices(raices)}). '
        "VOX Desk no abre nada fuera de ellas."
    )


def politica_de_ruta(ruta: str | Path, raices: Sequence[Path], origen: str = "La ruta") -> Path:
    """Ruta absoluta, normalizada y resuelta que cumple la política; si no, `RutaNoPermitida`.

    No comprueba si existe: eso lo hace `exigir_existencia`. `origen` encabeza los mensajes.
    """
    texto = str(ruta)
    if not texto.strip():
        raise RutaNoPermitida(f"{origen} está vacía.")
    _sin_caracteres_prohibidos(texto)
    windows = PureWindowsPath(texto)
    if ".." in windows.parts or ".." in Path(texto).parts:
        raise RutaNoPermitida(
            f'{origen} contiene "..": "{texto}". Indica la ruta completa, sin "..".'
        )
    if windows.drive.startswith("\\\\") or texto.startswith(("//", "\\\\")):
        raise RutaNoPermitida(f"{origen} es una ruta de red: \"{texto}\". Solo se abren rutas de este equipo.")
    if not Path(texto).is_absolute():
        raise RutaNoPermitida(
            f"{origen} debe ser absoluta (por ejemplo C:/Users/<usuario>/Proyectos/...), "
            f"no \"{texto}\"."
        )
    # Primero sin tocar el disco (no se resuelve nada fuera de las raíces) y después ya resuelta,
    # porque un enlace simbólico de dentro puede apuntar fuera.
    normalizada = _comprobar_raices(Path(os.path.normpath(texto)), raices)
    try:
        resuelta = normalizada.resolve()
    except (OSError, RuntimeError) as error:
        raise RutaNoPermitida(f"{origen} no es válida: \"{texto}\" ({error}).") from None
    return _comprobar_raices(resuelta, raices)


def sugerir_nombres(ruta: Path, raices: Sequence[Path]) -> list[str]:
    """Hasta MAX_SUGERENCIAS nombres de la carpeta padre parecidos al último de `ruta`."""
    padre = ruta.parent
    try:
        _comprobar_raices(padre, raices)
        if not padre.is_dir():
            return []
        nombres = [e.name for e in padre.iterdir() if e.name.casefold() not in _PROTEGIDAS]
    except (AccionRechazada, OSError):
        return []
    por_clave: dict[str, str] = {}
    for nombre in sorted(nombres):
        por_clave.setdefault(nombre.casefold(), nombre)
    cercanos = difflib.get_close_matches(ruta.name.casefold(), list(por_clave),
                                         n=MAX_SUGERENCIAS, cutoff=0.6)
    return [por_clave[c] for c in cercanos]


def exigir_existencia(ruta: Path, raices: Sequence[Path], descripcion: str,
                      pista: str = "") -> None:
    """Si `ruta` no existe, `RutaNoEncontrada` con nombres parecidos. Nunca la corrige."""
    if ruta.exists():
        return
    sugerencias = sugerir_nombres(ruta, raices)
    mensaje = f"{descripcion} no existe en disco: {ruta}."
    if sugerencias:
        mensaje += (f' En "{ruta.parent}" hay nombres parecidos: '
                    + ", ".join(f'"{n}"' for n in sugerencias) + ".")
    elif ruta.parent.is_dir():
        mensaje += f' No hay nombres parecidos en "{ruta.parent}".'
    raise RutaNoEncontrada(mensaje + " No se abrió nada." + pista, sugerencias)


def sanear_instruccion(texto: str) -> str:
    """Prepara la instrucción para `wt ... <asistente> "<instrucción>"`.

    `;` separa comandos en Windows Terminal y `" & | < > ^ % !` son especiales para cmd.exe
    (el asistente suele ser un .cmd), así que se sustituyen o se quitan. Los saltos de línea
    pasan a espacios.
    """
    if not isinstance(texto, str):
        raise AccionRechazada("La instrucción para el asistente de código debe ser texto.")
    limpio = " ".join(texto.split())
    limpio = limpio.replace('"', "'").replace(";", ",").replace("&", " y ")
    limpio = "".join(c for c in limpio if c not in "|<>^%!")
    limpio = " ".join(limpio.split())
    if len(limpio) > MAX_INSTRUCCION:
        raise AccionRechazada(
            f"La instrucción para el asistente de código es demasiado larga ({len(limpio)} caracteres; "
            f"máximo {MAX_INSTRUCCION}). Resúmela."
        )
    return limpio


def _mostrar(argv: list[str]) -> str:
    """Comando en forma legible, como en el catálogo: code "C:\\ruta"."""
    partes = [Path(argv[0]).stem]
    for arg in argv[1:]:
        partes.append(f'"{arg}"' if (" " in arg or not arg) else arg)
    return " ".join(partes)


def _lanzar(argv: list[str]) -> subprocess.CompletedProcess:
    """Único punto del programa que llama a subprocess. Siempre con lista y sin shell."""
    return subprocess.run(
        argv,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        errors="replace",
        timeout=TIEMPO_LIMITE_S,
        check=False,
    )


def _abrir_con_predeterminado(ruta: Path) -> None:
    """Abre un archivo con su programa predeterminado de Windows."""
    os.startfile(str(ruta))  # noqa: S606 — ruta ya validada y sin extensión ejecutable


class Acciones:
    """Catálogo cerrado de herramientas sobre los favoritos de proyectos.md o rutas del usuario."""

    def __init__(self, proyectos: list[Proyecto], confirmar: Confirmar, simular: bool = False,
                 config: Configuracion | None = None):
        # proyectos.md es una lista de favoritos opcional: puede estar vacía.
        self._proyectos = list(proyectos)
        self._confirmar = confirmar
        self._historial: list[tuple[str, str]] = []
        self.simular = simular
        # Comandos y argumentos de config.toml (o la configuración activa del proceso).
        self.config = config if config is not None else configuracion_activa()
        # Solo en simulación: comandos que se habrían ejecutado y confirmaciones respondidas solas.
        self.simulados: list[dict[str, Any]] = []
        self.confirmaciones_automaticas: list[str] = []

    def raices(self) -> list[Path]:
        """Raíces permitidas, consultadas en cada acción: exactamente raices_permitidas()."""
        return raices_permitidas()

    # ---------- definición de herramientas para el modelo ----------

    def herramientas(self) -> list[dict[str, Any]]:
        """Esquemas JSON de las 5 herramientas. `proyecto` solo admite nombres registrados;
        `ruta`, una ruta absoluta que la aplicación valida con la política de rutas."""
        destino: dict[str, Any] = {}
        if self._proyectos:
            destino["proyecto"] = {
                "type": "string",
                "enum": [p.nombre for p in self._proyectos],
                "description": "Nombre exacto del proyecto tal como aparece en proyectos.md "
                               "(favoritos). Usa `proyecto` o `ruta`, nunca los dos.",
            }
        destino["ruta"] = {
            "type": "string",
            "description": "Ruta absoluta que indicó el usuario, tal cual (por ejemplo "
                           "C:/Users/<usuario>/Proyectos/web), cuando el destino no está en "
                           "proyectos.md. No la completes ni la corrijas. Usa `proyecto` o "
                           "`ruta`, nunca los dos.",
        }

        def esquema(extra: dict[str, Any] | None = None) -> dict[str, Any]:
            return {
                "type": "object",
                "properties": {**destino, **(extra or {})},
                "required": [],
                "additionalProperties": False,
            }

        archivo = {
            "type": "string",
            "description": "Ruta relativa de un archivo dentro de la carpeta de `proyecto` o "
                           "de `ruta` (por ejemplo, el archivo principal).",
        }
        return [
            {
                "name": "listar_proyectos",
                "description": "A9. Devuelve los proyectos favoritos de proyectos.md "
                               "(nombre, descripción, ruta y archivo principal).",
                "input_schema": {
                    "type": "object", "properties": {}, "required": [],
                    "additionalProperties": False,
                },
            },
            {
                "name": "abrir_carpeta",
                "description": "A1. Abre una carpeta en el Explorador de archivos. Destino: "
                               "`proyecto` o `ruta` (ruta absoluta de una carpeta).",
                "input_schema": esquema(),
            },
            {
                "name": "abrir_archivo",
                "description": "A2. Abre un archivo con su programa predeterminado (PDF, "
                               "imagen, HTML...). Destino: `proyecto` + `archivo`, o `ruta` "
                               "(ruta absoluta del archivo, o de su carpeta + `archivo`). No "
                               "abre ejecutables.",
                "input_schema": esquema({"archivo": archivo}),
            },
            {
                "name": "abrir_proyecto_vscode",
                "description": "A3/A4. Abre una carpeta en VS Code y, opcionalmente, un archivo "
                               "dentro de ella. Destino: `proyecto` o `ruta` (si `ruta` es un "
                               "archivo, se abre su carpeta con ese archivo).",
                "input_schema": esquema({"archivo": {**archivo, "description":
                                                     "Opcional. " + archivo["description"]}}),
            },
            {
                "name": "iniciar_asistente",
                "description": "A5/A6. Abre Windows Terminal en la carpeta de `proyecto` o de "
                               "`ruta` con el asistente de código, opcionalmente con una "
                               "instrucción de programación. Comando (el `<asistente>` de "
                               f"acciones.md): {self._comando_asistente()}. La aplicación pide "
                               "confirmación al usuario antes de ejecutarlo.",
                "input_schema": esquema({
                    "instruccion": {
                        "type": "string",
                        "description": "Opcional. Instrucción completa para el asistente de "
                                       "código: "
                                       "dónde, qué, resultado esperado, límites y "
                                       "'Muéstrame los cambios antes de aplicarlos.'",
                    },
                }),
            },
        ]

    # ---------- despachador ----------

    def ejecutar(self, nombre: str, argumentos: Any) -> Resultado:
        """Ejecuta una herramienta del catálogo y deja constancia en el historial del turno."""
        try:
            resultado = self._despachar(nombre, argumentos)
        except AccionRechazada as error:
            resultado = Resultado(f"no se ejecutó: {error}", es_error=True)
        except OSError as error:
            resultado = Resultado(f"falló: {error}", es_error=True)
        self._historial.append((self._describir(nombre, argumentos), resultado.texto))
        return resultado

    def tomar_historial(self) -> list[tuple[str, str]]:
        """Acciones ejecutadas desde la última llamada: [(acción, resultado), ...]."""
        historial, self._historial = self._historial, []
        return historial

    @staticmethod
    def _describir(nombre: str, argumentos: Any) -> str:
        if isinstance(argumentos, dict) and argumentos:
            valores = ", ".join(f"{k}={v!r}" for k, v in argumentos.items())
            return f"{nombre}({valores})"
        return f"{nombre}()"

    def _despachar(self, nombre: str, argumentos: Any) -> Resultado:
        if nombre not in _PARAMETROS:
            raise AccionRechazada(f'La herramienta "{nombre}" no está en el catálogo de acciones.')
        if argumentos is None:
            argumentos = {}
        if not isinstance(argumentos, dict):
            raise AccionRechazada("Los argumentos de la herramienta no son válidos.")

        requeridos, opcionales = _PARAMETROS[nombre]
        extra = set(argumentos) - requeridos - opcionales
        if extra:
            raise AccionRechazada(f"Parámetros no admitidos en {nombre}: {', '.join(sorted(extra))}.")
        args: dict[str, str] = {}
        for clave, valor in argumentos.items():
            if valor is None or (clave in opcionales and valor == ""):
                continue
            if not isinstance(valor, str):
                raise AccionRechazada(f'El parámetro "{clave}" debe ser texto.')
            args[clave] = valor
        faltan = requeridos - set(args)
        if faltan:
            raise AccionRechazada(f"Faltan parámetros en {nombre}: {', '.join(sorted(faltan))}.")

        if nombre == "listar_proyectos":
            return self.listar_proyectos()

        proyecto, ruta, archivo = args.get("proyecto"), args.get("ruta"), args.get("archivo")
        if proyecto and ruta:
            raise AccionRechazada(
                f'En {nombre} indica el destino con "proyecto" o con "ruta", no con los dos.'
            )
        if not proyecto and not ruta:
            raise AccionRechazada(
                f'Falta el destino en {nombre}: "proyecto" (nombre o alias de proyectos.md) o '
                '"ruta" (ruta absoluta que indicó el usuario).'
            )
        if nombre == "abrir_archivo" and proyecto and not archivo:
            raise AccionRechazada("Faltan parámetros en abrir_archivo: archivo.")

        if nombre == "abrir_carpeta":
            return self.abrir_carpeta(proyecto, ruta=ruta)
        if nombre == "abrir_archivo":
            return self.abrir_archivo(proyecto, archivo, ruta=ruta)
        if nombre == "abrir_proyecto_vscode":
            return self.abrir_proyecto_vscode(proyecto, archivo, ruta=ruta)
        return self.iniciar_asistente(proyecto, args.get("instruccion"), ruta=ruta)

    # ---------- validación ----------

    def _buscar_proyecto(self, nombre: str) -> Proyecto:
        buscado = normalizar(nombre)
        coincidencias = [
            p for p in self._proyectos
            if buscado == normalizar(p.nombre) or buscado in {normalizar(a) for a in p.alias}
        ]
        if len(coincidencias) != 1:
            raise RutaNoPermitida(
                f'El proyecto "{nombre}" no está registrado en conocimiento/proyectos.md. '
                'Si el usuario dio una ruta absoluta, va en "ruta".'
            )
        return coincidencias[0]

    def validar_ruta(self, proyecto: str | None = None, archivo: str | None = None,
                     ruta: str | None = None) -> Path:
        """Ruta resuelta del destino (`proyecto` o `ruta`), o de `archivo` dentro de él.

        Aplica la política de rutas a todo: a la ruta del proyecto, a la del usuario y a la del
        archivo final. Si algo no existe, `RutaNoEncontrada` con nombres parecidos.
        """
        raices = self.raices()
        if proyecto is not None:
            p = self._buscar_proyecto(proyecto)
            _sin_caracteres_prohibidos(p.ruta)
            if not Path(p.ruta).is_absolute():
                raise RutaNoPermitida(f'La ruta registrada de "{p.nombre}" no es absoluta: {p.ruta}')
            origen = f'La ruta registrada de "{p.nombre}"'
            base = politica_de_ruta(p.ruta, raices, origen)
            exigir_existencia(base, raices, origen, " Corrígela en conocimiento/proyectos.md.")
        elif ruta is not None:
            base = politica_de_ruta(ruta, raices)
            exigir_existencia(base, raices, "La ruta")
        else:
            raise AccionRechazada('Falta el destino: "proyecto" o "ruta".')
        if archivo is None:
            return base

        if not base.is_dir():
            raise RutaNoPermitida(f'"{base}" es un archivo: "archivo" solo se usa con una carpeta.')
        _sin_caracteres_prohibidos(archivo)
        relativo = PureWindowsPath(archivo)
        if relativo.drive or relativo.root or Path(archivo).is_absolute():
            raise RutaNoPermitida(
                f"El archivo debe ser una ruta relativa dentro de la carpeta, no {archivo!r}."
            )
        destino = politica_de_ruta(base / archivo, raices, f'El archivo "{archivo}"')
        if not _dentro_de(destino, base):
            raise RutaNoPermitida(f'"{archivo}" queda fuera de "{base}".')
        exigir_existencia(destino, raices, f'El archivo "{archivo}"')
        if not destino.is_file():
            raise RutaNoPermitida(f'"{archivo}" no es un archivo dentro de "{base}".')
        return destino

    def _candidatos(self, programa: str) -> tuple[str, ...]:
        if programa == "editor":
            return candidatos_de_comando(self.config.comando_editor)
        if programa == "asistente":
            return candidatos_de_comando(self.config.comando_asistente, asistente=True)
        return EJECUTABLES[programa]

    def _comando_asistente(self) -> str:
        """El comando de iniciar_asistente tal como lo arma la configuración (para el modelo)."""
        nombre = Path(os.path.expandvars(self.config.comando_asistente)).stem
        argumentos = " ".join(f'"{a}"' if " " in a else a for a in self.config.argumentos_asistente)
        return f'wt -d "<ruta>" {nombre} {argumentos} ["<instrucción>"]'.replace("  ", " ")

    def _ejecutable(self, programa: str) -> str:
        """Ruta absoluta del programa. En simulación, si no está instalado en este equipo, se
        anota con su nombre (p. ej. `code.cmd`) para que el eval no dependa del equipo."""
        try:
            return self._buscar_ejecutable(programa)
        except AccionRechazada:
            if self.simular:
                return self._candidatos(programa)[0]
            raise

    def _buscar_ejecutable(self, programa: str) -> str:
        """Ruta absoluta del programa, probando sus candidatos en orden. Si no está, el motivo
        dice qué falta y qué campo de config.toml cambiar; no se ejecuta nada."""
        nombres: list[str] = []
        rutas: list[str] = []
        for candidato in self._candidatos(programa):
            if _es_ruta(candidato):
                # Ruta: solo vale si sus variables se expandieron a una ruta absoluta existente.
                ruta = os.path.expandvars(os.path.expanduser(candidato))
                rutas.append(ruta)
                if "%" not in ruta and os.path.isabs(ruta) and os.path.isfile(ruta):
                    return os.path.abspath(ruta)
            else:
                nombres.append(candidato)
                ruta = shutil.which(candidato)
                if ruta:
                    return os.path.abspath(ruta)
        if nombres:
            mensaje = f"no encontré {nombres[0]} en el PATH"
            if len(nombres) > 1:
                mensaje += f" (tampoco {', '.join(nombres[1:])})"
            if rutas:
                mensaje += f" ni en {' ni en '.join(rutas)}"
        else:
            mensaje = f'no encontré el programa "{rutas[0]}"'
        campo = CAMPO_DE_CONFIG.get(programa)
        if campo:
            valor = getattr(self.config, campo)
            mensaje += (f". Comprueba que está instalado o pon su nombre o su ruta absoluta en "
                        f'{campo} de config.toml (ahora: "{valor}")')
        else:
            mensaje += ". Comprueba que el programa está instalado"
        raise AccionRechazada(mensaje + ". No se ejecutó nada.")

    def _resultado_de(self, argv: list[str], codigos_ok: tuple[int, ...] = (0,)) -> Resultado:
        comando = _mostrar(argv)
        if self.simular:
            # El modelo recibe el mismo texto que en una ejecución real.
            self.simulados.append({"argv": list(argv), "comando": comando})
            return Resultado(f"hecho: {comando}")
        try:
            proceso = _lanzar(argv)
        except subprocess.TimeoutExpired:
            return Resultado(
                f"lanzado, pero no respondió en {TIEMPO_LIMITE_S} s: {comando} "
                "(puede que se haya abierto igualmente)"
            )
        if proceso.returncode in codigos_ok:
            return Resultado(f"hecho: {comando}")
        detalle = (proceso.stderr or "").strip() or f"código de salida {proceso.returncode}"
        return Resultado(f"falló: {comando} ({detalle})", es_error=True)

    # ---------- acciones ----------

    def listar_proyectos(self) -> Resultado:
        if not self._proyectos:
            return Resultado("No hay proyectos favoritos en conocimiento/proyectos.md. Se puede "
                             "abrir cualquier carpeta o archivo indicando su ruta absoluta.")
        lineas = ["Proyectos registrados en conocimiento/proyectos.md (favoritos):"]
        for p in self._proyectos:
            detalle = f"ruta: {p.ruta}"
            if p.archivo_principal:
                detalle += f"; archivo principal: {p.archivo_principal}"
            lineas.append(f"- {p.nombre}: {p.descripcion} ({detalle})")
        return Resultado("\n".join(lineas))

    def abrir_carpeta(self, proyecto: str | None = None, ruta: str | None = None) -> Resultado:
        destino = self.validar_ruta(proyecto, ruta=ruta)
        if not destino.is_dir():
            raise RutaNoPermitida(
                f'"{destino}" es un archivo, no una carpeta. Para abrirlo, usa abrir_archivo.'
            )
        # explorer.exe devuelve 1 aunque abra la carpeta.
        return self._resultado_de([self._ejecutable("explorer"), str(destino)], codigos_ok=(0, 1))

    def abrir_archivo(self, proyecto: str | None = None, archivo: str | None = None,
                      ruta: str | None = None) -> Resultado:
        destino = self.validar_ruta(proyecto, archivo, ruta=ruta)
        if destino.is_dir():
            raise RutaNoPermitida(
                f'"{destino}" es una carpeta, no un archivo. Para abrirla, usa abrir_carpeta.'
            )
        if destino.suffix.lower() in EXTENSIONES_EJECUTABLES:
            raise AccionRechazada(
                f'No abro archivos ejecutables ({destino.suffix}): "{destino.name}". '
                "Si quieres ejecutarlo, hazlo tú desde el Explorador."
            )
        comando = f'abrir "{destino}" con su programa predeterminado'
        if self.simular:
            self.simulados.append({"argv": None, "comando": comando})
        else:
            _abrir_con_predeterminado(destino)
        return Resultado(f"hecho: {comando}")

    def abrir_proyecto_vscode(self, proyecto: str | None = None, archivo: str | None = None,
                              ruta: str | None = None) -> Resultado:
        destino = self.validar_ruta(proyecto, ruta=ruta)
        if destino.is_file():
            # `ruta` apunta a un archivo: se abre su carpeta con ese archivo (A4).
            if archivo:
                raise RutaNoPermitida(f'"{destino}" es un archivo: "archivo" solo se usa con '
                                      "una carpeta.")
            argv = [self._ejecutable("editor"), str(destino.parent), str(destino)]
        else:
            argv = [self._ejecutable("editor"), str(destino)]
            if archivo:
                argv.append(str(self.validar_ruta(proyecto, archivo, ruta=ruta)))
        return self._resultado_de(argv)

    def iniciar_asistente(self, proyecto: str | None = None, instruccion: str | None = None,
                          ruta: str | None = None) -> Resultado:
        destino = self.validar_ruta(proyecto, ruta=ruta)
        if not destino.is_dir():
            raise RutaNoPermitida(
                f'"{destino}" es un archivo: el asistente de código se inicia en una carpeta.'
            )
        texto = sanear_instruccion(instruccion) if instruccion else None
        terminal = self._ejecutable("wt")
        asistente = self._ejecutable("asistente")
        argumentos = list(self.config.argumentos_asistente)
        argv = [terminal, "-d", str(destino), asistente, *argumentos]
        if texto:
            argv.append(texto)
        # El comando tal como se va a ejecutar (argumentos de config.toml incluidos) y la ruta
        # del programa del asistente.
        nombre = Path(asistente).stem
        partes = [f'wt -d "{destino}"', nombre, *(f'"{a}"' if " " in a else a for a in argumentos)]
        comando = " ".join(partes) + (f' "{texto}"' if texto else "")
        mensaje = (f"VOX Desk va a ejecutar:\n  {comando}\n  (asistente: {asistente})\n"
                   "¿Confirmas? (sí/no): ")
        if self.simular:
            self.confirmaciones_automaticas.append(mensaje)  # respondida "sí" automáticamente
        elif not self._confirmar(mensaje):
            return Resultado("cancelado por el usuario: no se ejecutó nada.")
        return self._resultado_de(argv)
