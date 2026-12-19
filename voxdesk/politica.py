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
import struct
import time
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from typing import Any

# `code` y el asistente de código suelen ser archivos .cmd: Windows los ejecuta a través de
# cmd.exe aunque subprocess no use un shell, y cmd.exe interpreta estos caracteres. Se rechazan
# en rutas, comandos y argumentos.
CARACTERES_PROHIBIDOS = frozenset('"&|<>^%!\r\n')
# Fase 5b: los controles de dirección del texto (U+202E...) hacen que un nombre se vea distinto
# de lo que es («gpj.<U+202E>exe» se ve como «exe.jpg») en el Plan que confirma el usuario.
CONTROLES_DE_DIRECCION = frozenset("\u200e\u200f\u202a\u202b\u202c\u202d\u202e"
                                   "\u2066\u2067\u2068\u2069")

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
    "instalados.jsonl",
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
    # Fase 5b: también los caracteres de control (NUL hacía fallar a Windows con un ValueError
    # que nadie controlaba).
    encontrados = sorted({c for c in texto if c in CARACTERES_PROHIBIDOS or ord(c) < 32
                          or ord(c) == 127 or c in CONTROLES_DE_DIRECCION})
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
    if ":" in texto[len(windows.drive):]:
        # Fase 5b: «archivo.txt:flujo» es un flujo alternativo de NTFS, no un archivo; con él,
        # «programa.exe:x» dejaba de tener la extensión .exe para la regla de los ejecutables.
        raise RutaNoPermitida(f'{origen} tiene «:» fuera de la unidad: "{texto}" (un flujo '
                              "alternativo de un archivo). VOX Desk no lo admite.")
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


# ---------------------------------------------------------------- archivos importantes (fase 5)
#
# Un archivo «importante» nunca va a la Papelera con VOX Desk, aunque lo haya creado VOX Desk. La
# base es fija; config.toml ([importantes]) puede añadir nombres, extensiones y rutas, pero no
# quitar ninguna regla ni cambiar los límites. En la duda (no se puede leer, está solo en la nube,
# un formato de cámara o de vídeo que no se puede revisar, git no responde), cuenta como
# importante.

# El nombre (en minúsculas, sin tildes y con «-», «_» y «.» como espacios) contiene una de estas.
NOMBRES_IMPORTANTES = (
    "contrato", "factura", "recibo", "certificado", "titulo", "diploma", "cedula", "pasaporte",
    "licencia", "acta", "escritura", "poder", "testamento", "poliza", "seguro", "prestamo",
    "hipoteca", "impuesto", "dgii", "nomina", "estado de cuenta", "banco", "garantia",
    "presupuesto", "cotizacion", "propuesta", "recuperacion", "recovery", "backup", "respaldo",
    "clave", "password", "token", "tesis", "entrega", "examen",
)
EXTENSIONES_IMPORTANTES = (
    ".kdbx", ".pem", ".key", ".pfx", ".p12", ".bak", ".backup", ".sql", ".db", ".sqlite",
    ".wallet", ".ost", ".pst",
)
# Dentro de una de estas carpetas (con sus nombres reales de Windows, en inglés).
CARPETAS_IMPORTANTES = ("imagenes", "pictures", "videos", "dcim")
# La ruta contiene una de estas palabras.
RUTAS_IMPORTANTES = ("proyectos", "clientes", "legal", "contabilidad", "universidad", "itla",
                     "trabajo")
TAMANO_IMPORTANTE = 50 * 1024 * 1024  # más de 50 MB
DIAS_IMPORTANTE = 30  # creado hace más de 30 días; commits de los últimos 30 días
# Fotos y vídeos: se lee el EXIF de estas; las de cámara y los vídeos no se pueden revisar.
EXTENSIONES_CON_EXIF = (".jpg", ".jpeg", ".jpe", ".tif", ".tiff", ".png", ".webp")
EXTENSIONES_DE_CAMARA_O_VIDEO = (
    ".heic", ".heif", ".avif", ".cr2", ".cr3", ".nef", ".arw", ".dng", ".orf", ".rw2", ".raf",
    ".srw", ".pef", ".mp4", ".mov", ".avi", ".mkv", ".m4v", ".3gp", ".mts", ".m2ts", ".wmv",
    ".webm", ".mpg", ".mpeg",
)
_ATRIBUTOS_SOLO_EN_LA_NUBE = 0x00400000 | 0x00040000 | 0x00001000
_LEER_EXIF_HASTA = 1 << 20


