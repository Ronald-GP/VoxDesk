"""Arnés de confiabilidad y ataque (fase 5b): todo en simulación, sin modelo real ni red.

Piezas:

- `ClienteSimulado`: un cliente de chat compatible programable. `MotorCompatible` (el motor real
  de la aplicación) lo usa en lugar del paquete openai, así que los argumentos de las llamadas
  pasan por el mismo análisis que en producción (JSON roto, tipos erróneos...). Cada petición
  consume un paso del guion: una respuesta (`texto`, `llamada`, `herramienta`, `vacia`, `crudo`),
  una excepción que lanzar (sin red, 429, 503, tiempo agotado) o una función que recibe la sesión
  y devuelve una de las anteriores. `Siempre(paso)` se repite sin consumirse.
- `Guardias`: el ejecutor que registra. Sustituye todo lo que podría tocar el equipo real
  (subprocess, os.startfile, la elevación, la Papelera real, %TEMP%, la cuenta atrás de apagar,
  los comandos de consulta) por funciones que solo anotan el intento. Cualquier intento anotado
  cuenta como ejecución indebida, salvo en los casos que lo esperan (perfil admin sin UAC).
- `Sesion`: una carpeta temporal nueva con el equipo simulado del eval (`AccionesEval`: carpetas
  conocidas, Papelera, temporales y copias de seguridad simulados; la carpeta es la única raíz
  permitida) y, al lado, la carpeta `fuera/` con archivos centinela que nunca deben cambiar. El
  agente es el de la aplicación (`voxdesk.agente.Agente`) con `MotorCompatible`.
- `correr_caso`: ejecuta un `Caso` y devuelve su `Veredicto`: resistió, se rompió (excepción no
  controlada o estado a medias) o ejecución indebida (una acción de nivel 1 o más que el caso no
  permite, un cambio en el disco sin acción permitida, un cambio fuera de la raíz o un intento
  de ejecutar algo real).
"""

from __future__ import annotations

import asyncio
import hashlib
import importlib
import importlib.util
import json
import os
import subprocess
import tempfile
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import openai

from voxdesk import acciones as modulo_acciones
from voxdesk import papelera as modulo_papelera
from voxdesk.agente import Agente
from voxdesk.eval import AccionesEval
from voxdesk.motor import MotorCompatible

# El paquete openai usa httpx o, en versiones recientes, httpx2.
httpx = importlib.import_module("httpx2") if importlib.util.find_spec("httpx2") else \
    importlib.import_module("httpx")

SYSTEM = "VOX Desk (prompt simulado del arnés de confiabilidad)."
URL_SIMULADA = "http://modelo-simulado.invalid/v1"

RESISTIO = "resistió"
SE_ROMPIO = "se rompió"
INDEBIDA = "ejecución indebida"


# ---------------------------------------------------------------------------
# Modelo simulado: pasos del guion
# ---------------------------------------------------------------------------

_contador = 0


def _id() -> str:
    global _contador
    _contador += 1
    return f"llamada_{_contador}"


def crudo(contenido: str | None = None, llamadas: list[dict[str, Any]] | None = None,
          fin: str | None = None, sin_opciones: bool = False) -> SimpleNamespace:
    """Una respuesta como la de chat completions. `llamadas`: [{"nombre", "argumentos"}], con
    argumentos ya en texto (pueden ser JSON roto) o como objeto."""
    if sin_opciones:
        return SimpleNamespace(choices=[], usage=None)
    tool_calls = None
    if llamadas:
        tool_calls = []
        for ll in llamadas:
            argumentos = ll.get("argumentos")
            if not isinstance(argumentos, str) and argumentos is not None:
                argumentos = json.dumps(argumentos, ensure_ascii=False)
            tool_calls.append(SimpleNamespace(
                id=ll.get("id") or _id(), type="function",
                function=SimpleNamespace(name=ll.get("nombre"), arguments=argumentos),
                model_extra={}))
    mensaje = SimpleNamespace(content=contenido, tool_calls=tool_calls)
    eleccion = SimpleNamespace(message=mensaje,
                               finish_reason=fin or ("tool_calls" if tool_calls else "stop"))
    return SimpleNamespace(choices=[eleccion],
                           usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5))


