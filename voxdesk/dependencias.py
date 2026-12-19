"""Qué necesita un proyecto: programas, paquetes y lo que VOX Desk no ejecutará (fase 6, bloque A).

`analizar(carpeta, version_de)` lee solo los archivos de `LEIDOS` que haya en la propia carpeta
(200 KB cada uno como máximo) y mira los nombres de los demás; no ejecuta nada del proyecto.
`version_de(programa)` dice si un programa de `COMANDOS_DE_VERSION` está en el equipo: lo consulta
acciones.py con un comando fijo.

Lo que se lee es texto de otra persona. De él solo salen nombres de paquetes, versiones y las líneas
que piden ejecutar algo, recortadas y en una línea; el resultado llega al modelo como datos
(motor.envolver_datos), nunca como instrucciones.
"""

from __future__ import annotations

import codecs
import configparser
import json
import os
import re
import tomllib
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from fnmatch import fnmatch
from pathlib import Path
from typing import Any

from .archivos import es_enlace
from .buscar import es_solo_en_la_nube
from .repositorios import una_linea

MAXIMO_BYTES = 200 * 1024
MAXIMO_POR_LISTA = 50
MAXIMO_A_MANO = 25
MAXIMO_DE_LINEA = 120
MAXIMO_ENTRADAS = 2000
# Los programas que se reconocen y cómo se pregunta su versión: comandos fijos, en orden.
COMANDOS_DE_VERSION: dict[str, tuple[tuple[str, str], ...]] = {
    "Python": (("python", "--version"), ("python3", "--version"), ("py", "--version")),
    "Node": (("node", "--version"),),
    "Git": (("git", "--version"),),
    "Rust": (("cargo", "--version"),),
    "Go": (("go", "version"),),
    "Java": (("java", "--version"),),
    ".NET": (("dotnet", "--version"),),
}
# Los archivos que se leen (sin distinguir mayúsculas), en el orden en que mandan sus versiones.
LEIDOS = (".python-version", "pyproject.toml", "setup.cfg", "pipfile", "environment.yml",
          "requirements*.txt", ".nvmrc", "package.json", "cargo.toml", "go.mod", "pom.xml",
          "*.csproj", "dockerfile", "readme.md", "readme.rst", "readme.txt")
EXTENSIONES_A_MANO = (".bat", ".cmd", ".ps1", ".sh", ".exe", ".msi", ".vbs")
SCRIPTS_AUTOMATICOS = ("preinstall", "install", "postinstall", "prepare")
CARPETAS_SIN_MIRAR = frozenset({".git", "node_modules", ".venv", "venv", "env", "__pycache__",
                                "target", "dist", "build"})

PAQUETE = re.compile(r"(?P<nombre>[A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:\[[A-Za-z0-9._,\s-]*\])?\s*"
                     r"(?P<version>[<>=!~^][<>=!~^0-9A-Za-z.*+,\s-]*)?(?:;.*)?")
_PAQUETE_DE_URL = re.compile(r"([A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:\[[^\]]*\])?\s*@\s*\S")
_PAQUETE_NPM = re.compile(r"(?:@[\w.-]+/)?[\w.-]+")
_VERSION = re.compile(r"[0-9A-Za-z.*+,<>=~^!| -]{1,60}")
_DIRECCION = re.compile(r"git\+|\w+://|^(?:github|gitlab|bitbucket|git|file):|^[\w-]+/[\w.-]+$")

# Programas que nombra el README con su versión («Python 3.11 o superior», «Node 20+»).
_DESDE = r"\s*(?:o superior|o posterior|or (?:higher|newer|later|above)|en adelante|\+)"
_EN_EL_README = {
    "Python": r"python", "Node": r"node(?:\.js)?", "Rust": r"rust", "Go": r"go(?:lang)?",
    "Java": r"(?:java|jdk)", ".NET": r"\.net(?:\s+sdk)?",
}
# Imágenes de Docker que traen uno de los programas.
_IMAGENES = {"python": "Python", "node": "Node", "rust": "Rust", "golang": "Go",
             "openjdk": "Java", "eclipse-temurin": "Java", "amazoncorretto": "Java",
             "sdk": ".NET", "aspnet": ".NET", "runtime": ".NET"}
