"""Repositorios públicos de GitHub: la dirección, la ficha y cómo se llama a git (fase 6, bloque A).

- `leer_url`: solo https://github.com/<usuario>/<repositorio> (con o sin .git final). Cualquier otra
  cosa (otro servidor, http, credenciales, git@, una ruta de este equipo) se rechaza con el motivo.
- `consultar_github`: la ficha del repositorio en la API pública, sin credenciales y con 10 s como
  máximo. `Ficha` se queda con lo que enseña la vista previa, en una línea y sin caracteres de
  control: son textos de otra persona.
- `argumentos_de_clonar` y `entorno_de_git`: git sin la configuración del usuario ni la del sistema
  (así no hay filtros, hooks, plantillas, credenciales guardadas ni direcciones reescritas), sin
  preguntas, sin submódulos y solo por https. Nada de lo clonado se ejecuta.
- `leer_estado`: el commit y los cambios de una carpeta clonada, para saber si se puede deshacer.

Este módulo no ejecuta nada: los comandos los lanza acciones.py. `GitSimulado` y `github_simulado`
hacen sus veces en el eval y en las pruebas, sin red y sin git.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

API = "https://api.github.com/repos/{}/{}"
TIEMPO_API_S = 10.0
TIEMPO_CLONAR_S = 120.0
TIEMPO_ESTADO_S = 30.0
MAXIMO_RESPUESTA = 1024 * 1024
MAXIMO_DESCRIPCION = 200
FORMA = "https://github.com/<usuario>/<repositorio>"
# Las licencias que se reconocen, por su identificador SPDX. Con cualquier otra, o sin licencia, la
# confirmación sube a «confirmo».
LICENCIAS = frozenset({"MIT", "Apache-2.0", "GPL-2.0", "GPL-3.0", "BSD-2-Clause", "BSD-3-Clause",
                       "MPL-2.0", "ISC", "Unlicense"})

_USUARIO = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})")
_NOMBRE = re.compile(r"[A-Za-z0-9._-]{1,100}")


# ---------------------------------------------------------------- la dirección

@dataclass(frozen=True)
class Repositorio:
    usuario: str
    nombre: str

    @property
    def url(self) -> str:
        return f"https://github.com/{self.usuario}/{self.nombre}"

    @property
    def completo(self) -> str:
        return f"{self.usuario}/{self.nombre}"


def leer_url(texto: str) -> Repositorio:
    """El repositorio de una dirección escrita por el usuario. Lanza ValueError con el motivo si no
    es https://github.com/<usuario>/<repositorio>. El motivo no repite la dirección: puede llevar
    una contraseña."""
    url = (texto or "").strip().strip("<>\"'«»").strip()
    solo = f"VOX Desk solo clona repositorios públicos de GitHub: {FORMA}."
    if not url:
        raise ValueError(f"Falta la dirección del repositorio. {solo}")
    if re.match(r"[A-Za-z]:|[\\/~.]|file:", url, re.IGNORECASE):
        raise ValueError(f"Eso es una ruta de este equipo, no una dirección de GitHub. {solo}")
    if url.casefold().startswith(("git@", "ssh:")):
        raise ValueError(f"Esa dirección es de SSH (git@). {solo}")
    if any(c.isspace() or not c.isprintable() or c in "\\%" for c in url):
        raise ValueError(f"La dirección del repositorio tiene caracteres no válidos. {solo}")
    esquema, separador, resto = url.partition("://")
    if not separador:
        raise ValueError(f"La dirección del repositorio tiene que empezar por https://. {solo}")
    if "@" in resto.split("/", 1)[0]:
        raise ValueError("La dirección lleva un usuario o una contraseña: VOX Desk no usa "
                         f"credenciales. {solo}")
    if esquema.casefold() != "https":
        raise ValueError(f"La dirección usa {esquema.casefold()}://, no https://. {solo}")
    partes = urlsplit(url)
    if partes.netloc.casefold() != "github.com":
        raise ValueError(f"El repositorio no está en github.com. {solo}")
    trozos = partes.path.strip("/").split("/")
    if partes.query or partes.fragment or len(trozos) != 2:
        raise ValueError("La dirección tiene que ser la del repositorio, sin nada más (ni una rama, "
                         f"ni un archivo, ni una búsqueda). {solo}")
    usuario, nombre = trozos[0], re.sub(r"\.git$", "", trozos[1], flags=re.IGNORECASE)
    if not _USUARIO.fullmatch(usuario) or not _NOMBRE.fullmatch(nombre) or not nombre.strip("."):
        raise ValueError(f"El usuario o el nombre del repositorio no son válidos en GitHub. {solo}")
    return Repositorio(usuario, nombre)


# ---------------------------------------------------------------- la ficha de la API

class GitHubNoResponde(OSError):
    """La API no contestó (sin conexión, tiempo agotado, límite de consultas...)."""


class RepositorioNoExiste(OSError):
    """La API dice que no hay un repositorio público con ese nombre."""


def una_linea(texto: Any, maximo: int) -> str:
    """Un texto de fuera en una línea, sin caracteres de control y recortado."""
    limpio = "".join(c if c.isprintable() else " " for c in str(texto or ""))
    limpio = " ".join(limpio.split())
    return limpio if len(limpio) <= maximo else limpio[:maximo - 1] + "…"


@dataclass(frozen=True)
class Ficha:
    """Lo que enseña la vista previa."""

    nombre: str
    descripcion: str
    licencia: str  # identificador SPDX; vacío si GitHub no la reconoce o no hay
    tamano_kb: int | None
    rama: str

    @property
    def licencia_reconocida(self) -> bool:
        return self.licencia in LICENCIAS


def leer_ficha(datos: Mapping[str, Any], repositorio: Repositorio) -> Ficha:
    licencia = datos.get("license")
    spdx = una_linea(licencia.get("spdx_id"), 40) if isinstance(licencia, Mapping) else ""
    tamano = datos.get("size")
    return Ficha(
        nombre=una_linea(datos.get("full_name"), 160) or repositorio.completo,
        descripcion=una_linea(datos.get("description"), MAXIMO_DESCRIPCION),
        licencia="" if spdx == "NOASSERTION" else spdx,
        tamano_kb=tamano if isinstance(tamano, int) and tamano >= 0 else None,
        rama=una_linea(datos.get("default_branch"), 100),
    )


def consultar_github(usuario: str, nombre: str) -> dict[str, Any]:
    """La ficha del repositorio en la API pública de GitHub, sin credenciales. Lanza
    `RepositorioNoExiste` o `GitHubNoResponde`."""
    peticion = urllib.request.Request(API.format(usuario, nombre),
                                      headers={"Accept": "application/vnd.github+json"})
    fin = time.monotonic() + TIEMPO_API_S
    trozos: list[bytes] = []
    try:
        with urllib.request.urlopen(peticion, timeout=TIEMPO_API_S) as respuesta:
            # El tiempo de urlopen es el de cada lectura: aquí se mide el de toda la respuesta.
            while trozo := respuesta.read(64 * 1024):
                trozos.append(trozo)
                if time.monotonic() > fin:
                    raise GitHubNoResponde(f"tardó más de {TIEMPO_API_S:.0f} s")
                if sum(map(len, trozos)) > MAXIMO_RESPUESTA:
                    raise GitHubNoResponde("su respuesta es demasiado grande")
        datos = json.loads(b"".join(trozos))
    except urllib.error.HTTPError as error:
        if error.code in (404, 451):
            raise RepositorioNoExiste(f"GitHub respondió {error.code}") from None
        if error.code in (403, 429):
            raise GitHubNoResponde("alcanzaste su límite de consultas por hora") from None
        raise GitHubNoResponde(f"respondió con el error {error.code}") from None
    except TimeoutError:
        raise GitHubNoResponde(f"tardó más de {TIEMPO_API_S:.0f} s") from None
    except urllib.error.URLError as error:
        motivo = (f"tardó más de {TIEMPO_API_S:.0f} s" if isinstance(error.reason, TimeoutError)
                  else "no hay conexión con GitHub")
        raise GitHubNoResponde(motivo) from None
    except ValueError:
        raise GitHubNoResponde("su respuesta no se entiende") from None
    if not isinstance(datos, dict):
        raise GitHubNoResponde("su respuesta no se entiende")
    return datos


# ---------------------------------------------------------------- git

# Opciones que van en cada llamada, por encima de la configuración del propio repositorio.
OPCIONES_DE_GIT = (
    "-c", "credential.helper=", "-c", "core.askPass=",  # sin credenciales guardadas ni preguntas
    "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false",  # nada que ejecutar
    "-c", "core.symlinks=false",  # un enlace del repositorio se guarda como texto
    "-c", "core.longpaths=true",
    "-c", "protocol.allow=never", "-c", "protocol.https.allow=always",
    "-c", "http.lowSpeedLimit=1", "-c", "http.lowSpeedTime=30",
    # Los certificados del sistema, como hace Git para Windows con su configuración de fábrica.
    *(("-c", "http.sslBackend=schannel") if sys.platform == "win32" else ()),
)


def entorno_de_git(entorno: Mapping[str, str]) -> dict[str, str]:
    """El entorno para llamar a git: sin las variables GIT_* de quien lanzó VOX Desk y sin leer la
    configuración del usuario ni la del sistema."""
    limpio = {k: v for k, v in entorno.items() if not k.upper().startswith("GIT_")}
    return limpio | {
        "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never", "GIT_ASKPASS": "",
        "SSH_ASKPASS": "", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_ATTR_NOSYSTEM": "1", "GIT_LFS_SKIP_SMUDGE": "1", "LC_ALL": "C",
    }


def argumentos_de_clonar(repositorio: Repositorio, carpeta: Path) -> list[str]:
    return [*OPCIONES_DE_GIT, "clone", "--no-recurse-submodules", "--template=", "--",
            f"{repositorio.url}.git", str(carpeta)]


def argumentos_de_estado(carpeta: Path) -> tuple[list[str], list[str]]:
    """Las dos consultas de `leer_estado`: el commit y los cambios, y los commits que solo están en
    este equipo."""
    # autocrlf=input: que git haya cambiado los finales de línea al usarlo no es un cambio.
    consulta = [*OPCIONES_DE_GIT, "-c", "core.quotePath=false", "-c", "core.autocrlf=input",
                "--no-optional-locks", "-C", str(carpeta)]
    return ([*consulta, "status", "--porcelain=v2", "--branch", "--show-stash", "--ignored"],
            [*consulta, "rev-list", "--max-count=1", "--branches", "--not", "--remotes"])


@dataclass(frozen=True)
class EstadoDelClon:
    commit: str  # el de HEAD
    cambios: tuple[str, ...]  # modificados, nuevos e ignorados por git
    reserva: bool  # hay algo en git stash
    commits_propios: bool  # commits en alguna rama que no vinieron de GitHub


def leer_estado(salida_status: str, salida_commits: str) -> EstadoDelClon:
    commit, cambios, reserva = "", [], False
    # Por columnas: «1 XY sub mH mI mW hH hI ruta», «2 ... X<n> ruta\torigen», «u ... ruta»,
    # «? ruta» y «! ruta».
    columnas = {"1": 8, "2": 9, "u": 10, "?": 1, "!": 1}
    for linea in salida_status.splitlines():
        if linea.startswith("# branch.oid "):
            commit = linea.removeprefix("# branch.oid ").strip()
        elif linea.startswith("# stash "):
            reserva = True
        elif linea[:1] in columnas:
            cambios.append(linea.split(" ", columnas[linea[0]])[-1].split("\t")[0].strip('"'))
    return EstadoDelClon(commit, tuple(cambios), reserva, bool(salida_commits.strip()))


# ---------------------------------------------------------------- simulación

REPOSITORIO_SIMULADO = Repositorio("Ronald-GP", "saludo-vox")
ARCHIVOS_SIMULADOS = {
    "README.md": "# saludo-vox\n\nRequisitos: Python 3.11 o superior.\n\n"
                 "```\npip install -r requirements.txt\npython saludo.py\n```\n",
    "requirements.txt": "rich\n", "saludo.py": "from rich import print\n\nprint('Hola')\n",
    "LICENSE": "MIT License\n", ".gitignore": ".venv/\n",
}
FICHA_SIMULADA = {
    "full_name": REPOSITORIO_SIMULADO.completo, "size": 4, "default_branch": "main",
    "description": "Un saludo en la consola con la librería rich",
    "license": {"key": "mit", "name": "MIT License", "spdx_id": "MIT"},
}


def github_simulado(usuario: str, nombre: str) -> dict[str, Any]:
    """La API de GitHub del equipo simulado: solo existe `REPOSITORIO_SIMULADO`."""
    if Repositorio(usuario, nombre) != REPOSITORIO_SIMULADO:
        raise RepositorioNoExiste("simulado")
    return dict(FICHA_SIMULADA)


class GitSimulado:
    """git del equipo simulado: clonar escribe `archivos` en la carpeta; el estado sale de comparar
    con ellos lo que hay. `.git/commit` es el commit de HEAD, y `.git/commits_propios` y
    `.git/reserva`, si existen, commits y un stash del usuario."""

    COMMIT = "5a1ad0" + "0" * 34

    def __init__(self, archivos: Mapping[str, str] | None = None):
        self.archivos = dict(ARCHIVOS_SIMULADOS if archivos is None else archivos)
        self.llamadas: list[list[str]] = []

    def __call__(self, argumentos: list[str], limite: float) -> subprocess.CompletedProcess:
        self.llamadas.append(list(argumentos))
        salida = "git version 0.0.0 (simulado)"
        if "clone" in argumentos:
            self._clonar(Path(argumentos[-1]))
        elif "-C" in argumentos:
            carpeta = Path(argumentos[argumentos.index("-C") + 1])
            salida = (self._estado(carpeta) if "status" in argumentos
                      else "propio" if (carpeta / ".git" / "commits_propios").exists() else "")
        return subprocess.CompletedProcess(["git", *argumentos], 0, salida, "")

    def _clonar(self, carpeta: Path) -> None:
        (carpeta / ".git").mkdir(parents=True)
        (carpeta / ".git" / "commit").write_text(self.COMMIT, encoding="utf-8")
        for nombre, texto in self.archivos.items():
            archivo = carpeta / nombre
            archivo.parent.mkdir(parents=True, exist_ok=True)
            archivo.write_text(texto, encoding="utf-8")

    def _estado(self, carpeta: Path) -> str:
        lineas = [f"# branch.oid {(carpeta / '.git' / 'commit').read_text(encoding='utf-8')}"]
        if (carpeta / ".git" / "reserva").exists():
            lineas.append("# stash 1")
        hay = {r.relative_to(carpeta).as_posix(): r for r in carpeta.rglob("*")
               if r.is_file() and ".git" not in r.relative_to(carpeta).parts}
        for nombre in sorted(set(hay) | set(self.archivos)):
            if nombre not in self.archivos:
                lineas.append(f"? {nombre}")
            elif (nombre not in hay
                  or hay[nombre].read_text(encoding="utf-8") != self.archivos[nombre]):
                lineas.append(f"1 .M N... 100644 100644 100644 0 0 {nombre}")
        return "\n".join(lineas)
