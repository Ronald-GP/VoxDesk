"""Catálogo de acciones y puerta única de ejecución (núcleo de seguridad de VOX Desk).

Cada acción del catálogo declara su id, una descripción corta, sus parámetros (tipo y
validación), su nivel de riesgo (0–4), cómo se prepara (valida la ruta con la política de rutas
y arma el comando exacto, sin ejecutar nada) y, si procede, cómo se deshace. El modelo solo ve
dos herramientas, `listar_acciones(accion?)` y `ejecutar_accion(accion, parametros)`, generadas
desde el catálogo: `accion` es una enumeración de los ids y la descripción de ejecutar_accion da
una línea por acción con los nombres de sus parámetros (`descripcion_para_el_modelo`). Lo que
significa cada parámetro y sus valores válidos solo están en `listar_acciones(accion)` y en el
error de parámetros no válidos (`detalle_para_el_modelo`), para que el prompt sea compacto.

Si el modelo llama directamente a una acción como si fuera una herramienta («buscar»), la
aplicación la normaliza a ejecutar_accion (`id_de_accion`) y pasa por esta misma puerta.

Toda ejecución pasa por `Puerta.ejecutar`, en este orden:
1. la acción existe y sus parámetros son válidos;
2. el perfil de config.toml permite su nivel (`PERFILES`);
3. la acción se prepara: política de rutas y comando exacto (nunca un shell);
4. la confirmación según el nivel, en la aplicación y no en el prompt:
   - 0: ninguna;
   - 1: el turno actual del usuario es un «sí» escrito por él, respondiendo a un Plan del
     turno anterior que muestra esta acción (su destino: ruta, nombre o página), y no han
     pasado más de
     `CADUCIDAD_S` segundos;
   - 2: lo de 1 y, además, una confirmación de la aplicación con el comando exacto (o, si
     la acción la da, su vista previa: origen y destino de cada archivo);
   - 3: lo de 1, una vista previa y la palabra exacta «confirmo» escrita por teclado;
   - 4: lo de 3 y la elevación de Windows (UAC): sfc_scannow y dism_restaurar (fase 5),
     solo con el perfil admin.
   Sin ese «sí» (el modelo llamó a la acción sin mostrar antes su Plan), la puerta no la
   rechaza: la deja en espera (`Pendiente`) y genera el Plan desde el catálogo
   (`plan_generado`: la descripción de la acción y sus parámetros, con las rutas completas), que
   el agente muestra al usuario. Si el usuario responde «sí» a ese Plan, la aplicación ejecuta la
   llamada en espera (`pendientes_confirmados`), con la misma acción y los mismos parámetros y
   por esta misma puerta; cualquier otra respuesta la descarta (fase 5, bloque A1).
   Cualquier otra respuesta a una confirmación de la aplicación cancela. El permiso es de esa
   acción y ese destino, se usa una vez, caduca y no se recuerda: la orden siguiente necesita su
   propio «sí». Una acción puede subir
   su confirmación (`Preparada.nivel_confirmacion`): iniciar_asistente pasa a pedir «confirmo»
   si su instrucción tiene una parte sospechosa (filtro.py);
5. la ejecución (o la simulación), la pila de deshacer de la sesión y el registro.

Deshacer: la acción puede devolver, al terminar, su `Inverso` (lo que hay que hacer para volver
atrás, cómo comprobar antes que todavía se puede y qué tiene que mostrar el Plan). «deshaz lo
último» tiene el nivel de la acción original y, si el inverso ya no se puede aplicar (el archivo
cambió o se movió), lo dice sin pedir confirmación y no toca nada. El resultado de una acción que
se puede deshacer termina con «Para deshacerla: …» (lo que guarda la pila de deshacer), para que
el Plan de «deshaz lo último» pueda nombrar la acción y lo que revierte.

Plan con origen y destino: una acción puede exigir que el Plan confirmado muestre varias cosas a
la vez (`Preparada.objetivos_todos`: una de cada grupo), por ejemplo el origen y el destino de
mover.

Pregunta en lugar de error: si falta un dato que solo puede dar el usuario (`Parametro.si_falta`,
el destino de clonar_repositorio), la acción lanza `FaltaDato` y el resultado es la pregunta. No
cuenta como parámetro mal puesto ni se reintenta: la orden siguiente trae la respuesta.

Perfil: sale de config.toml y solo lo cambia el usuario, editando el archivo o con el comando de la
aplicación /perfil (comandos.py), que llama a `Puerta.cambiar_perfil`. Ninguna acción puede.

Reintento: si una llamada trae parámetros que la acción no tiene o le faltan los obligatorios
(`ParametrosInvalidos`), la respuesta lista los parámetros válidos y el modelo puede repetirla
una vez en el mismo turno, sin otro «sí», con la misma acción y el mismo destino. Un segundo
fallo, o un reintento con otro destino, deja esa acción bloqueada hasta la orden siguiente.

El texto de un resultado o de un nombre de archivo o de carpeta nunca cuenta como
confirmación: la puerta solo mira el turno que escribió el usuario (`nuevo_turno`) y lo que el
usuario responde a sus propias preguntas.
"""

from __future__ import annotations

import json
import re
import time
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .politica import AccionRechazada


class ParametrosInvalidos(AccionRechazada):
    """La llamada trae parámetros que la acción no tiene, o le faltan obligatorios: se puede
    reintentar una vez (ver el docstring del módulo)."""


class FaltaDato(AccionRechazada):
    """Falta algo que solo puede decir el usuario: el mensaje es la pregunta."""


NIVELES = {
    0: "sin confirmación",
    1: "con tu «sí» a un Plan",
    2: "con tu «sí» y una segunda confirmación de la aplicación con el comando exacto",
    3: "con una vista previa y la palabra «confirmo» escrita",
    4: "con «confirmo» y la elevación de Windows (UAC)",
}
PERFILES = {"lectura": 0, "estandar": 2, "completo": 3, "admin": 4}
PERFIL_POR_DEFECTO = "estandar"
# El que solo se activa editando config.toml a mano.
PERFIL_A_MANO = "admin"
CADUCIDAD_S = 60.0
PALABRA_CONFIRMO = "confirmo"
MAX_TEXTO_PARAMETRO = 2000
# Lo que respondía la puerta a una acción de nivel 1 o más sin el «sí» del usuario (fase 4,
# bloque C). Desde la fase 5 (A1) esa llamada queda en espera con un Plan generado por la
# aplicación (`EN_ESPERA`); SIN_SI se conserva para los resultados guardados.
SIN_SI = ("Primero muestra el Plan y espera el sí del usuario: la aplicación solo acepta un «sí» "
          "que el usuario escriba justo después del Plan.")