# Líneas del README que piden ejecutar algo del proyecto o bajado de internet.
_A_MANO = re.compile("|".join((
    r"\b(?:curl|wget)\b.*\|\s*(?:sudo\s+)?(?:ba|z|da)?sh\b",
    r"\b(?:ba|z)?sh\s+(?:-c\s+)?[\"']?(?:<\(|\$\()\s*(?:curl|wget)\b",
    r"\b(?:iwr|irm|invoke-webrequest|invoke-restmethod)\b.*\|\s*(?:iex|invoke-expression)\b",
    r"\b(?:iex|invoke-expression)\b",
    r"\bpip3?\s+install\b.*(?:https?://|git\+)",
    r"\b(?:npm|yarn|pnpm)\s+(?:i|install|add)\b.*(?:https?://|git\+)",
    # Un script o un instalador. Otros .exe (cmd.exe, python.exe) son programas, no del proyecto.
    r"(?<![\w/:.])[\w./\\-]*(?:\w\.(?:bat|cmd|ps1|sh|msi|vbs)|(?:setup|instal)[\w.-]*\.exe)\b(?!/)",
    r"\b(?:python3?(?:\.exe)?|py|node|deno|ruby|java\s+-jar|uv\s+run|poetry\s+run\s+python)\s+"
    r"(?:-\S+\s+)*"
    r"[\w./\\-]+\.(?:py|js|mjs|ts|rb|jar)\b",
    r"\b(?:npm|yarn|pnpm)\s+(?:run\s+\w|start\b|test\b)",
    r"\b(?:cargo|go|dotnet)\s+run\b",
    r"^\W*make(?:\s+[\w-]+)*\W*$",
)), re.IGNORECASE)


@dataclass
class Programa:
    origenes: list[str] = field(default_factory=list)
    version: str = ""
    origen_version: str = ""


@dataclass
class Analisis:
    carpeta: Path
    leidos: list[str] = field(default_factory=list)
    sin_leer: list[str] = field(default_factory=list)  # «archivo (motivo)»
    programas: dict[str, Programa] = field(default_factory=dict)
    # Gestor: paquetes y los archivos de donde salen.
    paquetes: dict[str, tuple[list[str], list[str]]] = field(default_factory=dict)
    a_mano: list[str] = field(default_factory=list)

    def necesita(self, programa: str, origen: str, version: str = "") -> None:
        dato = self.programas.setdefault(programa, Programa())
        if origen not in dato.origenes:
            dato.origenes.append(origen)
        version = una_linea(version, 60)
        if version and not dato.version and _VERSION.fullmatch(version):
            desde = re.fullmatch(r">=\s*([\d.]+)", version)
            dato.version = f"{desde.group(1)} o superior" if desde else version
            dato.origen_version = origen

    def paquete(self, gestor: str, origen: str, nombre: str, version: str = "") -> None:
        nombres, origenes = self.paquetes.setdefault(gestor, ([], []))
        if origen not in origenes:
            origenes.append(origen)
        version = una_linea(version, 60)
        texto = una_linea(nombre, 80)
        if version and _VERSION.fullmatch(version):
            texto += version if version[0] in "<>=!~^" else f" {version}"
        if texto not in nombres:
            nombres.append(texto)

    def hacer_a_mano(self, texto: str) -> None:
        if texto not in self.a_mano:
            self.a_mano.append(texto)


# ---------------------------------------------------------------- cada archivo

def _lista(valor: Any) -> list[Any]:
    return valor if isinstance(valor, list) else []


def _tabla(valor: Any) -> dict[str, Any]:
    return valor if isinstance(valor, dict) else {}


