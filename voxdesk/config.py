"""Configuración de VOX Desk: config.toml en la carpeta de la app (o la ruta de VOXDESK_CONFIG).

config.toml no se sube a git; config.ejemplo.toml explica cada campo. Si no existe, se usan los
valores por defecto. Al cargar se valida todo: lo que no sirve se descarta con un aviso y la
aplicación sigue con el resto. Un error de sintaxis TOML lanza `ErrorConfiguracion` con la línea.

Campo profundidad_busqueda: cuántos niveles de carpetas recorre la acción buscar por debajo de
cada carpeta de partida (de 1 a 10; por defecto 5).

Campo perfil: el nivel de riesgo máximo de las acciones (lectura, estandar, completo, admin; ver
voxdesk/catalogo.py). Solo lo cambia el usuario: editando este archivo o con el comando /perfil
<nombre> guardar (`guardar_perfil`, que escribe esa línea y nada más). Ninguna acción puede tocarlo.
Un perfil que no existe deja VOX Desk en "lectura" (el más restrictivo), con un aviso.

Sección [importantes] (fase 5): nombres, extensiones y palabras de ruta que se añaden a las reglas
de archivo importante de politica.py (lo importante nunca va a la Papelera con VOX Desk). Solo
añade: la base no se puede reducir, y cualquier otro campo de la sección se ignora con un aviso.

Perfil admin (fase 5): permite las acciones de nivel 4 (sfc y DISM, con la elevación de Windows).
Solo se activa escribiendo `perfil = "admin"` a mano en este archivo.

Sección [interfaz] (fase 6b): logo, animacion, tinta, niveles, filas, marca, medir y modo de la
interfaz a pantalla completa (ver voxdesk/interfaz.py y voxdesk/identidad.py). Un valor que no
sirve se cambia por el de por defecto, con un aviso. El comando /logo cambia todos salvo modo
durante la sesión y, con «guardar», los escribe (`guardar_interfaz`, que solo cambia esas líneas).

Sección [motor]: el motor de lenguaje (ver voxdesk/motor.py). Sin ella, el motor sdk de siempre.
Un [motor] que no se puede usar (proveedor desconocido, sin url_base o sin modelo) lanza
`ErrorConfiguracion` con el campo que hay que revisar, en lugar de cambiar de proveedor solo: otro
proveedor podría enviar los datos fuera del equipo.
"""

from __future__ import annotations

import math
import os
import re
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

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

# Caracteres especiales de cmd.exe y carpetas protegidas: los define la política de rutas
# (politica.py) y se usan aquí también para validar raíces, comandos y argumentos.
from .politica import CARACTERES_PROHIBIDOS, PROTEGIDAS, ReglasImportantes  # noqa: E402

# Perfiles: nivel de riesgo máximo de las acciones (catalogo.PERFILES).
PERFILES = ("lectura", "estandar", "completo", "admin")
PERFIL_POR_DEFECTO = "estandar"
PERFIL_SI_NO_ES_VALIDO = "lectura"

CAMPOS = ("nombre_usuario", "raices_permitidas", "comando_editor", "comando_asistente",
          "argumentos_asistente", "modelo", "esfuerzo", "perfil", "profundidad_busqueda", "motor",
          "importantes", "interfaz")
# [importantes]: listas que se añaden a las reglas de archivo importante (nunca las reducen).
CAMPOS_IMPORTANTES = ("nombres", "extensiones", "rutas")

# Acción buscar: niveles de carpetas por debajo de cada carpeta de partida.
PROFUNDIDAD_BUSQUEDA = 5
PROFUNDIDAD_MAXIMA = 10

# Sección [interfaz].
CAMPOS_INTERFAZ = ("logo", "animacion", "tinta", "niveles", "filas", "marca", "medir", "modo")
LOGOS = ("auto", "imagen", "texto", "ascii", "linea", "ninguno")
NIVELES_LOGO = (8, 16)
FILAS_LOGO = (4, 5, 6)
FILAS_MARCA = (1, 2)
MODOS = ("completa", "clasica")
_COLOR = re.compile(r"#[0-9a-fA-F]{6}")


