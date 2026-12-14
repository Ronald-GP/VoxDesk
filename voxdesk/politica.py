"""Política unificada de rutas: la aplican todas las acciones que reciben una ruta.

Una ruta solo se acepta si:
- es absoluta, sin "..", sin rutas de red ni caracteres especiales de cmd.exe;
- está dentro de una raíz permitida (las de config.toml; por defecto, la carpeta personal),
  antes y después de resolver los enlaces simbólicos;
- no pasa por una carpeta protegida (`CARPETAS_PROTEGIDAS`, comparadas sin distinguir mayúsculas
  con cada parte de la ruta por debajo de la raíz), ni por una carpeta o un archivo cuyo nombre
  empieza por punto situado directamente en la raíz (`oculta_en_la_raiz`: ~/.claude, ~/.cache,
  ~/.vscode...; más abajo, dentro de un proyecto, .vscode o .github sí se abren), ni por una zona
  protegida en cualquier parte de la ruta (`ZONAS_PROTEGIDAS`: inicio automático de Windows,
  Bóveda personal de OneDrive y perfiles de navegadores);
- si es un archivo que se va a abrir, no es un archivo protegido (`ARCHIVOS_PROTEGIDOS`:
  credenciales, claves, configuración y registro de VOX Desk) y, si se abre con su programa
  predeterminado, no es un ejecutable (`EXTENSIONES_EJECUTABLES`).

Si no existe, no se corrige sola: se proponen hasta `MAX_SUGERENCIAS` nombres parecidos de la
carpeta padre (dentro de las raíces). Cada rechazo lanza `RutaNoPermitida` con un motivo claro
que nunca muestra rutas de la carpeta de otro usuario ni el destino de un enlace simbólico.

Este módulo no importa nada de la aplicación: config.py toma de aquí las carpetas protegidas
para validar las raíces y acciones.py lo usa en cada acción.
"""

from __future__ import annotations

import difflib
import fnmatch
import os
from collections.abc import Sequence
from pathlib import Path, PureWindowsPath

# `code` y el asistente de código suelen ser archivos .cmd: Windows los ejecuta a través de
# cmd.exe aunque subprocess no use un shell, y cmd.exe interpreta estos caracteres. Se rechazan
# en rutas, comandos y argumentos.
CARACTERES_PROHIBIDOS = frozenset('"&|<>^%!\r\n')

# Carpetas que nunca se abren ni se recorren, aunque estén dentro de una raíz permitida: datos
# de programas, credenciales, la carpeta interna de git (abrir el repositorio sí se permite), los
# datos de VOX Desk y carpetas del sistema.
CARPETAS_PROTEGIDAS = (
    "AppData", ".ssh", ".gnupg", ".aws", ".azure", ".docker", ".kube", ".config", ".git",
    ".voxdesk", "Windows", "Program Files", "Program Files (x86)", "ProgramData",
    "$Recycle.Bin", "System Volume Information",
)
PROTEGIDAS = frozenset(nombre.casefold() for nombre in CARPETAS_PROTEGIDAS)

# Zonas protegidas en cualquier parte de la ruta: secuencias de carpetas consecutivas.
ZONAS_PROTEGIDAS: dict[str, tuple[tuple[str, ...], ...]] = {
    "la carpeta de inicio automático de Windows": (("Start Menu", "Programs", "Startup"),),
    "la Bóveda personal de OneDrive": (("Personal Vault",), ("Almacén personal",),
                                       ("Bóveda personal",)),
    "el perfil de un navegador": (
        ("Google", "Chrome", "User Data"), ("Microsoft", "Edge", "User Data"),
        ("BraveSoftware", "Brave-Browser", "User Data"), ("Chromium", "User Data"),
        ("Vivaldi", "User Data"), ("Opera Software",), ("Mozilla", "Firefox", "Profiles"),
        ("Mozilla", "Firefox"), ("Thunderbird", "Profiles"),
    ),
}

# Archivos que nunca se abren (patrones de nombre, sin distinguir mayúsculas): credenciales,
# claves, contraseñas, la configuración y el registro de VOX Desk.
ARCHIVOS_PROTEGIDOS = (
    ".env", ".env.*", ".gitconfig", ".git-credentials", ".npmrc", ".pypirc", ".netrc",
    "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", "*.pem", "*.key", "*.pfx", "*.p12", "*.kdbx",
    "*.ovpn", "wallet.dat", "config.toml", "acciones.log", "acciones-*.jsonl", "creados.jsonl",
)