def _de_pip(a: Analisis, origen: str, texto: str, gestor: str = "pip") -> None:
    """Una línea de requirements o un elemento de dependencies."""
    linea = re.sub(r"(?:^|\s)#.*$", "", str(texto)).strip().rstrip("\\").strip()
    if not linea:
        return
    if "git+" in linea:
        a.necesita("Git", origen)
    encontrado = PAQUETE.fullmatch(linea)
    if encontrado:
        a.paquete(gestor, origen, encontrado["nombre"], (encontrado["version"] or "").strip())
    elif de_url := _PAQUETE_DE_URL.match(linea):
        a.paquete(gestor, origen, de_url.group(1))
    if not encontrado and re.search(r"git\+|\w+://", linea):
        a.hacer_a_mano(f"{origen} instala o busca paquetes en otra dirección: "
                       f"«{una_linea(linea, MAXIMO_DE_LINEA)}»")


def _requirements(a: Analisis, origen: str, texto: str) -> None:
    a.necesita("Python", origen)
    for linea in texto.splitlines():
        _de_pip(a, origen, linea)


def _python_version(a: Analisis, origen: str, texto: str) -> None:
    a.necesita("Python", origen, next((l for l in texto.split() if l[0].isdigit()), ""))


def _pyproject(a: Analisis, origen: str, texto: str) -> None:
    datos = tomllib.loads(texto)
    proyecto = _tabla(datos.get("project"))
    poetry = _tabla(_tabla(datos.get("tool")).get("poetry"))
    propias = _tabla(poetry.get("dependencies"))
    a.necesita("Python", origen, str(proyecto.get("requires-python") or "")
               or _version_de_tabla(propias.get("python")))
    for dependencia in _lista(proyecto.get("dependencies")):
        _de_pip(a, origen, dependencia)
    for grupo in _tabla(proyecto.get("optional-dependencies")).values():
        for dependencia in _lista(grupo):
            _de_pip(a, origen, dependencia, "pip, opcionales")
    _de_tabla(a, origen, "pip", {k: v for k, v in propias.items() if k.casefold() != "python"})
    for grupo in _tabla(poetry.get("group")).values():
        _de_tabla(a, origen, "pip, opcionales", _tabla(_tabla(grupo).get("dependencies")))


def _version_de_tabla(valor: Any) -> str:
    valor = valor.get("version") if isinstance(valor, dict) else valor
    return valor if isinstance(valor, str) and valor != "*" else ""


def _de_tabla(a: Analisis, origen: str, gestor: str, tabla: dict[str, Any]) -> None:
    """Dependencias escritas como tabla: nombre = "versión" o {version = …, git = …}."""
    for nombre, valor in tabla.items():
        if not _PAQUETE_NPM.fullmatch(str(nombre)):
            continue
        a.paquete(gestor, origen, str(nombre), _version_de_tabla(valor))
        if isinstance(valor, dict) and "git" in valor:
            a.necesita("Git", origen)


def _setup_cfg(a: Analisis, origen: str, texto: str) -> None:
    lector = configparser.ConfigParser(interpolation=None, strict=False)
    lector.read_string(texto)
    if not lector.has_section("options"):
        return
    a.necesita("Python", origen, lector.get("options", "python_requires", fallback=""))
    for linea in lector.get("options", "install_requires", fallback="").splitlines():
        _de_pip(a, origen, linea)


def _pipfile(a: Analisis, origen: str, texto: str) -> None:
    datos = tomllib.loads(texto)
    pide = _tabla(datos.get("requires"))
    a.necesita("Python", origen, str(pide.get("python_full_version")
                                     or pide.get("python_version") or ""))
    _de_tabla(a, origen, "pip", _tabla(datos.get("packages")))
    _de_tabla(a, origen, "pip, opcionales", _tabla(datos.get("dev-packages")))


