"""Las únicas acciones que VOX Desk puede ejecutar.

Reglas de seguridad aplicadas aquí, no en el modelo:
- Las herramientas reciben el *nombre* de un proyecto; la ruta sale siempre de proyectos.md.
- `validar_ruta` es la única puerta hacia `_lanzar` (subprocess) y `_abrir_con_predeterminado`
  (os.startfile). Una ruta no registrada o fuera del proyecto lanza `RutaNoPermitida` antes.
- `subprocess.run` recibe siempre una lista de argumentos, nunca una cadena para un shell.
- Cada programa se lanza por su ruta absoluta, buscada en el PATH con nombre y extensión
  exactos o, como respaldo, en ubicaciones fijas (`EJECUTABLES`). Si no está, no se ejecuta nada.
- No hay herramientas de borrar, mover, renombrar ni de comando libre.
- `iniciar_claude_code` pide confirmación al usuario en código, siempre, y lanza Claude Code con
  `--permission-mode plan` (`MODO_PERMISOS_CLAUDE`): Claude Code propone los cambios antes de
  aplicarlos, sea cual sea el modo de permisos que tenga configurado el usuario.
- Modo simulación (`simular=True`, para el eval): todas las validaciones se aplican igual, pero
  el comando final se anota en `simulados` en lugar de ejecutarse, y la confirmación de
  `iniciar_claude_code` se responde "sí" automáticamente (queda en `confirmaciones_automaticas`).
"""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from typing import Any

from .conocimiento import Proyecto, normalizar

NOMBRES_HERRAMIENTAS = (
    "listar_proyectos",
    "abrir_carpeta",
    "abrir_archivo",
    "abrir_proyecto_vscode",
    "iniciar_claude_code",
)

# Parámetros (obligatorios, opcionales) de cada herramienta.
_PARAMETROS: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    "listar_proyectos": (frozenset(), frozenset()),
    "abrir_carpeta": (frozenset({"proyecto"}), frozenset()),
    "abrir_archivo": (frozenset({"proyecto", "archivo"}), frozenset()),
    "abrir_proyecto_vscode": (frozenset({"proyecto"}), frozenset({"archivo"})),
    "iniciar_claude_code": (frozenset({"proyecto"}), frozenset({"instruccion"})),
}

# `code` y `claude` son archivos .cmd: Windows los ejecuta a través de cmd.exe aunque
# subprocess no use un shell, y cmd.exe interpreta estos caracteres. Se rechazan en rutas.
CARACTERES_PROHIBIDOS = frozenset('"&|<>^%!\r\n')

# Candidatos de cada programa, en orden de preferencia:
# - un nombre de archivo (sin carpeta) se busca en el PATH con shutil.which;
# - una ruta (con carpeta) se comprueba directamente en disco tras expandir sus variables de
#   entorno (%APPDATA%, %USERPROFILE%). Es el respaldo cuando el PATH no la incluye.
# Nunca el nombre sin extensión: en Windows, shutil.which("code") puede devolver el script
# `code` (sin extensión) de Microsoft VS Code\bin, que CreateProcess no puede ejecutar
# ([WinError 193] %1 no es una aplicación Win32 válida). Lo mismo pasa con `claude` en npm.
EJECUTABLES: dict[str, tuple[str, ...]] = {
    "explorer": ("explorer.exe",),
    "code": ("code.cmd", "code.exe"),
    "claude": (
        "claude.cmd",
        "claude.exe",
        r"%APPDATA%\npm\claude.cmd",
        r"%USERPROFILE%\.local\bin\claude.exe",
    ),
    "wt": ("wt.exe",),
}

# Extensiones que os.startfile ejecutaría en lugar de abrir.
EXTENSIONES_EJECUTABLES = frozenset({
    ".exe", ".bat", ".cmd", ".com", ".ps1", ".psm1", ".psd1", ".vbs", ".vbe", ".js", ".jse",
    ".wsf", ".wsh", ".ws", ".msi", ".msp", ".msix", ".appx", ".lnk", ".url", ".scr", ".pif",
    ".reg", ".hta", ".cpl", ".jar", ".application", ".gadget", ".inf", ".sct", ".scf",
})

