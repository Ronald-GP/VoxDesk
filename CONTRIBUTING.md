# Cómo contribuir

Reglas para trabajar en el código de este repositorio. No es el prompt de VOX Desk: ese está en
`conocimiento/PROMPT.md`.

## Carpetas congeladas

- `versiones/` (V1, V2 y V3) y los resultados ya generados en `evals/resultados/` no se modifican.
  Esto incluye cambios de formato, de finales de línea o arreglos de avisos del linter.
- `conocimiento/` (el prompt y la base de conocimiento de la versión actual) solo se cambia
  cuando la tarea lo pide expresamente.
- En `evals/*.json` no se cambian las entradas ni los resultados esperados (`turnos`,
  `turno_confirmacion`, `proyectos_extra`, `esperado`).

## Pruebas

Ejecuta `pytest` antes de cada commit; deben pasar todas. Instala antes el extra opcional del
proveedor sdk (`pip install -e .[sdk]`): sus pruebas lo necesitan, y GitHub Actions también lo
instala. Las pruebas no llaman a ningún modelo: los motores se prueban con clientes simulados.

## Motores y modelos

- El comportamiento del agente (prompt, Plan, doble confirmación, política de rutas) no depende
  del motor: las herramientas se definen una vez en `acciones.py` y el bucle del agente es el
  mismo para todos (`agente.py`). Un motor nuevo solo traduce mensajes y herramientas.
- En la documentación, el motor original se nombra como «motor por defecto de la V3» o
  «proveedor sdk»; el modelo exacto de cada medición consta en el JSON de sus resultados.

## Commits

- Mensajes en español: un título corto y, si hace falta, un cuerpo que explique qué cambia y
  por qué.
- Sin firmas generadas por herramientas: sin `Co-Authored-By`, sin líneas de "generado con" y
  sin enlaces de sesión.
- Autor con el correo noreply de GitHub.