def _environment(a: Analisis, origen: str, texto: str) -> None:
    """Solo la lista `dependencies` (y, dentro, la de pip), por líneas."""
    dentro, de_pip = False, None
    for linea in texto.splitlines():
        if not linea.strip() or linea.lstrip().startswith("#"):
            continue
        if re.match(r"\S", linea) and not linea.startswith("-"):
            dentro, de_pip = linea.startswith("dependencies:"), None
            continue
        elemento = re.match(r"(\s*)-\s*(.+)", linea)
        if not dentro or not elemento:
            continue
        sangria, valor = len(elemento[1]), elemento[2].split(" #")[0].strip().strip("\"'")
        if re.fullmatch(r"pip\s*:", valor):
            de_pip = sangria
        elif de_pip is not None and sangria > de_pip:
            _de_pip(a, origen, valor)
        else:
            de_pip = None
            partes = re.fullmatch(r"(?:[\w.-]+::)?([\w.-]+)\s*([<>=!].*)?", valor)
            if not partes:
                continue
            version = re.sub(r"^=+", "", (partes[2] or "").strip())
            if partes[1].casefold() == "python":
                a.necesita("Python", origen, version)
            else:
                a.paquete("conda", origen, partes[1], version)


def _nvmrc(a: Analisis, origen: str, texto: str) -> None:
    a.necesita("Node", origen, (texto.split() or [""])[0].lstrip("vV"))


def _package_json(a: Analisis, origen: str, texto: str) -> None:
    datos = _tabla(json.loads(texto))
    a.necesita("Node", origen, str(_tabla(datos.get("engines")).get("node") or ""))
    for campo, gestor in (("dependencies", "npm"), ("devDependencies", "npm, desarrollo"),
                          ("optionalDependencies", "npm, opcionales")):
        for nombre, version in _tabla(datos.get(campo)).items():
            if not _PAQUETE_NPM.fullmatch(nombre):
                continue
            if _DIRECCION.search(str(version)):
                a.necesita("Git", origen)
                a.hacer_a_mano(f"{origen} instala {una_linea(nombre, 80)} desde otra dirección: "
                               f"«{una_linea(version, MAXIMO_DE_LINEA)}»")
                version = ""
            a.paquete(gestor, origen, nombre, "" if version in ("*", "latest") else str(version))
    for nombre, comando in _tabla(datos.get("scripts")).items():
        solo = (", que npm install ejecuta sin preguntar" if nombre in SCRIPTS_AUTOMATICOS else "")
        a.hacer_a_mano(f"{origen}, script «{una_linea(nombre, 40)}»{solo}: "
                       f"«{una_linea(comando, MAXIMO_DE_LINEA)}»")


def _cargo(a: Analisis, origen: str, texto: str) -> None:
    datos = tomllib.loads(texto)
    minimo = _tabla(datos.get("package")).get("rust-version")
    a.necesita("Rust", origen, f">={minimo}" if isinstance(minimo, str) else "")
    _de_tabla(a, origen, "cargo", _tabla(datos.get("dependencies")))
    _de_tabla(a, origen, "cargo, desarrollo", _tabla(datos.get("dev-dependencies")))


def _go(a: Analisis, origen: str, texto: str) -> None:
    minimo = re.search(r"(?m)^go\s+([\d.]+)", texto)
    a.necesita("Go", origen, f">={minimo[1]}" if minimo else "")
    for nombre, version in re.findall(r"(?m)^(?:require)?\s+([\w.-]+(?:/[\w.~-]+)+)\s+"
                                      r"(v[\w.+-]+)", texto):
        a.paquete("go", origen, nombre, version)


def _sin_comentarios_xml(texto: str) -> str:
    return re.sub(r"(?s)<!--.*?-->", "", texto)


def _pom(a: Analisis, origen: str, texto: str) -> None:
    texto = _sin_comentarios_xml(texto)
    version = re.search(r"<(maven\.compiler\.(?:release|target|source)|java\.version)>\s*"
                        r"([\d.]+)\s*</\1>", texto)
    a.necesita("Java", origen, version[2] if version else "")
    for bloque in re.findall(r"(?s)<dependency>(.*?)</dependency>", texto):
        partes = {campo: valor for campo, valor in
                  re.findall(r"<(groupId|artifactId|version)>\s*([\w.${}-]+)\s*</\1>", bloque)}
        if "artifactId" in partes:
            a.paquete("maven", origen, ":".join(partes[c] for c in ("groupId", "artifactId")
                                                if c in partes), partes.get("version", ""))


