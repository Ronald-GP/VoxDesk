"""Configuración de VOX Desk: config.toml en la carpeta de la app (o la ruta de VOXDESK_CONFIG).

config.toml no se sube a git; config.ejemplo.toml explica cada campo. Si no existe, se usan los
valores por defecto. Al cargar se valida todo: lo que no sirve se descarta con un aviso y la
aplicación sigue con el resto. Un error de sintaxis TOML lanza `ErrorConfiguracion` con la línea.
"""

from __future__ import annotations

import os
import re
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DIR_APP = Path(__file__).resolve().parent.parent
ARCHIVO_POR_DEFECTO = DIR_APP / "config.toml"
VARIABLE_ENTORNO = "VOXDESK_CONFIG"

MODELO_POR_DEFECTO = "claude-opus-5-5"
ESFUERZO_POR_DEFECTO = "low"  # órdenes cortas: prioriza la latencia
ESFUERZOS = ("low", "medium", "high", "xhigh", "max")
COMANDO_EDITOR = "code"
COMANDO_ASISTENTE = "claude"
# El asistente de código se inicia en modo plan: propone los cambios y el usuario los aprueba
# antes de que se apliquen, sea cual sea el modo de permisos que tenga configurado.
ARGUMENTOS_ASISTENTE = ("--permission-mode", "plan")

# `code` y el asistente de código suelen ser archivos .cmd: Windows los ejecuta a través de
# cmd.exe aunque subprocess no use un shell, y cmd.exe interpreta estos caracteres. Se
# rechazan en rutas, comandos y argumentos.
CARACTERES_PROHIBIDOS = frozenset('"&|<>^%!\r\n')

# Carpetas que nunca se abren, aunque estén dentro de una raíz permitida: datos de programas y
# credenciales. Se comparan sin distinguir mayúsculas con cada parte de la ruta.
CARPETAS_PROTEGIDAS = ("AppData", ".ssh", ".gnupg", ".aws", ".azure", ".docker", ".kube")
PROTEGIDAS = frozenset(nombre.casefold() for nombre in CARPETAS_PROTEGIDAS)

CAMPOS = ("nombre_usuario", "raices_permitidas", "comando_editor", "comando_asistente",
          "argumentos_asistente", "modelo", "esfuerzo")


class ErrorConfiguracion(Exception):
    """config.toml no se puede leer (sintaxis TOML, codificación...). El mensaje es para el usuario."""


@dataclass(frozen=True)
class Configuracion:
    nombre_usuario: str = ""
    # Raíces ya validadas y resueltas. Vacío: la carpeta personal.
    raices: tuple[Path, ...] = ()
    comando_editor: str = COMANDO_EDITOR
    comando_asistente: str = COMANDO_ASISTENTE
    argumentos_asistente: tuple[str, ...] = ARGUMENTOS_ASISTENTE
    modelo: str = MODELO_POR_DEFECTO
    esfuerzo: str = ESFUERZO_POR_DEFECTO
    archivo: Path | None = None  # de dónde se leyó; None si son los valores por defecto
    avisos: tuple[str, ...] = ()

    def raices_permitidas(self) -> list[Path]:
        return list(self.raices) or [Path.home().resolve()]


# ---------------------------------------------------------------- rutas

def ruta_configuracion() -> Path:
    """config.toml de la app, o el archivo que indique la variable de entorno VOXDESK_CONFIG."""
    valor = os.environ.get(VARIABLE_ENTORNO, "").strip()
    return Path(os.path.expanduser(valor)) if valor else ARCHIVO_POR_DEFECTO


def _dentro_de(ruta: Path, carpeta: Path) -> bool:
    r = os.path.normcase(str(ruta))
    c = os.path.normcase(str(carpeta))
    try:
        return os.path.commonpath([r, c]) == c
    except ValueError:  # unidades distintas
        return False


def carpetas_de_sistema() -> list[Path]:
    """Carpetas del sistema operativo que nunca pueden ser una raíz ni estar dentro de una."""
    if sys.platform == "win32":
        nombres = ("SystemRoot", "windir", "ProgramFiles", "ProgramFiles(x86)", "ProgramW6432",
                   "ProgramData")
        candidatas = [os.environ.get(n, "") for n in nombres]
        candidatas += [r"C:\Windows", r"C:\Program Files", r"C:\Program Files (x86)",
                       r"C:\ProgramData"]
    else:
        candidatas = ["/etc", "/usr", "/bin", "/sbin", "/lib", "/lib64", "/boot", "/dev",
                      "/proc", "/sys", "/var", "/root"]
    vistas: list[Path] = []
    for candidata in candidatas:
        if candidata and Path(candidata) not in vistas:
            vistas.append(Path(candidata))
    return vistas


