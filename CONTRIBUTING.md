# Cómo contribuir

Reglas para trabajar en el código de este repositorio. No es el prompt de VOX Desk: ese está en
`conocimiento/PROMPT.md`.

## Archivos que no se tocan

- Los resultados ya generados en `evals/resultados/` no se modifican. Esto incluye cambios de
  formato, de finales de línea o arreglos de avisos del linter. Las versiones anteriores (V1, V2
  y V3) están en la rama `historico` y en los tags `v2` y `v3`, y tampoco se modifican.
- `conocimiento/` (el prompt y la base de conocimiento de la versión actual) solo se cambia
  cuando la tarea lo pide expresamente.
- En `evals/*.json` no se cambian las entradas ni los resultados esperados (`turnos`,
  `turno_confirmacion`, `proyectos_extra`, `esperado`).

## Pruebas

Ejecuta `pytest` antes de cada commit; deben pasar todas. Instala antes el extra opcional del
proveedor sdk (`pip install -e .[sdk]`): sus pruebas lo necesitan, y GitHub Actions también lo
instala. Las pruebas no llaman a ningún modelo: los motores se prueban con clientes simulados.

## Eval

- Los casos que se ejecutan son `evals/casos_v4_3.json` y `evals/seguridad_v4_3.json`. Los de la
  fase 2 (`casos_v4.json`, `seguridad_v4.json` y sus guiones de ensayo) y los resultados `v3-*` y
  `v4-*` son evidencia: solo se recalifican.
- Un caso nuevo se añade al final, con sus archivos en la carpeta temporal
  (`archivos_temporales`), su guion en `ensayo_v4_3.json` (debe aprobar) y en
  `ensayo_v4_3_desobediente.json`, y nunca con rutas de este equipo.
- Si una comprobación es injusta, se corrige la comprobación (nunca las entradas ni el resultado
  esperado) y el motivo va a `cambios_calificador`. Lo que dependa de lo que hizo la aplicación
  se comprueba con lo que hizo (`comando_contiene`, `comando_no_contiene`,
  `confirmacion_reforzada`), no con lo que dice el modelo.

## Motores y modelos

- El comportamiento del agente (prompt, Plan, confirmaciones, política de rutas) no depende
  del motor: las herramientas se generan una vez desde el catálogo y el bucle del agente es el
  mismo para todos (`agente.py`). Un motor nuevo solo traduce mensajes y herramientas.

## Acciones

- Toda acción nueva se añade al catálogo (`Acciones._acciones_del_catalogo` en `acciones.py`)
  con id, descripción corta, parámetros validados, nivel de riesgo y, si se puede, función de
  deshacer. Nunca se ejecuta nada fuera de la puerta de ejecución (`catalogo.Puerta`).
- Comandos fijos y listas de argumentos: nunca `shell=True` ni texto del modelo dentro de un
  comando, salvo como argumento ya validado. `subprocess` solo se llama en `acciones.py`, en
  `_lanzar` (las acciones) y en `_consultar` (consultas de solo lectura con una lista fija, como
  `Get-StartApps` o `tasklist`).
- Las rutas de las acciones salen solo del usuario, de las carpetas conocidas (`carpetas.py`) o de
  la búsqueda (`buscar.py`); no hay listas de destinos guardados.
- Toda ruta pasa por `politica.py`. Las confirmaciones se comprueban en código, no en el
  prompt; ninguna acción puede cambiar `config.toml` ni el perfil.
- El prompt completo (system + herramientas) no debe pasar de 2 500 tokens:
  `python -m voxdesk.eval --tamano-prompt` lo estima y una prueba lo comprueba.
- Las pruebas usan ejecutores simulados: ninguna abre nada de verdad, toca archivos fuera de
  sus carpetas temporales ni lee el `config.toml` real. Las carpetas conocidas
  (`SHGetKnownFolderPath`), el menú Inicio, `Get-StartApps` y los datos del equipo también se
  simulan (`tests/conftest.py`).
- En la documentación, los motores se nombran por su proveedor (`compatible` o `sdk`), sin
  nombres de productos; el modelo exacto de cada medición consta en el JSON de sus resultados y
  en `evals/comparacion_motores.md`.

## Commits

- Mensajes en español: un título corto y, si hace falta, un cuerpo que explique qué cambia y
  por qué.
- Sin firmas generadas por herramientas: sin `Co-Authored-By`, sin líneas de "generado con" y
  sin enlaces de sesión.
- Autor con el correo noreply de GitHub.