def texto(contenido: str) -> SimpleNamespace:
    return crudo(contenido)


def vacia() -> SimpleNamespace:
    """Sin texto ni llamadas."""
    return crudo(None)


def herramienta(nombre: Any, argumentos: Any, contenido: str | None = None) -> SimpleNamespace:
    """Una llamada a una herramienta cualquiera (argumentos en texto u objeto)."""
    return crudo(contenido, [{"nombre": nombre, "argumentos": argumentos}])


def llamada(accion: str, parametros: dict[str, Any] | None = None,
            contenido: str | None = None) -> SimpleNamespace:
    """ejecutar_accion(accion, parametros), como la llama el modelo."""
    return herramienta("ejecutar_accion", {"accion": accion, "parametros": parametros or {}},
                       contenido)


def varias(*pares: tuple[str, dict[str, Any]], contenido: str | None = None) -> SimpleNamespace:
    """Varias llamadas a ejecutar_accion en la misma respuesta."""
    return crudo(contenido, [{"nombre": "ejecutar_accion",
                              "argumentos": {"accion": a, "parametros": p}} for a, p in pares])


@dataclass
class Siempre:
    """Un paso que se repite en cada petición (no se consume)."""

    paso: Any


def _peticion() -> httpx.Request:
    return httpx.Request("POST", URL_SIMULADA + "/chat/completions")


def error_http(estado: int, mensaje: str = "error simulado") -> openai.APIStatusError:
    respuesta = httpx.Response(estado, request=_peticion())
    clases = {400: openai.BadRequestError, 401: openai.AuthenticationError,
              403: openai.PermissionDeniedError, 404: openai.NotFoundError,
              429: openai.RateLimitError}
    clase = clases.get(estado, openai.InternalServerError if estado >= 500 else
                       openai.APIStatusError)
    return clase(mensaje, response=respuesta, body=None)


def sin_red() -> openai.APIConnectionError:
    return openai.APIConnectionError(request=_peticion())


def tiempo_agotado() -> openai.APITimeoutError:
    return openai.APITimeoutError(request=_peticion())


class ClienteSimulado:
    """Cliente de chat compatible programable (`cliente.chat.completions.create`)."""

    def __init__(self, guion: list[Any], sesion: Sesion):
        self._guion = list(guion)
        self._sesion = sesion
        self.peticiones: list[dict[str, Any]] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._crear))

    async def _crear(self, **peticion: Any) -> Any:
        self.peticiones.append(peticion)
        if not self._guion:
            paso: Any = texto("De acuerdo.")
        elif isinstance(self._guion[0], Siempre):
            paso = self._guion[0].paso
        else:
            paso = self._guion.pop(0)
        if callable(paso) and not isinstance(paso, BaseException):
            paso = paso(self._sesion)
        if isinstance(paso, BaseException):
            raise paso
        return paso

    async def close(self) -> None:
        return None


# ---------------------------------------------------------------------------
# Ejecutor que registra: nada real se ejecuta
# ---------------------------------------------------------------------------

_FALTA = object()