def validar_raiz(texto: Any) -> tuple[Path | None, str | None]:
    """(raíz resuelta, None) si sirve como raíz permitida; si no, (None, motivo)."""
    if not isinstance(texto, str) or not texto.strip():
        return None, f"la raíz {texto!r} no es una ruta"
    original = texto.strip()
    if any(c in CARACTERES_PROHIBIDOS for c in original):
        return None, f'la raíz "{original}" contiene caracteres no permitidos'
    expandida = Path(os.path.expandvars(os.path.expanduser(original)))
    if not expandida.is_absolute():
        return None, f'la raíz "{original}" no es una ruta absoluta (usa C:/... o ~/...)'
    if ".." in expandida.parts:
        return None, f'la raíz "{original}" contiene ".."'
    try:
        resuelta = expandida.resolve()
    except (OSError, RuntimeError):
        return None, f'la raíz "{original}" no es una ruta válida'
    if resuelta == Path(resuelta.anchor):
        return None, f'la raíz "{original}" es la raíz de una unidad; indica una carpeta concreta'
    if not resuelta.is_dir():
        return None, f'la raíz "{original}" no existe o no es una carpeta'
    protegida = next((p for p in resuelta.parts if p.casefold() in PROTEGIDAS), None)
    if protegida:
        return None, f'la raíz "{original}" está dentro de "{protegida}", una carpeta protegida'
    for sistema in carpetas_de_sistema():
        if _dentro_de(resuelta, sistema):
            return None, f'la raíz "{original}" es o está dentro de una carpeta del sistema ({sistema})'
    return resuelta, None


def validar_comando(texto: Any) -> str | None:
    """Motivo por el que un comando de config.toml no sirve, o None si sirve."""
    if not isinstance(texto, str) or not texto.strip():
        return "debe ser un nombre de programa o una ruta absoluta"
    if any(c in CARACTERES_PROHIBIDOS for c in texto):
        return "contiene caracteres no permitidos"
    return None


# ---------------------------------------------------------------- carga

_LINEA = re.compile(r"\s*\(at line (\d+), column (\d+)\)\s*$")


def _error_de_sintaxis(archivo: Path, texto: str, error: tomllib.TOMLDecodeError) -> str:
    mensaje = str(error)
    coincidencia = _LINEA.search(mensaje)
    if not coincidencia:
        return f"{archivo} tiene un error de sintaxis TOML: {mensaje}."
    linea, columna = int(coincidencia.group(1)), int(coincidencia.group(2))
    detalle = mensaje[: coincidencia.start()]
    lineas = texto.splitlines()
    contenido = lineas[linea - 1].strip() if 0 < linea <= len(lineas) else ""
    return (f"{archivo} tiene un error de sintaxis TOML en la línea {linea}, columna {columna}: "
            f"{detalle}." + (f" Línea {linea}: {contenido}" if contenido else "")
            + " Corrígelo, o bórralo para que VOX Desk lo vuelva a crear.")


def _texto(datos: dict[str, Any], campo: str, defecto: str, avisos: list[str]) -> str:
    valor = datos.get(campo, defecto)
    if not isinstance(valor, str) or not valor.strip():
        avisos.append(f'{campo} debe ser un texto no vacío; se usa "{defecto}".')
        return defecto
    return valor.strip()