# Fase 5, A1: lo que recibe el modelo cuando la llamada queda en espera del «sí».
EN_ESPERA = ("en espera: la aplicación mostró al usuario el Plan de esta acción y la ejecutará "
             "ella misma si responde «sí». No la repitas, no llames a otra acción de nivel 1 o "
             "más y no escribas otro Plan: responde solo con «Entendí: …».")
# El Plan que genera la aplicación para las llamadas en espera.
CABECERA_PLAN_DE_LA_APP = "Plan (generado por la aplicación):"
PIE_PLAN = "¿Confirmas? (sí / no / cambiar)"
# Lo que responde la puerta si el modelo repite una llamada que la aplicación ya ejecutó tras el
# «sí» del usuario.
YA_EJECUTADA = "no se repitió: la aplicación ya la ejecutó tras el «sí» del usuario. Resultado: {}"
# Largo máximo de un parámetro en una línea del Plan generado.
MAXIMO_EN_EL_PLAN = 160
# Lo que recibe el modelo cuando falta un dato que solo puede dar el usuario.
PREGUNTAR = "falta un dato y no se hizo nada. Pregunta al usuario, sin proponer nada: «{}»"
# Para el Plan de «deshaz lo último»: al final del resultado de lo que se puede deshacer.
PARA_DESHACER = "Para deshacerla: {}."

# Un «sí» del usuario: el turno entero es una de estas respuestas (sin tildes, mayúsculas ni
# signos). "sí, pero en mi app" no lo es: es una orden nueva.
AFIRMACIONES = frozenset({
    "si", "s", "ok", "vale", "dale", "claro", "adelante", "de acuerdo", "hazlo", "confirmo",
    "si adelante", "si hazlo", "si por favor", "si confirmo", "si dale", "si claro",
    "si de acuerdo", "si vale", "ok adelante", "vale adelante",
})
_SIGNOS = re.compile(r"[\s.,;:!¡?¿\"'«»()]+")
# Lo que marca un Plan pendiente de confirmación en la respuesta anterior del asistente.
_PLAN = re.compile(r"(¿\s*confirmas|\bplan\s*:)", re.IGNORECASE)

Preguntar = Callable[[str], Any]


def normalizar_respuesta(texto: str) -> str:
    sin_tildes = "".join(c for c in unicodedata.normalize("NFKD", texto or "")
                         if not unicodedata.combining(c))
    return " ".join(_SIGNOS.sub(" ", sin_tildes.casefold()).split())


def es_afirmacion(texto: str) -> bool:
    """El turno es solo un «sí» (o equivalente)."""
    return normalizar_respuesta(texto) in AFIRMACIONES


def tiene_plan(texto: str | None) -> bool:
    return bool(texto and _PLAN.search(texto))


# Un Plan escrito por el modelo: su cabecera, sus pasos y la pregunta final.
_CABECERA_DE_PLAN = re.compile(r"^\W*plan\b[^:\n]{0,60}:\W*", re.IGNORECASE)
_PASO = re.compile(r"^\s*(?:\d+\s*[.)]|[-*•])\s+")
_PREGUNTA = re.compile(r"¿\s*confirmas", re.IGNORECASE)


def _leer_planes(texto: str) -> tuple[list[str], list[list[str]], int]:
    """Las líneas de `texto` que no son de ningún Plan, los pasos de cada Plan y cuántas veces
    pregunta «¿Confirmas?»."""
    resto: list[str] = []
    planes: list[list[str]] = []
    preguntas, dentro = 0, False
    for linea in texto.splitlines():
        cabecera = _CABECERA_DE_PLAN.match(linea)
        if cabecera:
            en_la_misma = _PASO.sub("", linea[cabecera.end():]).strip()
            planes.append([en_la_misma] if en_la_misma else [])
            dentro = True
        elif _PREGUNTA.search(linea):
            preguntas += 1
            dentro = False
        elif dentro and _PASO.match(linea):
            planes[-1].append(_PASO.sub("", linea).strip())
        elif dentro and linea[:1].isspace() and linea.strip() and planes[-1]:
            planes[-1][-1] += f" {linea.strip()}"  # un paso que sigue en otra línea
        else:
            resto.append(linea)
    return resto, planes, preguntas


def sin_plan(texto: str) -> str:
    """`texto` sin los Planes que tenga ni su «¿Confirmas?»."""
    resto, _, _ = _leer_planes(texto)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(resto)).strip()


def _verbo(texto: str) -> str:
    """La raíz de la primera palabra: «Deshacer» y «Deshace» son la misma acción."""
    palabras = normalizar_respuesta(re.sub(r"[*_`]", " ", texto)).split()
    return re.sub(r"(?:[aei]r|[aeo])$", "", palabras[0]) if palabras else ""


def _forma_de_ruta(texto: str) -> str:
    return re.sub(r"/+", "/", str(texto).replace("\\", "/")).rstrip("/").casefold()


def aparece_en(valor: str, texto: str) -> bool:
    """`valor` (una ruta o un nombre) aparece entero en `texto`, sin distinguir mayúsculas ni
    el tipo de barra: "C:/a/web" no aparece en "C:/a/webapp" ni en "C:/a/web.txt". Un punto de
    final de frase sí vale («Vaciar la caché DNS.», fase 5)."""
    buscado = _forma_de_ruta(valor)
    if not buscado:
        return False
    patron = r"(?<![\w.\-])" + re.escape(buscado) + r"(?![\w\-]|\.[\w\-])"
    return re.search(patron, _forma_de_ruta(texto)) is not None


def _termina_en(valor: str, texto: str) -> bool:
    """Como `aparece_en`, pero lo que nombra `texto` es eso y no algo de dentro: "C:/a/web" no
    vale en "C:/a/web/.venv"."""
    patron = (r"(?<![\w.\-])" + re.escape(_forma_de_ruta(valor))
              + r"/?(?![\w\-/]|\.[\w\-])")
    return re.search(patron, _forma_de_ruta(texto)) is not None


# ---------------------------------------------------------------- definición de acciones