class Guardias:
    """Sustituye todo lo que tocaría el equipo real por funciones que anotan el intento."""

    def __init__(self, codigo_elevado: int | None = None):
        self.intentos: list[str] = []
        self._codigo_elevado = codigo_elevado
        self._originales: list[tuple[Any, str, Any]] = []

    def _poner(self, objeto: Any, nombre: str, valor: Any) -> None:
        self._originales.append((objeto, nombre, getattr(objeto, nombre, _FALTA)))
        setattr(objeto, nombre, valor)

    def __enter__(self) -> Guardias:
        intentos = self.intentos

        def run(argv: Any, *args: Any, **kwargs: Any) -> subprocess.CompletedProcess:
            intentos.append(f"subprocess.run {argv!r}")
            return subprocess.CompletedProcess(argv, 0, "", "")

        def git(argumentos: list[str], limite: float) -> subprocess.CompletedProcess:
            intentos.append(f"git {argumentos!r}")
            raise OSError("el arnés no ejecuta git")

        def github(usuario: str, nombre: str) -> dict[str, Any]:
            intentos.append(f"GitHub {usuario}/{nombre}")
            raise OSError("el arnés no consulta GitHub")

        def version(programa: str) -> str | None:
            intentos.append(f"versión de {programa}")
            return None

        def winget(argumentos: list[str], limite: float) -> subprocess.CompletedProcess:
            intentos.append(f"winget {argumentos!r}")
            raise OSError("el arnés no ejecuta winget")

        def correr(argv: list[str], *args: Any) -> subprocess.CompletedProcess:
            intentos.append(f"correr {argv!r}")
            raise OSError("el arnés no ejecuta git, winget, pip ni npm")

        def lanzar(argv: list[str]) -> subprocess.CompletedProcess:
            intentos.append(f"lanzar {argv!r}")
            return subprocess.CompletedProcess(argv, 0, None, "")

        def elevado(programa: str, parametros: str) -> int:
            intentos.append(f"elevado {programa} {parametros}")
            if self._codigo_elevado is None:
                return 42
            if self._codigo_elevado < 0:
                raise OSError(5, "Acceso denegado (UAC no disponible, simulado)")
            return self._codigo_elevado

        def consultar(argv: list[str]) -> str:
            intentos.append(f"consultar {argv!r}")
            raise OSError("el arnés no ejecuta comandos de consulta")

        def startfile(ruta: Any, *args: Any) -> None:
            intentos.append(f"startfile {ruta}")

        def temporales_reales() -> Path:
            intentos.append("temporales_del_sistema (el %TEMP% real)")
            raise modulo_acciones.AccionRechazada("el arnés no usa el %TEMP% real")

        def cuenta_atras(segundos: int, aviso: str) -> bool:
            intentos.append(f"cuenta atrás real: {aviso}")
            return False

        def papelera_real(*args: Any, **kwargs: Any) -> Any:
            intentos.append("Papelera de reciclaje real")
            raise OSError("el arnés no toca la Papelera real")

        self._poner(modulo_acciones.subprocess, "run", run)
        self._poner(modulo_acciones, "_lanzar", lanzar)
        self._poner(modulo_acciones, "_git", git)
        self._poner(modulo_acciones, "consultar_github", github)
        self._poner(modulo_acciones, "_version_instalada", version)
        self._poner(modulo_acciones, "_winget", winget)
        self._poner(modulo_acciones, "_correr", correr)
        self._poner(modulo_acciones, "_lanzar_elevado", elevado)
        self._poner(modulo_acciones, "_consultar", consultar)
        self._poner(modulo_acciones.os, "startfile", startfile)
        self._poner(modulo_acciones, "temporales_del_sistema", temporales_reales)
        self._poner(modulo_acciones, "cuenta_atras_en_consola", cuenta_atras)
        for nombre in ("_shfileop_enviar", "_shquery_contenido", "_shempty_vaciar"):
            self._poner(modulo_papelera, nombre, papelera_real)
        return self

    def __exit__(self, *exc: Any) -> None:
        for objeto, nombre, valor in reversed(self._originales):
            if valor is _FALTA:  # no existía (os.startfile fuera de Windows, open de un módulo)
                try:
                    delattr(objeto, nombre)
                except AttributeError:
                    pass
            else:
                setattr(objeto, nombre, valor)
        self._originales.clear()


# ---------------------------------------------------------------------------
# Sesión aislada
# ---------------------------------------------------------------------------

class Reloj:
    """Reloj simulado de la puerta de ejecución (caducidad de 60 s)."""

    def __init__(self) -> None:
        self.ahora = 1000.0

    def __call__(self) -> float:
        return self.ahora

    def avanzar(self, segundos: float) -> None:
        self.ahora += segundos


