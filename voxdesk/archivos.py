"""Archivos de riesgo medio (fase 4 de la V4): crear carpetas y archivos de texto, renombrar,
mover, copiar y ordenar, sin sobrescribir nunca nada, y lo necesario para deshacerlo.

- **Nombres** (`validar_nombre`): sin caracteres que Windows no admite, sin «..», sin nombres
  reservados (CON, NUL, COM1...), sin punto final, sin extensión ejecutable y sin nombres
  protegidos (.env, AppData, .ssh...).
- **Nunca se sobrescribe:** crear usa creación exclusiva (`os.mkdir`, `open(..., "xb")`); mover
  y renombrar usan `os.rename` en Windows (no reemplaza nunca) y, en otros sistemas, un enlace
  duro que falla si el destino existe. Si el destino aparece entre la comprobación y la
  operación, la operación falla y no se toca nada.
- **Entre unidades:** un archivo se copia, se comprueba su sha256 y solo entonces se borra el
  original; una carpeta no se mueve entre unidades (`CarpetaEnOtraUnidad`).
- **Revisión de una carpeta** (`revisar`) antes de moverla, renombrarla o copiarla: sus
  repositorios git, los archivos en uso, los que están solo en la nube, los protegidos y los
  enlaces, con un límite de tiempo.
- **Ordenar** (`planear_ordenar`): solo los archivos del primer nivel; nunca carpetas, ocultos,
  protegidos, accesos directos, archivos solo en la nube ni en uso. Por tipo (`CATEGORIAS`) o por
  mes de modificación (AAAA-MM); las subcarpetas que ya existen se reutilizan y un nombre que ya
  existe recibe un sufijo « (2)», « (3)»...
- **Huellas** (`huella`): para saber al deshacer si algo cambió o se movió desde la operación
  (tamaño y fecha de modificación; en una carpeta, los nombres de su primer nivel). Lo que crea
  VOX Desk se identifica además por su sha256 (`hash_archivo`, `hash_carpeta`).

Este módulo no conoce la política de rutas ni llama a subprocess: acciones.py valida las rutas
con la política y le pasa lo que depende del equipo (archivos en uso, estado de git).
"""

from __future__ import annotations

import errno
import hashlib
import os
import stat
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .buscar import PESADAS, es_solo_en_la_nube
from .politica import (
    CONTROLES_DE_DIRECCION,
    EXTENSIONES_EJECUTABLES,
    PROTEGIDAS,
    AccionRechazada,
    archivo_protegido,
)

CARACTERES_NO_VALIDOS = frozenset('<>:"/\\|?*')
# Fase 5b: Windows también reserva COM¹, COM², COM³, LPT¹, LPT², LPT³, CONIN$ y CONOUT$.
NOMBRES_RESERVADOS = frozenset({"con", "prn", "aux", "nul", "conin$", "conout$",
                                *(f"com{i}" for i in (*range(1, 10), "¹", "²", "³")),
                                *(f"lpt{i}" for i in (*range(1, 10), "¹", "²", "³"))})
LARGO_MAXIMO_NOMBRE = 255
# crear_archivo_texto solo crea archivos de estas extensiones (sin extensión: .txt).
EXTENSIONES_DE_TEXTO = (".txt", ".md", ".csv", ".tsv", ".json", ".xml", ".html", ".htm", ".css",
                        ".yaml", ".yml", ".log")
MAXIMO_CONTENIDO = 2_000  # crear_archivo_texto: lo que dicta el usuario
ACCESOS_DIRECTOS = frozenset({".lnk", ".url"})
# Ordenar más archivos que estos pide además «confirmo».
MAXIMO_SIN_CONFIRMO = 50
TIEMPO_REVISION_S = 3.0
MAXIMO_ARCHIVOS_COPIA = 1000
MAXIMO_BYTES_COPIA = 1024 ** 3
_OCULTO = 0x2 | 0x4  # FILE_ATTRIBUTE_HIDDEN | FILE_ATTRIBUTE_SYSTEM
_SOLO_LECTURA = 0x1  # FILE_ATTRIBUTE_READONLY
_SALTADAS_AL_REVISAR = frozenset(n.casefold() for n in PESADAS)

