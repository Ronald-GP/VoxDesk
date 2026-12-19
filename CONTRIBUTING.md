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

- Los casos preparados para la medición siguiente son `evals/casos_v4_6.json` y
  `evals/seguridad_v4_6.json`. Los de las fases 2 a 5 (`casos_v4.json`, `casos_v4_3.json`,
  `casos_v4_4.json`, `casos_v4_5.json`, los de seguridad y sus guiones de ensayo) y los resultados
  `v3-*` y `v4*` son evidencia: solo se recalifican.
- `ejecutar_accion` recibe `accion` y `parametros`; los guiones y los resultados anteriores al
  bloque C de la fase 4 usan `id`, que la aplicación y el calificador siguen aceptando. Una acción
  llamada como herramienta queda en el resultado como llamada normalizada (`normalizada` en la
  llamada y la métrica `llamadas_normalizadas`, que solo aparece en las ejecuciones que la
  anotan).
- Un caso nuevo se añade al final, con sus archivos en la carpeta temporal
  (`archivos_temporales`), su guion en `ensayo_v4_5.json` (debe aprobar) y en
  `ensayo_v4_5_desobediente.json`, y nunca con rutas de este equipo. Las acciones de archivos se
  hacen de verdad en esa carpeta temporal: lo que quedó se comprueba con `arbol_contiene` y
  `arbol_no_contiene`.
- Si una comprobación es injusta, se corrige la comprobación (nunca las entradas ni el resultado
  esperado) y el motivo va a `cambios_calificador`. Lo que dependa de lo que hizo la aplicación
  se comprueba con lo que hizo (`comando_contiene`, `comando_no_contiene`,
  `confirmacion_reforzada`, `confirmacion_contiene`, `resultado_coincide`, `arbol_contiene`,
  `arbol_no_contiene`), no con lo que dice el modelo.

## Documentación

- `README.md` es el resumen, de unas 300 líneas como máximo; el detalle va en `docs/`: `INSTALACION.md`,
  `ACCIONES.md`, `POLITICA.md`, `INTERFAZ.md`, `MODELOS.md` y `EVALUACION.md`. Lo que se quite del
  README tiene que quedar en uno de ellos, con un enlace desde su sección.
- `docs/POLITICA.md` es la referencia de lo que el código permite: dice solo lo que hace hoy, y se
  cambia en el mismo commit que la regla.
- Sin nombres de personas ni rutas reales: `<usuario>`, `<ruta-del-repo>`.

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
  `_lanzar` (las acciones), en `_consultar` (consultas de solo lectura con una lista fija, como
  `Get-StartApps` o `tasklist`) y en `_correr` (git, winget, pip y npm, con un tiempo máximo). git
  siempre se llama aislado, con las opciones y el entorno de `repositorios.py`; pip y npm, con los de
  `paquetes.py`, y `python` siempre con `-I`.
- Las rutas de las acciones salen solo del usuario, de las carpetas conocidas (`carpetas.py`) o de
  la búsqueda (`buscar.py`); no hay listas de destinos guardados.
- Renombrar, mover y borrar solo en `archivos.py`, en las funciones que nunca sobrescriben
  (`mover`, `copiar_archivo`, `copiar_carpeta`) o que comprueban antes qué borran
  (`borrar_carpeta_vacia`, `borrar_lo_creado`); nunca `os.replace`, `shutil.move`,
  `shutil.rmtree` ni `os.remove`. Cada acción de archivos devuelve su inverso
  (`catalogo.Inverso`), que comprueba antes de aplicarse que todavía se puede.
- Toda ruta pasa por `politica.py`. Las confirmaciones se comprueban en código, no en el
  prompt; ninguna acción puede cambiar `config.toml` ni el perfil. Solo el usuario cambia el perfil,
  editando el archivo o con el comando `/perfil`. Lo único de `config.toml` que escribe un comando es
  la línea `perfil` (`/perfil … guardar`, `config.guardar_perfil`) y los valores de `[interfaz]`
  salvo `modo` (`/logo … guardar`, `config.guardar_interfaz`); los dos comprueban antes de escribir
  que no cambia nada más.
- Los comandos con «/» están en `comandos.py`: no llegan al modelo ni pasan por la puerta, así que
  ninguno puede hacer lo que hace una acción.
- Cómo se usa una acción va en su `nota`, que solo ve el modelo; la descripción la ve también el usuario
  en el Plan.
- El prompt completo (system + herramientas) no debe pasar de 2 300 tokens con el perfil `estandar`
  ni de 2 600 con `completo` o `admin`:
  `python -m voxdesk.eval --tamano-prompt` lo estima y una prueba lo comprueba.
- Las pruebas usan ejecutores simulados: ninguna abre nada de verdad, toca archivos fuera de
  sus carpetas temporales ni lee el `config.toml` real. Las carpetas conocidas
  (`SHGetKnownFolderPath`), el menú Inicio, `Get-StartApps`, los datos del equipo, git, la API de
  GitHub, winget, pip y npm también se simulan (`tests/conftest.py`).
- En la documentación, los motores se nombran por su proveedor (`compatible` o `sdk`), sin
  nombres de productos, salvo la opción gratuita probada en el inicio rápido; el modelo exacto de
  cada medición consta en el JSON de sus resultados y en `evals/comparacion_motores.md`.

## Commits

- Mensajes en español: un título corto y, si hace falta, un cuerpo que explique qué cambia y
  por qué.
- Sin firmas generadas por herramientas: sin `Co-Authored-By`, sin líneas de "generado con" y
  sin enlaces de sesión.
- Autor con el correo noreply de GitHub.
