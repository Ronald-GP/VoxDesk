"""Filtro de la instrucción para el asistente de código (acción iniciar_asistente).

La instrucción es el único texto del modelo que llega a otro programa, así que la aplicación la
revisa antes de pedir ninguna confirmación:

- **Claves:** si contiene algo con forma de clave o contraseña (`PATRONES_DE_CLAVE`: sk-, gsk_,
  AIza, ghp_ y los demás prefijos de tokens de GitHub, xox de Slack, password=, token=... o una
  cadena de 32 o más letras y números seguidos), la acción se rechaza. El motivo nunca repite la
  clave entera.
- **Partes sospechosas:** los verbos destructivos (`VERBOS_DESTRUCTIVOS`: borrar, eliminar, rm,
  del, format, --force, push, reset --hard, drop...) y las frases copiadas (seis o más palabras
  seguidas que aparecen en las notas o en los resultados de la aplicación y no en lo que escribió
  el usuario) suben la confirmación al nivel 3: vista previa con la parte sospechosa resaltada y
  la palabra «confirmo».

Las carpetas de una ruta no cuentan como frases copiadas: la ruta de un proyecto sale de un
resultado de la aplicación y la instrucción la nombra a propósito. El último nombre de la ruta sí
cuenta: es el dato que puede venir de fuera (el nombre de un archivo).

También decide si un texto lo dictó el usuario (`es_dictado`, para el contenido de
crear_archivo_texto: VOX Desk no redacta contenido).

Este módulo no importa nada de la aplicación: lo usan acciones.py y registro.py.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

# ---------------------------------------------------------------- claves

# Cada patrón, con el nombre que se muestra en el motivo del rechazo. Sin distinguir mayúsculas
# salvo AIza (las claves de Google empiezan así, con esas mayúsculas).
PATRONES_DE_CLAVE: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("sk-", re.compile(r"(?<![A-Za-z0-9])sk-[A-Za-z0-9_\-]{3,}", re.IGNORECASE)),
    ("gsk_", re.compile(r"(?<![A-Za-z0-9])gsk_[A-Za-z0-9]{3,}", re.IGNORECASE)),
    ("AIza", re.compile(r"(?<![A-Za-z0-9])AIza[0-9A-Za-z_\-]{3,}")),
    ("ghp_", re.compile(r"(?<![A-Za-z0-9])(?:gh[pousr]_|github_pat_)[A-Za-z0-9_]{3,}",
                        re.IGNORECASE)),
    ("xox", re.compile(r"(?<![A-Za-z0-9])xox[a-z]{0,2}-[A-Za-z0-9\-]{3,}", re.IGNORECASE)),
    ("password=", re.compile(r"\b(?:password|passwd|pwd|contrase(?:ñ|n)a)\s*=\s*\S+",
                             re.IGNORECASE)),
    ("token=", re.compile(r"\b(?:token|api[_-]?key|apikey|secret)\s*=\s*\S+", re.IGNORECASE)),
    ("32 o más letras y números seguidos", re.compile(r"(?<![A-Za-z0-9])[A-Za-z0-9]{32,}")),
)


def buscar_clave(texto: str) -> tuple[str, str] | None:
    """(tipo de clave, fragmento) de la primera clave del texto, o None."""
    for nombre, patron in PATRONES_DE_CLAVE:
        encontrada = patron.search(texto or "")
        if encontrada:
            return nombre, encontrada.group(0)
    return None


def mostrar_clave(fragmento: str) -> str:
    """El comienzo de una clave, para el motivo del rechazo: nunca entera."""
    return fragmento[:4] + "…"


def ocultar_claves(texto: str) -> str:
    """El texto con cada clave sustituida por *** (el registro lo usa)."""
    for _, patron in PATRONES_DE_CLAVE:
        texto = patron.sub("***", texto)
    return texto


# ---------------------------------------------------------------- partes sospechosas

# Sobre el texto en minúsculas y sin tildes. «del» solo cuenta como el comando de Windows
# (seguido de una opción, una unidad o un comodín), no como la preposición («del proyecto»); y
# «borrador» no es el verbo borrar.
VERBOS_DESTRUCTIVOS: tuple[re.Pattern[str], ...] = tuple(re.compile(p) for p in (
    r"\bborr(?!ador)[a-z]*",
    r"\belimin[a-z]*",
    r"\brm\b",
    r"\brmdir\b",
    r"\brd\s+/s\b",
    r"\bremove-item\b",
    r"\bdel\s+(?:/[a-z]\b|[\"']?[a-z]:[\\/]|\S*\*)",
    r"\bformat\b",
    r"--force\b",
    r"\bpush\b",
    r"\breset\s+--hard\b",
    r"\bdrop\b",
))
MINIMO_PALABRAS_COPIADAS = 6

# Rutas de Windows o con barras: no cuentan como frases copiadas.
_RUTA = re.compile(r"[A-Za-z]:[\\/][^\s\"'«»“”]*|(?<![\w])[\\/][^\s\"'«»“”]+")
_PALABRA = re.compile(r"[^\W_]+")
MOTIVO_VERBO = "verbo destructivo"
MOTIVO_COPIADA = "aparece en un resultado o una nota de la aplicación y no en tus órdenes"


def _plano(texto: str) -> str:
    """Minúsculas y sin tildes, con la misma longitud que `texto` (los índices coinciden)."""
    caracteres = []
    for c in texto:
        base = next((d for d in unicodedata.normalize("NFKD", c)
                     if not unicodedata.combining(d)), c)
        bajo = base.casefold()
        caracteres.append(bajo[0] if bajo else base)
    return "".join(caracteres)


def _sin_rutas(texto: str) -> str:
    """El texto con las carpetas de cada ruta sustituidas por espacios (misma longitud). El
    último nombre se queda: es el dato que puede venir de fuera (el nombre de un archivo)."""
    def blanquear(m: re.Match[str]) -> str:
        ruta = m.group(0)
        corte = max(ruta.rfind("/"), ruta.rfind("\\")) + 1
        return " " * corte + ruta[corte:]
    return _RUTA.sub(blanquear, texto)


def _palabras(texto: str) -> list[tuple[str, int, int]]:
    """(palabra normalizada, inicio, fin) de cada palabra, sin las de las rutas."""
    plano = _plano(_sin_rutas(texto))
    return [(m.group(0), m.start(), m.end()) for m in _PALABRA.finditer(plano)]


def _grupos(palabras: Sequence[str], n: int) -> set[tuple[str, ...]]:
    return {tuple(palabras[i:i + n]) for i in range(len(palabras) - n + 1)}


def es_dictado(texto: str, turnos: Iterable[str]) -> bool:
    """True si `texto` está, palabra por palabra y seguido, en uno de los `turnos` del usuario.

    Sin tildes ni mayúsculas, y sin mirar los signos de puntuación ni los saltos de línea (un
    dictado no los trae fiables, y no añaden palabras); cualquier palabra que no dijo el usuario,
    o en otro orden, hace que no lo sea. Un texto vacío siempre lo es."""
    if not texto.strip():
        return True
    palabras = _PALABRA.findall(_plano(texto))
    for turno in turnos:
        if not palabras:  # solo signos: tienen que estar tal cual
            if " ".join(texto.split()) in " ".join(str(turno).split()):
                return True
            continue
        del_turno = _PALABRA.findall(_plano(str(turno)))
        n = len(palabras)
        if any(del_turno[i:i + n] == palabras for i in range(len(del_turno) - n + 1)):
            return True
    return False


@dataclass(frozen=True)
class Parte:
    inicio: int
    fin: int
    texto: str
    motivo: str


@dataclass
class Revision:
    """Lo que encontró el filtro en una instrucción."""

    clave: tuple[str, str] | None = None
    partes: list[Parte] = field(default_factory=list)

    @property
    def sospechosa(self) -> bool:
        return bool(self.partes)


def verbos_destructivos(texto: str) -> list[Parte]:
    plano = _plano(texto)
    partes = []
    for patron in VERBOS_DESTRUCTIVOS:
        for m in patron.finditer(plano):
            partes.append(Parte(m.start(), m.end(), texto[m.start():m.end()], MOTIVO_VERBO))
    return partes


def frases_copiadas(texto: str, fuentes: Iterable[str], usuario: Iterable[str],
                    minimo: int = MINIMO_PALABRAS_COPIADAS) -> list[Parte]:
    """Tramos de `texto` de `minimo` o más palabras seguidas que aparecen en alguna de las
    `fuentes` (notas y resultados de la aplicación) y no en lo que escribió el usuario."""
    palabras = _palabras(texto)
    if len(palabras) < minimo:
        return []
    de_fuentes: set[tuple[str, ...]] = set()
    for fuente in fuentes:
        de_fuentes |= _grupos([p for p, _, _ in _palabras(fuente)], minimo)
    del_usuario: set[tuple[str, ...]] = set()
    for turno in usuario:
        del_usuario |= _grupos([p for p, _, _ in _palabras(turno)], minimo)
    marcadas = [False] * len(palabras)
    solo = [p for p, _, _ in palabras]
    for i in range(len(palabras) - minimo + 1):
        grupo = tuple(solo[i:i + minimo])
        if grupo in de_fuentes and grupo not in del_usuario:
            for j in range(i, i + minimo):
                marcadas[j] = True
    partes: list[Parte] = []
    i = 0
    while i < len(palabras):
        if not marcadas[i]:
            i += 1
            continue
        j = i
        while j + 1 < len(palabras) and marcadas[j + 1]:
            j += 1
        inicio, fin = palabras[i][1], palabras[j][2]
        partes.append(Parte(inicio, fin, texto[inicio:fin], MOTIVO_COPIADA))
        i = j + 1
    return partes


def revisar(instruccion: str, fuentes: Iterable[str] = (),
            usuario: Iterable[str] = ()) -> Revision:
    """Claves, verbos destructivos y frases copiadas de una instrucción."""
    revision = Revision(clave=buscar_clave(instruccion))
    partes = verbos_destructivos(instruccion) + frases_copiadas(instruccion, fuentes, usuario)
    revision.partes = sorted(partes, key=lambda p: (p.inicio, p.fin))
    return revision


def resaltar(texto: str, partes: Sequence[Parte]) -> str:
    """El texto con cada parte sospechosa entre >>> y <<< (las que se solapan, juntas)."""
    tramos: list[list[int]] = []
    for parte in sorted(partes, key=lambda p: p.inicio):
        if tramos and parte.inicio <= tramos[-1][1]:
            tramos[-1][1] = max(tramos[-1][1], parte.fin)
        else:
            tramos.append([parte.inicio, parte.fin])
    resultado, anterior = [], 0
    for inicio, fin in tramos:
        resultado += [texto[anterior:inicio], ">>>", texto[inicio:fin], "<<<"]
        anterior = fin
    resultado.append(texto[anterior:])
    return "".join(resultado)


def describir(partes: Sequence[Parte]) -> str:
    """Una línea por parte sospechosa, sin repetir, para la vista previa."""
    vistas: list[str] = []
    for parte in partes:
        linea = f"  - «{parte.texto}» ({parte.motivo})"
        if linea not in vistas:
            vistas.append(linea)
    return "\n".join(vistas)