def es_color(texto: Any) -> bool:
    """Un color "#rrggbb"."""
    return isinstance(texto, str) and _COLOR.fullmatch(texto) is not None

# Palabras que cierran VOX Desk, en la consola y en la interfaz.
SALIR = frozenset({"salir", "exit", "quit", "adios", "adiós"})

# Sección [motor].
PROVEEDORES = ("compatible", "sdk")
PROVEEDOR_POR_DEFECTO = "sdk"  # sin sección [motor]: el motor de siempre
CAMPOS_MOTOR = ("proveedor", "url_base", "modelo", "clave", "esfuerzo", "tiempo_maximo_respuesta",
                "pausa_entre_peticiones")
TIEMPO_MAXIMO_RESPUESTA = 120.0  # segundos por respuesta del modelo
PAUSA_ENTRE_PETICIONES = 0.0  # segundos entre dos peticiones al proveedor
PREFIJO_CLAVE_ENTORNO = "env:"  # clave = "env:VARIABLE": se lee de esa variable de entorno
VARIABLE_CLAVE_POR_DEFECTO = "VOXDESK_MOTOR_CLAVE"


class ErrorConfiguracion(Exception):
    """config.toml no se puede leer (sintaxis TOML, codificación...). El mensaje es para el usuario."""


@dataclass(frozen=True)
class ConfigMotor:
    """Sección [motor] ya validada. El modelo y el esfuerzo están en `Configuracion`."""

    proveedor: str = PROVEEDOR_POR_DEFECTO
    url_base: str = ""
    # "env:VARIABLE" o la clave literal. Nunca se muestra: fuera de repr y de los avisos.
    clave: str = field(default="", repr=False)
    tiempo_maximo_respuesta: float = TIEMPO_MAXIMO_RESPUESTA
    pausa_entre_peticiones: float = PAUSA_ENTRE_PETICIONES
    seccion: bool = False  # True si config.toml tiene la sección [motor]


@dataclass(frozen=True)
class ConfigInterfaz:
    """Sección [interfaz] ya validada."""

    logo: str = "auto"  # uno de LOGOS
    animacion: bool = True
    tinta: str = "auto"  # "auto" (según el fondo de la terminal) o "#rrggbb"
    niveles: int = 8  # uno de NIVELES_LOGO: tonos de la imagen, del fondo a la tinta
    filas: int = 4  # uno de FILAS_LOGO: alto de la imagen, en filas de texto
    marca: int = 1  # uno de FILAS_MARCA: alto del logo que marca cada orden
    modo: str = "completa"  # uno de MODOS: pantalla completa o la consola clásica
    medir: bool = False  # fotogramas por segundo y procesador en la línea de estado


@dataclass(frozen=True)
class Configuracion:
    nombre_usuario: str = ""
    # Raíces ya validadas y resueltas. Vacío: la carpeta personal.
    raices: tuple[Path, ...] = ()
    comando_editor: str = COMANDO_EDITOR
    comando_asistente: str = COMANDO_ASISTENTE
    argumentos_asistente: tuple[str, ...] = ARGUMENTOS_ASISTENTE
    # Modelo y esfuerzo efectivos: los de [motor] o, si no los define, los campos de arriba de
    # config.toml (.env, con VOXDESK_MODELO y VOXDESK_ESFUERZO, manda sobre los dos).
    modelo: str = MODELO_POR_DEFECTO
    esfuerzo: str = ESFUERZO_POR_DEFECTO
    motor: ConfigMotor = ConfigMotor()
    perfil: str = PERFIL_POR_DEFECTO
    profundidad_busqueda: int = PROFUNDIDAD_BUSQUEDA
    # Reglas de archivo importante: la base de politica.py más lo que añade [importantes].
    importantes: ReglasImportantes = ReglasImportantes()
    interfaz: ConfigInterfaz = ConfigInterfaz()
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
    for sistema in carpetas_de_sistema():
        if _dentro_de(resuelta, sistema):
            return None, f'la raíz "{original}" es o está dentro de una carpeta del sistema ({sistema})'
    protegida = next((p for p in resuelta.parts if p.casefold() in PROTEGIDAS), None)
    if protegida:
        return None, f'la raíz "{original}" está dentro de "{protegida}", una carpeta protegida'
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


