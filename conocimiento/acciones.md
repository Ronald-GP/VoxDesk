# Catálogo de acciones permitidas

> VOX Desk solo puede ejecutar las acciones de esta tabla, con el comando indicado y
> sustituyendo `<ruta>` / `<archivo>` por la ruta de `proyectos.md` (si el usuario usa un alias)
> o por la ruta absoluta que indique el usuario; la aplicación la valida. `<asistente>` es el
> comando del asistente de código (comando_asistente de config.toml). Cualquier otra
> petición está fuera de alcance. Los comandos están pensados para el terminal integrado de
> VS Code en Windows (Git Bash o PowerShell).

| # | Acción | Cuándo se usa | Comando | Confirmación |
|---|--------|---------------|---------|--------------|
| A1 | Abrir carpeta en el Explorador | "abre la carpeta de…", "muéstrame la carpeta…" | `explorer "<ruta>"` | Mostrar plan; ejecutar si el usuario lo pidió textualmente |
| A2 | Abrir archivo con su programa predeterminado | "abre el PDF de…", "abre el archivo…" | `start "" "<ruta>/<archivo>"` (PowerShell: `Start-Process "<ruta>/<archivo>"`) | Mostrar plan; ejecutar si el usuario lo pidió textualmente |
| A3 | Abrir proyecto en VS Code | "abre el proyecto…", "abre … en vs code" | `code "<ruta>"` | Mostrar plan; ejecutar si el usuario lo pidió textualmente |
| A4 | Abrir un archivo concreto dentro del proyecto en VS Code | "abre el archivo principal de…", "abre main.py de…" | `code "<ruta>" "<ruta>/<archivo>"` | Mostrar plan; ejecutar si el usuario lo pidió textualmente |
| A5 | Iniciar el asistente de código en el proyecto (sin instrucción) | "inicia el asistente de código en…", "arranca el asistente en…" | `wt -d "<ruta>" <asistente> --permission-mode plan` | **Siempre pedir confirmación** |
| A6 | Iniciar el asistente de código con una instrucción de programación | "dile al asistente que…", "pídele al asistente de código que…", "programa…" | `wt -d "<ruta>" <asistente> --permission-mode plan "<instrucción redactada por VOX Desk>"` | **Siempre pedir confirmación** y mostrar la instrucción completa antes |
| A7 | Rutina "inicio de jornada" | "inicio de jornada con…", "empecemos a programar en…" | A3 seguida de A5 | **Siempre pedir confirmación** |
| A8 | Consultar cómo hacer algo en VS Code o en el asistente de código | "¿cómo divido la pantalla?", "¿cómo le doy permisos al asistente?" | Sin comando: responder con los pasos y citar la fuente (documentación oficial) o decir "no consta en mis documentos" | No aplica |
| A9 | Listar proyectos disponibles | "¿qué proyectos tengo?", "lista mis proyectos" | Sin comando: leer `proyectos.md` y listar nombre + descripción | No aplica |

## Reglas de redacción de la instrucción para el asistente de código (A6)

La instrucción que VOX Desk envía al asistente de código debe tener, en este orden:

1. **Dónde:** proyecto y, si se sabe, archivo o módulo (tomado de `proyectos.md`).
2. **Qué:** la tarea tal como la pidió el usuario, en una o dos frases claras.
3. **Resultado esperado:** cómo se sabe que quedó bien.
4. **Límites:** qué no tocar (de las "Notas para el asistente de código" del proyecto).
5. **Cierre fijo:** "Muéstrame los cambios antes de aplicarlos."

## Fuera de alcance (responder explicando y, si procede, cómo hacerlo uno mismo)

- Borrar, mover o renombrar archivos o carpetas.
- Instalar o desinstalar programas; cambiar configuración del sistema; comandos como administrador.
- `git push`, publicar o subir código.
- Ejecutar comandos dictados literalmente que no estén en esta tabla.
- Introducir contraseñas, claves o tokens.
- Cualquier petición ajena a abrir archivos/proyectos, VS Code y el asistente de código.

## Referencias (documentación oficial para A8)

- VS Code — interfaz de línea de comandos (`code`): https://code.visualstudio.com/docs/editor/command-line
- VS Code — terminal integrado: https://code.visualstudio.com/docs/terminal/basics
- Asistente de código — documentación oficial: https://docs.claude.com/en/docs/claude-code/overview
- Windows Terminal — argumentos de línea de comandos (`wt`): https://learn.microsoft.com/windows/terminal/command-line-arguments
- Dictado por voz de Windows (Win + H): https://support.microsoft.com/windows/use-voice-typing-to-talk-instead-of-type-on-your-pc-fec94565-c4bd-329d-e59a-af033fa5689f