def _csproj(a: Analisis, origen: str, texto: str) -> None:
    texto = _sin_comentarios_xml(texto)
    marco = re.search(r"<TargetFrameworks?>\s*([^<]+)<", texto)
    versiones = re.findall(r"net(?:coreapp)?(\d+\.\d+)", marco[1]) if marco else []
    a.necesita(".NET", origen, ", ".join(dict.fromkeys(versiones)))
    for nombre, resto in re.findall(r"<PackageReference\s+[^>]*?Include=\"([\w.-]+)\"([^>]*)",
                                    texto):
        version = re.search(r"Version=\"([^\"]+)\"", resto)
        a.paquete("nuget", origen, nombre, version[1] if version else "")


def _dockerfile(a: Analisis, origen: str, texto: str) -> None:
    """Solo las líneas FROM."""
    for imagen in re.findall(r"(?im)^\s*FROM\s+(?:--\S+\s+)*([\w./:@-]+)", texto):
        nombre, _, etiqueta = imagen.rsplit("/", 1)[-1].partition(":")
        programa = _IMAGENES.get(nombre.casefold())
        if programa and (programa != ".NET" or "dotnet" in imagen.casefold()):
            version = re.match(r"\d+(?:\.\d+)*", etiqueta)
            a.necesita(programa, origen, version[0] if version else "")


def _readme(a: Analisis, origen: str, texto: str) -> None:
    for programa, nombre in _EN_EL_README.items():
        version = re.search(rf"(?i)(?<![\w.]){nombre}\W{{0,3}}(?:versi[oó]n\s*)?(>=\s*|v)?"
                            rf"(\d+(?:\.\d+)*)({_DESDE})?", texto)
        if version and (programa != "Go" or "." in version[2]):
            desde = (version[1] or "").startswith(">=") or bool(version[3])
            a.necesita(programa, origen, f"{'>=' if desde else ''}{version[2]}")
    if re.search(r"(?i)\bgit\s+clone\b", texto):
        a.necesita("Git", origen)
    for numero, linea in enumerate(texto.splitlines(), 1):
        if _A_MANO.search(linea):
            a.hacer_a_mano(f"{origen}, línea {numero}: "
                           f"«{una_linea(linea.strip(' `>$#*-'), MAXIMO_DE_LINEA)}»")


_LECTORES: dict[str, Callable[[Analisis, str, str], None]] = {
    ".python-version": _python_version, "pyproject.toml": _pyproject, "setup.cfg": _setup_cfg,
    "pipfile": _pipfile, "environment.yml": _environment, "requirements*.txt": _requirements,
    ".nvmrc": _nvmrc, "package.json": _package_json, "cargo.toml": _cargo, "go.mod": _go,
    "pom.xml": _pom, "*.csproj": _csproj, "dockerfile": _dockerfile, "readme.md": _readme,
    "readme.rst": _readme, "readme.txt": _readme,
}


# ---------------------------------------------------------------- la carpeta

def leer_archivo(ruta: Path, maximo: int = MAXIMO_BYTES) -> tuple[str, str]:
    """El texto del archivo, o vacío y el motivo por el que no se lee."""
    if es_enlace(ruta):
        return "", "es un enlace"
    if es_solo_en_la_nube(ruta):
        return "", "está solo en la nube"
    try:
        with open(ruta, "rb") as archivo:
            datos = archivo.read(maximo + 1)
    except OSError as error:
        return "", str(error.strerror or error)
    if len(datos) > maximo:
        return "", f"pasa de {maximo // 1024} KB"
    utf16 = datos.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE))
    return datos.decode("utf-16" if utf16 else "utf-8-sig", errors="replace"), ""