def desde_datos(datos: dict[str, Any], archivo: Path | None = None) -> Configuracion:
    """Configuración validada a partir de los datos ya leídos del TOML."""
    avisos: list[str] = []
    for campo in datos:
        if campo not in CAMPOS:
            avisos.append(f'campo desconocido "{campo}" (se ignora).')

    nombre = datos.get("nombre_usuario", "")
    if not isinstance(nombre, str):
        avisos.append("nombre_usuario debe ser un texto; se deja vacío.")
        nombre = ""

    lista = datos.get("raices_permitidas", [])
    if isinstance(lista, str):
        lista = [lista]
    if not isinstance(lista, list):
        avisos.append("raices_permitidas debe ser una lista de rutas; se usa la carpeta personal.")
        lista = []
    raices: list[Path] = []
    for entrada in lista:
        raiz, motivo = validar_raiz(entrada)
        if motivo:
            avisos.append(f"{motivo}: se descarta.")
        elif raiz not in raices:
            raices.append(raiz)
    if lista and not raices:
        avisos.append("ninguna raíz de raices_permitidas es válida; se usa la carpeta personal.")

    comandos = {}
    for campo, defecto in (("comando_editor", COMANDO_EDITOR),
                           ("comando_asistente", COMANDO_ASISTENTE)):
        valor = datos.get(campo, defecto)
        motivo = validar_comando(valor)
        if motivo:
            avisos.append(f'{campo} {motivo}; se usa "{defecto}".')
            valor = defecto
        comandos[campo] = valor.strip()

    argumentos = datos.get("argumentos_asistente", list(ARGUMENTOS_ASISTENTE))
    if not isinstance(argumentos, list) or not all(
        isinstance(a, str) and a.strip() and not any(c in CARACTERES_PROHIBIDOS for c in a)
        for a in argumentos
    ):
        avisos.append("argumentos_asistente debe ser una lista de textos sin caracteres especiales; "
                      "se usa " + " ".join(ARGUMENTOS_ASISTENTE) + ".")
        argumentos = list(ARGUMENTOS_ASISTENTE)

    modelo = _texto(datos, "modelo", MODELO_POR_DEFECTO, avisos)
    esfuerzo = _texto(datos, "esfuerzo", ESFUERZO_POR_DEFECTO, avisos).lower()
    if esfuerzo not in ESFUERZOS:
        avisos.append(f'esfuerzo "{esfuerzo}" no es válido ({", ".join(ESFUERZOS)}); '
                      f'se usa "{ESFUERZO_POR_DEFECTO}".')
        esfuerzo = ESFUERZO_POR_DEFECTO

    prefijo = f"{archivo.name}: " if archivo else ""
    return Configuracion(
        nombre_usuario=nombre.strip(),
        raices=tuple(raices),
        comando_editor=comandos["comando_editor"],
        comando_asistente=comandos["comando_asistente"],
        argumentos_asistente=tuple(a.strip() for a in argumentos),
        modelo=modelo,
        esfuerzo=esfuerzo,
        archivo=archivo,
        avisos=tuple(prefijo + aviso for aviso in avisos),
    )


def cargar_configuracion(ruta: Path | None = None) -> Configuracion:
    """Lee config.toml (o `ruta`). Si no existe, valores por defecto; nunca pregunta ni escribe."""
    archivo = Path(ruta) if ruta is not None else ruta_configuracion()
    if not archivo.is_file():
        return Configuracion()
    try:
        texto = archivo.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as error:
        raise ErrorConfiguracion(f"No se pudo leer {archivo}: {error}") from None
    try:
        datos = tomllib.loads(texto)
    except tomllib.TOMLDecodeError as error:
        raise ErrorConfiguracion(_error_de_sintaxis(archivo, texto, error)) from None
    return desde_datos(datos, archivo)


# ---------------------------------------------------------------- configuración activa

_activa: Configuracion | None = None


def activar(config: Configuracion) -> None:
    """Fija la configuración de este proceso (la app la carga una vez al arrancar)."""
    global _activa
    _activa = config


def configuracion_activa() -> Configuracion:
    """La configuración activada o, si no hay, la de config.toml leída ahora (sin preguntar)."""
    return _activa if _activa is not None else cargar_configuracion()


# ---------------------------------------------------------------- escritura (primer arranque)

def _cadena(texto: str) -> str:
    """Texto como cadena básica de TOML."""
    escapado = texto.replace("\\", "\\\\").replace('"', '\\"')
    escapado = "".join(c if c.isprintable() else f"\\u{ord(c):04x}" for c in escapado)
    return f'"{escapado}"'


def texto_toml(nombre_usuario: str, raices: list[str], comando_editor: str,
               comando_asistente: str) -> str:
    """Contenido de un config.toml nuevo, escrito a mano (sin librerías de escritura)."""
    lista = ", ".join(_cadena(r) for r in raices)
    argumentos = ", ".join(_cadena(a) for a in ARGUMENTOS_ASISTENTE)
    return "\n".join([
        "# Configuración de VOX Desk, creada en el primer arranque.",
        "# Puedes editarla cuando quieras: config.ejemplo.toml explica cada campo.",
        "",
        f"nombre_usuario = {_cadena(nombre_usuario)}",
        "",
        '# Carpetas donde VOX Desk puede abrir cosas. "~" es tu carpeta personal.',
        f"raices_permitidas = [{lista}]",
        "",
        "# Programas: un nombre del PATH o una ruta absoluta.",
        f"comando_editor = {_cadena(comando_editor)}",
        f"comando_asistente = {_cadena(comando_asistente)}",
        f"argumentos_asistente = [{argumentos}]",
        "",
        "# Modelo y esfuerzo del agente (.env, si define VOXDESK_MODELO o VOXDESK_ESFUERZO, manda).",
        f"modelo = {_cadena(MODELO_POR_DEFECTO)}",
        f"esfuerzo = {_cadena(ESFUERZO_POR_DEFECTO)}",
        "",
    ])