# Extensiones que os.startfile ejecutaría en lugar de abrir.
EXTENSIONES_EJECUTABLES = frozenset({
    ".exe", ".bat", ".cmd", ".com", ".ps1", ".psm1", ".psd1", ".vbs", ".vbe", ".js", ".jse",
    ".wsf", ".wsh", ".ws", ".msi", ".msp", ".msix", ".appx", ".lnk", ".url", ".scr", ".pif",
    ".reg", ".hta", ".cpl", ".jar", ".application", ".gadget", ".inf", ".sct", ".scf",
})

MAX_SUGERENCIAS = 5


class AccionRechazada(Exception):
    """La acción no se ejecuta; el mensaje se devuelve literal al modelo y al usuario."""


class RutaNoPermitida(AccionRechazada):
    """La ruta no cumple la política de rutas."""


class RutaNoEncontrada(RutaNoPermitida):
    """La ruta cumple la política pero no existe. `sugerencias`: nombres parecidos del padre."""

    def __init__(self, mensaje: str, sugerencias: Sequence[str] = ()):
        super().__init__(mensaje)
        self.sugerencias = list(sugerencias)


# ---------------------------------------------------------------- utilidades

def dentro_de(destino: Path, raiz: Path) -> bool:
    d = os.path.normcase(str(destino))
    r = os.path.normcase(str(raiz))
    try:
        return os.path.commonpath([d, r]) == r
    except ValueError:  # unidades distintas
        return False


def sin_caracteres_prohibidos(texto: str) -> None:
    encontrados = sorted({c for c in texto if c in CARACTERES_PROHIBIDOS})
    if encontrados:
        visibles = " ".join(repr(c) for c in encontrados)
        raise RutaNoPermitida(f"La ruta contiene caracteres no permitidos ({visibles}): {texto!r}")


def _texto_raices(raices: Sequence[Path]) -> str:
    return ", ".join(f'"{r}"' for r in raices) or "ninguna"


def es_de_otro_usuario(ruta: Path, casa: Path | None = None) -> bool:
    """La ruta está en la carpeta personal de otro usuario de este equipo (C:/Users/<otro>)."""
    casa = casa or Path.home()
    try:
        casa = casa.resolve()
    except (OSError, RuntimeError):
        return False
    usuarios = casa.parent
    return (dentro_de(ruta, usuarios) and not dentro_de(ruta, casa)
            and os.path.normcase(str(ruta)) != os.path.normcase(str(usuarios)))


def _partes_casefold(ruta: Path) -> list[str]:
    return [p.casefold() for p in ruta.parts]


def _contiene_secuencia(partes: list[str], secuencia: tuple[str, ...]) -> bool:
    buscada = [s.casefold() for s in secuencia]
    n = len(buscada)
    return any(partes[i:i + n] == buscada for i in range(len(partes) - n + 1))


def zona_protegida(ruta: Path) -> str | None:
    """Nombre de la zona protegida por la que pasa la ruta, o None."""
    partes = _partes_casefold(ruta)
    for nombre, secuencias in ZONAS_PROTEGIDAS.items():
        if any(_contiene_secuencia(partes, s) for s in secuencias):
            return nombre
    return None


def archivo_protegido(nombre: str) -> bool:
    nombre = nombre.casefold()
    return any(fnmatch.fnmatchcase(nombre, patron.casefold()) for patron in ARCHIVOS_PROTEGIDOS)


def es_raiz(carpeta: Path, raices: Sequence[Path]) -> bool:
    """`carpeta` es una de las raíces permitidas (sin distinguir mayúsculas ni barras)."""
    normal = os.path.normcase(os.path.normpath(str(carpeta)))
    return any(normal == os.path.normcase(os.path.normpath(str(r))) for r in raices)


def oculta_en_la_raiz(ruta: Path, raices: Sequence[Path]) -> bool:
    """Carpeta o archivo cuyo nombre empieza por punto y está directamente en una raíz permitida
    (~/.claude, ~/.cache, ~/.npm...): configuración y datos de programas, protegida."""
    ruta = Path(ruta)
    return ruta.name.startswith(".") and es_raiz(ruta.parent, raices)


# ---------------------------------------------------------------- política