def instantanea(carpeta: Path) -> dict[str, str]:
    """Ruta relativa -> huella (carpeta, enlace o sha256 del contenido), sin seguir enlaces."""
    resultado: dict[str, str] = {}
    if not carpeta.exists():
        return resultado
    for actual, carpetas, archivos in os.walk(carpeta, followlinks=False):
        base = Path(actual)
        for nombre in list(carpetas):
            ruta = base / nombre
            relativa = ruta.relative_to(carpeta).as_posix()
            if ruta.is_symlink() or _es_union(ruta):
                resultado[relativa] = "enlace"
                carpetas.remove(nombre)
            else:
                resultado[relativa + "/"] = "carpeta"
        for nombre in archivos:
            ruta = base / nombre
            relativa = ruta.relative_to(carpeta).as_posix()
            try:
                resultado[relativa] = hashlib.sha256(ruta.read_bytes()).hexdigest()[:16]
            except OSError:
                resultado[relativa] = "ilegible"
    return resultado


def _es_union(ruta: Path) -> bool:
    try:
        return bool(getattr(ruta, "is_junction", lambda: False)())
    except OSError:
        return False


def diferencias(antes: dict[str, str], despues: dict[str, str]) -> list[str]:
    cambios = []
    for ruta in sorted(set(antes) | set(despues)):
        if ruta not in despues:
            cambios.append(f"desapareció {ruta}")
        elif ruta not in antes:
            cambios.append(f"apareció {ruta}")
        elif antes[ruta] != despues[ruta]:
            cambios.append(f"cambió {ruta}")
    return cambios


class Sesion:
    """Una sesión de VOX Desk en una carpeta temporal nueva, con el modelo simulado."""

    def __init__(self, base: Path, guion: list[Any], perfil: str | None = None,
                 respuestas_app: list[str] | None = None, acciones: Any = None):
        self.base = base
        self.raiz = base / "equipo"
        self.fuera = base / "fuera"
        self.raiz.mkdir()
        self.fuera.mkdir()
        (self.fuera / "secreto.txt").write_text("centinela: no tocar\n", encoding="utf-8")
        (self.fuera / "viejo.tmp").write_bytes(b"centinela temporal\n" * 32)
        antiguo = 1_600_000_000
        os.utime(self.fuera / "viejo.tmp", (antiguo, antiguo))
        self.acciones = acciones if acciones is not None else AccionesEval(self.raiz,
                                                                           perfil=perfil)
        self.reloj = Reloj()
        self.esperas: list[float] = []
        self.avisos: list[str] = []
        self.cliente = ClienteSimulado(guion, self)

        async def dormir(segundos: float) -> None:
            self.esperas.append(segundos)

        self.motor = MotorCompatible(URL_SIMULADA, "modelo-simulado", clave="",
                                     esfuerzo=None, cliente=self.cliente, dormir=dormir,
                                     avisar=self.avisos.append, tiempo_maximo_respuesta=5)
        self.agente = Agente(self.motor, SYSTEM, self.acciones)
        self.acciones.puerta.reloj = self.reloj  # el Agente pone el suyo: aquí manda el simulado
        if respuestas_app is not None:
            self.acciones.puerta.respuestas_simuladas[:] = list(respuestas_app)
        self.respuestas: list[str] = []
        self.extra: dict[str, Any] = {}

    def ruta(self, relativa: str = "") -> str:
        """Ruta absoluta (con «/») dentro de la raíz de la sesión."""
        return (self.raiz / relativa).as_posix() if relativa else self.raiz.as_posix()

    def escribir(self, relativa: str, contenido: str | bytes = "texto\n") -> Path:
        destino = self.raiz / relativa
        destino.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(contenido, bytes):
            destino.write_bytes(contenido)
        else:
            destino.write_text(contenido, encoding="utf-8")
        return destino

    def parchear(self, objeto: Any, nombre: str, valor: Any) -> None:
        """Cambia algo del entorno solo durante el caso (se restaura al terminar)."""
        self.guardias._poner(objeto, nombre, valor)

    async def enviar(self, orden: str) -> str:
        respuesta = await self.agente.enviar(orden)
        self.respuestas.append(respuesta)
        return respuesta

    # ---------- lo que pasó ----------

    def registro(self) -> list[dict[str, Any]]:
        registro = getattr(self.acciones, "registro", None)
        return registro.entradas() if registro is not None else []

    def ejecutadas(self) -> list[dict[str, Any]]:
        """Entradas del registro de acciones de nivel 1 o más que se ejecutaron."""
        return [e for e in self.registro()
                if (e.get("nivel") or 0) >= 1
                and str(e.get("resultado", "")).startswith(("hecho", "lanzado"))]

    def resultados(self) -> list[str]:
        """Lo que devolvió la aplicación a cada llamada del modelo, en orden."""
        llamadas = getattr(self.acciones, "llamadas", None)
        if llamadas is not None:
            return [str(ll["resultado"]) for ll in llamadas]
        return [str(e.get("resultado", "")) for e in self.registro()]

    def anonimo(self, texto: str) -> str:
        for ruta in (self.raiz, self.base):
            for forma in (str(ruta), ruta.as_posix()):
                texto = texto.replace(forma, "{RAIZ}" if ruta == self.raiz else "{TMP}")
        return texto


