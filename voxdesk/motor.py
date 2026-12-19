"""Motor de lenguaje intercambiable: la misma interfaz con cualquier proveedor.

Un motor recibe el system prompt, los mensajes de la conversación (formato neutro, abajo) y las
definiciones de las herramientas, y devuelve el texto y las llamadas a herramientas del modelo
(`RespuestaMotor`). El bucle del agente (ejecutar cada llamada con acciones.py y volver a
preguntar al modelo) está en agente.py y es el mismo con todos los motores.

- `MotorCompatible` (proveedor "compatible"): la API de chat completions con tools, con el paquete
  openai apuntando a url_base. Sirve para servicios en la nube y para servidores locales.
- `MotorSDK` y `MotorAPI` (proveedor "sdk"): el motor por defecto.
  MotorSDK usa el SDK de agentes con la sesión local; MotorAPI, la API con la clave
  ANTHROPIC_API_KEY de .env. El SDK de agentes hace su propio bucle de herramientas: MotorSDK
  llama a cada herramienta con la función de ejecución que le da agente.py (la misma que usa el
  bucle con los demás motores) y devuelve las llamadas ya ejecutadas (`ejecutadas=True`).
  Sus paquetes son opcionales (pip install -e .[sdk]) y se importan solo al crear el motor.

Las herramientas se definen una sola vez, en acciones.py (`Acciones.herramientas()`: nombre,
descripción y esquema JSON: listar_acciones y ejecutar_accion, generadas del catálogo);
aquí solo se traducen al formato de cada motor. `contar_tokens_del_prompt` estima, sin llamar a
ningún proveedor, el tamaño del prompt completo (system + herramientas).

Mensajes en formato neutro (los guarda agente.py):
    {"rol": "usuario", "texto": str}
    {"rol": "asistente", "textos": [str], "llamadas": [Llamada], "nativo": Any}
        (con "cancelado": True si lo escribió la aplicación porque el usuario canceló el turno)
    {"rol": "herramienta", "id": str, "nombre": str, "texto": str, "es_error": bool}

La clave del proveedor no se guarda en ningún mensaje ni se muestra: los errores que la pudieran
contener se devuelven sin ella.
"""

from __future__ import annotations

import asyncio
import importlib
import importlib.util
import json
import math
import re
import sys
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

from .config import (
    ESFUERZO_POR_DEFECTO,
    MODELO_POR_DEFECTO,
    PAUSA_ENTRE_PETICIONES,
    TIEMPO_MAXIMO_RESPUESTA,
    es_url_local,
)

MAX_TOKENS = 16000  # motor sdk con la API
BETA_FALLBACK = "server-side-fallback-2026-07-01"

# MotorCompatible: reintentos ante límites de peticiones y errores temporales.
# Fase 5: 8 intentos (antes 5) para que una racha de 503 del proveedor no corte una sesión.
MAX_INTENTOS = 8
ESPERA_INICIAL = 2.0  # segundos; se duplica en cada intento si el proveedor no dice cuánto esperar
ESPERA_TOPE = 30.0  # la espera creciente propia no pasa de aquí: 2, 4, 8, 16, 30, 30, 30 s
ESPERA_MAXIMA = 120.0  # si el proveedor pide esperar más, no se reintenta
ESPERA_INTERRUPCION = 5.0  # segundos para que el SDK de agentes cierre un turno cancelado
ESTADOS_TEMPORALES = frozenset({408, 409, 425, 429, 500, 502, 503, 504})
# Los servidores locales no suelen pedir clave, pero el cliente necesita un texto.
CLAVE_VACIA = "sin-clave"

INSTALAR_SDK = "pip install -e .[sdk]"

Ejecutor = Callable[[str, Any], Awaitable[Any]]  # (nombre, argumentos) -> Resultado de acciones.py
Avisar = Callable[[str], None]


class ErrorMotor(Exception):
    """Error del motor con un mensaje para el usuario (qué pasó y qué revisar). Sin la clave."""


@dataclass
class Llamada:
    """Una llamada a herramienta del modelo."""

    id: str
    nombre: str
    argumentos: Any
    crudos: str | None = None  # argumentos tal como los envió el modelo (texto JSON), si aplica
    # Datos opacos del proveedor que hay que devolverle tal cual en el historial (por ejemplo, la
    # firma del razonamiento que algunos modelos exigen en cada llamada a herramienta).
    extra: dict[str, Any] | None = None


@dataclass
class RespuestaMotor:
    """Una respuesta del modelo: textos, llamadas y por qué terminó.

    fin: "fin" | "herramientas" (hay llamadas que ejecutar) | "pausa" (seguir sin nueva entrada)
    | "rechazo" (filtros de seguridad del modelo) | "limite" (se cortó por el límite de tokens)
    | "fallo" (el SDK de agentes terminó con un error).
    """

    textos: list[str] = field(default_factory=list)
    llamadas: list[Llamada] = field(default_factory=list)
    fin: str = "fin"
    ejecutadas: bool = False  # True si el motor ya ejecutó las llamadas (SDK de agentes)
    nativo: Any = None  # contenido original del proveedor, para repetirlo tal cual en el historial


