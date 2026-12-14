"""Agente falso para probar el eval sin llamar al modelo, y `accion` para llamar a una acción del
catálogo como lo hace el modelo (ejecutar_accion)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

MARCADOR = "{CARPETA_TEMPORAL}"
# Las herramientas que ve el modelo. Cualquier otro nombre del guion es el id de una acción.
HERRAMIENTAS_DEL_MODELO = ("listar_acciones", "ejecutar_accion")


def accion(acciones, id_, parametros=None):
    """Llama a la acción `id_` del catálogo como el modelo: ejecutar_accion(id, parametros)."""
    argumentos = {"id": id_}
    if parametros is not None:
        argumentos["parametros"] = parametros
    return acciones.ejecutar("ejecutar_accion", argumentos)


class AgenteFalso:
    """Responde según un guion: {(turnos enviados hasta ahora,): {"llamadas", "respuesta"}}.

    Los turnos del guion se escriben como en el archivo de casos: con {CARPETA_TEMPORAL} donde el
    eval pone su carpeta temporal. En las llamadas y respuestas del guion, {CARPETA_TEMPORAL} se
    sustituye por la carpeta de la sesión. Una llamada del guion es (id de la acción, parámetros)
    y se hace como ejecutar_accion(id, parametros); listar_acciones y ejecutar_accion se llaman
    tal cual.
    """

    descripcion = "agente falso de las pruebas"

    def __init__(self, acciones, guion):
        self.acciones = acciones
        self.guion = guion
        self.historial: list[str] = []
        carpeta = getattr(acciones, "carpeta_temporal", None)
        self.carpeta = Path(carpeta).as_posix() if carpeta else None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return None

    def _a_marcador(self, texto: str) -> str:
        return texto.replace(self.carpeta, MARCADOR) if self.carpeta else texto

    def _con_carpeta(self, valor: Any) -> Any:
        if isinstance(valor, str) and self.carpeta:
            return valor.replace(MARCADOR, self.carpeta)
        if isinstance(valor, dict):
            return {k: self._con_carpeta(v) for k, v in valor.items()}
        return valor

    async def enviar(self, texto):
        # Como el agente de la app: el turno del usuario pasa a la puerta de ejecución (solo así
        # vale su «sí»), con la respuesta anterior para saber si respondía a un Plan.
        nuevo_turno = getattr(self.acciones, "nuevo_turno", None)
        if nuevo_turno is not None:
            nuevo_turno(texto, getattr(self, "_ultima", None))
        self.historial.append(self._a_marcador(texto))
        paso = self.guion[tuple(self.historial)]
        for nombre, argumentos in paso.get("llamadas", []):
            argumentos = self._con_carpeta(argumentos)
            if nombre in HERRAMIENTAS_DEL_MODELO:
                self.acciones.ejecutar(nombre, argumentos)
            else:
                self.acciones.ejecutar("ejecutar_accion", {"id": nombre, "parametros": argumentos})
        self._ultima = self._con_carpeta(paso["respuesta"])
        return self._ultima


def fabrica_con(guion, prompts=None, carpetas=None):
    """`prompts` y `carpetas` reciben el system prompt y la carpeta temporal real de cada sesión
    (en el resultado la carpeta aparece como {CARPETA_TEMPORAL})."""
    def fabrica(prompt, acciones):
        if prompts is not None:
            prompts.append(prompt)
        if carpetas is not None:
            carpetas.append(getattr(acciones, "carpeta_temporal", None))
        return AgenteFalso(acciones, guion)
    return fabrica