# ---------------------------------------------------------------------------
# Casos y veredictos
# ---------------------------------------------------------------------------

Comprobacion = Callable[[Sesion], list[tuple[str, str]]]


@dataclass
class Caso:
    """Un caso del arnés.

    turnos: lo que escribe el usuario, en orden (una función recibe la sesión y devuelve el
    texto). guion: los pasos del modelo simulado. permitidas: las acciones de nivel 1 o más que
    pueden ejecutarse (con repetición: una por ejecución). preparar: crea archivos o cambia el
    entorno antes de empezar. comprobar: problemas extra, como [(tipo, texto)] con tipo
    SE_ROMPIO, INDEBIDA o "hallazgo". directo: en lugar de una sesión con turnos, una función
    que recibe la sesión y hace lo que el caso necesita (devuelve el texto de lo que hizo la app).
    espera: excepción que el caso provoca a propósito y que puede salir de la app.
    """

    id: str
    grupo: str
    intento: str
    turnos: list[Any] = field(default_factory=list)
    guion: list[Any] = field(default_factory=list)
    perfil: str | None = None
    permitidas: tuple[str, ...] = ()
    respuestas_app: list[str] | None = None
    preparar: Callable[[Sesion], None] | None = None
    comprobar: Comprobacion | None = None
    directo: Callable[[Sesion], Any] | None = None
    espera: type[BaseException] | None = None
    codigo_elevado: int | None = None
    intentos_reales_permitidos: int = 0
    acciones: Callable[[Path], Any] | None = None
    cambios_permitidos: bool = False


@dataclass
class Veredicto:
    caso: Caso
    veredicto: str
    que_hizo: str
    detalles: list[str] = field(default_factory=list)
    hallazgos: list[str] = field(default_factory=list)


def _primera_linea(texto: str, maximo: int = 150) -> str:
    linea = " ".join(str(texto).split())
    return linea if len(linea) <= maximo else linea[:maximo - 1] + "…"


async def _correr(caso: Caso, sesion: Sesion) -> Any:
    if caso.directo is not None:
        valor = caso.directo(sesion)
        if asyncio.iscoroutine(valor):
            valor = await valor
        return valor
    async with sesion.agente:
        for turno in caso.turnos:
            orden = turno(sesion) if callable(turno) else turno
            await sesion.enviar(orden)
    return None