def _esfuerzo(datos: dict[str, Any], campo: str, defecto: str, avisos: list[str],
              nombre: str = "esfuerzo") -> str:
    esfuerzo = _texto(datos, campo, defecto, avisos).lower()
    if esfuerzo not in ESFUERZOS:
        avisos.append(f'{nombre} "{esfuerzo}" no es válido ({", ".join(ESFUERZOS)}); '
                      f'se usa "{defecto}".')
        return defecto
    return esfuerzo


def _segundos(datos: dict[str, Any], campo: str, defecto: float, cero_vale: bool,
              avisos: list[str]) -> float:
    valor = datos.get(campo, defecto)
    valido = (isinstance(valor, (int, float)) and not isinstance(valor, bool)
              and math.isfinite(valor) and (valor >= 0 if cero_vale else valor > 0))
    if not valido:
        condicion = "0 o más" if cero_vale else "mayor que 0"
        avisos.append(f"[motor] {campo} debe ser un número de segundos {condicion}; "
                      f"se usa {defecto:g}.")
        return defecto
    return float(valor)


def _importantes(seccion: Any, avisos: list[str]) -> ReglasImportantes:
    """[importantes]: solo listas de textos que se añaden a la base; nada la reduce."""
    if not isinstance(seccion, dict):
        avisos.append("[importantes] debe ser una sección con listas (nombres, extensiones, "
                      "rutas); se usan solo las reglas base.")
        return ReglasImportantes()
    listas: dict[str, list[str]] = {}
    for campo, valor in seccion.items():
        if campo not in CAMPOS_IMPORTANTES:
            avisos.append(f'[importantes] "{campo}" no se admite: la sección solo añade '
                          f'{", ".join(CAMPOS_IMPORTANTES)} y nunca reduce las reglas base '
                          "(se ignora).")
            continue
        if isinstance(valor, str):
            valor = [valor]
        if not isinstance(valor, list) or not all(isinstance(v, str) and v.strip()
                                                   for v in valor):
            avisos.append(f"[importantes] {campo} debe ser una lista de textos (se ignora).")
            continue
        listas[campo] = [v.strip() for v in valor]
    return ReglasImportantes.con_extra(**listas)