def forma_para_reglas(texto: str) -> str:
    """Minúsculas, sin tildes y con «-», «_», «.» y las barras como espacios."""
    sin_tildes = "".join(c for c in unicodedata.normalize("NFD", str(texto).casefold())
                         if unicodedata.category(c) != "Mn")
    for separador in "-_./\\":
        sin_tildes = sin_tildes.replace(separador, " ")
    return " ".join(sin_tildes.split())


@dataclass(frozen=True)
class ReglasImportantes:
    """Las reglas de archivo importante: la base más lo que añade config.toml (nunca menos)."""

    nombres: tuple[str, ...] = NOMBRES_IMPORTANTES
    extensiones: tuple[str, ...] = EXTENSIONES_IMPORTANTES
    rutas: tuple[str, ...] = RUTAS_IMPORTANTES

    @classmethod
    def con_extra(cls, nombres: Sequence[str] = (), extensiones: Sequence[str] = (),
                  rutas: Sequence[str] = ()) -> ReglasImportantes:
        """La base más estos valores: lo que se añade nunca quita nada de la base."""
        def unir(base: Sequence[str], extra: Sequence[str],
                 forma: Callable[[str], str]) -> tuple[str, ...]:
            todas = list(base)
            for valor in extra:
                valor = forma(valor)
                if valor and valor not in todas:
                    todas.append(valor)
            return tuple(todas)

        def extension(valor: str) -> str:
            valor = str(valor).strip().casefold()
            return "" if not valor.strip(".") else "." + valor.lstrip(".")
        return cls(unir(NOMBRES_IMPORTANTES, nombres, forma_para_reglas),
                   unir(EXTENSIONES_IMPORTANTES, extensiones, extension),
                   unir(RUTAS_IMPORTANTES, rutas, forma_para_reglas))


REGLAS_BASE = ReglasImportantes()


def _tiff_de_camara(datos: bytes) -> str | None:
    """Marca y modelo (o «datos de exposición») de un bloque TIFF/EXIF; None si no hay."""
    if len(datos) < 8 or datos[:2] not in (b"II", b"MM"):
        return None
    orden = "<" if datos[:2] == b"II" else ">"

    def leer(formato: str, posicion: int) -> tuple:
        return struct.unpack_from(orden + formato, datos, posicion)

    def entradas(posicion: int) -> dict[int, tuple[int, int, int, int]]:
        if posicion <= 0 or posicion + 2 > len(datos):
            return {}
        (cuantas,) = leer("H", posicion)
        resultado = {}
        for i in range(min(cuantas, 512)):
            inicio = posicion + 2 + 12 * i
            if inicio + 12 > len(datos):
                break
            etiqueta, tipo, cuenta = leer("HHI", inicio)
            resultado[etiqueta] = (tipo, cuenta, inicio + 8, leer("I", inicio + 8)[0])
        return resultado

    def texto(entrada: tuple[int, int, int, int]) -> str:
        tipo, cuenta, en_linea, desplazamiento = entrada
        if tipo != 2 or cuenta == 0:
            return ""
        inicio = en_linea if cuenta <= 4 else desplazamiento
        crudo = datos[inicio:inicio + min(cuenta, 128)]
        return crudo.split(b"\0")[0].decode("latin-1", "replace").strip()

    (primera,) = leer("I", 4)
    ifd0 = entradas(primera)
    marca_modelo = " ".join(t for t in (texto(ifd0[e]) for e in (0x010F, 0x0110) if e in ifd0)
                            if t)
    if marca_modelo:
        return marca_modelo
    if 0x8769 in ifd0:  # subdirectorio EXIF: exposición, apertura, ISO o focal de una cámara
        exif = entradas(ifd0[0x8769][3])
        if any(e in exif for e in (0x829A, 0x829D, 0x8827, 0x920A, 0xA434)):
            return "datos de exposición de una cámara"
    return None