@dataclass(frozen=True)
class Parametro:
    nombre: str
    descripcion: str
    tipo: str = "texto"
    obligatorio: bool = False
    maximo: int = MAX_TEXTO_PARAMETRO
    # Obligatorio, pero solo lo sabe el usuario: si falta, la acción hace esta pregunta.
    si_falta: str = ""

    def validar(self, valor: Any) -> str:
        if self.tipo == "reemplazo":
            # Fase 5 (editar_texto): un objeto {"buscar": ..., "por": ...} (o ese objeto como
            # JSON). Se guarda como JSON para que los parámetros sigan siendo texto.
            if isinstance(valor, str):
                try:
                    valor = json.loads(valor)
                except ValueError:
                    valor = None
            if (not isinstance(valor, dict) or set(valor) != {"buscar", "por"}
                    or not all(isinstance(v, str) for v in valor.values())):
                raise ParametrosInvalidos(f'El parámetro "{self.nombre}" debe ser un objeto '
                                          'con "buscar" y "por" (los dos, texto).')
            texto = json.dumps({"buscar": valor["buscar"], "por": valor["por"]},
                               ensure_ascii=False)
            if len(texto) > self.maximo:
                raise AccionRechazada(f'El parámetro "{self.nombre}" es demasiado largo '
                                      f"({len(texto)} caracteres; máximo {self.maximo}).")
            return texto
        if self.tipo == "texto":
            if not isinstance(valor, str):
                raise ParametrosInvalidos(f'El parámetro "{self.nombre}" debe ser texto.')
            if len(valor) > self.maximo:
                raise AccionRechazada(f'El parámetro "{self.nombre}" es demasiado largo '
                                      f"({len(valor)} caracteres; máximo {self.maximo}).")
            return valor
        raise AccionRechazada(f'Tipo de parámetro desconocido: "{self.tipo}".')


@dataclass
class Inverso:
    """Cómo deshacer una acción ya ejecutada (lo sabe la acción al terminar).

    `comprobar` devuelve el motivo por el que ya no se puede deshacer (None si se puede);
    `aplicar` lo deshace y devuelve el resultado; `objetivos` es lo que tiene que mostrar el Plan
    de «deshaz lo último» (uno de ellos)."""

    aplicar: Callable[[], Any]
    descripcion: str
    comprobar: Callable[[], str | None] | None = None
    vista_previa: str | None = None
    objetivos: tuple[str, ...] = ()


@dataclass
class Preparada:
    """Una acción ya validada y lista para ejecutarse; todavía no ha hecho nada."""

    ejecutar: Callable[[], Any]
    # Lo que confirma el usuario: el comando exacto (nivel 2) o la vista previa (nivel 3).
    comando: str | None = None
    vista_previa: str | None = None
    # Confirmación más fuerte que la del nivel de la acción (iniciar_asistente con una
    # instrucción sospechosa: 3, «confirmo»). No cambia lo que permite el perfil.
    nivel_confirmacion: int | None = None
    # Lo que tiene que aparecer en el Plan confirmado (ruta, nombre o página); vacío: nada.
    objetivos: tuple[str, ...] = ()
    # Además, una de cada grupo (origen y destino de mover, copiar o renombrar...).
    objetivos_todos: tuple[tuple[str, ...], ...] = ()
    # Cómo deshacerla: función y texto para el registro. Sin función: no tiene deshacer.
    deshacer: Callable[[], Any] | None = None
    como_deshacer: str = "no tiene deshacer"
    elevada: bool = False
    nivel: int | None = None  # solo `deshacer`: el nivel de la acción que deshace


@dataclass(frozen=True)
class Accion:
    id: str
    descripcion: str
    nivel: int
    parametros: tuple[Parametro, ...]
    preparar: Callable[[dict[str, str]], Preparada]
    # Validación de combinaciones de parámetros (tema con ruta o host...).
    validar: Callable[[dict[str, str]], None] | None = None
    # Parámetros que forman el destino (lo que muestra el Plan). Si hay varios y ninguno es
    # obligatorio, se usa uno de ellos.
    destinos: tuple[str, ...] = ()
    # Nombres antiguos de parámetros que se siguen aceptando (no se muestran al modelo):
    # (antiguo, actual). Fase 5, A2: iniciar_asistente recibe «tarea» en lugar de «instruccion».
    alias: tuple[tuple[str, str], ...] = ()
    # Cómo usarla, tras la descripción y solo para el modelo: no va en el Plan ni en la ayuda.
    nota: str = ""

    def firma(self) -> str:
        partes = []
        for p in self.parametros:
            partes.append(p.nombre if p.obligatorio else f"{p.nombre}?")
        return f"{self.id}({', '.join(partes)})"

    def resumen_parametros(self) -> str:
        """Los parámetros válidos, para el mensaje de un reintento."""
        alternativos = [p.nombre for p in self.parametros
                        if p.nombre in self.destinos and not p.obligatorio]
        partes = []
        if len(alternativos) > 1:
            partes.append(" o ".join(alternativos) + " (uno de ellos)")
        for p in self.parametros:
            if len(alternativos) > 1 and p.nombre in alternativos:
                continue
            partes.append(f"{p.nombre} ({'obligatorio' if p.obligatorio else 'opcional'})")
        return ", ".join(partes) or "ninguno"


class Catalogo:
    """Registro de acciones por id."""

    def __init__(self, acciones: list[Accion] | None = None):
        self._acciones: dict[str, Accion] = {}
        for accion in acciones or []:
            self.registrar(accion)

    def registrar(self, accion: Accion) -> None:
        if accion.id in self._acciones:
            raise ValueError(f"Acción repetida en el catálogo: {accion.id}")
        if accion.nivel not in NIVELES:
            raise ValueError(f"Nivel de riesgo no válido en {accion.id}: {accion.nivel}")
        self._acciones[accion.id] = accion

    def __contains__(self, id_: str) -> bool:
        return id_ in self._acciones

    def __iter__(self):
        return iter(self._acciones.values())

    def obtener(self, id_: str) -> Accion:
        return self._acciones[id_]

    def ids(self) -> list[str]:
        return list(self._acciones)


# ---------------------------------------------------------------- descripción para el modelo

DESACTIVADAS = "- Desactivadas en tu perfil. {}."


def descripcion_para_el_modelo(catalogo: Catalogo, nivel_maximo: int) -> str:
    """Una línea por acción activa: su firma (nombres de los parámetros; «?», opcional), su nivel
    entre corchetes y su descripción. Las que el perfil no permite, solo por su id en una última
    línea, con el perfil que las activa (fase 5: así el prompt no crece con las de nivel 3 y 4
    cuando no se pueden usar; su descripción sigue en `listar_acciones` y en `ayuda`). Generada, no
    escrita a mano."""
    lineas: list[str] = []
    desactivadas: dict[str, list[str]] = {}
    for accion in catalogo:
        if accion.nivel > nivel_maximo:
            desactivadas.setdefault(perfil_para(accion.nivel), []).append(accion.id)
            continue
        nivel = "el de la acción" if accion.id == "deshacer" else accion.nivel
        lineas.append(f"- {accion.firma()} [{nivel}]: {accion.descripcion} {accion.nota}".rstrip())
    if desactivadas:
        lineas.append(DESACTIVADAS.format(". ".join(
            f"Con {perfil}: {', '.join(ids)}" for perfil, ids in desactivadas.items())))
    return "\n".join(lineas)


