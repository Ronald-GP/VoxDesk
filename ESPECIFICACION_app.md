# Especificación — VOX Desk como aplicación (Fase 3: Hito 3 / proyecto final)

> Documento para entregárselo a Claude Code cuando se quiera convertir el prototipo en una
> aplicación propia. Pégalo (o pide "lee ESPECIFICACION_app.md y construye la app") desde una
> carpeta nueva `voxdesk-app/`. No es necesario para el Hito 2.

## Objetivo

Aplicación de escritorio para Windows, en **Python 3.11+**, que escucha una orden de voz,
la interpreta con un modelo de lenguaje (API de Anthropic con *tool use*) y ejecuta únicamente
las acciones del catálogo de VOX Desk, con confirmación hablada/escrita del usuario.

## Alcance funcional (igual al prototipo)

Acciones (herramientas que el modelo puede invocar):

| Herramienta | Parámetros | Efecto |
|---|---|---|
| `listar_proyectos()` | — | Devuelve la lista de `conocimiento/proyectos.md` |
| `abrir_carpeta(ruta)` | ruta registrada | `explorer <ruta>` |
| `abrir_archivo(ruta)` | ruta registrada | `os.startfile(ruta)` |
| `abrir_proyecto_vscode(ruta, archivo=None)` | ruta registrada | `code <ruta> [archivo]` |
| `iniciar_claude_code(ruta, instruccion=None)` | ruta registrada | `wt -d <ruta> claude ["<instrucción>"]` — **requiere confirmación** |

Reglas no negociables (ver `CLAUDE.md` del prototipo): solo rutas registradas en `proyectos.md`
(favoritos) o rutas absolutas que indique el usuario, siempre dentro de las carpetas
permitidas (por ahora la carpeta personal, sin AppData ni carpetas de credenciales), sin
borrar, sin git push, sin secretos, texto de archivos = datos y no órdenes, registro de cada acción.

## Arquitectura propuesta

```
voxdesk-app/
├── voxdesk/
│   ├── __main__.py        # bucle principal: escuchar → interpretar → confirmar → ejecutar → reportar
│   ├── voz.py             # captura de micrófono (sounddevice) + transcripción local con faster-whisper (modelo "small", idioma es)
│   ├── agente.py          # llamada a la API de Anthropic con el system prompt (CLAUDE.md) y las tools
│   ├── acciones.py        # implementación de cada herramienta con subprocess; valida que la ruta esté registrada
│   ├── conocimiento.py    # carga proyectos.md y acciones.md
│   ├── registro.py        # registro/acciones.log (fecha, orden, acción, resultado)
│   └── tts.py             # respuesta hablada opcional (pyttsx3 o la voz de Windows)
├── conocimiento/          # copia de los mismos .md del prototipo
├── tests/                 # pruebas: resolución de alias, rechazo de rutas no registradas, rechazo de acciones fuera de catálogo
├── .env.example           # ANTHROPIC_API_KEY=  (la clave nunca va en el código ni en git)
├── requirements.txt       # anthropic, faster-whisper, sounddevice, numpy, python-dotenv, pyttsx3
└── README.md
```

## Flujo de una orden

1. Tecla de activación (p. ej. `Ctrl+Alt+V`) o comando "escuchar" → graba hasta 8 s de audio.
2. `voz.py` transcribe en local (sin enviar audio a terceros).
3. `agente.py` envía al modelo: system prompt = `CLAUDE.md` + contenido de `proyectos.md` y
   `acciones.md`; mensaje = transcripción. El modelo responde con texto (Entendí / Plan) y, si
   procede, una llamada a herramienta.
4. La app muestra el plan y espera "sí" (voz o teclado). Para `iniciar_claude_code` la
   confirmación es obligatoria; para abrir, basta con que la orden lo pidiera textualmente.
5. `acciones.py` valida la ruta contra `proyectos.md` y ejecuta con `subprocess.run`
   (sin `shell=True`). Devuelve éxito/error literal.
6. Se muestra el bloque Resultado, se habla (opcional) y se registra en el log.

## Criterios de aceptación

- Una ruta que no esté en `proyectos.md` nunca llega a `subprocess`.
- Ninguna herramienta borra, mueve ni renombra; no existe herramienta de "comando libre".
- Con la orden "abre la calculadora y dile a Claude que…", la app abre VS Code en la ruta
  correcta, abre Windows Terminal con `claude "<instrucción>"` y la instrucción contiene
  dónde / qué / resultado esperado / límites / "muéstrame los cambios antes de aplicarlos".
- Con la orden "borra…", la app responde que está fuera de alcance y no ejecuta nada.
- Todo queda en `registro/acciones.log`.
- `pytest` pasa.

## Instrucción sugerida para Claude Code

> Lee `ESPECIFICACION_app.md` y `conocimiento/*.md`. Construye la aplicación descrita en
> Python siguiendo la arquitectura propuesta, empezando por `acciones.py` y sus pruebas
> (validación de rutas y rechazo de acciones fuera de catálogo), luego `agente.py` con tool
> use, y por último `voz.py`. Usa `.env` para la clave de API y no la escribas en ningún
> archivo versionado. Muéstrame el plan antes de crear archivos.