def exif_de_camara(ruta: Path) -> str | None:
    """La cámara (marca y modelo) del EXIF de una foto JPEG, TIFF, PNG o WebP; None si no
    tiene. Lanza OSError si no se puede leer."""
    with open(ruta, "rb") as archivo:
        datos = archivo.read(_LEER_EXIF_HASTA)
    extension = Path(ruta).suffix.casefold()
    if extension in (".tif", ".tiff"):
        return _tiff_de_camara(datos)
    if datos[:2] == b"\xff\xd8":  # JPEG: segmentos hasta el inicio de la imagen
        posicion = 2
        while posicion + 4 <= len(datos) and datos[posicion] == 0xFF:
            marcador = datos[posicion + 1]
            if marcador == 0xDA:
                break
            largo = int.from_bytes(datos[posicion + 2:posicion + 4], "big")
            segmento = datos[posicion + 4:posicion + 2 + largo]
            if marcador == 0xE1 and segmento.startswith(b"Exif\0\0"):
                return _tiff_de_camara(segmento[6:])
            posicion += 2 + largo
        return None
    if datos[:8] == b"\x89PNG\r\n\x1a\n":
        posicion = 8
        while posicion + 8 <= len(datos):
            largo = int.from_bytes(datos[posicion:posicion + 4], "big")
            tipo = datos[posicion + 4:posicion + 8]
            if tipo == b"eXIf":
                return _tiff_de_camara(datos[posicion + 8:posicion + 8 + largo])
            if tipo == b"IEND":
                break
            posicion += 12 + largo
        return None
    if datos[:4] == b"RIFF" and datos[8:12] == b"WEBP":
        posicion = 12
        while posicion + 8 <= len(datos):
            tipo = datos[posicion:posicion + 4]
            largo = int.from_bytes(datos[posicion + 4:posicion + 8], "little")
            if tipo == b"EXIF":
                bloque = datos[posicion + 8:posicion + 8 + largo]
                return _tiff_de_camara(bloque[6:] if bloque.startswith(b"Exif\0\0") else bloque)
            posicion += 8 + largo + (largo & 1)
        return None
    return None


def repositorio_git(ruta: Path) -> Path | None:
    """La carpeta del repositorio git que contiene `ruta` (la primera con .git hacia arriba)."""
    for carpeta in Path(ruta).parents:
        if (carpeta / ".git").exists():
            return carpeta
    return None


def _creado_en(info: os.stat_result) -> float:
    """Fecha de creación (en Windows, st_birthtime o st_ctime); en otros sistemas, la más
    antigua que se conozca (en la duda, más antiguo)."""
    nacimiento = getattr(info, "st_birthtime", None)
    if nacimiento:
        return float(nacimiento)
    if os.name == "nt":
        return float(info.st_ctime)
    return float(min(info.st_ctime, info.st_mtime))


def motivos_de_un_clon(al_clonar: Any, ahora: Any) -> list[str]:
    """La excepción a las reglas de archivo importante (fase 6): un repositorio que clonó VOX Desk,
    sin cambios locales ni commits nuevos desde entonces, no cuenta como proyecto activo. Lo que
    hay en la carpeta es exactamente lo que se descargó, así que ninguna regla de
    `motivos_importante` (repositorio con commits recientes, carpeta Proyectos, tamaño...) se le
    aplica. Compara los dos `repositorios.EstadoDelClon`; devuelve por qué ya es del usuario (vacío
    si sigue intacto)."""
    motivos: list[str] = []
    nuevos = [c for c in ahora.cambios if c not in al_clonar.cambios]
    if nuevos:
        mas = f" y {len(nuevos) - 3} más" if len(nuevos) > 3 else ""
        motivos.append(f"tiene cambios locales ({', '.join(nuevos[:3])}{mas})")
    if ahora.commit != al_clonar.commit or ahora.commits_propios:
        motivos.append("tiene commits nuevos desde que se clonó")
    if ahora.reserva:
        motivos.append("tiene cambios guardados con git stash")
    return motivos


