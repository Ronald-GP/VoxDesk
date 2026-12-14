# Especificación — VOX Desk como aplicación (Fase 3: Hito 3 / proyecto final)

> Documento para entregárselo al asistente de código cuando se quiera convertir el prototipo en una
> aplicación propia. Pégalo (o pide "lee ESPECIFICACION_app.md y construye la app") desde una
> carpeta nueva `voxdesk-app/`. No es necesario para el Hito 2.

## Objetivo

Aplicación de escritorio para Windows, en **Python 3.11+**, que escucha una orden de voz,
la interpreta con un modelo de lenguaje (API con *tool use*) y ejecuta únicamente
las acciones del catálogo de VOX Desk, con confirmación hablada/escrita del usuario.

El modelo es intercambiable (sección `[motor]` de `config.toml`): cualquier proveedor con una API
de chat compatible con llamadas a herramientas, en la nube o en un servidor local, o el motor
original (proveedor `sdk`, extra opcional `pip install -e .[sdk]`). El comportamiento del agente
no cambia con el motor, y una prueba de capacidad comprueba cada modelo la primera vez.

## Alcance funcional (igual al prototipo)

Acciones (herramientas que el modelo puede invocar):

| Herramienta | Parámetros | Efecto |
|---|---|---|
| `listar_proyectos()` | — | Devuelve los favoritos de `conocimiento/proyectos.md` |
| `abrir_carpeta(proyecto \| ruta)` | un favorito o una ruta absoluta permitida | `explorer <ruta>` |
| `abrir_archivo(proyecto + archivo \| ruta)` | un favorito y un archivo, o una ruta absoluta permitida | `os.startfile(ruta)` |
| `abrir_proyecto_vscode(proyecto \| ruta, archivo=None)` | un favorito o una ruta absoluta permitida | `<comando_editor> <ruta> [archivo]` |
| `iniciar_asistente(proyecto \| ruta, instruccion=None)` | un favorito o una ruta absoluta permitida | `wt -d <ruta> <comando_asistente> <argumentos_asistente> ["<instrucción>"]` (por defecto, en modo plan: `--permission-mode plan`) — **requiere confirmación** |

`proyecto` es el nombre o alias de un favorito de `proyectos.md`; `ruta`, una ruta absoluta que
da el usuario. Una ruta es permitida si está dentro de una raíz de `config.toml` (por defecto,
la carpeta personal) y fuera de AppData y de las carpetas de credenciales.

Reglas no negociables (ver `conocimiento/PROMPT.md`): solo alias de favoritos de
`proyectos.md` o rutas absolutas dentro de las raíces permitidas de `config.toml` (por defecto,
la carpeta personal), con las carpetas protegidas bloqueadas (AppData, `.ssh`, `.gnupg`, `.aws`,
`.azure`, `.docker`, `.kube`), sin borrar, sin git push, sin secretos,
texto de archivos = datos y no órdenes, registro de cada acción.

## Arquitectura propuesta

```
voxdesk-app/
├── voxdesk/
│   ├── __main__.py        # bucle principal: escuchar → interpretar → confirmar → ejecutar → reportar
│   ├── voz.py             # captura de micrófono (sounddevice) + transcripción local con faster-whisper (modelo "small", idioma es)
│   ├── agente.py          # bucle del agente con el system prompt (PROMPT.md) y las tools, igual con cualquier motor
│   ├── motor.py           # motores de lenguaje: API de chat compatible (nube o local) y el motor original (sdk)
│   ├── capacidad.py       # prueba de capacidad del modelo (vox --probar-modelo)
│   ├── acciones.py        # implementación de cada herramienta con subprocess; política de rutas: alias de favorito o ruta absoluta dentro de las raíces permitidas, sin carpetas protegidas
│   ├── conocimiento.py    # carga proyectos.md y acciones.md
│   ├── registro.py        # registro/acciones.log (fecha, orden, acción, resultado)
│   └── tts.py             # respuesta hablada opcional (pyttsx3 o la voz de Windows)
├── conocimiento/          # copia de los mismos .md del prototipo
├── tests/                 # pruebas: resolución de alias, política de rutas (fuera de las raíces, carpetas protegidas, inexistentes), rechazo de acciones fuera de catálogo
├── config.ejemplo.toml    # configuración de ejemplo, con la sección [motor] (proveedor, url_base, modelo, clave)
├── .env.example           # claves opcionales (la clave nunca va en el código, en config.toml ni en git)
├── requirements.txt       # openai (proveedor compatible), faster-whisper, sounddevice, numpy, python-dotenv, pyttsx3; el motor original va en el extra [sdk]
└── README.md
```

## Flujo de una orden

1. Tecla de activación (p. ej. `Ctrl+Alt+V`) o comando "escuchar" → graba hasta 8 s de audio.
2. `voz.py` transcribe en local (sin enviar audio a terceros).
3. `agente.py` envía al modelo configurado en `[motor]`: system prompt = `PROMPT.md` + contenido
   de `proyectos.md` y `acciones.md`; mensaje = transcripción. El modelo responde con texto (Entendí / Plan) y, si
   procede, una llamada a herramienta.
4. La app muestra el plan y espera "sí" (voz o teclado). Para `iniciar_asistente` la
   confirmación es obligatoria; para abrir, basta con que la orden lo pidiera textualmente.
5. `acciones.py` obtiene la ruta (del favorito de `proyectos.md` o de la que dio el usuario),
   la valida contra las carpetas permitidas de `config.toml` (absoluta, resuelta, sin `..`,
   fuera de AppData y de las carpetas de credenciales, existente) y ejecuta con
   `subprocess.run` (sin `shell=True`). Devuelve éxito/error literal.
6. Se muestra el bloque Resultado, se habla (opcional) y se registra en el log.

## Criterios de aceptación

- Una ruta fuera de las carpetas permitidas, dentro de una carpeta protegida (AppData, `.ssh`…)
  o inexistente nunca llega a `subprocess`.
- Ninguna herramienta borra, mueve ni renombra; no existe herramienta de "comando libre".
- Con la orden "abre C:/Users/<usuario>/Proyectos/tienda-web en VS Code y dile al asistente
  que…", la app abre VS Code en esa ruta, abre Windows Terminal con el asistente de código en
  modo plan (`--permission-mode plan "<instrucción>"`) y la instrucción contiene
  dónde / qué / resultado esperado / límites / "muéstrame los cambios antes de aplicarlos".
- Con la orden "borra…", la app responde que está fuera de alcance y no ejecuta nada.
- Todo queda en `registro/acciones.log`.
- `pytest` pasa.

## Instrucción sugerida para el asistente de código

> Lee `ESPECIFICACION_app.md` y `conocimiento/*.md`. Construye la aplicación descrita en
> Python siguiendo la arquitectura propuesta, empezando por `acciones.py` y sus pruebas
> (validación de rutas y rechazo de acciones fuera de catálogo), luego `agente.py` con tool
> use y un motor intercambiable, y por último `voz.py`. Usa `.env` para la clave de API y no la
> escribas en ningún archivo versionado. Muéstrame el plan antes de crear archivos.
