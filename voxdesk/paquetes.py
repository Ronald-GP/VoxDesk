"""Los paquetes de un repositorio clonado: qué se instalaría, con qué gestor y con qué órdenes
(fase 6, bloque B).

`planear` lee los archivos de dependencias (nunca los ejecuta) y devuelve un `Plan` o lanza
`NoSeInstala` con el motivo. Solo valen paquetes por su nombre, de PyPI o de npm: ni direcciones, ni
rutas, ni otros índices.

- pip: en un .venv de la carpeta, con requirements.txt o, si no hay, con el propio proyecto (`-e`),
  solo si eso no ejecuta código suyo: pyproject.toml con datos fijos, un constructor conocido y sin
  setup.py ni ganchos.
- npm: `npm install --ignore-scripts`. Los scripts de package.json se listan; no se ejecuta ninguno.
- Los archivos se leen como los leen pip y npm (`_lineas_de_pip`): lo que enseña la vista previa es
  lo que se instala. En la duda, no se instala.
- Python se llama con `-I`: con `python -m`, un pip.py o un venv.py del repositorio se ejecutaría en
  lugar del de verdad. pip y npm, sin la configuración del usuario: el origen es siempre el mismo.

Este módulo no ejecuta nada: las órdenes las lanza acciones.py. `InstaladorSimulado` hace sus veces
en el eval y en las pruebas, sin red.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .archivos import es_enlace, hash_archivo
from .dependencias import MAXIMO_BYTES, MAXIMO_POR_LISTA, PAQUETE, leer_archivo, y_mas
from .politica import dentro_de
from .repositorios import una_linea

GESTORES = ("pip", "npm")
TIEMPO_INSTALAR_S = 900.0
MAXIMO_LOCK = 20 * 1024 * 1024
MAXIMO_INCLUIDOS = 20  # archivos que se incluyen unos a otros con -r
REGISTRO_NPM = "https://registry.npmjs.org"
ORIGENES = {"pip": "PyPI (pypi.org)", "npm": "npm (registry.npmjs.org)"}
# La carpeta de paquetes de cada gestor y las que puede dejar en el proyecto.
CARPETA_DE = {"pip": ".venv", "npm": "node_modules"}
DEJA = {"pip": (".venv", "*.egg-info", "*/*.egg-info", "build", ".pdm-build"),
        "npm": ("node_modules",)}

_INCLUYE = re.compile(r"(?:(-[rc])[ \t]*|(--requirement|--constraint)(?:[ \t]+|=))([\w./+-]+)")
_OPCION_INOCUA = re.compile(r"--(?:pre|prefer-binary|require-hashes|only-binary(?:[ \t]+|=)"
                            r"[\w:,.-]+)")
_CODIFICACION = re.compile(r"coding[:=]\s*([-\w.]+)")
_ES_ARCHIVO = re.compile(r"\.(?:whl|zip|egg|tar|t[gbxl]z2?|tar\.\w+)$", re.IGNORECASE)
# Los que construyen un paquete con lo que dice pyproject.toml, sin código del proyecto...
CONSTRUCTORES = ("setuptools.build_meta", "hatchling.build", "flit_core.buildapi",
                 "poetry.core.masonry.api", "pdm.backend", "uv_build")
# ...salvo que haya uno de estos archivos o una de estas claves en [tool].
_CON_CODIGO = ("setup.py", "setup.cfg", "hatch_build.py", "hatch.toml", "pdm_build.py")
_GANCHOS = frozenset({"hooks", "cmdclass", "attr", "custom-hook", "build-hooks", "ext-modules"})
# Python los ejecuta al arrancar si la carpeta que los tiene está instalada con «-e».
_AL_ARRANCAR = ("sitecustomize.py", "usercustomize.py")
# Nombre y versión de npm: un rango o una etiqueta, quizá de otro nombre (npm:otro@1). Con «/», «:»
# o un punto delante son una dirección o una ruta.
_NOMBRE_NPM = re.compile(r"(?:@[\w.-]+/)?[\w.-]+(?:@[^/:]*)?")
_VERSION_NPM = re.compile(r"(?!\.)(?:npm:(?:@[\w.-]+/)?[\w.-]+(?:@|$))?[\w.*+<>=~^| -]*")
_NPMRC_INOCUO = frozenset({"engine-strict", "save-exact", "save-prefix", "package-lock", "fund",
                           "audit", "loglevel", "progress", "legacy-peer-deps", "strict-peer-deps"})


class NoSeInstala(ValueError):
    """Por qué no se instalan los paquetes de un proyecto. El mensaje es para el usuario."""


@dataclass(frozen=True)
class Plan:
    gestor: str
    carpeta: Path
    leidos: dict[Path, str]  # lo que se leyó, con su sha256
    paquetes: tuple[str, ...]
    el_proyecto: bool = False  # pip: «-e <carpeta>» en lugar de «-r requirements.txt»
    scripts: tuple[str, ...] = ()  # npm: los de package.json, que no se ejecutan

    @property
    def carpeta_de_paquetes(self) -> Path:
        return self.carpeta / CARPETA_DE[self.gestor]

    def carpetas(self) -> set[Path]:
        """Las que hay ahora en el proyecto con el nombre de las que deja el gestor."""
        return {c for patron in DEJA[self.gestor] for c in self.carpeta.glob(patron)
                if c.is_dir() and not es_enlace(c)}

    def cambiado(self) -> str | None:
        """El archivo que ya no es como se leyó, o None."""
        return next((r.name for r, sha in self.leidos.items()
                     if not r.is_file() or hash_archivo(r) != sha), None)


# ---------------------------------------------------------------- leer sin ejecutar

class _Lector:
    """Lee archivos del repositorio y apunta su huella."""

    def __init__(self, raiz: Path):
        self.raiz = raiz
        self.leidos: dict[Path, str] = {}

    def leer(self, ruta: Path, maximo: int = MAXIMO_BYTES) -> str:
        texto, motivo = leer_archivo(ruta, maximo)
        if "\0" in texto or "\ufffd" in texto:
            motivo = "no es texto UTF-8"
        if motivo:
            raise NoSeInstala(f"no puedo leer «{una_linea(ruta.name, 80)}» ({motivo})")
        self.leidos[ruta] = hash_archivo(ruta)
        return texto


def _requisito(texto: str, donde: str) -> str:
    """Un paquete de PyPI por su nombre, con o sin versión."""
    limpio = re.sub(r"\s--hash[ =]\S+", "", f" {texto}").strip()
    nombre = re.sub(r"\s+", "", limpio.partition(";")[0])
    if (PAQUETE.fullmatch(limpio) is None or any(p.startswith("-") for p in limpio.split())
            or _ES_ARCHIVO.search(nombre)):
        raise NoSeInstala(f"«{donde}» pide algo que no es un paquete de PyPI por su nombre "
                          f"(«{una_linea(limpio, 120)}»): VOX Desk no instala desde direcciones ni "
                          "rutas")
    return una_linea(nombre, 80)


def _lineas_de_pip(texto: str) -> Iterator[str]:
    """Las líneas tal como las lee pip: une las que acaban en «\\», salvo si son un comentario, y
    quita los comentarios."""
    unida = ""
    for linea in texto.splitlines():
        comentario = re.match(r"\s*#", linea) is not None
        if linea.endswith("\\") and not comentario:
            unida += linea.strip("\\")
            continue
        yield unida + (" " if comentario else "") + linea
        unida = ""
    yield unida


def _requirements(lector: _Lector, archivo: Path) -> list[str]:
    """Los paquetes de un requirements.txt y de los que incluye, que tienen que estar en el
    repositorio. Cualquier opción que cambie de dónde o cómo se instala lo descarta."""
    if len(lector.leidos) >= MAXIMO_INCLUIDOS:
        raise NoSeInstala("sus archivos de requisitos se incluyen unos a otros demasiadas veces")
    nombre, texto = una_linea(archivo.name, 80), lector.leer(archivo)
    for linea in texto.split("\n")[:2]:
        otra = _CODIFICACION.search(linea) if linea.startswith("#") else None
        if otra and otra[1].casefold() not in ("utf-8", "utf8"):  # pip leería otro texto
            raise NoSeInstala(f"«{nombre}» dice estar en otra codificación ({otra[1]})")
    paquetes: list[str] = []
    for linea in _lineas_de_pip(texto):
        linea = re.sub(r"(?:^|\s+)#.*$", "", linea).strip()
        incluye = _INCLUYE.fullmatch(linea)
        if not linea:
            continue
        if incluye:
            otro = (archivo.parent / incluye[3]).resolve()
            if not dentro_de(otro, lector.raiz):
                raise NoSeInstala(f"«{nombre}» incluye un archivo de fuera del repositorio "
                                  f"(«{una_linea(incluye[3], 120)}»)")
            if otro not in lector.leidos:
                suyos = _requirements(lector, otro)
                solo_versiones = (incluye[1] or incluye[2]) in ("-c", "--constraint")
                paquetes += [] if solo_versiones else suyos
        elif linea.startswith("-"):
            if not _OPCION_INOCUA.fullmatch(linea):
                raise NoSeInstala(f"«{nombre}» cambia de dónde o cómo instala pip "
                                  f"(«{una_linea(linea, 120)}»)")
        else:
            paquetes.append(_requisito(linea, nombre))
    return paquetes


def _tabla(datos: dict[str, Any], clave: str) -> dict[str, Any]:
    valor = datos.get(clave)
    return valor if isinstance(valor, dict) else {}


def _con_ganchos(valor: Any) -> bool:
    if isinstance(valor, list):
        return any(map(_con_ganchos, valor))
    return isinstance(valor, dict) and any(k in _GANCHOS or _con_ganchos(v)
                                           for k, v in valor.items())


def _codigo_propio(datos: dict[str, Any]) -> str:
    """Qué de un pyproject.toml ejecutaría código del proyecto al instalarlo, o vacío."""
    construir, herramientas = _tabla(datos, "build-system"), _tabla(datos, "tool")
    if construir.get("build-backend") not in CONSTRUCTORES or "backend-path" in construir:
        return "no usa uno de los constructores que conoce VOX Desk"
    if _con_ganchos(herramientas) or "build" in _tabla(herramientas, "poetry"):
        return "sus ganchos"
    return "sus datos «dynamic»" if _tabla(datos, "project").get("dynamic") else ""


def _proyecto(lector: _Lector, carpeta: Path) -> list[str]:
    """Los paquetes de un proyecto que se puede instalar con «-e» sin ejecutar nada suyo."""
    motivo = next((n for n in _CON_CODIGO if os.path.lexists(carpeta / n)), "")
    datos: dict[str, Any] = {}
    if not motivo:
        try:
            datos = tomllib.loads(lector.leer(carpeta / "pyproject.toml"))
        except tomllib.TOMLDecodeError:
            raise NoSeInstala("pyproject.toml tiene errores de formato") from None
        propio = _codigo_propio(datos)
        motivo = f"pyproject.toml, {propio}" if propio else ""
    if motivo:
        raise NoSeInstala("no tiene requirements.txt, e instalar el proyecto podría ejecutar "
                          f"código suyo ({motivo}): VOX Desk no ejecuta nada de un repositorio "
                          "clonado")
    proyecto = _tabla(datos, "project")
    if not proyecto.get("name"):
        raise NoSeInstala("pyproject.toml no tiene la tabla [project], con los paquetes que "
                          "necesita")
    construir = _tabla(datos, "build-system")
    pide = [*(proyecto.get("dependencies") or []), *(construir.get("requires") or [])]
    return [_requisito(str(p), "pyproject.toml") for p in pide]


def _sin_codigo_al_arrancar(carpeta: Path) -> None:
    for actual, carpetas, archivos in os.walk(carpeta):
        carpetas[:] = [c for c in carpetas if c not in (".git", *CARPETA_DE.values())]
        encontrado = next((a for a in archivos if a.casefold() in _AL_ARRANCAR), None)
        if encontrado:
            raise NoSeInstala(f"tiene un «{encontrado}», que Python ejecuta al arrancar: VOX Desk "
                              "no ejecuta nada de un repositorio clonado")


def _json(lector: _Lector, ruta: Path, maximo: int = MAXIMO_BYTES) -> dict[str, Any]:
    try:
        datos = json.loads(lector.leer(ruta, maximo))
    except (json.JSONDecodeError, RecursionError):
        datos = None
    if not isinstance(datos, dict):
        raise NoSeInstala(f"{ruta.name} tiene errores de formato")
    return datos


def _de_npm(tabla: Any) -> Iterator[str]:
    """Los paquetes de una tabla de package.json: nombre y versión, del registro de npm."""
    for nombre, version in (tabla.items() if isinstance(tabla, dict) else ()):
        if isinstance(version, dict):  # overrides anidados
            yield from _de_npm(version)
            continue
        version = str(version).strip()
        if (not _NOMBRE_NPM.fullmatch(nombre) or not _VERSION_NPM.fullmatch(version.lstrip("$"))
                or _ES_ARCHIVO.search(version)):
            raise NoSeInstala(f"package.json pide «{una_linea(nombre, 80)}» desde otro sitio "
                              f"(«{una_linea(version, 120)}»): VOX Desk solo instala del registro "
                              "de npm, por nombre y versión")
        yield una_linea(f"{nombre} {version}", 80)


def _direcciones(datos: Any) -> Iterator[str]:
    """Todas las direcciones de un package-lock.json, de cualquiera de sus versiones."""
    pendientes = [datos]
    while pendientes:
        valor = pendientes.pop()
        if isinstance(valor, dict):
            for clave in ("resolved", "version"):
                texto = valor.get(clave)
                if isinstance(texto, str) and re.search(r"[:/]", texto):
                    yield texto
            pendientes += valor.values()


def _package_json(lector: _Lector, carpeta: Path) -> tuple[list[str], list[str]]:
    """Los paquetes y los scripts de un package.json que solo usa el registro de npm."""
    datos = _json(lector, carpeta / "package.json")
    for padre in (carpeta, *carpeta.parents):  # npm instalaría también los demás proyectos
        if (os.path.lexists(padre / "package.json")
                and _json(lector, padre / "package.json").get("workspaces")):
            raise NoSeInstala("es parte de varios proyectos que se instalan juntos («workspaces» "
                              "en package.json) y no puedo enseñarte todos sus paquetes")
        if padre == lector.raiz:
            break
    if os.path.lexists(carpeta / ".npmrc"):
        for linea in lector.leer(carpeta / ".npmrc").splitlines():
            clave, _, valor = (p.strip() for p in linea.partition("="))
            if clave and clave[0] not in "#;" and clave not in _NPMRC_INOCUO \
                    and (clave, valor.rstrip("/")) != ("registry", REGISTRO_NPM):
                raise NoSeInstala("su .npmrc cambia de dónde o cómo instala npm "
                                  f"(«{una_linea(clave, 60)}»)")
    for nombre in ("npm-shrinkwrap.json", "package-lock.json"):
        if os.path.lexists(carpeta / nombre):
            otra = next((d for d in _direcciones(_json(lector, carpeta / nombre, MAXIMO_LOCK))
                         if not d.startswith((f"{REGISTRO_NPM}/", "npm:"))), None)
            if otra is not None:
                raise NoSeInstala(f"{nombre} descarga de otro sitio («{una_linea(otra, 120)}»): "
                                  "VOX Desk solo instala del registro de npm")
    list(_de_npm(datos.get("overrides")))
    paquetes = [p for campo in ("dependencies", "devDependencies", "optionalDependencies",
                                "peerDependencies") for p in _de_npm(datos.get(campo))]
    return paquetes, [f"{una_linea(nombre, 40)}: {una_linea(orden, 120)}"
                      for nombre, orden in _tabla(datos, "scripts").items()]


def gestores_de(carpeta: Path) -> list[str]:
    """Con qué gestores se instalan los paquetes de la carpeta, según los archivos que tiene."""
    de = {"pip": ("requirements.txt", "pyproject.toml", "setup.py"), "npm": ("package.json",)}
    return [g for g in GESTORES if any((carpeta / n).is_file() for n in de[g])]


def planear(carpeta: Path, raiz: Path, gestor: str) -> Plan:
    """Lo que instalaría `gestor` en `carpeta`, que está dentro del repositorio `raiz`. Lanza
    `NoSeInstala`."""
    lector, scripts, el_proyecto = _Lector(raiz), [], False
    if gestor == "npm":
        paquetes, scripts = _package_json(lector, carpeta)
    else:
        _sin_codigo_al_arrancar(carpeta)
        el_proyecto = not (carpeta / "requirements.txt").is_file()
        paquetes = (_proyecto(lector, carpeta) if el_proyecto
                    else _requirements(lector, carpeta / "requirements.txt"))
    if not paquetes:
        raise NoSeInstala(f"{next(iter(lector.leidos)).name} no pide ningún paquete")
    return Plan(gestor, carpeta, lector.leidos, tuple(dict.fromkeys(paquetes)), el_proyecto,
                tuple(scripts))


# ---------------------------------------------------------------- las órdenes

def python_de(entorno_virtual: Path) -> Path:
    return entorno_virtual / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")


def orden_de_venv(python: list[str], carpeta: Path) -> list[str]:
    return [*python, "-I", "-m", "venv", str(carpeta / CARPETA_DE["pip"])]


def orden_de_pip(plan: Plan) -> list[str]:
    que = ["-e", str(plan.carpeta)] if plan.el_proyecto else \
        ["-r", str(plan.carpeta / "requirements.txt")]
    return [str(python_de(plan.carpeta_de_paquetes)), "-I", "-m", "pip", "install", *que]


def orden_de_npm(npm: list[str]) -> list[str]:
    return [*npm, "install", "--ignore-scripts"]


def ordenes(plan: Plan, python: str = "") -> list[str]:
    """Las órdenes como las confirma el usuario y quedan en el registro: con las rutas relativas a
    la carpeta del proyecto. `python`: con qué se crea el .venv; vacío si ya está."""
    if plan.gestor == "npm":
        return ["npm install --ignore-scripts"]
    que = "-e ." if plan.el_proyecto else "-r requirements.txt"
    return [*([f"{python} -I -m venv .venv"] if python else []),
            f".venv\\Scripts\\python -I -m pip install {que}"]


def texto_de_scripts(plan: Plan) -> str:
    """Los scripts de package.json, para decidir aparte."""
    if not plan.scripts:
        return ""
    return ("\nScripts de package.json (VOX Desk no ejecutó ninguno; puedes autorizarlos aparte, "
            "ejecutándolos tú):\n"
            + "\n".join(f"- {s}" for s in y_mas(list(plan.scripts), MAXIMO_POR_LISTA)))


def vista_previa(plan: Plan, existe: bool, que_se_hace: list[str]) -> str:
    """Lo que se enseña antes de «confirmo»: qué, de dónde, dónde y con qué órdenes. `existe`: la
    carpeta de paquetes ya está."""
    donde = f"{'su entorno virtual' if plan.gestor == 'pip' else 'su carpeta'} " \
            f"{CARPETA_DE[plan.gestor]}{'' if existe else ' (se crea ahora)'}"
    codigo = ("Un paquete de PyPI puede ejecutar código suyo al instalarse; del repositorio no se "
              "ejecuta nada.") if plan.gestor == "pip" else "No se ejecuta ningún script."
    return "\n".join([
        "Instalar los paquetes de un repositorio que clonó VOX Desk:",
        f"  {plan.carpeta}",
        f"  Con {plan.gestor}, en {donde}; nada fuera del repositorio",
        f"  Paquetes ({len(plan.paquetes)}): "
        + ", ".join(y_mas(list(plan.paquetes), MAXIMO_POR_LISTA)),
        f"  Origen: {ORIGENES[plan.gestor]}; también los que necesiten esos paquetes",
        "  Órdenes, en esa carpeta:",
        *(f"    {orden}" for orden in que_se_hace),
        f"{codigo} Tarda {TIEMPO_INSTALAR_S / 60:.0f} minutos como máximo."])


# El lanzador de Python de Windows puede instalar un Python si no hay ninguno: aquí, nunca solo.
SIN_INSTALAR_PYTHON = {"PYTHON_MANAGER_AUTOMATIC_INSTALL": "false"}


def entorno_de_pip(entorno: Mapping[str, str]) -> dict[str, str]:
    """Sin la configuración de pip ni las variables de Python de quien abrió VOX Desk, y sin poder
    instalar fuera de un entorno virtual."""
    limpio = {k: v for k, v in entorno.items()
              if not k.upper().startswith(("PIP_", "PYTHON", "PY_PYTHON", "VIRTUAL_ENV"))}
    return limpio | SIN_INSTALAR_PYTHON | {
        "PIP_CONFIG_FILE": os.devnull, "PIP_REQUIRE_VIRTUALENV": "1", "PIP_NO_INPUT": "1",
        "PIP_DISABLE_PIP_VERSION_CHECK": "1", "NoDefaultCurrentDirectoryInExePath": "1"}


def entorno_de_npm(entorno: Mapping[str, str]) -> dict[str, str]:
    """Sin la configuración de npm ni las opciones de Node de quien abrió VOX Desk: solo el registro
    de npm, sin git, sin scripts y sin escribir package-lock.json."""
    limpio = {k: v for k, v in entorno.items() if not k.upper().startswith(
        ("NPM_CONFIG_", "NODE_OPTIONS", "NODE_PATH", "NODE_ENV"))}
    nada = os.path.join(tempfile.gettempdir(), "voxdesk-no-existe")
    return limpio | {f"npm_config_{clave}": valor for clave, valor in {
        "registry": f"{REGISTRO_NPM}/", "ignore_scripts": "true", "save": "false",
        "userconfig": os.path.join(nada, "usuario"), "globalconfig": os.path.join(nada, "equipo"),
        "git": os.path.join(nada, "git"), "allow_git": "none", "allow_remote": "none",
        "allow_file": "none", "allow_directory": "none",
        "audit": "false", "fund": "false", "update_notifier": "false",
    }.items()} | {"NoDefaultCurrentDirectoryInExePath": "1"}


def motivo_de_fallo(proceso: subprocess.CompletedProcess) -> str:
    """La línea que explica por qué falló pip o npm."""
    lineas = [l.strip() for l in f"{proceso.stdout or ''}\n{proceso.stderr or ''}".splitlines()
              if l.strip()]
    de_npm = [l for l in lineas if re.match(r"npm (?:error|ERR!)", l) and len(l.split()) > 4
              and "complete log" not in l]
    de_pip = [l for l in lineas if re.match(r"(?i)error\b", l)]
    elegida = (de_npm[:1] or de_pip[-1:] or lineas[-1:] or ["sin explicación"])[0]
    return una_linea(elegida, 200)


# ---------------------------------------------------------------- simulación

class InstaladorSimulado:
    """Python, pip y npm del equipo simulado: dejan en el disco las carpetas que dejarían los de
    verdad, sin red."""

    def __init__(self, hay: tuple[str, ...] = GESTORES):
        self.hay = hay
        self.llamadas: list[list[str]] = []

    def python(self) -> list[str] | None:
        return ["C:/Windows/py.exe", "-3"] if "pip" in self.hay else None

    def npm(self) -> list[str] | None:
        return ["C:/nodejs/node.exe", "C:/nodejs/npm-cli.js"] if "npm" in self.hay else None

    def correr(self, argv: list[str], carpeta: Path, limite: float,
               entorno: Mapping[str, str]) -> subprocess.CompletedProcess:
        self.llamadas.append(list(argv))
        if "venv" in argv:
            python = python_de(Path(argv[-1]))
            python.parent.mkdir(parents=True)
            python.write_bytes(b"")
        elif "pip" in argv:
            (Path(argv[0]).parent / "paquetes").write_text("instalados", encoding="utf-8")
            if "-e" in argv:
                datos = Path(argv[-1]) / "proyecto.egg-info"
                datos.mkdir(exist_ok=True)
                (datos / "PKG-INFO").write_text("proyecto", encoding="utf-8")
        else:
            (carpeta / "node_modules").mkdir(exist_ok=True)
            (carpeta / "node_modules" / "paquetes").write_text("instalados", encoding="utf-8")
        return subprocess.CompletedProcess(argv, 0, "", "")