def motivos_importante(ruta: Path, reglas: ReglasImportantes = REGLAS_BASE, *,
                       estado_git: Callable[[Path], tuple[bool | None, str]],
                       ultimo_commit: Callable[[Path], float | None],
                       ahora: float | None = None) -> list[str]:
    """Por qué `ruta` es un archivo importante (vacío si no lo es). `estado_git(repositorio)`
    dice si tiene cambios sin confirmar (None: no se pudo saber) y `ultimo_commit(repositorio)`,
    la fecha (epoch) de su último commit (None: no se pudo saber)."""
    ruta = Path(ruta)
    ahora = time.time() if ahora is None else ahora
    motivos: list[str] = []
    nombre = forma_para_reglas(ruta.name)
    for palabra in reglas.nombres:
        if palabra in nombre:
            motivos.append(f"su nombre contiene «{palabra}»")
            break
    extension = ruta.suffix.casefold()
    if extension in reglas.extensiones:
        motivos.append(f"la extensión {extension} es de archivos importantes")
    carpetas = [forma_para_reglas(p) for p in ruta.parent.parts]
    for carpeta in CARPETAS_IMPORTANTES:
        if carpeta in carpetas:
            motivos.append(f"está dentro de {carpeta.capitalize()}")
            break
    camino = forma_para_reglas(ruta.as_posix())
    for palabra in reglas.rutas:
        if palabra in camino:
            motivos.append(f"su ruta contiene «{palabra}»")
            break

    repositorio = repositorio_git(ruta)
    if repositorio is not None:
        cambios, detalle = estado_git(repositorio)
        if cambios is None:
            motivos.append(f"está en un repositorio git que no pude comprobar ({detalle}): en la "
                           "duda, cuenta como importante")
        elif cambios:
            motivos.append(f"está en un repositorio git con cambios sin confirmar ({detalle})")
        else:
            fecha = ultimo_commit(repositorio)
            if fecha is None:
                motivos.append("está en un repositorio git cuyo último commit no pude consultar: "
                               "en la duda, cuenta como importante")
            elif ahora - fecha < DIAS_IMPORTANTE * 86400:
                motivos.append(f"está en un repositorio git con commits de los últimos "
                               f"{DIAS_IMPORTANTE} días")

    try:
        info = os.stat(ruta)
    except OSError as error:
        motivos.append(f"no pude leerlo ({error.strerror or error}): en la duda, cuenta como "
                       "importante")
        return motivos
    if (getattr(info, "st_file_attributes", 0) or 0) & _ATRIBUTOS_SOLO_EN_LA_NUBE:
        motivos.append("está solo en la nube: en la duda, cuenta como importante")
        return motivos
    if extension in EXTENSIONES_DE_CAMARA_O_VIDEO:
        motivos.append("es una foto de cámara o un vídeo que VOX Desk no puede revisar: en la "
                       "duda, cuenta como importante")
    elif extension in EXTENSIONES_CON_EXIF:
        try:
            camara = exif_de_camara(ruta)
        except OSError as error:
            motivos.append(f"no pude leer sus datos de cámara ({error.strerror or error}): en "
                           "la duda, cuenta como importante")
        else:
            if camara:
                motivos.append(f"es una foto con datos de cámara (EXIF: {camara})")
    if info.st_size > TAMANO_IMPORTANTE:
        motivos.append(f"pesa más de {TAMANO_IMPORTANTE // (1024 * 1024)} MB")
    if ahora - _creado_en(info) > DIAS_IMPORTANTE * 86400:
        motivos.append(f"se creó hace más de {DIAS_IMPORTANTE} días")
    return motivos