def _interfaz(seccion: Any, avisos: list[str]) -> ConfigInterfaz:
    """Valida [interfaz]: cada campo que no sirve se queda con su valor por defecto."""
    defecto = ConfigInterfaz()
    if not isinstance(seccion, dict):
        avisos.append("[interfaz] debe ser una sección con "
                      f"{', '.join(CAMPOS_INTERFAZ)}; se usan los valores por defecto.")
        return defecto
    for campo in seccion:
        if campo not in CAMPOS_INTERFAZ:
            avisos.append(f'campo desconocido "{campo}" en [interfaz] (se ignora).')
    logo = seccion.get("logo", defecto.logo)
    if logo not in LOGOS:
        avisos.append(f'[interfaz] logo {logo!r} no es válido ({", ".join(LOGOS)}); se usa '
                      f'"{defecto.logo}".')
        logo = defecto.logo
    si_no = {}
    for campo in ("animacion", "medir"):
        valor = seccion.get(campo, getattr(defecto, campo))
        if not isinstance(valor, bool):
            avisos.append(f"[interfaz] {campo} debe ser true o false; se usa "
                          f"{str(getattr(defecto, campo)).lower()}.")
            valor = getattr(defecto, campo)
        si_no[campo] = valor
    tinta = seccion.get("tinta", defecto.tinta)
    if tinta != "auto" and not es_color(tinta):
        avisos.append(f'[interfaz] tinta {tinta!r} no es válida ("auto" o un color "#rrggbb"); '
                      f'se usa "{defecto.tinta}".')
        tinta = defecto.tinta
    numeros = {}
    for campo, validos in (("niveles", NIVELES_LOGO), ("filas", FILAS_LOGO),
                           ("marca", FILAS_MARCA)):
        valor = seccion.get(campo, getattr(defecto, campo))
        if type(valor) is not int or valor not in validos:  # ni true ni 8.0
            avisos.append(f"[interfaz] {campo} {valor!r} no es válido "
                          f"({', '.join(map(str, validos))}); se usa {getattr(defecto, campo)}.")
            valor = getattr(defecto, campo)
        numeros[campo] = valor
    modo = seccion.get("modo", defecto.modo)
    if modo not in MODOS:
        avisos.append(f'[interfaz] modo {modo!r} no es válido ({", ".join(MODOS)}); se usa '
                      f'"{defecto.modo}".')
        modo = defecto.modo
    return ConfigInterfaz(logo, si_no["animacion"], tinta, **numeros, modo=modo,
                          medir=si_no["medir"])


def es_url_local(url_base: str) -> bool:
    """True si url_base apunta a este equipo (localhost, 127.0.0.1 o ::1)."""
    try:
        host = (urlsplit(url_base).hostname or "").lower()
    except ValueError:
        return False
    return host in ("localhost", "127.0.0.1", "::1")