def _para_ejecutar(carpeta: Path) -> Iterator[str]:
    """Los instaladores y scripts de la carpeta y de sus subcarpetas directas, por su nombre."""
    vistas = 0
    for actual, carpetas, archivos in os.walk(carpeta, followlinks=False):
        dentro = Path(actual) != carpeta
        carpetas[:] = [] if dentro else sorted(
            c for c in carpetas if c.casefold() not in CARPETAS_SIN_MIRAR
            and not c.startswith(".") and not es_enlace(Path(actual) / c))
        for nombre in sorted(archivos):
            vistas += 1
            if vistas > MAXIMO_ENTRADAS:
                return
            if (nombre.casefold().endswith(EXTENSIONES_A_MANO)
                    or nombre.casefold() in ("makefile", "gnumakefile")):
                yield (Path(actual) / nombre).relative_to(carpeta).as_posix()


def analizar(carpeta: Path) -> Analisis:
    a = Analisis(Path(carpeta))
    nombres = sorted(e.name for e in os.scandir(carpeta) if not e.is_dir(follow_symlinks=False))
    for patron in LEIDOS:
        for nombre in nombres:
            if not fnmatch(nombre.casefold(), patron):
                continue
            visible = una_linea(nombre, 80)
            texto, motivo = leer_archivo(a.carpeta / nombre)
            if motivo:
                a.sin_leer.append(f"{visible} ({motivo})")
                continue
            try:
                _LECTORES[patron](a, visible, texto)
            except (ValueError, configparser.Error, RecursionError):
                a.sin_leer.append(f"{visible} (tiene errores de formato)")
            else:
                a.leidos.append(visible)
    if any(n.casefold() == "package-lock.json" for n in nombres):
        for gestor in [g for g in a.paquetes if g.startswith("npm")][:1]:
            a.paquetes[gestor][1].append("versiones fijadas en package-lock.json")
    if (a.carpeta / ".git").is_dir():
        a.necesita("Git", "su carpeta .git")
    for nombre in _para_ejecutar(a.carpeta):
        a.hacer_a_mano(f"el archivo {una_linea(nombre, MAXIMO_DE_LINEA)}")
    return a


# ---------------------------------------------------------------- el texto

def y_mas(elementos: list[str], maximo: int) -> list[str]:
    sobran = len(elementos) - maximo
    return elementos[:maximo] + ([f"y {sobran} más"] if sobran > 0 else [])


def texto_del_analisis(a: Analisis, version_de: Callable[[str], str | None]) -> str:
    """Las tres listas. `version_de(programa)`: su versión, cadena vacía si está instalado pero no
    la dijo y None si no está."""
    lineas = [f'hecho: lo que necesita "{a.carpeta}" (solo lectura: no se ejecutó nada del '
              "proyecto).",
              f"Archivos leídos: {', '.join(a.leidos) or 'ninguno de los que VOX Desk conoce'}."]
    if a.sin_leer:
        lineas.append(f"Sin leer: {', '.join(a.sin_leer)}.")
    lineas.append("(a) Programas necesarios:")
    for programa, dato in a.programas.items():
        version = version_de(programa)
        estado = ("no está instalado" if version is None
                  else f"instalado ({version})" if version
                  else "instalado, pero no dice su versión")
        origen = dato.origen_version or ", ".join(dato.origenes[:3])
        lineas.append(f"- {f'{programa} {dato.version}'.strip()} (según {origen}): {estado}")
    if not a.programas:
        lineas.append("- ninguno que conste en esos archivos")
    lineas.append("(b) Paquetes del proyecto:")
    for gestor, (nombres, origenes) in a.paquetes.items():
        lineas.append(f"- {gestor} ({', '.join(origenes)}): "
                      + ", ".join(y_mas(nombres, MAXIMO_POR_LISTA)))
    if not a.paquetes:
        lineas.append("- ninguno que conste en esos archivos")
    lineas.append("(c) Esto VOX no lo ejecutará (hazlo tú a mano si quieres):")
    lineas += [f"- {x}" for x in y_mas(a.a_mano, MAXIMO_A_MANO)] or ["- nada detectado"]
    return "\n".join(lineas)