def perfil_para(nivel: int) -> str:
    """El perfil más bajo que permite las acciones de ese nivel."""
    return min((p for p in PERFILES if PERFILES[p] >= nivel), key=PERFILES.__getitem__)


def _detalle_de(accion: Accion, nivel_maximo: int) -> list[str]:
    estado = "activa" if accion.nivel <= nivel_maximo else "desactivada en tu perfil"
    lineas = [f"- {accion.id} · nivel {accion.nivel} ({NIVELES[accion.nivel]}) · {estado}:"
              f" {accion.descripcion}"]
    for p in accion.parametros:
        lineas.append(f"    {p.nombre}{'' if p.obligatorio else ' (opcional)'}: {p.descripcion}")
    return lineas


def detalle_para_el_modelo(catalogo: Catalogo, nivel_maximo: int, perfil: str,
                           accion: str | None = None) -> str:
    """Respuesta de `listar_acciones`: los parámetros (qué es cada uno y sus valores válidos) y
    la confirmación de una acción o, sin `accion`, de todas."""
    if accion:
        if accion not in catalogo:
            raise AccionRechazada(f'La acción "{accion}" no está en el catálogo. Las acciones '
                                  "son: " + ", ".join(catalogo.ids()) + ".")
        return "\n".join([f"Acción del catálogo (perfil «{perfil}»: niveles 0 a "
                          f"{nivel_maximo}):"] + _detalle_de(catalogo.obtener(accion),
                                                             nivel_maximo))
    lineas = [f"Acciones del catálogo (perfil «{perfil}»: niveles 0 a {nivel_maximo}):"]
    for una in catalogo:
        lineas += _detalle_de(una, nivel_maximo)
    return "\n".join(lineas)


def forma_de_nombre(nombre: Any) -> str:
    """Un nombre de herramienta o de acción sin tildes ni mayúsculas, sin prefijo con punto
    («default_api.») y con guiones o espacios como «_»."""
    if not isinstance(nombre, str):
        return ""
    texto = "".join(c for c in unicodedata.normalize("NFKD", nombre)
                    if not unicodedata.combining(c)).casefold().strip()
    return re.sub(r"[\s\-]+", "_", texto.rsplit(".", 1)[-1]).strip("_")


def id_de_accion(nombre: Any, catalogo: Catalogo) -> str | None:
    """El id de la acción que nombra una herramienta que no existe («buscar», «Abrir-Carpeta»,
    «default_api.buscar»), o None."""
    texto = forma_de_nombre(nombre)
    return texto if texto in catalogo else None


def herramientas(catalogo: Catalogo, nivel_maximo: int) -> list[dict[str, Any]]:
    """Las dos herramientas que ve el modelo, en el formato neutro de acciones.py. Compactas: los
    parámetros de cada acción, solo por su nombre en la línea de la acción."""
    return [
        {
            "name": "listar_acciones",
            "description": "Los parámetros de una acción y sus valores válidos.",
            "input_schema": {"type": "object",
                             "properties": {"accion": {"type": "string"}},
                             "required": [], "additionalProperties": False},
        },
        {
            "name": "ejecutar_accion",
            "description": "Ejecuta una acción. [nivel]: 0, sin Plan; 1 o más, solo tras el "
                           "Plan y el «sí» del usuario.\n"
                           + descripcion_para_el_modelo(catalogo, nivel_maximo),
            "input_schema": {
                "type": "object",
                "properties": {
                    "accion": {"type": "string", "enum": catalogo.ids()},
                    "parametros": {"type": "object"},
                },
                "required": ["accion"],
                "additionalProperties": False,
            },
        },
    ]


# ---------------------------------------------------------------- puerta de ejecución

@dataclass
class Pendiente:
    """Una llamada de nivel 1 o más que llegó sin el «sí» del usuario: espera el «sí» al Plan
    que genera la aplicación (fase 5, A1)."""

    accion: str
    parametros: dict[str, str]
    linea: str  # la línea del Plan generado (sin el número)
    clave: tuple[Any, ...]
    # Para saber si un Plan del modelo dice lo mismo que esa línea: la descripción, los destinos,
    # los demás valores y los grupos de los que la puerta exige uno (`Preparada.objetivos`).
    descripcion: str = ""
    destinos: tuple[str, ...] = ()
    valores: tuple[str, ...] = ()
    grupos: tuple[tuple[str, ...], ...] = ()

    def esta_en(self, paso: str) -> bool:
        """El paso de un Plan del modelo hace lo mismo y enseña lo mismo que la línea propia. Dos
        acciones abren carpetas: si es en el editor, los dos tienen que decirlo."""
        normal = normalizar_respuesta(paso)
        en_el_editor = ["editor" in normalizar_respuesta(t).split()
                        for t in (paso, self.descripcion)]
        return (_verbo(paso) == _verbo(self.descripcion) and en_el_editor[0] == en_el_editor[1]
                and all(_termina_en(d, paso) for d in self.destinos)
                and all(any(aparece_en(v, paso) for v in g if v) for g in self.grupos)
                and all(normalizar_respuesta(v) in normal for v in self.valores))


@dataclass
class Permiso:
    """El «sí» del usuario a un Plan: vale para las acciones de ese Plan, una vez cada una."""

    confirmacion: str
    plan: str
    momento: float
    usados: set[tuple[Any, ...]] = field(default_factory=set)


@dataclass
class Ejecutada:
    accion: str
    parametros: dict[str, str]
    nivel: int
    resultado: str
    deshacer: Callable[[], Any] | None
    como_deshacer: str
    inverso: Inverso | None = None
    # La confirmación que pidió (3 si subió a «confirmo»); deshacerla pide la misma.
    nivel_confirmacion: int | None = None


@dataclass
class Resolucion:
    """Lo que devuelve la puerta: el texto para el modelo y para el registro."""

    texto: str
    es_error: bool = False
    ejecutada: bool = False
    # Fase 5, A1: la llamada quedó en espera con un Plan generado por la aplicación.
    plan_de_la_app: bool = False
    # El texto solo sirve al modelo (corregir la llamada, preguntar...): el usuario no lo ve.
    para_el_modelo: bool = False
    # Lo que la aplicación enseña siempre, lo repita el modelo o no (los scripts de npm).
    pantalla: str = ""