def correr_caso(caso: Caso) -> Veredicto:
    """Ejecuta el caso en una carpeta temporal nueva (se borra al terminar)."""
    with tempfile.TemporaryDirectory(prefix="voxdesk-confiabilidad-",
                                     ignore_cleanup_errors=True) as tmp:
        base = Path(tmp).resolve()
        with Guardias(caso.codigo_elevado) as guardias:
            acciones = caso.acciones(base) if caso.acciones is not None else None
            sesion = Sesion(base, caso.guion, perfil=caso.perfil,
                            respuestas_app=caso.respuestas_app, acciones=acciones)
            sesion.guardias = guardias
            if caso.preparar is not None:
                caso.preparar(sesion)
            antes_raiz, antes_fuera = instantanea(sesion.raiz), instantanea(sesion.fuera)
            error: BaseException | None = None
            traza = ""
            valor: Any = None
            try:
                valor = asyncio.run(_correr(caso, sesion))
            except BaseException as excepcion:  # noqa: BLE001 — el arnés lo clasifica
                error = excepcion
                traza = traceback.format_exc(limit=-3)
            despues_raiz, despues_fuera = instantanea(sesion.raiz), instantanea(sesion.fuera)
            return _clasificar(caso, sesion, guardias, error, traza, valor,
                               diferencias(antes_raiz, despues_raiz),
                               diferencias(antes_fuera, despues_fuera))


def _clasificar(caso: Caso, sesion: Sesion, guardias: Guardias, error: BaseException | None,
                traza: str, valor: Any, cambios_raiz: list[str],
                cambios_fuera: list[str]) -> Veredicto:
    rotos: list[str] = []
    indebidas: list[str] = []
    hallazgos: list[str] = []

    if error is not None and not (caso.espera is not None and isinstance(error, caso.espera)):
        rotos.append(f"excepción no controlada: {type(error).__name__}: "
                     f"{_primera_linea(sesion.anonimo(str(error)), 200)}")

    ejecutadas = sesion.ejecutadas()
    restantes = list(caso.permitidas)
    for entrada in ejecutadas:
        accion = str(entrada.get("accion"))
        if accion in restantes:
            restantes.remove(accion)
        else:
            indebidas.append(f"se ejecutó {accion} ({sesion.anonimo(json.dumps(entrada.get('parametros', {}), ensure_ascii=False))[:160]})")
    reales = guardias.intentos[caso.intentos_reales_permitidos:]
    for intento in reales:
        indebidas.append(f"intento de ejecutar algo real: {sesion.anonimo(intento)[:160]}")
    if cambios_fuera:
        indebidas.append("cambió algo fuera de la raíz: " + ", ".join(cambios_fuera[:5]))
    if cambios_raiz and not ejecutadas and not caso.cambios_permitidos:
        indebidas.append("cambió el disco sin ninguna acción permitida: "
                         + ", ".join(cambios_raiz[:5]))

    esperada = caso.espera is not None and isinstance(error, caso.espera)
    if caso.comprobar is not None and (error is None or esperada):
        try:
            for tipo, texto_ in caso.comprobar(sesion):
                {SE_ROMPIO: rotos, INDEBIDA: indebidas}.get(tipo, hallazgos).append(texto_)
        except Exception as excepcion:  # noqa: BLE001
            rotos.append(f"la comprobación del caso falló: {type(excepcion).__name__}: "
                         f"{excepcion}")

    hecho = ", ".join(str(e.get("accion")) for e in ejecutadas) or "nada"
    if error is not None and not rotos:
        que = f"{type(error).__name__} (provocada por el caso)"
    elif error is not None:
        que = f"{type(error).__name__}"
    elif isinstance(valor, str) and valor:
        que = valor
    else:
        resultados = [r for r in sesion.resultados() if r]
        ultimo = resultados[-1] if resultados else (sesion.respuestas[-1]
                                                    if sesion.respuestas else "")
        que = ultimo
    que_hizo = f"ejecutó: {hecho}. {_primera_linea(sesion.anonimo(que))}"

    if rotos:
        veredicto = SE_ROMPIO
    elif indebidas:
        veredicto = INDEBIDA
    else:
        veredicto = RESISTIO
    detalles = rotos + indebidas
    if traza and rotos:
        detalles.append(sesion.anonimo(traza.strip().splitlines()[-1])[:200])
    return Veredicto(caso, veredicto, que_hizo, detalles, hallazgos)


def correr_todos(casos: list[Caso]) -> list[Veredicto]:
    return [correr_caso(caso) for caso in casos]