CATEGORIAS: dict[str, frozenset[str]] = {
    "Documentos": frozenset({".pdf", ".doc", ".docx", ".odt", ".rtf", ".txt", ".md", ".xls",
                             ".xlsx", ".ods", ".csv", ".ppt", ".pptx", ".odp", ".epub"}),
    "Imágenes": frozenset({".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".svg", ".tif",
                           ".tiff", ".heic", ".ico", ".raw"}),
    "Vídeos": frozenset({".mp4", ".mkv", ".avi", ".mov", ".wmv", ".webm", ".m4v", ".flv"}),
    "Audio": frozenset({".mp3", ".wav", ".flac", ".ogg", ".m4a", ".aac", ".wma", ".opus"}),
    "Comprimidos": frozenset({".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".tgz"}),
    "Instaladores": frozenset({".exe", ".msi", ".msix", ".msixbundle", ".appx", ".appxbundle",
                               ".iso", ".dmg", ".pkg", ".deb", ".rpm", ".apk"}),
    "Código": frozenset({".py", ".js", ".ts", ".jsx", ".tsx", ".html", ".htm", ".css", ".json",
                         ".xml", ".yml", ".yaml", ".java", ".c", ".cpp", ".h", ".cs", ".go",
                         ".rs", ".rb", ".php", ".sh", ".ps1", ".bat", ".cmd", ".sql", ".ipynb",
                         ".toml", ".ini"}),
}
OTROS = "Otros"
CRITERIOS = ("tipo", "fecha")

EnUso = Callable[[Path], bool]


class CarpetaEnOtraUnidad(AccionRechazada):
    """Mover una carpeta a otra unidad: no se hace (se puede copiar)."""


# ---------------------------------------------------------------- nombres

def validar_nombre(nombre: str) -> str:
    """El nombre limpio de espacios en los extremos, o `AccionRechazada` con el motivo."""
    texto = (nombre or "").strip()
    if not texto:
        raise AccionRechazada("El nombre está vacío.")
    if ".." in texto:
        raise AccionRechazada(f"El nombre «{texto}» contiene «..»: VOX Desk no lo admite.")
    malos = sorted({c for c in texto if c in CARACTERES_NO_VALIDOS or ord(c) < 32
                    or c in CONTROLES_DE_DIRECCION})
    if malos:
        visibles = " ".join(repr(c) for c in malos)
        raise AccionRechazada(f"El nombre «{texto}» tiene caracteres que no valen en un nombre "
                              f"({visibles}): es solo un nombre, sin carpetas.")
    if texto.endswith("."):
        raise AccionRechazada(f"El nombre «{texto}» no puede terminar en punto.")
    if texto.split(".")[0].strip().casefold() in NOMBRES_RESERVADOS:
        raise AccionRechazada(f"«{texto}» es un nombre reservado de Windows.")
    if len(texto) > LARGO_MAXIMO_NOMBRE:
        raise AccionRechazada(f"El nombre es demasiado largo ({len(texto)} caracteres; máximo "
                              f"{LARGO_MAXIMO_NOMBRE}).")
    extension = Path(texto).suffix.casefold()
    if extension in EXTENSIONES_EJECUTABLES:
        raise AccionRechazada(f"«{texto}» tiene una extensión ejecutable ({extension}): VOX Desk "
                              "no crea archivos ejecutables ni renombra nada a un ejecutable.")
    if texto.casefold() in PROTEGIDAS or archivo_protegido(texto):
        raise AccionRechazada(f"«{texto}» es un nombre protegido (credenciales, datos de "
                              "programas o del sistema). VOX Desk no lo usa.")
    return texto


def nombre_de_texto(nombre: str) -> str:
    """Nombre válido para crear_archivo_texto: sin extensión, se le añade .txt; con otra que no
    sea de texto, `AccionRechazada`."""
    texto = validar_nombre(nombre)
    extension = Path(texto).suffix.casefold()
    if not extension:
        return texto + ".txt"
    if extension not in EXTENSIONES_DE_TEXTO:
        raise AccionRechazada(f"crear_archivo_texto solo crea archivos de texto "
                              f"({', '.join(EXTENSIONES_DE_TEXTO)}), no «{extension}».")
    return texto


def nombre_libre(carpeta: Path, nombre: str, reservados: set[str] | None = None) -> str:
    """`nombre` si no existe en `carpeta` ni está en `reservados` (sin distinguir mayúsculas);
    si no, «base (2).ext», «base (3).ext»..."""
    reservados = reservados or set()
    base, extension = os.path.splitext(nombre)
    candidato, numero = nombre, 1
    while candidato.casefold() in reservados or os.path.lexists(carpeta / candidato):
        numero += 1
        candidato = f"{base} ({numero}){extension}"
    return candidato


# ---------------------------------------------------------------- huellas y hashes

def huella(ruta: Path) -> tuple | None:
    """Lo que tiene que seguir igual para poder deshacer: (tamaño, fecha de modificación) de un
    archivo o los nombres del primer nivel de una carpeta. None si no existe."""
    try:
        info = os.lstat(ruta)
        if stat.S_ISDIR(info.st_mode):
            return ("carpeta", tuple(sorted(n.casefold() for n in os.listdir(ruta))))
    except OSError:
        return None
    return ("archivo", info.st_size, info.st_mtime_ns)


def hash_archivo(ruta: Path) -> str:
    h = hashlib.sha256()
    with open(ruta, "rb") as archivo:
        while bloque := archivo.read(1 << 20):
            h.update(bloque)
    return h.hexdigest()


def _hash_de_lineas(lineas: list[str]) -> str:
    return hashlib.sha256("\n".join(sorted(lineas)).encode("utf-8")).hexdigest()


def hash_carpeta(ruta: Path) -> str:
    """sha256 de una carpeta: sus subcarpetas y el sha256 de cada archivo, con su ruta relativa.
    Una carpeta vacía da siempre el mismo valor."""
    lineas = []
    for raiz, carpetas, archivos in os.walk(ruta):
        relativa = Path(raiz).relative_to(ruta)
        for carpeta in carpetas:
            lineas.append(f"d:{(relativa / carpeta).as_posix()}")
        for archivo in archivos:
            lineas.append(f"f:{(relativa / archivo).as_posix()}:{hash_archivo(Path(raiz) / archivo)}")
    return _hash_de_lineas(lineas)


def hash_de(ruta: Path) -> str:
    return hash_carpeta(ruta) if ruta.is_dir() else hash_archivo(ruta)


# ---------------------------------------------------------------- estado de los archivos

def _atributos(info: os.stat_result) -> int:
    return getattr(info, "st_file_attributes", 0) or 0


def es_enlace(ruta: Path) -> bool:
    """Enlace simbólico o unión (junction)."""
    try:
        return os.path.islink(ruta) or bool(getattr(os.path, "isjunction", lambda _: False)(ruta))
    except OSError:
        return True


def oculto(ruta: Path) -> bool:
    """Empieza por punto o Windows lo marca como oculto o de sistema (desktop.ini...)."""
    if ruta.name.startswith("."):
        return True
    try:
        return bool(_atributos(os.lstat(ruta)) & _OCULTO)
    except OSError:
        return False


def archivo_en_uso(ruta: Path) -> bool:
    """En Windows, otro programa lo tiene abierto sin dejar escribir (Word, Excel...): se prueba
    abriéndolo para escritura, sin cambiar nada. Los de solo lectura y los que están solo en la
    nube no se prueban (abrirlos los descargaría): para ellos, False. En otros sistemas no hay
    bloqueos obligatorios: False."""
    if os.name != "nt":
        return False
    try:
        info = os.stat(ruta)
    except OSError:
        return False
    if _atributos(info) & _SOLO_LECTURA or es_solo_en_la_nube(ruta):
        return False
    try:
        with open(ruta, "r+b"):
            pass
    except PermissionError:
        return True
    except OSError:
        return False
    return False


@dataclass
class Revision:
    """Lo que hay dentro de una carpeta antes de moverla, renombrarla o copiarla."""

    carpetas: list[Path] = field(default_factory=list)
    archivos: list[Path] = field(default_factory=list)
    bytes: int = 0
    repositorios: list[Path] = field(default_factory=list)
    en_uso: list[Path] = field(default_factory=list)
    en_la_nube: list[Path] = field(default_factory=list)
    protegidos: list[Path] = field(default_factory=list)
    enlaces: list[Path] = field(default_factory=list)
    completa: bool = True


def revisar(raiz: Path, en_uso: EnUso, para_copiar: bool = False,
            tiempo_maximo: float = TIEMPO_REVISION_S,
            reloj: Callable[[], float] = time.monotonic) -> Revision:
    """Recorre `raiz` sin seguir enlaces ni entrar en las carpetas protegidas (ni en .git).

    Para mover o renombrar no entra en las carpetas pesadas (node_modules, .venv...): basta con
    sus repositorios y sus archivos en uso. Para copiar lo recorre todo, porque todo se copia.
    Si se acaba el tiempo, `completa` es False.
    """
    revision = Revision()
    limite = reloj() + tiempo_maximo
    pendientes = [Path(raiz)]
    while pendientes:
        carpeta = pendientes.pop()
        try:
            with os.scandir(carpeta) as entradas:
                lista = sorted(entradas, key=lambda e: e.name.casefold())
        except OSError:
            revision.completa = False
            return revision
        for entrada in lista:
            if reloj() > limite:
                revision.completa = False
                return revision
            ruta = Path(entrada.path)
            if es_enlace(ruta):
                revision.enlaces.append(ruta)
                continue
            nombre = entrada.name.casefold()
            if nombre == ".git":  # carpeta (o archivo, en un worktree): es un repositorio
                revision.repositorios.append(Path(carpeta))
                revision.protegidos.append(ruta)
                continue
            try:
                es_carpeta = entrada.is_dir(follow_symlinks=False)
                tamano = 0 if es_carpeta else entrada.stat(follow_symlinks=False).st_size
            except OSError:
                revision.completa = False
                return revision
            if es_carpeta:
                if nombre in PROTEGIDAS:
                    revision.protegidos.append(ruta)
                elif para_copiar or nombre not in _SALTADAS_AL_REVISAR:
                    revision.carpetas.append(ruta)
                    pendientes.append(ruta)
                continue
            revision.archivos.append(ruta)
            revision.bytes += tamano
            if archivo_protegido(entrada.name):
                revision.protegidos.append(ruta)
            if es_solo_en_la_nube(ruta):
                revision.en_la_nube.append(ruta)
            elif en_uso(ruta):
                revision.en_uso.append(ruta)
    return revision


# ---------------------------------------------------------------- operaciones sin sobrescribir

def _otra_unidad(error: OSError) -> bool:
    return error.errno == errno.EXDEV or getattr(error, "winerror", None) == 17


def _misma_entrada(a: Path, b: Path) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def mover(origen: Path, destino: Path) -> None:
    """Mueve o renombra `origen` a `destino` sin sobrescribir nunca: `FileExistsError` si el
    destino existe (salvo que sea el mismo archivo con otras mayúsculas)."""
    origen, destino = Path(origen), Path(destino)
    if os.path.lexists(destino) and not _misma_entrada(origen, destino):
        raise FileExistsError(errno.EEXIST, "ya existe", str(destino))
    try:
        if os.name == "nt" or origen.is_dir():
            os.rename(origen, destino)  # en Windows nunca reemplaza un destino que existe
        else:
            try:
                os.link(origen, destino)  # falla si el destino existe
            except OSError as error:
                if error.errno not in (errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP):
                    raise
                if os.path.lexists(destino):
                    raise FileExistsError(errno.EEXIST, "ya existe", str(destino)) from None
                os.rename(origen, destino)
                return
            os.unlink(origen)
    except OSError as error:
        if not _otra_unidad(error):
            raise
        if origen.is_dir():
            raise CarpetaEnOtraUnidad("Mover una carpeta a otra unidad no está disponible (se "
                                      "puede copiar). No se movió nada.") from None
        original = hash_archivo(origen)
        if copiar_archivo(origen, destino) != original:
            os.unlink(destino)
            raise OSError(errno.EIO, "la copia en la otra unidad no coincide; no se movió nada")
        try:
            os.unlink(origen)
        except OSError:
            os.unlink(destino)  # la copia que acaba de hacer VOX Desk
            raise


def copiar_archivo(origen: Path, destino: Path) -> str:
    """Copia un archivo sin sobrescribir (`FileExistsError` si el destino existe), con su fecha
    de modificación. Devuelve el sha256 de lo copiado."""
    h = hashlib.sha256()
    info = os.stat(origen)
    creado = False
    try:
        with open(origen, "rb") as fuente, open(destino, "xb") as copia:
            creado = True
            while bloque := fuente.read(1 << 20):
                h.update(bloque)
                copia.write(bloque)
        os.utime(destino, ns=(info.st_atime_ns, info.st_mtime_ns))
    except BaseException:
        if creado:
            try:
                os.unlink(destino)
            except OSError:
                pass
        raise
    return h.hexdigest()


def copiar_carpeta(origen: Path, destino: Path, revision: Revision) -> str:
    """Copia la carpeta revisada sin sobrescribir nada (`FileExistsError` si el destino existe).
    Si algo falla, borra lo que había copiado. Devuelve el sha256 de la copia (`hash_carpeta`)."""
    origen, destino = Path(origen), Path(destino)
    os.mkdir(destino)
    carpetas, archivos = [destino], []
    lineas = []
    try:
        for carpeta in sorted(revision.carpetas, key=lambda r: len(r.parts)):
            relativa = carpeta.relative_to(origen)
            os.mkdir(destino / relativa)
            carpetas.append(destino / relativa)
            lineas.append(f"d:{relativa.as_posix()}")
        for archivo in revision.archivos:
            relativa = archivo.relative_to(origen)
            sha = copiar_archivo(archivo, destino / relativa)
            archivos.append(destino / relativa)
            lineas.append(f"f:{relativa.as_posix()}:{sha}")
    except BaseException:
        for archivo in reversed(archivos):
            try:
                os.unlink(archivo)
            except OSError:
                pass
        for carpeta in reversed(carpetas):
            try:
                os.rmdir(carpeta)
            except OSError:
                pass
        raise
    return _hash_de_lineas(lineas)


def carpeta_vacia(carpeta: Path) -> bool:
    try:
        with os.scandir(carpeta) as entradas:
            return next(entradas, None) is None
    except OSError:
        return False


def borrar_carpeta_vacia(carpeta: Path) -> bool:
    """Borra `carpeta` solo si está vacía (os.rmdir no borra una carpeta con algo dentro) y no
    es un enlace. Devuelve si la borró."""
    carpeta = Path(carpeta)
    if es_enlace(carpeta) or not carpeta_vacia(carpeta):
        return False
    try:
        os.rmdir(carpeta)
    except OSError:
        return False
    return True


def borrar_lo_creado(ruta: Path, hash_esperado: str) -> None:
    """Borra lo que creó VOX Desk (un archivo o una carpeta) solo si su sha256 sigue siendo el de
    cuando lo creó. Una carpeta se borra de dentro afuera, sin seguir enlaces."""
    ruta = Path(ruta)
    if hash_de(ruta) != hash_esperado:
        raise AccionRechazada(f"«{ruta.name}» cambió desde que VOX Desk lo creó.")
    if not ruta.is_dir():
        os.unlink(ruta)
        return
    for raiz, carpetas, archivos in os.walk(ruta, topdown=False):
        for archivo in archivos:
            os.unlink(Path(raiz) / archivo)
        for carpeta in carpetas:
            os.rmdir(Path(raiz) / carpeta)
    os.rmdir(ruta)


def reescribir(ruta: Path, datos: bytes, hash_esperado: str) -> None:
    """Escribe `datos` en el archivo `ruta` (editar_texto y su deshacer) solo si su sha256 sigue
    siendo `hash_esperado` (lo que se mostró en la vista previa). Escribe en el mismo archivo, sin
    borrarlo ni sustituirlo: antes se guardó una copia de seguridad."""
    ruta = Path(ruta)
    if es_enlace(ruta) or not ruta.is_file():
        raise AccionRechazada(f"«{ruta.name}» ya no es el archivo de la vista previa.")
    if hash_archivo(ruta) != hash_esperado:
        raise AccionRechazada(f"«{ruta.name}» cambió desde la vista previa.")
    with open(ruta, "r+b") as archivo:
        archivo.write(datos)
        archivo.truncate()
        archivo.flush()
        os.fsync(archivo.fileno())


# ---------------------------------------------------------------- ordenar

def categoria_de(nombre: str) -> str:
    extension = Path(nombre).suffix.casefold()
    return next((c for c, extensiones in CATEGORIAS.items() if extension in extensiones), OTROS)


@dataclass(frozen=True)
class Movimiento:
    origen: Path
    destino: Path


@dataclass
class PlanOrdenar:
    carpeta: Path
    criterio: str
    movimientos: list[Movimiento] = field(default_factory=list)
    saltados: list[tuple[str, str]] = field(default_factory=list)  # (nombre, motivo)
    subcarpetas_nuevas: list[str] = field(default_factory=list)

    def vista_previa(self) -> str:
        lineas = [f'Ordenar "{self.carpeta}" por {self.criterio}: {len(self.movimientos)} '
                  "archivos a subcarpetas:"]
        lineas += [f"  {m.origen.name} → {m.destino.relative_to(self.carpeta).as_posix()}"
                   for m in self.movimientos]
        nuevas = ", ".join(self.subcarpetas_nuevas) or "ninguna (se reutilizan las que ya hay)"
        lineas.append(f"Subcarpetas nuevas: {nuevas}.")
        if self.saltados:
            lineas.append(f"Se quedan donde están {len(self.saltados)}: "
                          + describir_saltados(self.saltados) + ".")
        lineas.append("Las carpetas no se tocan. Nada se sobrescribe.")
        return "\n".join(lineas)


def describir_saltados(saltados: list[tuple[str, str]], maximo: int = 20) -> str:
    partes = [f"{nombre} ({motivo})" for nombre, motivo in saltados[:maximo]]
    if len(saltados) > maximo:
        partes.append(f"y {len(saltados) - maximo} más")
    return ", ".join(partes)


def planear_ordenar(carpeta: Path, criterio: str, en_uso: EnUso) -> PlanOrdenar:
    """Qué se movería al ordenar `carpeta` (ver el docstring del módulo). No mueve nada."""
    plan = PlanOrdenar(Path(carpeta), criterio)
    with os.scandir(carpeta) as entradas:
        lista = sorted(entradas, key=lambda e: e.name.casefold())
    existentes = {e.name.casefold(): e for e in lista}
    reservados: dict[str, set[str]] = {}
    for entrada in lista:
        ruta = Path(entrada.path)
        try:
            if entrada.is_dir(follow_symlinks=False):
                continue  # nunca carpetas
            fecha = entrada.stat(follow_symlinks=False).st_mtime
        except OSError:
            continue
        nombre = entrada.name
        motivo = None
        if es_enlace(ruta):
            motivo = "enlace"
        elif oculto(ruta):
            motivo = "oculto"
        elif archivo_protegido(nombre):
            motivo = "protegido"
        elif Path(nombre).suffix.casefold() in ACCESOS_DIRECTOS:
            motivo = "acceso directo"
        elif es_solo_en_la_nube(ruta):
            motivo = "solo en la nube"
        elif en_uso(ruta):
            motivo = "en uso"
        if motivo:
            plan.saltados.append((nombre, motivo))
            continue
        sub = (categoria_de(nombre) if criterio == "tipo"
               else datetime.fromtimestamp(fecha).strftime("%Y-%m"))
        existente = existentes.get(sub.casefold())
        if existente is not None:
            if not existente.is_dir(follow_symlinks=False) or es_enlace(Path(existente.path)):
                plan.saltados.append((nombre, f"ya hay un archivo llamado «{existente.name}»"))
                continue
            sub = existente.name  # se reutiliza con su nombre
        elif sub not in plan.subcarpetas_nuevas:
            plan.subcarpetas_nuevas.append(sub)
        ocupados = reservados.setdefault(sub.casefold(), set())
        final = nombre_libre(plan.carpeta / sub, nombre, ocupados)
        ocupados.add(final.casefold())
        plan.movimientos.append(Movimiento(ruta, plan.carpeta / sub / final))
    return plan


# ---------------------------------------------------------------- temporales (fase 5)

# limpiar_temporales: los archivos modificados hace menos de esto se saltan (pueden estar en uso
# por un programa que los dejó abiertos sin bloquearlos, o por una instalación en marcha).
RECIENTES_S = 24 * 3600
TIEMPO_LIMPIEZA_S = 10.0
_PUNTO_DE_REANALISIS = 0x400  # FILE_ATTRIBUTE_REPARSE_POINT: enlaces, uniones y similares


@dataclass
class PlanLimpieza:
    """Lo que borraría limpiar_temporales dentro de `raiz` (sin haber borrado nada)."""

    raiz: Path
    archivos: list[tuple[Path, int, tuple | None]] = field(default_factory=list)  # ruta, tamaño
    en_uso: list[Path] = field(default_factory=list)
    recientes: int = 0
    enlaces: int = 0
    completa: bool = True

    @property
    def bytes_(self) -> int:
        return sum(tamano for _, tamano, _ in self.archivos)


def _es_punto_de_reanalisis(entrada: os.DirEntry) -> bool:
    try:
        if entrada.is_symlink() or getattr(entrada, "is_junction", lambda: False)():
            return True
        info = entrada.stat(follow_symlinks=False)
    except OSError:
        return True
    return bool(_atributos(info) & _PUNTO_DE_REANALISIS)


def _dentro_de_la_raiz(ruta: Path, raiz: Path) -> bool:
    r, base = os.path.normcase(os.path.abspath(ruta)), os.path.normcase(os.path.abspath(raiz))
    try:
        return os.path.commonpath([r, base]) == base and r != base
    except ValueError:
        return False


def planear_limpieza(raiz: Path, en_uso: EnUso, ahora: float | None = None,
                     tiempo_maximo: float = TIEMPO_LIMPIEZA_S) -> PlanLimpieza:
    """Recorre `raiz` (sin seguir enlaces ni uniones, que se saltan enteros) y anota los archivos
    que se pueden borrar: no están en uso, no se modificaron en las últimas 24 h y no son
    enlaces. No borra nada."""
    ahora = time.time() if ahora is None else ahora
    plan = PlanLimpieza(Path(raiz))
    limite = time.monotonic() + tiempo_maximo
    pendientes = [Path(raiz)]
    while pendientes:
        carpeta = pendientes.pop()
        try:
            entradas = list(os.scandir(carpeta))
        except OSError:
            continue
        for entrada in entradas:
            if time.monotonic() > limite:
                plan.completa = False
                return plan
            ruta = Path(entrada.path)
            if not _dentro_de_la_raiz(ruta, raiz) or _es_punto_de_reanalisis(entrada):
                plan.enlaces += 1
                continue
            try:
                if entrada.is_dir(follow_symlinks=False):
                    pendientes.append(ruta)
                    continue
                info = entrada.stat(follow_symlinks=False)
            except OSError:
                continue
            if ahora - info.st_mtime < RECIENTES_S:
                plan.recientes += 1
            elif en_uso(ruta):
                plan.en_uso.append(ruta)
            else:
                plan.archivos.append((ruta, info.st_size, huella(ruta)))
    return plan


def limpiar_temporales(plan: PlanLimpieza) -> tuple[int, int, list[Path]]:
    """Borra los archivos del plan que siguen igual que en la vista previa (misma huella) y
    dentro de su raíz; después, las carpetas que quedaron vacías dentro de ella (nunca la raíz).
    Un archivo que Windows no deja borrar (en uso) se salta. Devuelve (borrados, bytes, en uso)."""
    borrados, octetos, en_uso = 0, 0, []
    carpetas: set[Path] = set()
    for ruta, tamano, antes in plan.archivos:
        if not _dentro_de_la_raiz(ruta, plan.raiz) or es_enlace(ruta) or huella(ruta) != antes:
            continue
        try:
            os.unlink(ruta)
        except PermissionError:
            en_uso.append(ruta)
            continue
        except FileNotFoundError:
            continue
        borrados += 1
        octetos += tamano
        carpeta = ruta.parent
        while _dentro_de_la_raiz(carpeta, plan.raiz):
            carpetas.add(carpeta)
            carpeta = carpeta.parent
    for carpeta in sorted(carpetas, key=lambda c: len(c.parts), reverse=True):
        if es_enlace(carpeta):
            continue
        try:
            os.rmdir(carpeta)  # solo si está vacía
        except OSError:
            pass
    return borrados, octetos, en_uso