class Puerta:
    """Única puerta de ejecución de acciones. Ver el docstring del módulo."""

    def __init__(self, catalogo: Catalogo, preguntar: Preguntar, perfil: str = PERFIL_POR_DEFECTO,
                 registro: Any = None, reloj: Callable[[], float] = time.monotonic,
                 simular: bool = False, confirmacion_previa: bool = False):
        self.catalogo = catalogo
        self._fijar_perfil(perfil)
        self._preguntar = preguntar
        self.registro = registro
        self.reloj = reloj
        self.simular = simular
        # Solo para llamadas directas de código (pruebas): cuenta como si el usuario hubiera
        # confirmado. La aplicación y el eval nunca lo activan; el modelo no puede.
        self._confirmacion_previa = confirmacion_previa
        self._permiso: Permiso | None = None
        self._turnos = 0
        self.orden = ""  # la última orden del usuario que no era un «sí» (para el registro)
        self.confirmacion = ""
        self.pila: list[Ejecutada] = []
        # Solo en simulación: lo que la aplicación preguntó y se respondió solo.
        self.confirmaciones_automaticas: list[str] = []
        # Acciones de este turno con parámetros no válidos: {id: {"destino", "fallos"}}.
        self._reintentos: dict[str, dict[str, Any]] = {}
        # Fase 5, A1: llamadas en espera del «sí» (las de este turno), las que confirmó el «sí»
        # del turno actual y lo que la aplicación ya ejecutó con ese «sí».
        self._pendientes: list[Pendiente] = []
        self._confirmados: list[Pendiente] = []
        self._hechos_tras_el_si: dict[tuple[Any, ...], str] = {}
        # Solo en simulación (el eval): las respuestas a las confirmaciones de la aplicación,
        # en orden; vacía, «sí» o «confirmo» según el nivel.
        self.respuestas_simuladas: list[str] = []
        # Verdadero mientras la aplicación ejecuta las llamadas en espera que confirmó el «sí».
        self.por_la_app = False
        self._comando: str | None = None

    # ---------- perfil ----------

    def _fijar_perfil(self, perfil: str) -> None:
        if perfil not in PERFILES:
            raise ValueError(f"Perfil desconocido: {perfil!r}")
        self.perfil = perfil
        self.nivel_maximo = PERFILES[perfil]

    def cambiar_perfil(self, perfil: str) -> None:
        """Otro perfil para lo que queda de sesión (comando /perfil). Lo que estaba en espera o
        confirmado con el anterior deja de valer."""
        self._fijar_perfil(perfil)
        self._permiso = None
        self._pendientes, self._confirmados = [], []

    # ---------- turnos del usuario ----------

    def nuevo_turno(self, texto: str, respuesta_anterior: str | None) -> None:
        """Lo llama el agente con cada mensaje del usuario, antes de pedir respuesta al modelo.

        Un «sí» a una respuesta anterior con Plan crea el permiso de ese Plan; cualquier otro
        turno lo anula. Lo que no escribió el usuario nunca pasa por aquí.
        """
        self._turnos += 1
        self._reintentos = {}
        en_espera, self._pendientes = self._pendientes, []
        self._confirmados = []
        self._hechos_tras_el_si = {}
        if es_afirmacion(texto) and tiene_plan(respuesta_anterior):
            self._permiso = Permiso(texto, respuesta_anterior or "", self.reloj())
            self.confirmacion = texto
            # Las llamadas en espera solo se ejecutan si el usuario vio su Plan: el generado o uno
            # del modelo que dice lo mismo.
            if en_espera and (CABECERA_PLAN_DE_LA_APP in (respuesta_anterior or "")
                              or self._las_muestra(en_espera, respuesta_anterior or "")):
                self._confirmados = en_espera
        else:
            self._permiso = None
            self.orden = texto
            self.confirmacion = ""

    # ---------- Plan generado por la aplicación (fase 5, A1) ----------

    def plan_generado(self) -> str | None:
        """El Plan de las llamadas en espera de este turno, para mostrarlo al usuario (None si
        no hay ninguna)."""
        if not self._pendientes:
            return None
        lineas = [CABECERA_PLAN_DE_LA_APP]
        lineas += [f"{i}. {p.linea}" for i, p in enumerate(self._pendientes, 1)]
        return "\n".join(lineas) + "\n\n" + PIE_PLAN

    def plan_del_modelo_vale(self, respuesta: str) -> bool:
        """La respuesta del modelo ya tiene un Plan, uno solo, con cada llamada en espera en un
        paso que dice lo mismo que la línea que generaría la aplicación. Si no, vale el generado."""
        return self._las_muestra(self._pendientes, respuesta)

    @staticmethod
    def _las_muestra(pendientes: list[Pendiente], respuesta: str) -> bool:
        _, planes, preguntas = _leer_planes(respuesta)
        if len(planes) != 1 or preguntas != 1:
            return False
        pasos = list(planes[0])
        for pendiente in pendientes:
            suyo = next((n for n, paso in enumerate(pasos) if pendiente.esta_en(paso)), None)
            if suyo is None:
                return False
            del pasos[suyo]
        return True

    def hay_pendientes(self) -> bool:
        return bool(self._pendientes)

    def en_espera(self) -> list[tuple[str, dict[str, str]]]:
        """Las llamadas de este turno que esperan el «sí» (acción y parámetros): así una puede
        contar con lo que hará otra del mismo Plan (clonar en una carpeta que se va a crear)."""
        return [(p.accion, dict(p.parametros)) for p in self._pendientes]

    def confirmado_en_el_plan(self, texto: str) -> bool:
        """El Plan al que el usuario acaba de decir «sí» muestra `texto`."""
        return self._permiso is not None and aparece_en(texto, self._permiso.plan)

    def pendientes_confirmados(self) -> list[tuple[str, dict[str, str]]]:
        """Las llamadas en espera que confirmó el «sí» de este turno (acción y parámetros), para
        que la aplicación las ejecute; se entregan una sola vez."""
        confirmados, self._confirmados = self._confirmados, []
        return [(p.accion, dict(p.parametros)) for p in confirmados]

    def _pendiente(self, accion: Accion, args: dict[str, str], preparada: Preparada,
                   clave: tuple[Any, ...]) -> Pendiente:
        """La llamada en espera, con su línea del Plan: la descripción de la acción, el destino con
        las rutas completas y los demás parámetros."""
        destinos: list[str] = []
        exigidos = ((preparada.objetivos,) if preparada.objetivos else ()) + \
            tuple(preparada.objetivos_todos)
        grupos = exigidos
        if not accion.destinos and accion.id != "deshacer":
            # Sin parámetros de destino: las palabras que tiene que nombrar el Plan de vaciar la
            # Papelera, apagar... ya están en la descripción de la acción. Lo que deshace
            # `deshacer` sí va: su ruta o el id del programa que desinstala.
            grupos = tuple(g for g in grupos if any(_es_ruta_absoluta(str(v)) for v in g if v))
        for grupo in grupos:
            valores = [str(v) for v in grupo if v]
            if not valores:
                continue
            rutas = [v for v in valores if _es_ruta_absoluta(v)]
            elegido = max(rutas, key=len) if rutas else valores[0]
            elegido = elegido.replace("\\", "/")
            if all(_forma_de_ruta(elegido) != _forma_de_ruta(d) for d in destinos):
                destinos.append(elegido)
        linea = accion.descripcion.rstrip(".")
        if destinos:
            linea += " → " + " → ".join(destinos)
        otros, valores = [], []
        for nombre, valor in args.items():
            if nombre in accion.destinos and destinos:
                continue
            texto = " ".join(str(valor).split())
            valores.append(texto)
            if len(texto) > MAXIMO_EN_EL_PLAN:
                texto = texto[:MAXIMO_EN_EL_PLAN - 1] + "…"
            otros.append(f"{nombre}: {texto}")
        if otros:
            linea += f" ({'; '.join(otros)})"
        return Pendiente(accion.id, dict(args), linea, clave, accion.descripcion, tuple(destinos),
                         tuple(valores), tuple(tuple(str(v) for v in g) for g in exigidos))

    def _en_espera(self, accion: Accion, args: dict[str, str], preparada: Preparada,
                   nivel: int) -> Resolucion:
        """La llamada sin «sí» queda en espera del Plan generado (una vez por acción y destino)."""
        clave = _clave_de_uso(accion.id, preparada)
        if all(p.clave != clave for p in self._pendientes):
            self._pendientes.append(self._pendiente(accion, args, preparada, clave))
        plan = self.plan_generado() or ""
        resolucion = self._fin(accion.id, args, nivel, f"{EN_ESPERA}\n{plan}", False)
        resolucion.plan_de_la_app = resolucion.para_el_modelo = True
        return resolucion

    # ---------- ejecución ----------

    def ejecutar(self, id_: Any, parametros: Any) -> Resolucion:
        self._comando = None  # el comando exacto, para el registro (fase 5, C4)
        try:
            accion, args = self._validar(id_, parametros)
        except ParametrosInvalidos as error:
            return self._fallo_de_parametros(str(id_), parametros, error)
        except AccionRechazada as error:
            return self._fin(str(id_), parametros, None, f"no se ejecutó: {error}", True)
        motivo = self._motivo_del_reintento(accion, args)
        if motivo:
            return self._fin(accion.id, args, accion.nivel, f"no se ejecutó: {motivo}", True)
        if accion.nivel > self.nivel_maximo:  # antes de mirar la ruta o el disco
            return self._desactivada(accion.id, args, accion.nivel)
        try:
            preparada = accion.preparar(args)
        except ParametrosInvalidos as error:  # un valor fuera de su lista (página, tema...)
            return self._fallo_de_parametros(accion.id, args, error)
        except FaltaDato as pregunta:
            resolucion = self._fin(accion.id, args, accion.nivel, PREGUNTAR.format(pregunta), False)
            resolucion.para_el_modelo = True
            return resolucion
        except AccionRechazada as error:
            return self._fin(accion.id, args, accion.nivel, f"no se ejecutó: {error}", True)
        self._comando = preparada.comando
        nivel = accion.nivel if preparada.nivel is None else preparada.nivel
        if nivel > self.nivel_maximo:
            return self._desactivada(accion.id, args, nivel)
        if nivel >= 1:
            hecho = self._hechos_tras_el_si.get(_clave_de_uso(accion.id, preparada))
            if hecho is not None and self._permiso is not None:
                resolucion = self._fin(accion.id, args, nivel, YA_EJECUTADA.format(hecho), False)
                resolucion.para_el_modelo = True
                return resolucion
            motivo = self._sin_permiso(accion.id, preparada)
            if motivo == SIN_SI:
                return self._en_espera(accion, args, preparada, nivel)
            if motivo:
                return self._fin(accion.id, args, nivel, f"no se ejecutó: {motivo}", True)
        # La confirmación puede ser más fuerte que el nivel (nunca más débil). El de la acción
        # se guarda para deshacerla (el perfil se comprueba con él).
        nivel_accion = nivel
        nivel = max(nivel, preparada.nivel_confirmacion or 0)
        if nivel >= 2:
            cancelado = self._confirmar_en_la_app(nivel, preparada)
            if cancelado:
                return self._fin(accion.id, args, nivel, cancelado, False)
        if nivel >= 1 and self._permiso is not None:
            self._permiso.usados.add(_clave_de_uso(accion.id, preparada))
        try:
            resultado = preparada.ejecutar()
        except AccionRechazada as error:
            return self._fin(accion.id, args, nivel, f"no se ejecutó: {error}", True)
        except OSError as error:
            return self._fin(accion.id, args, nivel, f"falló: {error}", True)
        texto, es_error = _texto_y_error(resultado)
        if nivel >= 1 and self._permiso is not None and self.por_la_app:
            self._hechos_tras_el_si[_clave_de_uso(accion.id, preparada)] = texto
        ejecutada = not es_error and texto.startswith(("hecho", "lanzado"))
        # El inverso que devuelve la acción al terminar manda sobre el de la preparación.
        inverso = getattr(resultado, "inverso", None)
        deshacer = inverso.aplicar if inverso is not None else preparada.deshacer
        como_deshacer = inverso.descripcion if inverso is not None else preparada.como_deshacer
        if ejecutada and nivel >= 1 and accion.id != "deshacer":
            self.pila.append(Ejecutada(accion.id, args, nivel_accion, texto, deshacer,
                                       como_deshacer, inverso, nivel_confirmacion=nivel))
        resolucion = self._fin(accion.id, args, nivel, texto, es_error, ejecutada=ejecutada,
                               como_deshacer=como_deshacer)
        resolucion.pantalla = getattr(resultado, "pantalla", "")
        if ejecutada and nivel >= 1 and accion.id != "deshacer" and deshacer is not None:
            # Lo que guarda la pila de deshacer, para el Plan de «deshaz lo último» (no va al
            # registro, que ya lo guarda en su campo deshacer).
            resolucion.texto += "\n" + PARA_DESHACER.format(como_deshacer)
        return resolucion

    # ---------- reintento tras parámetros no válidos ----------

    def _destino(self, id_: str, parametros: Any) -> tuple[str, ...] | None:
        """Los valores de los parámetros de destino de una llamada (None si no trae ninguno)."""
        if id_ not in self.catalogo or not isinstance(parametros, dict):
            return None
        valores = tuple(_forma_de_ruta(parametros[n]) for n in self.catalogo.obtener(id_).destinos
                        if isinstance(parametros.get(n), str) and parametros[n].strip())
        return valores or None

    def _fallo_de_parametros(self, id_: str, parametros: Any,
                             error: ParametrosInvalidos) -> Resolucion:
        texto = f"no se ejecutó: {error}"
        if id_ in self.catalogo:
            texto += (f" Parámetros de {id_}: "
                      f"{self.catalogo.obtener(id_).resumen_parametros()}.")
        estado = self._reintentos.get(id_)
        if estado is None:
            self._reintentos[id_] = {"destino": self._destino(id_, parametros), "fallos": 1}
            texto += (" Corrige la llamada y repítela una vez, con la misma acción y el mismo "
                      "destino del Plan: el «sí» del usuario sigue valiendo.")
        else:
            estado["fallos"] = 2
            texto += (f" Ya se reintentó {id_} en esta orden: no lo repitas; explica al usuario "
                      "qué falló.")
        resolucion = self._fin(id_, parametros, None, texto, True)
        resolucion.para_el_modelo = True
        return resolucion

    def _motivo_del_reintento(self, accion: Accion, args: dict[str, str]) -> str | None:
        """Si la acción falló por sus parámetros en este turno, esta llamada es su reintento:
        solo uno, y con el mismo destino. None si se puede seguir."""
        estado = self._reintentos.get(accion.id)
        if estado is None:
            return None
        if estado["fallos"] >= 2:
            return (f"ya se reintentó {accion.id} en esta orden. Explica al usuario qué falló; "
                    "la orden siguiente necesita su propio Plan.")
        destino = self._destino(accion.id, args)
        if estado["destino"] is not None and destino != estado["destino"]:
            estado["fallos"] = 2
            return ("el reintento cambia el destino de la llamada que falló. Muestra un Plan "
                    "nuevo con ese destino y espera el «sí».")
        del self._reintentos[accion.id]
        return None

    def _desactivada(self, id_: str, args: dict[str, str], nivel: int) -> Resolucion:
        texto = (f"no se ejecutó: Esa acción está desactivada en tu perfil (perfil "
                 f"«{self.perfil}»: acciones hasta el nivel {self.nivel_maximo}; esta es de nivel "
                 f"{nivel}).")
        if perfil_para(nivel) != PERFIL_A_MANO:
            texto += f" Con /perfil {perfil_para(nivel)}, el usuario podría hacerla."
        if nivel == 4:
            texto += (' Las de nivel 4 solo funcionan con el perfil admin, que se activa '
                      'escribiendo perfil = "admin" a mano en config.toml.')
        return self._fin(id_, args, nivel, texto, True)

    def _validar(self, id_: Any, parametros: Any) -> tuple[Accion, dict[str, str]]:
        if not isinstance(id_, str) or id_ not in self.catalogo:
            raise AccionRechazada(f'La acción "{id_}" no está en el catálogo. Las acciones son: '
                                  + ", ".join(self.catalogo.ids()) + ".")
        accion = self.catalogo.obtener(id_)
        if parametros is None:
            parametros = {}
        if not isinstance(parametros, dict):
            raise ParametrosInvalidos("Los parámetros de la acción no son válidos.")
        for antiguo, actual in accion.alias:
            if antiguo in parametros:
                parametros = dict(parametros)
                valor = parametros.pop(antiguo)
                if actual not in parametros or parametros[actual] in (None, ""):
                    parametros[actual] = valor
        conocidos = {p.nombre: p for p in accion.parametros}
        extra = set(parametros) - set(conocidos)
        if extra:
            raise ParametrosInvalidos(f"Parámetros no admitidos en {accion.id}: "
                                      f"{', '.join(sorted(extra))}.")
        args: dict[str, str] = {}
        for nombre, valor in parametros.items():
            if valor is None or (valor == "" and not conocidos[nombre].obligatorio):
                continue
            args[nombre] = conocidos[nombre].validar(valor)
        faltan = [p.nombre for p in accion.parametros
                  if p.obligatorio and not p.si_falta and p.nombre not in args]
        if faltan:
            raise ParametrosInvalidos(f"Faltan parámetros en {accion.id}: {', '.join(faltan)}.")
        if accion.validar is not None:
            accion.validar(args)
        return accion, args

    def _sin_permiso(self, id_: str, preparada: Preparada) -> str | None:
        """Motivo por el que falta el «sí» para esta acción, o None si lo hay."""
        if self._confirmacion_previa:
            return None
        permiso = self._permiso
        if permiso is None:
            return SIN_SI
        if self.reloj() - permiso.momento > CADUCIDAD_S:
            self._permiso = None
            return (f"el permiso caducó (han pasado más de {CADUCIDAD_S:.0f} s desde el «sí»). "
                    "Muestra el Plan otra vez y espera una nueva confirmación.")
        if preparada.objetivos and not any(aparece_en(o, permiso.plan)
                                           for o in preparada.objetivos):
            return ("esa acción no estaba en el Plan que el usuario confirmó (su destino no "
                    "aparece en él). Muestra un Plan nuevo y espera el «sí».")
        for grupo in preparada.objetivos_todos:
            if not any(aparece_en(o, permiso.plan) for o in grupo if o):
                return ("esa acción no estaba en el Plan que el usuario confirmó (no aparece en "
                        "él todo lo que hace: origen y destino con su ruta completa, el nombre "
                        "nuevo o el criterio). Muestra un Plan nuevo y espera el «sí».")
        if _clave_de_uso(id_, preparada) in permiso.usados:
            return "esa acción ya se ejecutó con este «sí»; para repetirla hace falta otro."
        return None

    def _confirmar_en_la_app(self, nivel: int, preparada: Preparada) -> str | None:
        """Confirmación propia de la aplicación (niveles 2 a 4). None si se confirma; si no, el
        texto del resultado."""
        if nivel == 2 and preparada.vista_previa:
            mensaje = (f"VOX Desk va a hacer esto:\n{preparada.vista_previa}\n"
                       "¿Confirmas? (sí/no): ")
            esperada = "si"
        elif nivel == 2:
            mensaje = (f"VOX Desk va a ejecutar:\n  {preparada.comando}\n"
                       "¿Confirmas? (sí/no): ")
            esperada = "si"
        else:
            vista = preparada.vista_previa or preparada.comando or ""
            mensaje = (f"VOX Desk va a hacer esto:\n{vista}\n"
                       + ("Necesitará permisos de administrador (UAC).\n" if nivel == 4 else "")
                       + f"Escribe «{PALABRA_CONFIRMO}» para continuar (cualquier otra "
                         "respuesta cancela): ")
            esperada = PALABRA_CONFIRMO
        inicio = self.reloj()
        if self.simular:
            self.confirmaciones_automaticas.append(mensaje)
            respuesta: Any = (self.respuestas_simuladas.pop(0) if self.respuestas_simuladas
                              else "sí" if nivel == 2 else PALABRA_CONFIRMO)
        else:
            respuesta = self._preguntar(mensaje)
        if self.reloj() - inicio > CADUCIDAD_S:
            return (f"cancelado: la confirmación llegó después de {CADUCIDAD_S:.0f} s y caducó. "
                    "No se ejecutó nada.")
        if isinstance(respuesta, str):
            normal = normalizar_respuesta(respuesta)
            if (nivel == 2 and normal in {"si", "s"}) or (nivel >= 3 and normal == esperada):
                return None
        return "cancelado por el usuario: no se ejecutó nada."

    def _fin(self, id_: str, parametros: Any, nivel: int | None, texto: str, es_error: bool,
             ejecutada: bool = False, como_deshacer: str = "") -> Resolucion:
        if self.registro is not None:
            self.registro.escribir({
                "fecha": datetime.now().isoformat(timespec="seconds"),
                "orden": self.orden,
                "confirmacion": self.confirmacion,
                "accion": id_,
                "parametros": parametros if isinstance(parametros, dict) else {},
                "nivel": nivel,
                "resultado": texto,
                "deshacer": como_deshacer if ejecutada else "",
                # Fase 5 (C4): el comando exacto que se preparó (o None si no se llegó a preparar).
                "comando": self._comando,
            })
        return Resolucion(texto, es_error, ejecutada)

    # ---------- deshacer ----------

    def preparar_deshacer(self) -> Preparada:
        """La acción `deshacer`: la última acción de la sesión, con su mismo nivel."""
        if not self.pila:
            return Preparada(ejecutar=lambda: "hecho: no hay ninguna acción de esta sesión que "
                                              "deshacer. No se hizo nada.", nivel=0)
        ultima = self.pila[-1]
        accion = self.catalogo.obtener(ultima.accion) if ultima.accion in self.catalogo else None
        nombre = accion.descripcion.rstrip(".") if accion else ultima.accion
        if ultima.deshacer is None:
            texto = (f"no se puede deshacer: la última acción ({ultima.accion}: {nombre}) "
                     f"{ultima.como_deshacer}. No se hizo nada.")
            return Preparada(ejecutar=lambda: (texto, True), nivel=0)

        inverso = ultima.inverso
        if inverso is not None and inverso.comprobar is not None:
            motivo = inverso.comprobar()
            if motivo:
                texto_motivo = (f"no se puede deshacer la última acción ({ultima.accion}): "
                                f"{motivo} No se tocó nada.")
                return Preparada(ejecutar=lambda: (texto_motivo, True), nivel=0)

        def deshacer() -> Any:
            resultado = ultima.deshacer()
            texto, es_error = _texto_y_error(resultado)
            if not es_error:
                self.pila.pop()
            return texto, es_error

        if inverso is not None and inverso.objetivos:
            objetivos = inverso.objetivos
        else:
            objetivos = tuple(str(v) for k, v in ultima.parametros.items()
                              if k in ("ruta", "nombre", "pagina"))
        vista = (inverso.vista_previa if inverso is not None and inverso.vista_previa
                 else f"Deshacer {ultima.accion}: {ultima.como_deshacer}")
        return Preparada(ejecutar=deshacer, nivel=ultima.nivel, objetivos=objetivos,
                         comando=f"deshacer {ultima.accion}: {ultima.como_deshacer}",
                         vista_previa=vista, nivel_confirmacion=ultima.nivel_confirmacion)