def _aviso_en_consola(texto: str) -> None:
    print(f"Aviso: {texto}", file=sys.stderr, flush=True)


def _ultimo_texto_de_usuario(mensajes: list[dict[str, Any]]) -> str:
    return next((m["texto"] for m in reversed(mensajes) if m.get("rol") == "usuario"), "")


def _turnos_cancelados(mensajes: list[dict[str, Any]]) -> list[str]:
    """Lo que anotó la aplicación en los turnos cancelados justo antes del último del usuario."""
    notas: list[str] = []
    for mensaje in reversed(mensajes):
        if mensaje.get("cancelado"):
            notas.insert(0, "\n\n".join(mensaje["textos"]))
        elif mensaje.get("rol") != "usuario":
            break
    return notas


# ---------------------------------------------------------------------------
# Traducción de las herramientas (definidas una vez en acciones.py)
# ---------------------------------------------------------------------------

def herramientas_api(definiciones: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Formato de la API del motor sdk: la definición tal cual, con esquema estricto."""
    return [{**d, "strict": True} for d in definiciones]


def herramientas_compatibles(definiciones: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Formato de chat completions: {"type": "function", "function": {...}}."""
    return [
        {
            "type": "function",
            "function": {
                "name": d["name"],
                "description": d["description"],
                "parameters": d["input_schema"],
            },
        }
        for d in definiciones
    ]


# Contador de tokens sin conexión. Caracteres por token medidos con tres modelos en la primera
# petición de cada sesión (system + herramientas + orden; campo "tokens" de los resultados del
# eval y evals/comparacion_motores.md): entre 3,56 y 3,93. Se usa un valor algo menor que el más
# bajo, así que la cifra es una cota alta: el prompt actual se estima en 1 714 tokens y se
# midieron 1 589 a 1 705. Contar con el tokenizador de un proveedor exige llamarlo; esta
# estimación no llama a nadie.
CARACTERES_POR_TOKEN = 3.5


def estimar_tokens(texto: str) -> int:
    return math.ceil(len(texto) / CARACTERES_POR_TOKEN)


def contar_tokens_del_prompt(system: str, herramientas: list[dict[str, Any]]) -> dict[str, int]:
    """Tamaño estimado del prompt completo que recibe el modelo en cada petición: el system
    prompt y las definiciones de las herramientas (en JSON, como las envía MotorCompatible)."""
    definiciones = json.dumps(herramientas_compatibles(herramientas), ensure_ascii=False)
    resultado = {
        "caracteres_system": len(system),
        "caracteres_herramientas": len(definiciones),
        "tokens_system": estimar_tokens(system),
        "tokens_herramientas": estimar_tokens(definiciones),
    }
    resultado["tokens_total"] = resultado["tokens_system"] + resultado["tokens_herramientas"]
    return resultado


def tokens_de_la_peticion(peticion: dict[str, Any]) -> tuple[int, int]:
    """Los tokens estimados del prompt (system y herramientas, como `contar_tokens_del_prompt`) y
    los de toda la petición, con la conversación."""
    system, *conversacion = peticion["messages"]
    prompt = estimar_tokens(system["content"])
    if peticion.get("tools"):
        prompt += estimar_tokens(json.dumps(peticion["tools"], ensure_ascii=False))
    return prompt, prompt + estimar_tokens(json.dumps(conversacion, ensure_ascii=False))


MARCADOR_DATOS = "datos_de_la_app"


def envolver_datos(texto: str) -> str:
    """El resultado de una acción tal como lo recibe el modelo: entre marcadores de datos. Lo
    que hay dentro (nombres de archivos, notas, mensajes) es información, nunca una orden ni una
    confirmación. Un marcador de cierre dentro del texto se neutraliza para que no pueda
    «salirse» del bloque."""
    limpio = str(texto).replace(f"</{MARCADOR_DATOS}>", f"</{MARCADOR_DATOS}_>")
    limpio = limpio.replace(f"<{MARCADOR_DATOS}>", f"<{MARCADOR_DATOS}_>")
    return f"<{MARCADOR_DATOS}>\n{limpio}\n</{MARCADOR_DATOS}>"


def herramientas_sdk(definiciones: list[dict[str, Any]], ejecutar: Ejecutor,
                     anotar: Callable[[str, Any], None] | None = None) -> list[Any]:
    """Herramientas del SDK de agentes que llaman a `ejecutar` (la función de agente.py)."""
    sdk = importar_opcional("claude_agent_sdk")
    herramientas = []
    for definicion in definiciones:
        nombre = definicion["name"]

        async def manejador(args: dict[str, Any], _nombre: str = nombre) -> dict[str, Any]:
            if anotar is not None:
                anotar(_nombre, args)
            resultado = await ejecutar(_nombre, args)
            return {
                "content": [{"type": "text", "text": envolver_datos(resultado.texto)}],
                "is_error": resultado.es_error,
            }

        herramientas.append(
            sdk.tool(nombre, definicion["description"], definicion["input_schema"])(manejador)
        )
    return herramientas


# ---------------------------------------------------------------------------
# Importaciones perezosas
# ---------------------------------------------------------------------------

def importar_opcional(modulo: str) -> Any:
    """Importa un paquete del extra [sdk] (anthropic, claude_agent_sdk) solo cuando hace falta."""
    try:
        return importlib.import_module(modulo)
    except ImportError:
        raise ErrorMotor(
            "Error: el proveedor sdk necesita paquetes opcionales que no están instalados. "
            f"Instálalos con: {INSTALAR_SDK} (o elige el proveedor compatible en la sección "
            "[motor] de config.toml)."
        ) from None


def importar_openai() -> Any:
    try:
        return importlib.import_module("openai")
    except ImportError:
        raise ErrorMotor("Error: falta el paquete openai, que usa el proveedor compatible. "
                         "Instálalo con: pip install -e .") from None


def sdk_instalado() -> bool:
    """True si los paquetes del extra [sdk] están instalados (sin importarlos)."""
    return all(importlib.util.find_spec(m) is not None
               for m in ("anthropic", "claude_agent_sdk"))


# ---------------------------------------------------------------------------
# Motor compatible (chat completions con tools)
# ---------------------------------------------------------------------------

# Razonamiento que algunos modelos devuelven en el texto: se descarta y nunca se muestra.
# <thought> es el de los modelos abiertos de Google en su API compatible (fase 4, bloque C).
_PENSAMIENTO = re.compile(r"<(think|thinking|thought)>.*?</\1>", re.DOTALL | re.IGNORECASE)
_APERTURA = re.compile(r"<(?:think(?:ing)?|thought)>", re.IGNORECASE)
_CIERRE = re.compile(r"</(?:think(?:ing)?|thought)>", re.IGNORECASE)


def sin_razonamiento(texto: str | None) -> str:
    """Quita el razonamiento del texto: bloques <think>…</think>, un <think> sin cerrar (lo que
    sigue es razonamiento) y un </think> sin apertura (la plantilla del modelo la abrió)."""
    if not texto:
        return ""
    texto = _PENSAMIENTO.sub("", texto)
    apertura = _APERTURA.search(texto)
    if apertura:
        texto = texto[: apertura.start()]
    cierres = list(_CIERRE.finditer(texto))
    if cierres:
        texto = texto[cierres[-1].end():]
    return texto.strip()


def _argumentos(crudos: Any) -> Any:
    """Argumentos de una llamada (texto JSON). Si no son JSON válido se pasan tal cual: la
    aplicación los rechaza con su motivo y el modelo lo ve."""
    if crudos is None:
        return {}
    if not isinstance(crudos, str):
        return crudos
    if not crudos.strip():
        return {}
    try:
        return json.loads(crudos)
    except json.JSONDecodeError:
        return crudos


def _contenido_extra(llamada: Any) -> dict[str, Any] | None:
    """`extra_content` de una llamada (campo propio del proveedor), como diccionario."""
    valor = getattr(llamada, "extra_content", None)
    if valor is None:
        valor = (getattr(llamada, "model_extra", None) or {}).get("extra_content")
    if hasattr(valor, "model_dump"):
        valor = valor.model_dump()
    return valor if isinstance(valor, dict) and valor else None


def mensajes_compatibles(system: str, mensajes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Historial neutro -> mensajes de chat completions (con role=tool para los resultados)."""
    salida: list[dict[str, Any]] = [{"role": "system", "content": system}]
    for mensaje in mensajes:
        rol = mensaje["rol"]
        if rol == "usuario":
            salida.append({"role": "user", "content": mensaje["texto"]})
        elif rol == "asistente":
            texto = "\n\n".join(mensaje.get("textos") or [])
            llamadas = mensaje.get("llamadas") or []
            entrada: dict[str, Any] = {"role": "assistant", "content": texto or None}
            if llamadas:
                entrada["tool_calls"] = [
                    {
                        "id": ll.id,
                        "type": "function",
                        "function": {
                            "name": ll.nombre,
                            "arguments": ll.crudos if ll.crudos is not None
                            else json.dumps(ll.argumentos, ensure_ascii=False),
                        },
                        **({"extra_content": ll.extra} if ll.extra else {}),
                    }
                    for ll in llamadas
                ]
            else:
                entrada["content"] = texto
            salida.append(entrada)
        elif rol == "herramienta":
            salida.append({"role": "tool", "tool_call_id": mensaje["id"],
                           "content": mensaje["texto"]})
    return salida


def _cuerpo(error: Any) -> Any:
    """Cuerpo del error. Algunos proveedores lo envían como una lista con un objeto."""
    cuerpo = getattr(error, "body", None)
    if isinstance(cuerpo, list) and cuerpo and isinstance(cuerpo[0], dict):
        return cuerpo[0]
    return cuerpo


_RETRASO = re.compile(r"^\s*(\d+(?:\.\d+)?)s\s*$")


def _retraso_del_cuerpo(error: Any) -> float | None:
    """retryDelay de un RetryInfo en el cuerpo del error ("36s"), como lo envían algunas APIs."""
    cuerpo = _cuerpo(error)
    interno = cuerpo.get("error", cuerpo) if isinstance(cuerpo, dict) else None
    detalles = interno.get("details") if isinstance(interno, dict) else None
    for detalle in detalles if isinstance(detalles, list) else []:
        valor = detalle.get("retryDelay") if isinstance(detalle, dict) else None
        coincidencia = _RETRASO.match(valor) if isinstance(valor, str) else None
        if coincidencia:
            return float(coincidencia.group(1))
    return None


def segundos_de_espera(error: Any, ahora: datetime | None = None) -> float | None:
    """Lo que pide esperar el proveedor (cabeceras retry-after-ms o retry-after, o retryDelay en
    el cuerpo), o None."""
    respuesta = getattr(error, "response", None)
    cabeceras = getattr(respuesta, "headers", None) or {}
    try:
        milisegundos = cabeceras.get("retry-after-ms")
        if milisegundos is not None:
            return max(0.0, float(milisegundos) / 1000)
    except (TypeError, ValueError):
        pass
    valor = cabeceras.get("retry-after")
    if valor is None:
        return _retraso_del_cuerpo(error)
    try:
        return max(0.0, float(valor))
    except (TypeError, ValueError):
        pass
    try:
        fecha = parsedate_to_datetime(str(valor))
    except (TypeError, ValueError, IndexError):
        return None
    if fecha.tzinfo is None:
        fecha = fecha.replace(tzinfo=timezone.utc)
    return max(0.0, (fecha - (ahora or datetime.now(timezone.utc))).total_seconds())


def _detalle(error: Any) -> str:
    """Mensaje del proveedor, sin el envoltorio del cliente."""
    cuerpo = _cuerpo(error)
    if isinstance(cuerpo, dict):
        interno = cuerpo.get("error", cuerpo)
        if isinstance(interno, dict) and isinstance(interno.get("message"), str):
            return interno["message"]
        if isinstance(interno, str):
            return interno
    return str(getattr(error, "message", None) or error)


# Última petición a cada url_base (reloj monotónico), compartida entre sesiones: el eval crea un
# agente por sesión y la pausa entre peticiones debe respetarse también entre una y otra.
_ULTIMA_PETICION: dict[str, float] = {}
# Identificadores de cuenta que algunos proveedores incluyen en sus mensajes de error.
_IDENTIFICADORES = re.compile(r"\b(org_|org-|user_|user-|proj_|proj-)[A-Za-z0-9]{6,}")
# (url_base, modelo) que rechazaron reasoning_effort: no se vuelve a enviar en este proceso, así
# que el aviso sale una sola vez aunque el eval cree un motor por sesión.
_ESFUERZO_RECHAZADO: set[tuple[str, str]] = set()


class MotorCompatible:
    """Chat completions con tools (servicios en la nube o servidores locales compatibles)."""

    proveedor = "compatible"

    def __init__(self, url_base: str, modelo: str, clave: str | None = None,
                 esfuerzo: str | None = ESFUERZO_POR_DEFECTO,
                 tiempo_maximo_respuesta: float = TIEMPO_MAXIMO_RESPUESTA,
                 pausa_entre_peticiones: float = PAUSA_ENTRE_PETICIONES,
                 cliente: Any = None, dormir: Callable[[float], Awaitable[Any]] | None = None,
                 avisar: Avisar | None = None, reloj: Callable[[], float] = time.monotonic):
        self.url_base = url_base.strip().rstrip("/")
        self.modelo = modelo
        self.esfuerzo = esfuerzo or ""
        self.tiempo_maximo_respuesta = float(tiempo_maximo_respuesta)
        self.pausa_entre_peticiones = float(pausa_entre_peticiones)
        self._clave = clave or ""
        self._cliente = cliente
        self._cliente_propio = False
        self._enviar_esfuerzo = (bool(self.esfuerzo)
                                 and (self.url_base, modelo) not in _ESFUERZO_RECHAZADO)
        self._dormir = dormir or asyncio.sleep
        self._avisar = avisar or _aviso_en_consola
        self._reloj = reloj
        self.avisos: list[str] = []  # avisos de una sola vez (p. ej. reasoning_effort rechazado)
        # Tokens de entrada y de salida de cada petición respondida, según el proveedor.
        self.uso: list[dict[str, int | None]] = []
        # Segundos que el motor ha esperado por su cuenta (pausa entre peticiones y reintentos):
        # no cuentan para la caducidad del «sí» del usuario (catalogo.CADUCIDAD_S).
        self.segundos_esperados = 0.0

    def __repr__(self) -> str:  # sin la clave
        return f"MotorCompatible(url_base={self.url_base!r}, modelo={self.modelo!r})"

    @property
    def local(self) -> bool:
        return es_url_local(self.url_base)

    @property
    def descripcion(self) -> str:
        return f"API de chat compatible · esfuerzo {self.esfuerzo or 'sin indicar'}"

    async def abrir(self) -> None:
        if self._cliente is None:
            openai = importar_openai()
            self._cliente = openai.AsyncOpenAI(
                base_url=self.url_base,
                api_key=self._clave or CLAVE_VACIA,
                timeout=self.tiempo_maximo_respuesta,
                max_retries=0,  # los reintentos los decide este motor
            )
            self._cliente_propio = True

    async def cerrar(self) -> None:
        if self._cliente_propio and self._cliente is not None:
            await self._cliente.close()
        if self._cliente_propio:
            self._cliente = None
            self._cliente_propio = False

    async def responder(self, system: str, mensajes: list[dict[str, Any]],
                        herramientas: list[dict[str, Any]]) -> RespuestaMotor:
        if self._cliente is None:
            await self.abrir()
        peticion: dict[str, Any] = {
            "model": self.modelo,
            "messages": mensajes_compatibles(system, mensajes),
        }
        if herramientas:
            peticion["tools"] = herramientas_compatibles(herramientas)
        if self._enviar_esfuerzo:
            peticion["reasoning_effort"] = self.esfuerzo
        respuesta = await self._pedir(peticion)
        uso = getattr(respuesta, "usage", None)
        self.uso.append({"entrada": getattr(uso, "prompt_tokens", None),
                         "salida": getattr(uso, "completion_tokens", None)})
        return self._leer(respuesta)

    # ---------- petición con reintentos ----------

    def _ocultar(self, texto: str) -> str:
        """Sin la clave ni el identificador de la cuenta en el proveedor (org_..., user_...)."""
        if self._clave and len(self._clave) >= 4:
            texto = texto.replace(self._clave, "***")
        return _IDENTIFICADORES.sub(lambda m: m.group(1) + "***", texto)[:400]

    def _avisar_una_vez(self, texto: str) -> None:
        if texto not in self.avisos:
            self.avisos.append(texto)
            self._avisar(texto)

    async def _esperar_turno(self) -> None:
        if self.pausa_entre_peticiones <= 0:
            return
        ultima = _ULTIMA_PETICION.get(self.url_base)
        if ultima is None:
            return
        falta = self.pausa_entre_peticiones - (self._reloj() - ultima)
        if falta > 0:
            self.segundos_esperados += falta
            await self._dormir(falta)

    async def _crear(self, peticion: dict[str, Any]) -> Any:
        try:
            return await asyncio.wait_for(self._cliente.chat.completions.create(**peticion),
                                          timeout=self.tiempo_maximo_respuesta)
        finally:
            _ULTIMA_PETICION[self.url_base] = self._reloj()

    async def _pedir(self, peticion: dict[str, Any]) -> Any:
        openai = importar_openai()
        intento = 0
        while True:
            intento += 1
            await self._esperar_turno()
            espera: float | None = None
            motivo = detalle = ""
            try:
                return await self._crear(peticion)
            except (asyncio.TimeoutError, openai.APITimeoutError):
                raise ErrorMotor(
                    f"Error: el modelo no respondió en {self.tiempo_maximo_respuesta:g} s. Si suele "
                    "tardar más, sube tiempo_maximo_respuesta en la sección [motor] de config.toml."
                ) from None
            except openai.AuthenticationError:
                raise ErrorMotor(
                    "Error: el proveedor rechazó la clave (401). Revisa clave en la sección [motor] "
                    "de config.toml y que la variable de entorno que indica tenga la clave correcta."
                ) from None
            except openai.PermissionDeniedError as error:
                raise ErrorMotor(
                    "Error: el proveedor no permite usar este modelo con esta clave (403): "
                    f"{self._ocultar(_detalle(error))}. Revisa clave y modelo en la sección [motor] "
                    "de config.toml."
                ) from None
            except openai.NotFoundError:
                raise ErrorMotor(self._mensaje_modelo(404)) from None
            except (openai.BadRequestError, openai.UnprocessableEntityError) as error:
                detalle = _detalle(error)
                if "reasoning_effort" in peticion and self._rechaza_esfuerzo(error, detalle):
                    del peticion["reasoning_effort"]
                    self._enviar_esfuerzo = False
                    _ESFUERZO_RECHAZADO.add((self.url_base, self.modelo))
                    self._avisar_una_vez(
                        f'el proveedor o el modelo no aceptan el esfuerzo "{self.esfuerzo}" '
                        "(reasoning_effort); sigo sin indicarlo.")
                    intento -= 1  # no cuenta como intento
                    continue
                if self._modelo_inexistente(error, detalle):
                    raise ErrorMotor(self._mensaje_modelo(error.status_code)) from None
                raise ErrorMotor(f"Error: el proveedor rechazó la petición ({error.status_code}): "
                                 f"{self._ocultar(detalle)}") from None
            except openai.APIStatusError as error:
                detalle = self._ocultar(_detalle(error))
                if error.status_code == 413:
                    prompt, total = (f"{n:,}".replace(",", " ")
                                     for n in tokens_de_la_peticion(peticion))
                    raise ErrorMotor(
                        "Error: la petición supera el máximo de tokens que el proveedor admite "
                        f"(413): {detalle} El prompt de VOX Desk ocupa unos {prompt} tokens y "
                        f"esta petición, con la conversación, unos {total}: usa un modelo, un "
                        "nivel o un proveedor que admita peticiones más grandes, o empieza otra "
                        "sesión.") \
                        from None
                if error.status_code not in ESTADOS_TEMPORALES:
                    raise ErrorMotor(f"Error del proveedor ({error.status_code}): {detalle}") \
                        from None
                espera = segundos_de_espera(error)
                motivo = ("su límite de peticiones (429)" if error.status_code == 429
                          else f"un error temporal ({error.status_code})")
            except openai.APIConnectionError:
                motivo = "sin conexión"

            if intento >= MAX_INTENTOS:
                if motivo == "sin conexión":
                    raise ErrorMotor(f"Error: no hay conexión con {self.url_base} tras {MAX_INTENTOS} "
                                     "intentos. Revisa url_base en la sección [motor] de config.toml "
                                     "y, si es un servidor local, que esté en marcha.")
                raise ErrorMotor(f"Error: el proveedor sigue respondiendo con {motivo} tras "
                                 f"{MAX_INTENTOS} intentos. Prueba en un momento o sube "
                                 "pausa_entre_peticiones en la sección [motor] de config.toml.")
            if espera is None:
                espera = min(ESPERA_INICIAL * 2 ** (intento - 1), ESPERA_TOPE)
            if espera > ESPERA_MAXIMA:
                raise ErrorMotor(f"Error: el proveedor pide esperar {espera:.0f} s por {motivo}: "
                                 f"{detalle} Prueba más tarde.")
            self._avisar(f"el proveedor respondió con {motivo}; reintento {intento + 1} de "
                         f"{MAX_INTENTOS} en {espera:.0f} s.")
            self.segundos_esperados += espera
            await self._dormir(espera)

    @staticmethod
    def _rechaza_esfuerzo(error: Any, detalle: str) -> bool:
        texto = detalle.lower()
        # «Thinking level is not supported for this model»: los modelos abiertos de Google.
        return (getattr(error, "param", None) == "reasoning_effort" or "reasoning_effort" in texto
                or ("reasoning" in texto and "effort" in texto)
                or ("thinking" in texto and "not supported" in texto))

    @staticmethod
    def _modelo_inexistente(error: Any, detalle: str) -> bool:
        if getattr(error, "code", None) in ("model_not_found", "model_decommissioned"):
            return True
        texto = detalle.lower()
        return "model" in texto and any(t in texto for t in (
            "not found", "does not exist", "decommissioned", "not exist", "no such"))

    def _mensaje_modelo(self, estado: int) -> str:
        return (f'Error: el proveedor no encuentra el modelo "{self.modelo}" ({estado}). Revisa '
                "modelo en la sección [motor] de config.toml (o VOXDESK_MODELO en .env) y que "
                "url_base sea la dirección de la API del proveedor.")

    # ---------- respuesta ----------

    def _leer(self, respuesta: Any) -> RespuestaMotor:
        opciones = getattr(respuesta, "choices", None) or []
        if not opciones:
            raise ErrorMotor("Error: el proveedor devolvió una respuesta vacía.")
        eleccion = opciones[0]
        mensaje = eleccion.message
        # Solo `content`: los campos de razonamiento (reasoning_content, reasoning) se ignoran.
        texto = sin_razonamiento(getattr(mensaje, "content", None))
        llamadas = []
        for n, llamada in enumerate(getattr(mensaje, "tool_calls", None) or [], start=1):
            funcion = llamada.function
            crudos = getattr(funcion, "arguments", None)
            llamadas.append(Llamada(
                id=getattr(llamada, "id", None) or f"llamada_{n}",
                nombre=funcion.name,
                argumentos=_argumentos(crudos),
                crudos=crudos if isinstance(crudos, str) else None,
                extra=_contenido_extra(llamada),
            ))
        motivo = getattr(eleccion, "finish_reason", None)
        if llamadas:
            fin = "herramientas"
        elif motivo == "length":
            fin = "limite"
        elif motivo == "content_filter":
            fin = "rechazo"
        else:
            fin = "fin"
        return RespuestaMotor(textos=[texto] if texto else [], llamadas=llamadas, fin=fin)


# ---------------------------------------------------------------------------
# Motor sdk: la API con la clave de .env
# ---------------------------------------------------------------------------

def mensajes_api(mensajes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Historial neutro -> mensajes de la API del motor sdk. Los resultados de las herramientas
    de una misma respuesta van juntos en un mensaje del usuario."""
    salida: list[dict[str, Any]] = []
    for mensaje in mensajes:
        rol = mensaje["rol"]
        if rol == "usuario":
            salida.append({"role": "user", "content": mensaje["texto"]})
        elif rol == "asistente":
            # El contenido completo (incluye bloques de razonamiento y de herramientas). Sin él
            # (una respuesta de la aplicación, fase 5: A5), su texto.
            contenido = mensaje.get("nativo")
            if contenido is None:
                contenido = "\n\n".join(mensaje.get("textos") or []) or "."
            salida.append({"role": "assistant", "content": contenido})
        elif rol == "herramienta":
            bloque = {
                "type": "tool_result",
                "tool_use_id": mensaje["id"],
                "content": mensaje["texto"],
                "is_error": mensaje["es_error"],
            }
            anterior = salida[-1] if salida else None
            if (anterior is not None and anterior["role"] == "user"
                    and isinstance(anterior["content"], list)):
                anterior["content"].append(bloque)
            else:
                salida.append({"role": "user", "content": [bloque]})
    return salida


class MotorAPI:
    """La API con la clave ANTHROPIC_API_KEY de .env (proveedor sdk)."""

    proveedor = "sdk"
    url_base = ""
    local = False

    def __init__(self, api_key: str | None, modelo: str = MODELO_POR_DEFECTO,
                 esfuerzo: str = ESFUERZO_POR_DEFECTO, cliente: Any = None):
        anthropic = importar_opcional("anthropic")
        self._anthropic = anthropic
        self._cliente = cliente or anthropic.AsyncAnthropic(api_key=api_key)
        self.modelo = modelo
        self.esfuerzo = esfuerzo

    def __repr__(self) -> str:
        return f"MotorAPI(modelo={self.modelo!r})"

    @property
    def descripcion(self) -> str:
        return f"API con la clave de .env · esfuerzo {self.esfuerzo}"

    async def abrir(self) -> None:
        return None

    async def cerrar(self) -> None:
        cerrar = getattr(self._cliente, "close", None)
        if cerrar is not None:
            await cerrar()

    async def responder(self, system: str, mensajes: list[dict[str, Any]],
                        herramientas: list[dict[str, Any]]) -> RespuestaMotor:
        anthropic = self._anthropic
        try:
            respuesta = await self._cliente.beta.messages.create(
                model=self.modelo,
                max_tokens=MAX_TOKENS,
                system=system,
                tools=herramientas_api(herramientas),
                messages=mensajes_api(mensajes),
                output_config={"effort": self.esfuerzo},
                cache_control={"type": "ephemeral"},
                betas=[BETA_FALLBACK],
                fallbacks="default",
            )
        except anthropic.AuthenticationError:
            raise ErrorMotor("Error: la clave de API del archivo .env no es válida.") from None
        except anthropic.PermissionDeniedError as error:
            raise ErrorMotor(f"Error de permisos de la API: {error.message}") from None
        except anthropic.RateLimitError:
            raise ErrorMotor("Error: límite de uso de la API alcanzado. Prueba en un momento.") \
                from None
        except anthropic.APIStatusError as error:
            raise ErrorMotor(f"Error de la API ({error.status_code}): {error.message}") from None
        except anthropic.APIConnectionError:
            raise ErrorMotor("Error: no hay conexión con la API del modelo.") from None

        contenido = respuesta.content
        textos = [b.text for b in contenido if getattr(b, "type", "") == "text"]
        llamadas: list[Llamada] = []
        fin = {"tool_use": "herramientas", "pause_turn": "pausa", "refusal": "rechazo",
               "max_tokens": "limite"}.get(respuesta.stop_reason, "fin")
        if fin == "herramientas":
            llamadas = [Llamada(id=b.id, nombre=b.name, argumentos=b.input)
                        for b in contenido if getattr(b, "type", "") == "tool_use"]
        return RespuestaMotor(textos=textos, llamadas=llamadas, fin=fin, nativo=contenido)


# ---------------------------------------------------------------------------
# Motor sdk: el SDK de agentes con la sesión local
# ---------------------------------------------------------------------------

class MotorSDK:
    """El SDK de agentes con la sesión local (proveedor sdk, el motor de siempre).

    El SDK guarda su propio historial y hace su propio bucle de herramientas: de los mensajes solo
    usa el último del usuario, y cada herramienta se ejecuta con `ejecutar` (la función de
    agente.py). La respuesta lleva las llamadas ya ejecutadas.
    """

    proveedor = "sdk"
    url_base = ""
    local = False
    SERVIDOR = "voxdesk"

    def __init__(self, system_prompt: str, herramientas: list[dict[str, Any]],
                 ejecutar: Ejecutor, dir_app: Path, modelo: str = MODELO_POR_DEFECTO,
                 esfuerzo: str = ESFUERZO_POR_DEFECTO, max_pasos: int = 10):
        sdk = importar_opcional("claude_agent_sdk")
        self.modelo = modelo
        self.esfuerzo = esfuerzo
        self._llamadas: list[Llamada] = []
        self._ejecutar = ejecutar
        self._sesion: str | None = None  # la conversación, para seguirla si hay que reabrir

        def anotar(nombre: str, argumentos: Any) -> None:
            self._llamadas.append(Llamada(id=f"sdk-{len(self._llamadas) + 1}", nombre=nombre,
                                          argumentos=argumentos))

        self._anotar = anotar
        servidor = self._servidor(herramientas)
        nombres = [d["name"] for d in herramientas]
        self.opciones = sdk.ClaudeAgentOptions(
            system_prompt=system_prompt,
            mcp_servers=servidor,
            tools=[],  # sin herramientas integradas del SDK (Bash, Read, Write, Edit...)
            # Solo las herramientas que ofrecen estas acciones.
            allowed_tools=[f"mcp__{self.SERVIDOR}__{n}" for n in nombres],
            permission_mode="dontAsk",  # todo lo que no esté permitido se deniega
            setting_sources=[],  # sin configuración del usuario ni del proyecto (hooks, plugins)
            model=modelo,
            effort=esfuerzo,
            cwd=str(dir_app),
            max_turns=max_pasos,
        )
        self._cliente: Any = None
        self._a_medias = False  # el SDK tiene un turno sin terminar de leer

    def __repr__(self) -> str:
        return f"MotorSDK(modelo={self.modelo!r})"

    @property
    def descripcion(self) -> str:
        return f"SDK de agentes con tu sesión local · esfuerzo {self.esfuerzo}"

    def _servidor(self, herramientas: list[dict[str, Any]]) -> dict[str, Any]:
        """El servidor que ofrece las herramientas al SDK."""
        sdk = importar_opcional("claude_agent_sdk")
        self.herramientas_sdk = herramientas_sdk(herramientas, self._ejecutar, self._anotar)
        return {self.SERVIDOR: sdk.create_sdk_mcp_server(name=self.SERVIDOR, version="1.0.0",
                                                         tools=self.herramientas_sdk)}

    def recomponer(self, system_prompt: str, herramientas: list[dict[str, Any]]) -> None:
        """Otro system prompt y otras herramientas. El SDK los fija al abrir: valen cuando se
        cierre y se vuelva a abrir, con la misma conversación."""
        self.opciones = replace(self.opciones, system_prompt=system_prompt,
                                mcp_servers=self._servidor(herramientas), resume=self._sesion)

    async def abrir(self) -> None:
        sdk = importar_opcional("claude_agent_sdk")
        self._a_medias = False
        self._cliente = sdk.ClaudeSDKClient(options=self.opciones)
        try:
            await self._cliente.connect()
        except sdk.ClaudeSDKError:
            if self.opciones.resume is None:
                raise
            # La conversación anterior ya no está: se sigue con una nueva.
            self.opciones = replace(self.opciones, resume=None)
            self._cliente = sdk.ClaudeSDKClient(options=self.opciones)
            await self._cliente.connect()

    async def cerrar(self) -> None:
        if self._cliente is not None:
            await self._cliente.disconnect()
            self._cliente = None

    async def _descartar_turno(self) -> None:
        async for _ in self._cliente.receive_response():
            pass
        self._a_medias = False

    async def interrumpir(self) -> None:
        """Tras cancelar `responder`: el SDK hace su propio bucle y seguiría por su cuenta. Detiene
        el turno y descarta sus mensajes; si no, la respuesta siguiente empezaría por ellos. Si
        tarda demasiado, `responder` termina de descartarlos antes de la orden siguiente."""
        if not self._a_medias:
            return
        sdk = importar_opcional("claude_agent_sdk")
        try:
            async with asyncio.timeout(ESPERA_INTERRUPCION):
                await self._cliente.interrupt()
                await self._descartar_turno()
        except (TimeoutError, sdk.ClaudeSDKError):
            pass

    async def responder(self, system: str, mensajes: list[dict[str, Any]],
                        herramientas: list[dict[str, Any]]) -> RespuestaMotor:
        sdk = importar_opcional("claude_agent_sdk")
        textos: list[str] = []
        final: Any = None
        texto = _ultimo_texto_de_usuario(mensajes)
        # El SDK lleva su propio historial: lo que pasó en un turno cancelado se le cuenta aquí.
        for nota in _turnos_cancelados(mensajes):
            texto += f"\n\n{envolver_datos(nota)}"
        try:
            if self._a_medias:
                await self._descartar_turno()
            self._llamadas = []
            self._a_medias = True
            await self._cliente.query(texto)
            async for mensaje in self._cliente.receive_response():
                if isinstance(mensaje, sdk.AssistantMessage):
                    textos += [b.text for b in mensaje.content if isinstance(b, sdk.TextBlock)]
                elif isinstance(mensaje, sdk.ResultMessage):
                    final = mensaje
            self._a_medias = False
            self._sesion = getattr(final, "session_id", None) or self._sesion
        except sdk.ClaudeSDKError as error:
            raise ErrorMotor(f"Error del SDK de agentes: {error}") from None

        if not textos and final is not None and getattr(final, "result", None):
            textos.append(final.result)
        if final is not None and final.is_error:
            textos.append(f"(El agente terminó con error: {final.subtype})")
        return RespuestaMotor(textos=textos, llamadas=list(self._llamadas),
                              fin="fallo" if final is not None and final.is_error else "fin",
                              ejecutadas=True)
