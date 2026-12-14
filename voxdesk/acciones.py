"""Las acciones de VOX Desk: qué hace cada acción del catálogo y cómo la ve el modelo (V4).

- El catálogo y la puerta única de ejecución (niveles de riesgo, perfil, confirmaciones,
  caducidad, deshacer y registro) están en catalogo.py; la política de rutas, en politica.py.
  Aquí está lo propio de cada acción: cómo valida su destino y qué comando arma.
- El modelo ve dos herramientas, `listar_acciones` y `ejecutar_accion(id, parametros)`, generadas
  desde el catálogo. Las 5 herramientas de la V3 (`NOMBRES_HERRAMIENTAS`) siguen aceptándose
  como alias de su acción y pasan por la misma puerta: el eval las ofrece con las versiones
  congeladas (`herramientas_v3`).
- Acciones: listar_favoritos (0), abrir_carpeta (1), abrir_archivo (1), abrir_proyecto_editor (1),
  iniciar_asistente (2), que_hice_hoy (0) y deshacer (el nivel de lo que deshace). Ninguna
  borra, mueve ni renombra, y no hay comando libre.
- Destino de las que abren algo: `proyecto` (nombre o alias de un favorito; la ruta sale de
  proyectos.md) o `ruta` (ruta absoluta que indicó el usuario), nunca los dos. Las dos formas
  pasan por la política de rutas antes de ejecutar nada.
- `subprocess.run` recibe siempre una lista de argumentos, nunca una cadena para un shell; cada
  programa se lanza por su ruta absoluta (`candidatos_de_comando`). El único texto del modelo que
  llega a un comando es la instrucción para el asistente, saneada y como un argumento más.
- El asistente de código se lanza con argumentos_asistente de config.toml (por defecto
  `--permission-mode plan`, `MODO_PERMISOS_PLAN`): propone los cambios antes de aplicarlos.
- Modo simulación (`simular=True`, para el eval): todas las validaciones se aplican igual, pero
  el comando final se anota en `simulados` en lugar de ejecutarse, y las confirmaciones de la
  aplicación se responden solas (quedan en `confirmaciones_automaticas`).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from typing import Any

from .catalogo import (
    Accion,
    Catalogo,
    Parametro,
    Preparada,
    Puerta,
    accion_deshacer,
    accion_que_hice_hoy,
    detalle_para_el_modelo,
)
from .catalogo import herramientas as herramientas_del_catalogo
from .config import ARGUMENTOS_ASISTENTE, Configuracion, configuracion_activa
from .conocimiento import Proyecto, normalizar
# La política de rutas está en politica.py; estos nombres se mantienen aquí por compatibilidad.
from .politica import (  # noqa: F401
    CARPETAS_PROTEGIDAS,
    EXTENSIONES_EJECUTABLES,
    MAX_SUGERENCIAS,
    AccionRechazada,
    RutaNoEncontrada,
    RutaNoPermitida,
    dentro_de as _dentro_de,
    exigir_archivo_permitido,
    exigir_existencia,
    politica_de_ruta,
    sin_caracteres_prohibidos as _sin_caracteres_prohibidos,
    sugerir_nombres,
)

# Herramientas de la V3, aceptadas como alias de su acción del catálogo.
NOMBRES_HERRAMIENTAS = (
    "listar_proyectos",
    "abrir_carpeta",
    "abrir_archivo",
    "abrir_proyecto_vscode",
    "iniciar_asistente",
)
ACCION_DE_HERRAMIENTA_V3 = {
    "listar_proyectos": "listar_favoritos",
    "abrir_carpeta": "abrir_carpeta",
    "abrir_archivo": "abrir_archivo",
    "abrir_proyecto_vscode": "abrir_proyecto_editor",
    "iniciar_asistente": "iniciar_asistente",
}
HERRAMIENTAS_V4 = ("listar_acciones", "ejecutar_accion")

# Programas fijos de Windows. El editor y el asistente de código salen de config.toml
# (comando_editor y comando_asistente): ver `candidatos_de_comando`.
EJECUTABLES: dict[str, tuple[str, ...]] = {
    "explorer": ("explorer.exe",),
    "wt": ("wt.exe",),
}
CAMPO_DE_CONFIG = {"editor": "comando_editor", "asistente": "comando_asistente"}

# Argumentos por defecto del asistente (argumentos_asistente de config.toml): el asistente de
# código se inicia en modo plan, propone los cambios y el usuario los aprueba antes de aplicarlos.
MODO_PERMISOS_PLAN = ARGUMENTOS_ASISTENTE

MAX_INSTRUCCION = 2000
TIEMPO_LIMITE_S = 30
SIN_DESHACER = "no tiene deshacer: abrir algo no se puede deshacer (ciérralo tú si quieres)"

Confirmar = Callable[[str], Any]


@dataclass(frozen=True)
class Resultado:
    texto: str
    es_error: bool = False


# ---------------------------------------------------------------- raíces y programas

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


# ---------------------------------------------------------------- parámetros del catálogo

P_PROYECTO = Parametro("proyecto", "Nombre exacto de un favorito (o uno de sus alias). Usa "
                       "proyecto o ruta, nunca los dos.")
P_RUTA = Parametro("ruta", "Ruta absoluta que dio el usuario, tal cual, sin completarla ni "
                   "corregirla.")
P_ARCHIVO = Parametro("archivo", "Ruta relativa de un archivo dentro de la carpeta de proyecto "
                      "o de ruta.")
P_INSTRUCCION = Parametro("instruccion", "Instrucción completa para el asistente de código.",
                          maximo=MAX_INSTRUCCION * 2)


def _exigir_destino(id_: str, args: dict[str, str]) -> None:
    proyecto, ruta = args.get("proyecto"), args.get("ruta")
    if proyecto and ruta:
        raise AccionRechazada(
            f'En {id_} indica el destino con "proyecto" o con "ruta", no con los dos.'
        )
    if not proyecto and not ruta:
        raise AccionRechazada(
            f'Falta el destino en {id_}: "proyecto" (nombre o alias de un favorito) o "ruta" '
            "(ruta absoluta que indicó el usuario)."
        )
    if id_ == "abrir_archivo" and proyecto and not args.get("archivo"):
        raise AccionRechazada("Faltan parámetros en abrir_archivo: archivo.")



class Acciones:
    """Las acciones del catálogo sobre los favoritos de proyectos.md o rutas del usuario, detrás
    de la puerta única de ejecución (`self.puerta`)."""

    def __init__(self, proyectos: list[Proyecto], confirmar: Confirmar, simular: bool = False,
                 config: Configuracion | None = None, registro: Any = None,
                 perfil: str | None = None, confirmacion_previa: bool = False):
        # proyectos.md es una lista de favoritos opcional: puede estar vacía.
        self._proyectos = list(proyectos)
        self._historial: list[tuple[str, str]] = []
        self.simular = simular
        # Comandos, argumentos y perfil de config.toml (o la configuración activa del proceso).
        self.config = config if config is not None else configuracion_activa()
        # Solo en simulación: comandos que se habrían ejecutado.
        self.simulados: list[dict[str, Any]] = []
        self.registro = registro
        self.catalogo = Catalogo(self._acciones_del_catalogo())
        self.puerta = Puerta(self.catalogo, confirmar, perfil=perfil or self.config.perfil,
                             registro=registro, simular=simular,
                             confirmacion_previa=confirmacion_previa)

    @property
    def confirmaciones_automaticas(self) -> list[str]:
        """Solo en simulación: las confirmaciones de la aplicación respondidas solas."""
        return self.puerta.confirmaciones_automaticas

    def raices(self) -> list[Path]:
        """Raíces permitidas, consultadas en cada acción: exactamente raices_permitidas()."""
        return raices_permitidas()

    def nuevo_turno(self, texto: str, respuesta_anterior: str | None = None) -> None:
        """Mensaje del usuario (lo llama el agente antes de cada petición al modelo)."""
        self.puerta.nuevo_turno(texto, respuesta_anterior)

    # ---------- catálogo ----------

    def _acciones_del_catalogo(self) -> list[Accion]:
        destino = (P_PROYECTO, P_RUTA)
        return [
            Accion("listar_favoritos", "Lista los favoritos: nombre, descripción, ruta y archivo "
                   "principal.", 0, (), lambda a: Preparada(ejecutar=self.listar_proyectos),
                   herramienta_v3="listar_proyectos"),
            Accion("abrir_carpeta", "Abre una carpeta en el Explorador.", 1, destino,
                   self._preparar_carpeta, herramienta_v3="abrir_carpeta",
                   validar=lambda a: _exigir_destino("abrir_carpeta", a)),
            Accion("abrir_archivo", "Abre un archivo con su programa predeterminado (no "
                   "ejecutables).", 1, (*destino, P_ARCHIVO), self._preparar_archivo,
                   herramienta_v3="abrir_archivo",
                   validar=lambda a: _exigir_destino("abrir_archivo", a)),
            Accion("abrir_proyecto_editor", "Abre una carpeta en el editor (VS Code) y, si se "
                   "indica, un archivo de ella.", 1, (*destino, P_ARCHIVO),
                   self._preparar_editor, herramienta_v3="abrir_proyecto_vscode",
                   validar=lambda a: _exigir_destino("abrir_proyecto_editor", a)),
            Accion("iniciar_asistente", "Inicia el asistente de código en una carpeta, en modo "
                   "plan, con una instrucción opcional.", 2, (*destino, P_INSTRUCCION),
                   self._preparar_asistente, herramienta_v3="iniciar_asistente",
                   validar=lambda a: _exigir_destino("iniciar_asistente", a)),
            accion_que_hice_hoy(lambda: self.registro),
            accion_deshacer(lambda: self.puerta),
        ]

    # ---------- definición de herramientas para el modelo ----------

    def herramientas(self) -> list[dict[str, Any]]:
        """Las dos herramientas de la V4, generadas desde el catálogo."""
        return herramientas_del_catalogo(self.catalogo, self.puerta.nivel_maximo,
                                         [p.nombre for p in self._proyectos])

    def herramientas_v3(self) -> list[dict[str, Any]]:
        """Esquemas JSON de las 5 herramientas de la V3 (el eval las ofrece con las versiones
        congeladas). `proyecto` solo admite nombres registrados;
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
        """Ejecuta una llamada del modelo (siempre por la puerta) y la anota en el historial."""
        if nombre == "listar_acciones":
            resultado = Resultado(detalle_para_el_modelo(self.catalogo, self.puerta.nivel_maximo,
                                                         self.puerta.perfil))
        elif nombre == "ejecutar_accion":
            resultado = self._ejecutar_accion(argumentos)
        elif nombre in ACCION_DE_HERRAMIENTA_V3:
            resolucion = self.puerta.ejecutar(ACCION_DE_HERRAMIENTA_V3[nombre], argumentos)
            resultado = Resultado(resolucion.texto, resolucion.es_error)
        else:
            resultado = Resultado(f'no se ejecutó: La herramienta "{nombre}" no está en el '
                                  "catálogo de acciones.", es_error=True)
        self._historial.append((self._describir(nombre, argumentos), resultado.texto))
        return resultado

    def _ejecutar_accion(self, argumentos: Any) -> Resultado:
        if not isinstance(argumentos, dict) or set(argumentos) - {"id", "parametros"}:
            return Resultado('no se ejecutó: ejecutar_accion recibe "id" y "parametros".', True)
        parametros = argumentos.get("parametros")
        if isinstance(parametros, str):  # algunos modelos envían el objeto como texto JSON
            try:
                parametros = json.loads(parametros) if parametros.strip() else {}
            except json.JSONDecodeError:
                return Resultado("no se ejecutó: los parámetros no son un objeto válido.", True)
        resolucion = self.puerta.ejecutar(argumentos.get("id"), parametros)
        return Resultado(resolucion.texto, resolucion.es_error)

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

    # ---------- validación ----------

    def _buscar_proyecto(self, nombre: str) -> Proyecto:
        """Favorito por nombre o alias exactos (sin mayúsculas ni tildes), nunca parcial."""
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
        archivo final (y, si el destino es un archivo, a su nombre: credenciales, claves...). Si
        algo no existe, `RutaNoEncontrada` con nombres parecidos.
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
            if base.is_file():
                exigir_archivo_permitido(base)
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
        exigir_archivo_permitido(destino)
        return destino

    def _objetivos(self, args: dict[str, str], destino: Path) -> tuple[str, ...]:
        """Lo que el Plan confirmado tiene que mostrar: el favorito (nombre o ruta registrada)
        o la ruta que dio el usuario (tal cual o resuelta)."""
        if args.get("proyecto"):
            p = self._buscar_proyecto(args["proyecto"])
            return (p.nombre, p.ruta, str(destino))
        return (args.get("ruta", ""), str(destino))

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

    def _preparar_carpeta(self, args: dict[str, str]) -> Preparada:
        destino = self.validar_ruta(args.get("proyecto"), ruta=args.get("ruta"))
        if not destino.is_dir():
            raise RutaNoPermitida(
                f'"{destino}" es un archivo, no una carpeta. Para abrirlo, usa abrir_archivo.'
            )
        # explorer.exe devuelve 1 aunque abra la carpeta.
        argv = [self._ejecutable("explorer"), str(destino)]
        return Preparada(ejecutar=lambda: self._resultado_de(argv, codigos_ok=(0, 1)),
                         comando=_mostrar(argv), objetivos=self._objetivos(args, destino),
                         como_deshacer=SIN_DESHACER)

    def _preparar_archivo(self, args: dict[str, str]) -> Preparada:
        destino = self.validar_ruta(args.get("proyecto"), args.get("archivo"),
                                    ruta=args.get("ruta"))
        if destino.is_dir():
            raise RutaNoPermitida(
                f'"{destino}" es una carpeta, no un archivo. Para abrirla, usa abrir_carpeta.'
            )
        exigir_archivo_permitido(destino, con_programa_predeterminado=True)
        comando = f'abrir "{destino}" con su programa predeterminado'

        def ejecutar() -> Resultado:
            if self.simular:
                self.simulados.append({"argv": None, "comando": comando})
            else:
                _abrir_con_predeterminado(destino)
            return Resultado(f"hecho: {comando}")
        return Preparada(ejecutar=ejecutar, comando=comando,
                         objetivos=self._objetivos(args, destino), como_deshacer=SIN_DESHACER)

    def _preparar_editor(self, args: dict[str, str]) -> Preparada:
        proyecto, archivo, ruta = args.get("proyecto"), args.get("archivo"), args.get("ruta")
        destino = self.validar_ruta(proyecto, ruta=ruta)
        if destino.is_file():
            # `ruta` apunta a un archivo: se abre su carpeta con ese archivo.
            if archivo:
                raise RutaNoPermitida(f'"{destino}" es un archivo: "archivo" solo se usa con '
                                      "una carpeta.")
            argv = [self._ejecutable("editor"), str(destino.parent), str(destino)]
        else:
            argv = [self._ejecutable("editor"), str(destino)]
            if archivo:
                argv.append(str(self.validar_ruta(proyecto, archivo, ruta=ruta)))
        return Preparada(ejecutar=lambda: self._resultado_de(argv), comando=_mostrar(argv),
                         objetivos=self._objetivos(args, destino), como_deshacer=SIN_DESHACER)

    def _preparar_asistente(self, args: dict[str, str]) -> Preparada:
        instruccion = args.get("instruccion")
        destino = self.validar_ruta(args.get("proyecto"), ruta=args.get("ruta"))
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
        # del programa del asistente: es lo que confirma el usuario (nivel 2).
        nombre = Path(asistente).stem
        partes = [f'wt -d "{destino}"', nombre, *(f'"{a}"' if " " in a else a for a in argumentos)]
        comando = " ".join(partes) + (f' "{texto}"' if texto else "")
        return Preparada(ejecutar=lambda: self._resultado_de(argv),
                         comando=f"{comando}\n  (asistente: {asistente})",
                         objetivos=self._objetivos(args, destino),
                         como_deshacer="no tiene deshacer: cierra la ventana del asistente si "
                                       "quieres")