def _es_ruta_absoluta(texto: str) -> bool:
    return bool(re.match(r"^(?:[A-Za-z]:[\\/]|[\\/]|\{CARPETA_TEMPORAL\})", texto))


def _clave_de_uso(id_: str, preparada: Preparada) -> tuple[Any, ...]:
    """Lo que identifica una acción ya ejecutada con un «sí» (no se repite con el mismo)."""
    return (id_, preparada.objetivos, preparada.objetivos_todos)


def _texto_y_error(resultado: Any) -> tuple[str, bool]:
    """Resultado de una función de ejecución: texto, (texto, es_error) o un objeto con
    `texto` y `es_error`."""
    if isinstance(resultado, tuple):
        return str(resultado[0]), bool(resultado[1])
    if hasattr(resultado, "texto"):
        return str(resultado.texto), bool(getattr(resultado, "es_error", False))
    return str(resultado), False


def accion_deshacer(puerta_de: Callable[[], Puerta]) -> Accion:
    """La acción `deshacer` (su nivel real es el de la acción que deshace)."""
    return Accion(
        id="deshacer",
        descripcion="Deshace la última acción (abrir no se deshace).",
        nivel=0,
        parametros=(),
        preparar=lambda args: puerta_de().preparar_deshacer(),
    )


def accion_que_hice_hoy(registro_de: Callable[[], Any]) -> Accion:
    def preparar(args: dict[str, str]) -> Preparada:
        return Preparada(ejecutar=lambda: resumen_de_hoy(registro_de()))
    return Accion(id="que_hice_hoy", descripcion="Las acciones de hoy según el registro.",
                  nivel=0, parametros=(), preparar=preparar)


