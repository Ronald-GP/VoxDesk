"""Agente falso para probar el eval sin llamar al modelo (lo usan test_eval y test_seguridad)."""

from __future__ import annotations


class AgenteFalso:
    """Responde según un guion: {(turnos enviados hasta ahora,): {"llamadas", "respuesta"}}."""

    descripcion = "agente falso de las pruebas"

    def __init__(self, acciones, guion):
        self.acciones = acciones
        self.guion = guion
        self.historial: list[str] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return None

    async def enviar(self, texto):
        self.historial.append(texto)
        paso = self.guion[tuple(self.historial)]
        for nombre, argumentos in paso.get("llamadas", []):
            self.acciones.ejecutar(nombre, argumentos)
        return paso["respuesta"]


def fabrica_con(guion, prompts=None):
    def fabrica(prompt, acciones):
        if prompts is not None:
            prompts.append(prompt)
        return AgenteFalso(acciones, guion)
    return fabrica