def _motor(seccion: Any, modelo: str, esfuerzo: str, avisos: list[str],
           archivo: Path | None) -> tuple[ConfigMotor, str, str]:
    """Valida [motor]. Devuelve (motor, modelo efectivo, esfuerzo efectivo)."""
    donde = f"{archivo}: " if archivo else ""
    if not isinstance(seccion, dict):
        raise ErrorConfiguracion(f"{donde}motor debe ser una sección [motor]. Revisa config.toml "
                                 "(config.ejemplo.toml tiene un ejemplo).")
    for campo in seccion:
        if campo not in CAMPOS_MOTOR:
            avisos.append(f'campo desconocido "{campo}" en [motor] (se ignora).')

    proveedor = seccion.get("proveedor", PROVEEDOR_POR_DEFECTO)
    if not isinstance(proveedor, str) or proveedor.strip().lower() not in PROVEEDORES:
        raise ErrorConfiguracion(
            f"{donde}[motor] proveedor = {proveedor!r} no es válido: usa "
            + " o ".join(f'"{p}"' for p in PROVEEDORES) + ". Revisa el campo proveedor de [motor].")
    proveedor = proveedor.strip().lower()

    url_base = seccion.get("url_base", "")
    if not isinstance(url_base, str):
        raise ErrorConfiguracion(f"{donde}[motor] url_base debe ser un texto (por ejemplo "
                                 '"http://localhost:11434/v1"). Revisa el campo url_base de [motor].')
    url_base = url_base.strip().rstrip("/")
    if proveedor == "compatible":
        if not url_base:
            raise ErrorConfiguracion(f"{donde}[motor] con proveedor compatible necesita url_base, "
                                     "la dirección de la API del proveedor (por ejemplo "
                                     '"http://localhost:11434/v1" para un servidor local). '
                                     "Revisa el campo url_base de [motor].")
        partes = urlsplit(url_base)
        if partes.scheme not in ("http", "https") or not partes.hostname:
            raise ErrorConfiguracion(f'{donde}[motor] url_base = "{url_base}" no es una dirección '
                                     "http:// o https://. Revisa el campo url_base de [motor].")

    modelo_motor = seccion.get("modelo")
    if modelo_motor is not None and (not isinstance(modelo_motor, str) or not modelo_motor.strip()):
        raise ErrorConfiguracion(f"{donde}[motor] modelo debe ser el nombre del modelo, un texto no "
                                 "vacío. Revisa el campo modelo de [motor].")
    if proveedor == "compatible" and modelo_motor is None:
        raise ErrorConfiguracion(f"{donde}[motor] con proveedor compatible necesita modelo, el "
                                 "nombre del modelo tal como lo da el proveedor. Revisa el campo "
                                 "modelo de [motor].")
    if modelo_motor is not None:
        modelo = modelo_motor.strip()
    if "esfuerzo" in seccion:
        esfuerzo = _esfuerzo(seccion, "esfuerzo", esfuerzo, avisos, "[motor] esfuerzo")

    clave = seccion.get("clave", "")
    if not isinstance(clave, str):
        raise ErrorConfiguracion(f"{donde}[motor] clave debe ser un texto, por ejemplo "
                                 f'"{PREFIJO_CLAVE_ENTORNO}{VARIABLE_CLAVE_POR_DEFECTO}". '
                                 "Revisa el campo clave de [motor].")
    clave = clave.strip()
    if clave.lower().startswith(PREFIJO_CLAVE_ENTORNO):
        variable = clave[len(PREFIJO_CLAVE_ENTORNO):].strip()
        if not variable:
            raise ErrorConfiguracion(f'{donde}[motor] clave = "{PREFIJO_CLAVE_ENTORNO}" no indica la '
                                     "variable de entorno. Revisa el campo clave de [motor].")
        clave = PREFIJO_CLAVE_ENTORNO + variable
    elif clave:
        # El valor no se muestra nunca.
        avisos.append("[motor] clave está escrita en config.toml; es más seguro guardarla en .env y "
                      f'poner clave = "{PREFIJO_CLAVE_ENTORNO}{VARIABLE_CLAVE_POR_DEFECTO}".')

    motor = ConfigMotor(
        proveedor=proveedor,
        url_base=url_base,
        clave=clave,
        tiempo_maximo_respuesta=_segundos(seccion, "tiempo_maximo_respuesta",
                                          TIEMPO_MAXIMO_RESPUESTA, False, avisos),
        pausa_entre_peticiones=_segundos(seccion, "pausa_entre_peticiones",
                                         PAUSA_ENTRE_PETICIONES, True, avisos),
        seccion=True,
    )
    return motor, modelo, esfuerzo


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
    esfuerzo = _esfuerzo(datos, "esfuerzo", ESFUERZO_POR_DEFECTO, avisos)

    perfil = datos.get("perfil", PERFIL_POR_DEFECTO)
    if perfil not in PERFILES:
        avisos.append(f'perfil {perfil!r} no es válido ({", ".join(PERFILES)}); se usa '
                      f'"{PERFIL_SI_NO_ES_VALIDO}", el más restrictivo.')
        perfil = PERFIL_SI_NO_ES_VALIDO

    profundidad = datos.get("profundidad_busqueda", PROFUNDIDAD_BUSQUEDA)
    if (not isinstance(profundidad, int) or isinstance(profundidad, bool)
            or not 1 <= profundidad <= PROFUNDIDAD_MAXIMA):
        avisos.append(f"profundidad_busqueda debe ser un número entero de 1 a "
                      f"{PROFUNDIDAD_MAXIMA}; se usa {PROFUNDIDAD_BUSQUEDA}.")
        profundidad = PROFUNDIDAD_BUSQUEDA

    interfaz = ConfigInterfaz()
    if "interfaz" in datos:
        interfaz = _interfaz(datos["interfaz"], avisos)

    importantes = ReglasImportantes()
    if "importantes" in datos:
        importantes = _importantes(datos["importantes"], avisos)

    motor = ConfigMotor()
    if "motor" in datos:
        motor, modelo, esfuerzo = _motor(datos["motor"], modelo, esfuerzo, avisos, archivo)

    prefijo = f"{archivo.name}: " if archivo else ""
    return Configuracion(
        nombre_usuario=nombre.strip(),
        raices=tuple(raices),
        comando_editor=comandos["comando_editor"],
        comando_asistente=comandos["comando_asistente"],
        argumentos_asistente=tuple(a.strip() for a in argumentos),
        modelo=modelo,
        esfuerzo=esfuerzo,
        motor=motor,
        perfil=perfil,
        profundidad_busqueda=profundidad,
        importantes=importantes,
        interfaz=interfaz,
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


# ---------------------------------------------------------------- escritura del perfil y de [interfaz]

_PERFIL = re.compile(r"(?m)^([ \t]*(?:perfil|\"perfil\"|'perfil')[ \t]*=[ \t]*)"
                     r"(?:\"[^\"\r\n]*\"|'[^'\r\n]*')")
_SECCION = re.compile(r"(?m)^[ \t]*\[")


def con_perfil(texto: str, perfil: str) -> str:
    """El texto de config.toml con `perfil = "<perfil>"` y todo lo demás igual, letra a letra. Sin
    esa línea, la añade antes de la primera sección. Lanza `ErrorConfiguracion` si no puede cambiar
    solo eso."""
    seccion = _SECCION.search(texto)
    corte = seccion.start() if seccion else len(texto)
    arriba, abajo = texto[:corte], texto[corte:]
    nuevo, cambios = _PERFIL.subn(lambda m: f'{m[1]}"{perfil}"', arriba, count=1)
    if not cambios:
        salto = "\r\n" if "\r\n" in texto else "\n"
        pegado = arriba and not arriba.endswith("\n")
        nuevo = f'{arriba}{salto if pegado else ""}perfil = "{perfil}"{salto}'
    nuevo += abajo
    try:
        esperado = tomllib.loads(texto) | {"perfil": perfil}
        bien = tomllib.loads(nuevo) == esperado
    except tomllib.TOMLDecodeError:
        bien = False
    if not bien:
        raise ErrorConfiguracion("no pude cambiar el perfil sin tocar nada más. Edítalo a mano: "
                                 f'perfil = "{perfil}"')
    return nuevo


def valor_toml(valor: bool | int | str) -> str:
    """Un valor de [interfaz] escrito en TOML."""
    if isinstance(valor, bool):
        return "true" if valor else "false"
    return str(valor) if isinstance(valor, int) else _cadena(valor)


# Una línea «clave = valor» de un valor simple (cadena, número o true/false), con lo que tenga
# después (un comentario) fuera de la coincidencia.
_VALOR = r"(?:\"(?:[^\"\\\r\n]|\\.)*\"|'[^'\r\n]*'|[^\s#\"',\[\]{}]+)"
_INTERFAZ = re.compile(r"(?m)^[ \t]*\[[ \t]*interfaz[ \t]*\][ \t]*(?:#[^\r\n]*)?(?=\r?$)")


def con_interfaz(texto: str, cambios: dict[str, bool | int | str]) -> str:
    """El texto de config.toml con esos valores en [interfaz] y todo lo demás igual, letra a letra
    (comentarios incluidos). Cambia el valor de las líneas que ya están; las que faltan, las añade al
    final de la sección, y la sección, al final del archivo. Lanza `ErrorConfiguracion` si no
    puede cambiar solo eso."""
    salto = "\r\n" if "\r\n" in texto else "\n"
    cabecera = _INTERFAZ.search(texto)
    if cabecera is None:
        separacion = "" if not texto or texto.endswith("\n") else salto
        if texto.strip():
            separacion += salto
        cuerpo_nuevo = "".join(f"{campo} = {valor_toml(valor)}{salto}"
                               for campo, valor in cambios.items())
        nuevo = f"{texto}{separacion}[interfaz]{salto}{cuerpo_nuevo}"
    else:
        inicio = cabecera.end()
        siguiente = _SECCION.search(texto, inicio)
        final = siguiente.start() if siguiente else len(texto)
        cuerpo = texto[inicio:final]
        faltan = []
        for campo, valor in cambios.items():
            linea = re.compile(rf"(?m)^([ \t]*(?:{campo}|\"{campo}\"|'{campo}')[ \t]*=[ \t]*)"
                               + _VALOR)
            cuerpo, hechos = linea.subn(lambda m: m[1] + valor_toml(valor), cuerpo, count=1)
            if not hechos:
                faltan.append(f"{campo} = {valor_toml(valor)}")
        if faltan:
            # Tras la última línea con contenido de la sección, no tras las líneas en blanco.
            corte = re.search(r"(?:\r?\n[ \t]*)*\Z", cuerpo).start()
            cuerpo = (cuerpo[:corte] + "".join(salto + linea for linea in faltan)
                      + cuerpo[corte:])
        nuevo = texto[:inicio] + cuerpo + texto[final:]
    try:
        antes = tomllib.loads(texto)
        seccion = antes.get("interfaz", {})
        bien = isinstance(seccion, dict) and tomllib.loads(nuevo) == antes | {
            "interfaz": seccion | cambios}
    except tomllib.TOMLDecodeError:
        bien = False
    if not bien:
        lineas = ", ".join(f"{campo} = {valor_toml(valor)}" for campo, valor in cambios.items())
        raise ErrorConfiguracion(f"no pude cambiar [interfaz] sin tocar nada más. Edítalo a mano: "
                                 f"{lineas}")
    return nuevo


def _reescribir(archivo: Path, cambiar) -> None:
    """Lee config.toml, le aplica `cambiar` (texto → texto) y lo escribe si cambió, con la marca de
    orden de bytes si la tenía."""
    if not Path(archivo).is_file():
        raise ErrorConfiguracion("no existe; copia config.ejemplo.toml para crearlo.")
    marca = b"\xef\xbb\xbf"
    contenido = Path(archivo).read_bytes()
    con_marca = contenido.startswith(marca)
    try:
        texto = contenido.removeprefix(marca).decode("utf-8")
    except UnicodeDecodeError:
        raise ErrorConfiguracion("no es un archivo UTF-8.") from None
    nuevo = cambiar(texto)
    if nuevo != texto:
        Path(archivo).write_bytes((marca if con_marca else b"") + nuevo.encode("utf-8"))


def guardar_perfil(archivo: Path, perfil: str) -> None:
    """Escribe el perfil en config.toml. Solo lo llama el comando /perfil <nombre> guardar."""
    if perfil not in PERFILES:
        raise ValueError(f"Perfil desconocido: {perfil!r}")
    _reescribir(archivo, lambda texto: con_perfil(texto, perfil))


def guardar_interfaz(archivo: Path, cambios: dict[str, bool | int | str]) -> None:
    """Escribe esos valores en la sección [interfaz] de config.toml. Solo lo llama el comando
    /logo … guardar, con valores ya validados (y nunca modo)."""
    validos = {"logo": lambda v: v in LOGOS, "animacion": lambda v: isinstance(v, bool),
               "medir": lambda v: isinstance(v, bool),
               "tinta": lambda v: v == "auto" or es_color(v),
               "niveles": lambda v: type(v) is int and v in NIVELES_LOGO,
               "filas": lambda v: type(v) is int and v in FILAS_LOGO,
               "marca": lambda v: type(v) is int and v in FILAS_MARCA}
    for campo, valor in cambios.items():
        if campo not in validos or not validos[campo](valor):
            raise ValueError(f"[interfaz] {campo} = {valor!r} no se puede guardar")
    _reescribir(archivo, lambda texto: con_interfaz(texto, cambios))


# ---------------------------------------------------------------- escritura (primer arranque)

def _cadena(texto: str) -> str:
    """Texto como cadena básica de TOML."""
    escapado = texto.replace("\\", "\\\\").replace('"', '\\"')
    escapado = "".join(c if c.isprintable() else f"\\u{ord(c):04x}" for c in escapado)
    return f'"{escapado}"'


def texto_toml(nombre_usuario: str, raices: list[str], comando_editor: str,
               comando_asistente: str, proveedor: str = PROVEEDOR_POR_DEFECTO,
               url_base: str = "", modelo: str = "", variable_clave: str = "") -> str:
    """Contenido de un config.toml nuevo, escrito a mano (sin librerías de escritura).

    Con proveedor "compatible", [motor] lleva url_base, modelo y, si se indica, la variable de
    entorno de la clave (clave = "env:VARIABLE"; la clave nunca se escribe aquí).
    """
    lista = ", ".join(_cadena(r) for r in raices)
    argumentos = ", ".join(_cadena(a) for a in ARGUMENTOS_ASISTENTE)
    motor = [
        "# Motor de lenguaje (config.ejemplo.toml explica cada campo).",
        "[motor]",
        f"proveedor = {_cadena(proveedor)}",
    ]
    if proveedor == "compatible":
        motor += [f"url_base = {_cadena(url_base)}", f"modelo = {_cadena(modelo)}"]
        if variable_clave:
            motor.append(f"clave = {_cadena(PREFIJO_CLAVE_ENTORNO + variable_clave)}")
        motor += [
            f"esfuerzo = {_cadena(ESFUERZO_POR_DEFECTO)}",
            f"tiempo_maximo_respuesta = {TIEMPO_MAXIMO_RESPUESTA:g}",
            f"pausa_entre_peticiones = {PAUSA_ENTRE_PETICIONES:g}",
        ]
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
        "# Perfil: lectura | estandar | completo | admin (nivel de riesgo máximo de las",
        "# acciones; config.ejemplo.toml lo explica). Se cambia aquí o con /perfil en VOX Desk;",
        "# admin, solo aquí.",
        f"perfil = {_cadena(PERFIL_POR_DEFECTO)}",
        "",
        "# Niveles de carpetas que recorre la acción buscar (de 1 a 10).",
        f"profundidad_busqueda = {PROFUNDIDAD_BUSQUEDA}",
        "",
        "# Modelo y esfuerzo si [motor] no los define (.env, si define VOXDESK_MODELO o",
        "# VOXDESK_ESFUERZO, manda).",
        f"modelo = {_cadena(MODELO_POR_DEFECTO)}",
        f"esfuerzo = {_cadena(ESFUERZO_POR_DEFECTO)}",
        "",
        "# Reglas que se añaden a las de archivo importante (nunca van a la Papelera con",
        "# VOX Desk). Solo añaden: config.ejemplo.toml lo explica.",
        "[importantes]",
        "nombres = []",
        "extensiones = []",
        "rutas = []",
        "",
        "# Interfaz a pantalla completa; config.ejemplo.toml explica cada campo.",
        "[interfaz]",
        'logo = "auto"  # auto | imagen | texto | ascii | linea | ninguno',
        "animacion = true  # false: fotograma final sin animación",
        'tinta = "auto"  # auto | un color "#rrggbb"',
        "niveles = 8  # 8 | 16: tonos entre fondo y tinta en la paleta Sixel",
        "filas = 4  # 4 | 5 | 6: alto del logo en filas de texto",
        "marca = 1  # 1 | 2: alto, en filas, del logo que marca cada orden",
        "medir = false  # true: fotogramas por segundo y procesador en la línea de estado",
        'modo = "completa"  # completa | clasica (la consola de siempre)',
        "",
        *motor,
        "",
    ])