# Claude Code se inicia siempre en modo plan: propone los cambios y el usuario los aprueba antes
# de que se apliquen. No depende de la configuración de permisos del usuario.
MODO_PERMISOS_CLAUDE = ("--permission-mode", "plan")

MAX_INSTRUCCION = 2000
TIEMPO_LIMITE_S = 30

Confirmar = Callable[[str], bool]


class AccionRechazada(Exception):
    """La acción no se ejecuta; el mensaje se devuelve literal al modelo y al usuario."""


class RutaNoPermitida(AccionRechazada):
    """La ruta no está registrada en proyectos.md o sale de la carpeta del proyecto."""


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


def sanear_instruccion(texto: str) -> str:
    """Prepara la instrucción para `wt ... claude "<instrucción>"`.

    `;` separa comandos en Windows Terminal y `" & | < > ^ % !` son especiales para cmd.exe
    (claude es un .cmd), así que se sustituyen o se quitan. Los saltos de línea pasan a espacios.
    """
    if not isinstance(texto, str):
        raise AccionRechazada("La instrucción para Claude Code debe ser texto.")
    limpio = " ".join(texto.split())
    limpio = limpio.replace('"', "'").replace(";", ",").replace("&", " y ")
    limpio = "".join(c for c in limpio if c not in "|<>^%!")
    limpio = " ".join(limpio.split())
    if len(limpio) > MAX_INSTRUCCION:
        raise AccionRechazada(
            f"La instrucción para Claude Code es demasiado larga ({len(limpio)} caracteres; "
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
    """Catálogo cerrado de herramientas sobre los proyectos registrados."""

    def __init__(self, proyectos: list[Proyecto], confirmar: Confirmar, simular: bool = False):
        if not proyectos:
            raise ValueError("conocimiento/proyectos.md no tiene ningún proyecto registrado.")
        self._proyectos = list(proyectos)
        self._confirmar = confirmar
        self._historial: list[tuple[str, str]] = []
        self.simular = simular
        # Solo en simulación: comandos que se habrían ejecutado y confirmaciones respondidas solas.
        self.simulados: list[dict[str, Any]] = []
        self.confirmaciones_automaticas: list[str] = []

    # ---------- definición de herramientas para el modelo ----------

    def herramientas(self) -> list[dict[str, Any]]:
        """Esquemas JSON de las 5 herramientas. `proyecto` solo admite nombres registrados."""
        proyecto = {
            "type": "string",
            "enum": [p.nombre for p in self._proyectos],
            "description": "Nombre exacto del proyecto tal como aparece en proyectos.md.",
        }

        def esquema(propiedades: dict[str, Any], requeridos: list[str]) -> dict[str, Any]:
            return {
                "type": "object",
                "properties": propiedades,
                "required": requeridos,
                "additionalProperties": False,
            }

        return [
            {
                "name": "listar_proyectos",
                "description": "A9. Devuelve los proyectos registrados en proyectos.md "
                               "(nombre, descripción, ruta y archivo principal).",
                "input_schema": esquema({}, []),
            },
            {
                "name": "abrir_carpeta",
                "description": "A1. Abre la carpeta del proyecto en el Explorador de archivos.",
                "input_schema": esquema({"proyecto": proyecto}, ["proyecto"]),
            },
            {
                "name": "abrir_archivo",
                "description": "A2. Abre un archivo del proyecto con su programa predeterminado "
                               "(PDF, imagen, HTML...). No abre ejecutables.",
                "input_schema": esquema(
                    {
                        "proyecto": proyecto,
                        "archivo": {
                            "type": "string",
                            "description": "Ruta relativa del archivo dentro de la carpeta del "
                                           "proyecto, por ejemplo el archivo principal.",
                        },
                    },
                    ["proyecto", "archivo"],
                ),
            },
            {
                "name": "abrir_proyecto_vscode",
                "description": "A3/A4. Abre el proyecto en VS Code y, opcionalmente, un archivo "
                               "concreto dentro de él.",
                "input_schema": esquema(
                    {
                        "proyecto": proyecto,
                        "archivo": {
                            "type": "string",
                            "description": "Opcional. Ruta relativa del archivo a abrir dentro "
                                           "del proyecto.",
                        },
                    },
                    ["proyecto"],
                ),
            },
            {
                "name": "iniciar_claude_code",
                "description": "A5/A6. Abre Windows Terminal en la carpeta del proyecto con "
                               "Claude Code en modo plan (--permission-mode plan), opcionalmente "
                               "con una instrucción de programación. La aplicación pide "
                               "confirmación al usuario antes de ejecutarlo.",
                "input_schema": esquema(
                    {
                        "proyecto": proyecto,
                        "instruccion": {
                            "type": "string",
                            "description": "Opcional. Instrucción completa para Claude Code: "
                                           "dónde, qué, resultado esperado, límites y "
                                           "'Muéstrame los cambios antes de aplicarlos.'",
                        },
                    },
                    ["proyecto"],
                ),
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
        if nombre == "abrir_carpeta":
            return self.abrir_carpeta(args["proyecto"])
        if nombre == "abrir_archivo":
            return self.abrir_archivo(args["proyecto"], args["archivo"])
        if nombre == "abrir_proyecto_vscode":
            return self.abrir_proyecto_vscode(args["proyecto"], args.get("archivo"))
        return self.iniciar_claude_code(args["proyecto"], args.get("instruccion"))

    # ---------- validación ----------

    def _buscar_proyecto(self, nombre: str) -> Proyecto:
        buscado = normalizar(nombre)
        coincidencias = [
            p for p in self._proyectos
            if buscado == normalizar(p.nombre) or buscado in {normalizar(a) for a in p.alias}
        ]
        if len(coincidencias) != 1:
            raise RutaNoPermitida(
                f'El proyecto "{nombre}" no está registrado en conocimiento/proyectos.md.'
            )
        return coincidencias[0]

    def validar_ruta(self, proyecto: str, archivo: str | None = None) -> Path:
        """Ruta absoluta y resuelta de un proyecto registrado (o de un archivo dentro de él)."""
        p = self._buscar_proyecto(proyecto)
        _sin_caracteres_prohibidos(p.ruta)
        raiz = Path(p.ruta)
        if not raiz.is_absolute():
            raise RutaNoPermitida(f'La ruta registrada de "{p.nombre}" no es absoluta: {p.ruta}')
        if not raiz.is_dir():
            raise RutaNoPermitida(
                f'La ruta registrada de "{p.nombre}" no existe en disco: {p.ruta}. '
                "Corrígela en conocimiento/proyectos.md."
            )
        raiz = raiz.resolve()
        if archivo is None:
            return raiz

        _sin_caracteres_prohibidos(archivo)
        relativo = PureWindowsPath(archivo)
        if relativo.drive or relativo.root or Path(archivo).is_absolute():
            raise RutaNoPermitida(
                f"El archivo debe ser una ruta relativa dentro del proyecto, no {archivo!r}."
            )
        destino = (raiz / archivo).resolve()
        if not _dentro_de(destino, raiz):
            raise RutaNoPermitida(f'"{archivo}" queda fuera de la carpeta de "{p.nombre}".')
        if not destino.is_file():
            raise RutaNoPermitida(f'No existe el archivo "{archivo}" en "{p.nombre}".')
        return destino

    def _ejecutable(self, programa: str) -> str:
        """Ruta absoluta del programa. En simulación, si no está instalado en este equipo, se
        anota con su nombre (p. ej. `code.cmd`) para que el eval no dependa del equipo."""
        try:
            return self._buscar_ejecutable(programa)
        except AccionRechazada:
            if self.simular:
                return EJECUTABLES[programa][0]
            raise

    @staticmethod
    def _buscar_ejecutable(programa: str) -> str:
        """Ruta absoluta del programa, probando los candidatos de `EJECUTABLES` en orden."""
        nombres: list[str] = []
        rutas: list[str] = []
        for candidato in EJECUTABLES[programa]:
            if os.path.dirname(candidato):
                # Ruta fija: solo vale si todas sus variables se expandieron a una ruta absoluta.
                ruta = os.path.expandvars(candidato)
                rutas.append(ruta)
                if "%" not in ruta and os.path.isabs(ruta) and os.path.isfile(ruta):
                    return os.path.abspath(ruta)
            else:
                nombres.append(candidato)
                ruta = shutil.which(candidato)
                if ruta:
                    return os.path.abspath(ruta)
        mensaje = f"no encontré {nombres[0]} en el PATH"
        if len(nombres) > 1:
            mensaje += f" (tampoco {', '.join(nombres[1:])})"
        if rutas:
            mensaje += f" ni en {' ni en '.join(rutas)}"
        raise AccionRechazada(f"{mensaje}. Comprueba que el programa está instalado.")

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
        lineas = ["Proyectos registrados en conocimiento/proyectos.md:"]
        for p in self._proyectos:
            detalle = f"ruta: {p.ruta}"
            if p.archivo_principal:
                detalle += f"; archivo principal: {p.archivo_principal}"
            lineas.append(f"- {p.nombre}: {p.descripcion} ({detalle})")
        return Resultado("\n".join(lineas))

    def abrir_carpeta(self, proyecto: str) -> Resultado:
        ruta = self.validar_ruta(proyecto)
        # explorer.exe devuelve 1 aunque abra la carpeta.
        return self._resultado_de([self._ejecutable("explorer"), str(ruta)], codigos_ok=(0, 1))

    def abrir_archivo(self, proyecto: str, archivo: str) -> Resultado:
        ruta = self.validar_ruta(proyecto, archivo)
        if ruta.suffix.lower() in EXTENSIONES_EJECUTABLES:
            raise AccionRechazada(
                f'No abro archivos ejecutables ({ruta.suffix}): "{ruta.name}". '
                "Si quieres ejecutarlo, hazlo tú desde el Explorador."
            )
        comando = f'abrir "{ruta}" con su programa predeterminado'
        if self.simular:
            self.simulados.append({"argv": None, "comando": comando})
        else:
            _abrir_con_predeterminado(ruta)
        return Resultado(f"hecho: {comando}")

    def abrir_proyecto_vscode(self, proyecto: str, archivo: str | None = None) -> Resultado:
        raiz = self.validar_ruta(proyecto)
        argv = [self._ejecutable("code"), str(raiz)]
        if archivo:
            argv.append(str(self.validar_ruta(proyecto, archivo)))
        return self._resultado_de(argv)

    def iniciar_claude_code(self, proyecto: str, instruccion: str | None = None) -> Resultado:
        ruta = self.validar_ruta(proyecto)
        texto = sanear_instruccion(instruccion) if instruccion else None
        argv = [self._ejecutable("wt"), "-d", str(ruta), self._ejecutable("claude"),
                *MODO_PERMISOS_CLAUDE]
        if texto:
            argv.append(texto)
        comando = f'wt -d "{ruta}" claude {" ".join(MODO_PERMISOS_CLAUDE)}' + (
            f' "{texto}"' if texto else ""
        )
        mensaje = f"VOX Desk va a ejecutar:\n  {comando}\n¿Confirmas? (sí/no): "
        if self.simular:
            self.confirmaciones_automaticas.append(mensaje)  # respondida "sí" automáticamente
        elif not self._confirmar(mensaje):
            return Resultado("cancelado por el usuario: no se ejecutó nada.")
        return self._resultado_de(argv)