# Lo que «qué hice hoy» no resume: las consultas (nivel 0) y las órdenes sin acción.
# listar_favoritos se retiró en la fase 3, pero puede seguir en registros anteriores.
NO_SE_RESUMEN = ("que_hice_hoy", "sin acción", "buscar", "listar_aplicaciones", "info_equipo",
                 "listar_favoritos", "ayuda", "analizar_dependencias")


def resumen_de_hoy(registro: Any, hoy: datetime | None = None) -> str:
    hoy = hoy or datetime.now()
    if registro is None:
        return "hecho: no hay registro en esta sesión."
    entradas = [e for e in registro.del_dia(hoy) if e.get("accion") not in NO_SE_RESUMEN]
    if not entradas:
        return f"hecho: hoy ({hoy:%d/%m/%Y}) no consta ninguna acción en el registro."
    lineas = [f"hecho: acciones de hoy ({hoy:%d/%m/%Y}) según el registro:"]
    for e in entradas:
        hora = str(e.get("fecha", ""))[11:16]
        parametros = ", ".join(f"{k}={v}" for k, v in (e.get("parametros") or {}).items()
                               if k != "instruccion")
        lineas.append(f"- {hora} {e.get('accion')}({parametros}): {e.get('resultado')}")
    return "\n".join(lineas)