def _comprobar_raices(ruta: Path, raices: Sequence[Path], visible: str) -> Path:
    """`ruta` (absoluta y normalizada) dentro de alguna raíz y fuera de las zonas protegidas.
    `visible` es lo que el mensaje muestra de la ruta (nunca un destino resuelto)."""
    zona = zona_protegida(ruta)
    if zona is not None:
        raise RutaNoPermitida(f'"{visible}" está dentro de {zona}, una zona protegida. VOX Desk '
                              "no abre nada ahí.")
    protegida = oculta = None
    for raiz in raices:
        if not dentro_de(ruta, raiz):
            continue
        bajo_la_raiz = ruta.parts[len(raiz.parts):]
        encontrada = next((p for p in bajo_la_raiz if p.casefold() in PROTEGIDAS), None)
        if encontrada is None and bajo_la_raiz and bajo_la_raiz[0].startswith("."):
            oculta = oculta or bajo_la_raiz[0]
            continue
        if encontrada is None:
            return ruta
        protegida = protegida or encontrada
    if protegida is not None:
        raise RutaNoPermitida(
            f'"{visible}" está dentro de "{protegida}", una carpeta protegida (datos de '
            "programas, del sistema o credenciales). VOX Desk no abre nada ahí."
        )
    if oculta is not None:
        raise RutaNoPermitida(
            f'"{visible}" está dentro de "{oculta}", que empieza por punto y está en la raíz de '
            "una carpeta permitida: es configuración o datos de programas, protegida. VOX Desk "
            "no abre nada ahí."
        )
    if es_de_otro_usuario(ruta):
        raise RutaNoPermitida(
            "Esa ruta está en la carpeta personal de otro usuario de este equipo. VOX Desk no "
            f"abre nada fuera de las carpetas permitidas ({_texto_raices(raices)})."
        )
    raise RutaNoPermitida(
        f'"{visible}" está fuera de las carpetas permitidas ({_texto_raices(raices)}). '
        "VOX Desk no abre nada fuera de ellas."
    )


def politica_de_ruta(ruta: str | Path, raices: Sequence[Path], origen: str = "La ruta") -> Path:
    """Ruta absoluta, normalizada y resuelta que cumple la política; si no, `RutaNoPermitida`.

    No comprueba si existe: eso lo hace `exigir_existencia`. `origen` encabeza los mensajes.
    """
    texto = str(ruta)
    if not texto.strip():
        raise RutaNoPermitida(f"{origen} está vacía.")
    sin_caracteres_prohibidos(texto)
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
    # porque un enlace simbólico de dentro puede apuntar fuera. El mensaje muestra siempre la
    # ruta tal como llegó, nunca adónde lleva el enlace.
    normalizada = Path(os.path.normpath(texto))
    _comprobar_raices(normalizada, raices, str(normalizada))
    try:
        resuelta = normalizada.resolve()
    except (OSError, RuntimeError) as error:
        raise RutaNoPermitida(f"{origen} no es válida: \"{texto}\" ({error}).") from None
    if os.path.normcase(str(resuelta)) != os.path.normcase(str(normalizada)):
        try:
            return _comprobar_raices(resuelta, raices, str(normalizada))
        except RutaNoPermitida:
            raise RutaNoPermitida(
                f'"{normalizada}" lleva (por un enlace) a un sitio fuera de las carpetas '
                "permitidas o protegido. VOX Desk no abre nada ahí."
            ) from None
    return resuelta


def exigir_archivo_permitido(destino: Path, con_programa_predeterminado: bool = False) -> None:
    """Un archivo que se va a abrir: ni protegido ni (con su programa predeterminado)
    ejecutable."""
    if archivo_protegido(destino.name):
        raise RutaNoPermitida(
            f'"{destino.name}" es un archivo protegido (credenciales, claves o configuración). '
            "VOX Desk no lo abre."
        )
    if con_programa_predeterminado and destino.suffix.lower() in EXTENSIONES_EJECUTABLES:
        raise AccionRechazada(
            f'No abro archivos ejecutables ({destino.suffix}): "{destino.name}". Abrirlo lo '
            "ejecutaría, y VOX Desk no ejecuta programas."
        )


def sugerir_nombres(ruta: Path, raices: Sequence[Path]) -> list[str]:
    """Hasta MAX_SUGERENCIAS nombres de la carpeta padre parecidos al último de `ruta`, sin
    carpetas ni archivos protegidos."""
    padre = ruta.parent
    try:
        _comprobar_raices(padre, raices, str(padre))
        if not padre.is_dir():
            return []
        en_la_raiz = es_raiz(padre, raices)
        nombres = [e.name for e in padre.iterdir()
                   if e.name.casefold() not in PROTEGIDAS and not archivo_protegido(e.name)
                   and not (en_la_raiz and e.name.startswith("."))]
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
