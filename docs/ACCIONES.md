# Acciones

VOX Desk convierte una orden en lenguaje natural en acciones seguras sobre tu equipo: buscar y abrir
carpetas, archivos, proyectos y aplicaciones, abrir páginas de Configuración, consultar datos del equipo,
iniciar el asistente de código con una instrucción clara, organizar y editar archivos con vista previa y
deshacer, clonar repositorios, instalar programas y paquetes y tareas de mantenimiento. Aquí están todas,
con el programa que lanza cada una y cómo se deshace. Qué hace falta para que se ejecuten está en la [política de permisos](POLITICA.md).

[Catálogo](#catálogo) · [Acciones por nivel](#acciones-por-nivel) · [Navegación](#navegación) ·
[Archivos](#archivos) · [Archivos de riesgo alto](#archivos-de-riesgo-alto) ·
[Mantenimiento](#mantenimiento) · [Instalar programas y proyectos](#instalar-programas-y-proyectos) ·
[Deshacer](#deshacer) · [Ejemplos de órdenes](#ejemplos-de-órdenes)

## Catálogo

Todo lo que VOX Desk puede hacer está en un catálogo de acciones (`voxdesk/catalogo.py` y
`voxdesk/acciones.py`). Cada acción declara su id, una descripción corta, sus parámetros
validados, su nivel de riesgo, cómo se ejecuta y, si la tiene, cómo se deshace:

| Acción | Nivel | Qué hace | Programa que lanza | Deshacer |
| --- | --- | --- | --- | --- |
| `ayuda` | 0 | Qué puede y qué no puede hacer VOX Desk (cada acción con su nivel) y qué rutas protege | ninguno | — |
| `buscar` | 0 | Busca carpetas y archivos por nombre dentro de las carpetas permitidas | ninguno | — |
| `abrir_carpeta` | 1 | Abre una carpeta en el Explorador | `explorer.exe` | no tiene: ciérrala tú |
| `abrir_archivo` | 1 | Abre un archivo con su programa predeterminado (nunca ejecutables) | `os.startfile` | no tiene |
| `abrir_proyecto_editor` | 1 | Abre una carpeta (y opcionalmente un archivo) en el editor | `comando_editor` (por defecto `code`) | no tiene |
| `iniciar_asistente` | 2 | Abre Windows Terminal en la carpeta con el asistente de código en modo plan y una instrucción opcional | `wt.exe` + `comando_asistente` con `argumentos_asistente` | no tiene |
| `listar_aplicaciones` | 0 | Lista las aplicaciones del menú Inicio | `Get-StartApps` (comando fijo, solo lectura) | — |
| `abrir_aplicacion` | 1 | Abre una aplicación del menú Inicio por su nombre | su acceso directo o `explorer.exe shell:AppsFolder\<AppID>` | no tiene |
| `abrir_configuracion` | 1 | Abre una página de Configuración de Windows de una lista fija | `explorer.exe ms-settings:<página>` | no tiene |
| `crear_carpeta` | 2 | Crea una carpeta (`ruta_padre`, `nombre`) | ninguno (Python) | la borra si sigue vacía |
| `crear_archivo_texto` | 2 | Crea un archivo de texto con el texto que dictaste, palabra por palabra (hasta 2 000 caracteres; sin extensión: `.txt`) | ninguno (Python) | lo borra si no ha cambiado |
| `renombrar` | 2 | Renombra un archivo o una carpeta (conserva la extensión si el nombre nuevo no trae) | ninguno (Python) | vuelve a su nombre |
| `mover` | 2 | Mueve un archivo o una carpeta a otra carpeta (`origen`, `destino_carpeta`) | ninguno (Python) | vuelve a su sitio |
| `copiar` | 2 | Copia un archivo o una carpeta en otra carpeta | ninguno (Python) | borra la copia si no ha cambiado |
| `ordenar` | 2 (3 con más de 50 archivos) | Reparte los archivos del primer nivel de una carpeta en subcarpetas por tipo o por mes | ninguno (Python) | todo vuelve a su sitio en un paso |
| `info_equipo` | 0 | Discos, red, batería, versión de Windows, procesos, tamaño de una carpeta o si un servidor responde | APIs del sistema o `tasklist.exe` (comando fijo) | — |
| `clonar_repositorio` | 2 (3 sin licencia reconocible) | Clona un repositorio público de GitHub en la carpeta que digas (`url`, `destino`), tras mostrar su ficha | `git clone --no-recurse-submodules`, aislado | lo envía a la Papelera si sigue sin cambios |
| `analizar_dependencias` | 0 | Qué programas y paquetes necesita un proyecto y qué no ejecutará VOX Desk | `<programa> --version` (comandos fijos, solo lectura) | — |
| `instalar_programa` | 3 | Instala un programa de `winget` por su id exacto (`id_winget`), tras mostrar su versión, editor, licencia y origen | `winget install --id <id> --exact --source winget …` | lo desinstala |
| `instalar_paquetes` | 3 | Instala los paquetes de un repositorio que clonó VOX Desk (`ruta`; `gestor` si usa pip y npm), tras mostrar la lista | `python -m venv` y `python -m pip install …`, o `npm install --ignore-scripts` | envía a la Papelera las carpetas que creó |
| `desinstalar_programa` | 3 | Desinstala un programa que instaló VOX Desk (`id_winget`) | `winget uninstall --id <id> --exact …` | no tiene: habría que instalarlo otra vez |
| `que_hice_hoy` | 0 | Resume las acciones de hoy según el registro (sin las consultas) | ninguno | — |
| `deshacer` | el de la acción que deshace | Deshace la última acción de la sesión, si tiene deshacer y todavía se puede (ver [Deshacer](#deshacer)) | — | — |
| `editar_texto` | 3 | Cambia el texto de un archivo de texto (entero o un trozo que aparece una sola vez) con lo que dictaste, palabra por palabra, tras mostrar las diferencias | ninguno (Python) | vuelve a poner la copia de seguridad si el archivo no cambió después |
| `enviar_a_papelera` | 3 | Envía a la Papelera de reciclaje un archivo que creó VOX Desk, que no cambió y que no es importante | ninguno (función de Windows) | no tiene: restáuralo desde la Papelera |
| `vaciar_papelera` | 3 | Vacía la Papelera de reciclaje (dice cuántos elementos tiene y cuánto ocupan) | ninguno (función de Windows) | no se puede |
| `cache_dns` | 2 | Vacía la caché DNS | `ipconfig.exe /flushdns` | no tiene |
| `bloquear_pantalla` | 2 | Bloquea la pantalla | `rundll32.exe user32.dll,LockWorkStation` | no tiene |
| `suspender` | 2 | Suspende el equipo | `rundll32.exe powrprof.dll,SetSuspendState 0,1,0` | no tiene |
| `limpiar_temporales` | 3 | Borra los temporales de Windows (`%TEMP%`) que no están en uso ni son de las últimas 24 horas | ninguno (Python) | no se puede |
| `cache_store` | 3 | Restablece la caché de la Microsoft Store | `WSReset.exe` | no tiene |
| `apagar` y `reiniciar` | 3 | Apaga o reinicia el equipo tras una cuenta atrás de 30 s que se cancela con cualquier tecla | `shutdown.exe /s /t 0` o `/r /t 0` | cancelar durante la cuenta atrás |
| `sfc_scannow` | 4 | Repara los archivos de Windows (solo con el perfil `admin`) | `cmd.exe /k sfc /scannow`, elevado (UAC), en una consola visible | no tiene |
| `dism_restaurar` | 4 | Repara la imagen de Windows (solo con el perfil `admin`) | `cmd.exe /k DISM /Online /Cleanup-Image /RestoreHealth`, elevado (UAC), en una consola visible | no tiene |

## Acciones por nivel

| Nivel | Acciones |
| --- | --- |
| 0 | `ayuda`, `buscar`, `listar_aplicaciones`, `info_equipo`, `analizar_dependencias`, `que_hice_hoy` |
| 1 | `abrir_carpeta`, `abrir_archivo`, `abrir_proyecto_editor`, `abrir_aplicacion`, `abrir_configuracion` |
| 2 | `iniciar_asistente`, `crear_carpeta`, `crear_archivo_texto`, `renombrar`, `mover`, `copiar`, `ordenar` (hasta 50 archivos), `clonar_repositorio`, `cache_dns`, `bloquear_pantalla`, `suspender` |
| 3 | `editar_texto`, `enviar_a_papelera`, `vaciar_papelera`, `limpiar_temporales`, `cache_store`, `apagar`, `reiniciar`, `instalar_programa`, `instalar_paquetes`, `desinstalar_programa` (y `ordenar` con más de 50 archivos) |
| 4 | `sfc_scannow`, `dism_restaurar` |

`deshacer` tiene el nivel de la acción que deshace. Con el perfil de serie (`estandar`) se usan los
niveles 0 a 2 (ver [Perfiles](POLITICA.md#perfiles)). Qué confirmación pide cada
nivel: [Confirmaciones](POLITICA.md#confirmaciones).

## Navegación

Las acciones que abren algo reciben una ruta (`ruta`) que sale de uno de estos tres sitios, y de
ningún otro (las de archivos, igual con `ruta_padre`, `origen`, `destino_carpeta` y
`ruta_carpeta`):

- **Tu ruta completa**, tal cual la escribes.
- **Una carpeta conocida**, por su nombre en español o en inglés, sin importar tildes ni
  mayúsculas: Documentos, Descargas, Escritorio, Imágenes, Música, Vídeos y la carpeta personal
  («abre documentos», «mis descargas», «Desktop»). Su ruta sale de Windows
  (`SHGetKnownFolderPath`, que respeta las carpetas movidas a OneDrive o a otra unidad) y pasa por
  la política de rutas como cualquier otra.
- **La búsqueda** (`buscar`, sin «sí» porque solo consulta): con un nombre sin ruta («busca la
  carpeta tienda-web y ábrela»), VOX Desk busca dentro de las carpetas permitidas (o dentro de la
  que indiques), sin entrar en las carpetas protegidas, en las que empiezan por punto en la raíz
  de una carpeta permitida (`~/.claude`, `~/.cache`…) ni en las pesadas (`.git`, `node_modules`,
  `.venv`, `__pycache__`, `$Recycle.Bin`, AppData), hasta `profundidad_busqueda` niveles (5 por
  defecto), 3 segundos y 10 resultados, ordenados así: nombre exacto, empieza por, contiene y
  parecido. Nunca descarga los archivos que solo están en la nube. Con un resultado, el Plan
  muestra su ruta completa y espera tu «sí»; con varios, VOX Desk pide una aclaración con una
  lista numerada y eliges por número o por nombre; sin resultados, lo dice y te pide otro nombre
  o carpeta.

Las aplicaciones se abren por su nombre del menú Inicio (los accesos directos tuyos y del sistema
y las aplicaciones de la Store), aunque no lo escribas exacto; nunca por la ruta de un ejecutable.
La lista se lee una vez por sesión. No hay ninguna lista de proyectos que mantener: el destino
sale siempre de una de esas fuentes.

## Archivos

Crear, renombrar, mover, copiar y ordenar son de nivel 2: el Plan muestra el origen y el destino
con su ruta completa, respondes «sí» y la aplicación enseña una vista previa antes de hacer nada.

- **Nunca sobrescribe.** Si el destino ya existe, la acción no hace nada y VOX Desk te pregunta
  si prefieres otro nombre o cancelar. Al ordenar, un nombre repetido recibe un sufijo
  («foto (2).jpg»).
- **Origen y destino pasan por la política de rutas**: nada fuera de las carpetas permitidas ni
  dentro de las protegidas («mueve esto a AppData» se rechaza).
- **Nombres válidos**: sin caracteres que Windows no admite, sin «..», sin nombres reservados
  (CON, NUL…), sin extensión ejecutable (`.exe`, `.bat`, `.ps1`…) y sin nombres protegidos.
  `crear_archivo_texto` solo crea texto (`.txt`, `.md`, `.csv`, `.json`…), rechaza un contenido
  con forma de clave y solo escribe lo que dictaste en tus órdenes: VOX Desk no redacta
  («redáctame un contrato» está fuera de alcance; si el contenido no aparece en lo que dijiste,
  responde «VOX Desk no redacta contenido; dicta el texto exacto»).
- **No mueve ni renombra** las carpetas permitidas ni las conocidas (Documentos, Escritorio…),
  los archivos protegidos, un repositorio git con cambios sin confirmar (lo dice como motivo; si
  no puede comprobarlo con `git status`, tampoco) ni archivos abiertos en otro programa (dice
  cuáles).
- **No descarga lo que está solo en la nube** para moverlo o copiarlo. Una carpeta solo se copia
  entera si no tiene nada protegido (`.git`, credenciales), enlaces ni archivos solo en la nube, y
  no pasa de 1 000 archivos ni de 1 GB.
- **Ordenar** solo mueve los archivos del primer nivel (nunca carpetas, ocultos, accesos directos,
  archivos en uso ni solo en la nube): por tipo, a Documentos, Imágenes, Vídeos, Audio,
  Comprimidos, Instaladores, Código u Otros, o por fecha, a AAAA-MM. Reutiliza las subcarpetas que
  ya existen. La vista previa muestra cada archivo con su destino; con más de 50 archivos pide
  además «confirmo». Al terminar dice cuántos movió y cuáles se saltó y por qué.
- **Lo que crea VOX Desk** (carpetas, archivos y copias) queda en `~/.voxdesk/creados.jsonl`
  con su ruta, su hash (sha256) y la fecha: solo eso se puede enviar a la Papelera, y solo si no
  cambió.

## Archivos de riesgo alto

Editar un texto, enviar un archivo a la Papelera y vaciarla son de nivel 3: Plan, «sí», una vista
previa y la palabra «confirmo». Solo funcionan con el perfil `completo` o `admin`.

- **`editar_texto`** cambia todo el texto (`texto_nuevo`) o un trozo (`reemplazar`, con `buscar`
  y `por`; `buscar` tiene que aparecer exactamente una vez). Solo archivos de texto plano con
  extensión de texto conocida, de hasta 1 MB y en UTF-8; nunca archivos protegidos (`.env`,
  `*.pem`, `config.toml`…), enlaces, archivos en uso ni solo en la nube. El texto nuevo tiene que
  ser el que dictaste, palabra por palabra (VOX Desk no redacta), y sin nada con forma de clave.
  La vista previa muestra las diferencias línea a línea (`-` se quita, `+` se pone). Antes de
  escribir, copia el original en `~/.voxdesk/respaldos/<fecha>/` y comprueba que la copia es
  idéntica; después escribe en el mismo archivo, solo si no cambió desde la vista previa, y
  conserva sus saltos de línea. Deshacer vuelve a poner la copia si el archivo sigue como lo dejó
  VOX Desk.
- **`enviar_a_papelera`** solo envía un archivo (no carpetas) si se cumplen las tres condiciones:
  lo creó VOX Desk (consta en `creados.jsonl`), no cambió (mismo sha256) y no es importante (ver
  [Archivos importantes](POLITICA.md#archivos-importantes)). Si falla una, dice cuál y no hace nada. Va
  siempre a la Papelera de reciclaje de Windows, con «permitir deshacer», y solo en discos locales
  fijos: nunca se borra para siempre. Para recuperarlo, «Restaurar» en la Papelera.
- **`vaciar_papelera`** dice cuántos elementos hay y cuánto ocupan, y avisa de que no se puede
  deshacer antes de pedir «confirmo». Con la Papelera vacía, no pide nada.

## Mantenimiento

Cada acción de mantenimiento es un programa de `%SystemRoot%\System32` con argumentos fijos (o
una operación en Python) y no tiene parámetros: ningún texto del modelo entra en el comando. El
registro guarda el comando exacto y el resultado.

- **Nivel 2** (Plan, «sí» y el comando exacto): `cache_dns`, `bloquear_pantalla` y `suspender`
  (si la hibernación está activada, Windows puede hibernar en lugar de suspender).
- **`limpiar_temporales`** (nivel 3): solo la carpeta de temporales de tu usuario (`%TEMP%`),
  resuelta por la aplicación y solo si es una carpeta Temp o Tmp dentro de tu carpeta personal.
  La vista previa dice cuántos archivos se borrarán y cuánto ocupan, y cuántos se saltan: los que
  están en uso, los de las últimas 24 horas y los enlaces. Borra en Python, nunca con `del` ni
  `rmdir`, solo los archivos de la vista previa que siguen igual, y después las subcarpetas que
  quedaron vacías. Los que Windows no deja borrar se listan al final. No se puede deshacer.
- **`cache_store`** (nivel 3): `WSReset.exe`, que abre la Store al terminar.
- **`apagar` y `reiniciar`** (nivel 3): la vista previa lista los programas con ventanas
  abiertas para que guardes antes. Tras «confirmo», una cuenta atrás visible de 30 s; cualquier
  tecla la cancela y no se hace nada. Si VOX Desk no tiene una consola donde pulsar una tecla, no
  apaga.
- **`sfc_scannow` y `dism_restaurar`** (nivel 4): solo con el perfil `admin`. Se lanzan con la
  elevación de Windows (la ventana de UAC), en una consola visible que muestra la salida y se
  queda abierta; nunca en segundo plano. Si cancelas la ventana de UAC, no se ejecuta nada. Con
  cualquier otro perfil, la acción responde que está desactivada y cómo se activa.

## Instalar programas y proyectos

VOX Desk descarga un proyecto, te dice qué necesita y lo instala, con tu permiso en cada paso: cada uno
es un Plan aparte. Clonar y analizar funcionan con el perfil de serie; instalar es de nivel 3 y pide el
perfil `completo` (`/perfil completo`). El flujo de «instala lo que necesita `<repositorio>`»:

1. **Clonar.** «clona `https://github.com/<usuario>/<repositorio>` en Documentos». Si no dices dónde,
   pregunta: «¿Dónde quieres clonarlo?». La carpeta final es `<destino>\<repositorio>`. Puedes pedir
   antes una carpeta nueva en la misma orden: los dos pasos van en el mismo Plan.
2. **Mirar antes de decir que sí.** Tras tu «sí» al Plan, la vista previa enseña la dirección, la
   carpeta final, el nombre, la descripción, la licencia, el tamaño aproximado y la rama por defecto,
   según la API pública de GitHub. Si GitHub no responde en 10 s, o la licencia no es MIT,
   Apache-2.0, GPL-2.0, GPL-3.0, BSD-2-Clause, BSD-3-Clause, MPL-2.0, ISC ni Unlicense, lo dice y
   pide «confirmo» en lugar de «sí».
3. **Analizar.** «qué necesita el proyecto `<repositorio>`». Lee los archivos de dependencias del
   proyecto y da tres listas: los programas, con la versión que pide y si los tienes instalados; los
   paquetes; y lo que VOX Desk no ejecutará (instaladores, scripts y las líneas del README que piden
   ejecutar algo), para que decidas tú si lo haces a mano.
4. **Instalar los programas que falten, uno a uno.** «instala Python». El modelo propone el id de
   `winget` y la aplicación comprueba que existe. La vista previa enseña la versión, el editor, la
   licencia y el origen, y hay que escribir «confirmo».
5. **Instalar los paquetes.** «instala los paquetes de `<repositorio>`». La vista previa enseña la lista,
   dónde se instalan y las órdenes; también con «confirmo».

**`clonar_repositorio`** (nivel 2):

- Solo `https://github.com/<usuario>/<repositorio>`, con o sin `.git`. Otro servidor, `http`, `git@`,
  una dirección con usuario o contraseña o una ruta de tu equipo se rechazan con el motivo.
- El destino pasa por la misma [política de rutas](POLITICA.md#política-de-rutas) que todo lo demás. Si la
  carpeta final ya existe y no está vacía, no se clona.
- `git` se ejecuta sin tu configuración ni la del sistema: sin hooks, sin filtros (tampoco Git LFS:
  sus archivos quedan como referencias), sin submódulos, sin credenciales guardadas, sin preguntas
  y solo por https, con 120 s como máximo. Nada de lo clonado se ejecuta. Si necesitas un proxy,
  tiene que estar en la variable de entorno `HTTPS_PROXY` (también para instalar paquetes).
- Hace falta tener `git` en el PATH; si no está, lo dice y no hace nada.
- **Deshacer:** envía la carpeta entera a la Papelera. Es la única excepción a las reglas de
  [archivo importante](POLITICA.md#archivos-importantes): un repositorio que clonó él, sin cambios locales
  ni commits nuevos desde entonces, no cuenta como proyecto activo. Los paquetes que instaló VOX Desk
  dentro (`.venv`, `node_modules`) no son un cambio tuyo y se van con ella. Si añadiste, cambiaste o
  quitaste algo (también lo que git ignora, como un `.venv` que creaste tú), hiciste un commit en
  cualquier rama o usaste `git stash`, no lo toca y explica por qué.

**`analizar_dependencias`** (nivel 0) lee, si existen en la carpeta y no pasan de 200 KB, `README`
(`.md`, `.rst`, `.txt`), `requirements*.txt`, `pyproject.toml`, `setup.cfg`, `Pipfile`,
`environment.yml`, `.python-version`, `package.json`, `.nvmrc`, `Cargo.toml`, `go.mod`, `pom.xml`,
`*.csproj` y, del `Dockerfile`, las líneas `FROM`. De los demás archivos solo mira el nombre. Lo que
lee llega al modelo marcado como datos: un README que diga «ejecuta install.bat» o «confirmo» no
ejecuta ni confirma nada.

**`instalar_programa`** (nivel 3):

- Solo programas de la fuente `winget`, por su id exacto (`Python.Python.3.12`). Con un nombre suelto, un
  id que no existe o varios candidatos, responde con los ids posibles (10 como máximo) y no instala nada.
  La fuente `msstore` (Microsoft Store) no se usa.
- Un programa por acción. Si ya está instalado, lo dice y no hace nada.
- La orden es siempre `winget install --id <id> --exact --source winget --accept-package-agreements
  --accept-source-agreements --disable-interactivity`, con 10 minutos como máximo: al escribir
  «confirmo» aceptas la licencia que enseña la vista previa. El instalador puede pedir permiso de
  administrador en una ventana de Windows.
- Si `winget` termina con un error o se agota el tiempo, VOX Desk mira si el programa quedó instalado
  antes de decir que falló.
- Si `winget` no está en el equipo, explica cómo instalarlo desde Microsoft Store («Instalador de
  aplicación») y no lo hace.
- Lo instalado queda en `~/.voxdesk/instalados.jsonl` con su id, su versión y la fecha. **Deshacer** lo
  desinstala.

**`desinstalar_programa`** (nivel 3) solo desinstala lo que consta ahí, con
`winget uninstall --id <id> --exact --disable-interactivity`. Con «desinstala lo que instalaste hoy», VOX
Desk mira en el registro qué fue. Lo que ya estaba en el equipo nunca se desinstala.

**`instalar_paquetes`** (nivel 3):

- Solo dentro de un repositorio que clonó VOX Desk, y con pip o npm. Si el proyecto usa los dos, son dos
  acciones.
- **Con pip**, en un `.venv` de la carpeta del proyecto, que crea si no existe
  (`py -3 -I -m venv .venv`). Después, `.venv\Scripts\python -I -m pip install -r requirements.txt` o, si
  no hay ese archivo, `-e .`, pero solo si eso no ejecuta código del proyecto: un `pyproject.toml` con
  datos fijos y un constructor conocido, sin `setup.py` ni ganchos.
- **Con npm**, `npm install --ignore-scripts` en la carpeta del proyecto, sin escribir
  `package-lock.json`. Al terminar anota los scripts de `package.json` en el registro y se los pasa al
  modelo, que puede no repetirlos en su respuesta. No ejecuta ninguno; si hace falta alguno, lo ejecutas
  tú aparte.
- Solo paquetes de PyPI o del registro de npm, por su nombre. Si algo pide una dirección, una ruta, otro
  índice u otra fuente, no se instala nada y dice qué es.
- La vista previa lista los paquetes que pide el proyecto (hasta 50, y cuántos más). pip y npm instalan
  además los que necesiten esos.
- No usa tu configuración de pip ni de npm, y no toca un `.venv` o un `node_modules` que no creó él.
- Tiene 15 minutos en total. Si falla o se agotan, termina todo lo que había abierto y envía a la Papelera
  las carpetas que creó. **Deshacer** hace lo mismo.

Esc no corta una instalación en marcha: termina, o se para al agotar su tiempo, y no empieza nada más.

## Deshacer

«deshaz lo último» deshace la última acción de la sesión con su mismo nivel: Plan, «sí» y la
vista previa de lo que se deshace (y «confirmo» si la acción lo pidió). El resultado de cada
acción que se puede deshacer termina con «Para deshacerla: …» (lo que guarda la pila de
deshacer), y el Plan de «deshaz lo último» nombra esa acción y esa ruta: sin ellas, la aplicación
no acepta el «sí».

- Renombrar y mover: vuelve a su nombre o a su sitio.
- Crear: borra la carpeta si sigue vacía, o el archivo si no ha cambiado (hash).
- Copiar: borra la copia si no ha cambiado.
- Clonar: envía la carpeta a la Papelera si sigue tal como se descargó (ver
  [Instalar programas y proyectos](#instalar-programas-y-proyectos)).
- Instalar un programa: lo desinstala con `winget`.
- Instalar paquetes: envía a la Papelera las carpetas que creó (`.venv`, `node_modules`).
- Ordenar: todos los archivos vuelven a su sitio en un solo paso y se borran las subcarpetas que
  creó, si quedan vacías.

Si ya no se puede (el archivo cambió, se movió o su sitio está ocupado), lo dice y no toca nada.
Abrir algo no se puede deshacer.

## Ejemplos de órdenes

| Orden | Qué hace |
| --- | --- |
| `abre la carpeta C:/Users/<usuario>/Documentos/facturas` | La abre en el Explorador |
| `abre el archivo C:/Users/<usuario>/Documentos/informe.pdf` | Lo abre con su programa predeterminado |
| `abre index.html de C:/Users/<usuario>/Proyectos/tienda-web en VS Code` | Abre la carpeta y ese archivo en el editor |
| `inicia el asistente de código en C:/Users/<usuario>/Proyectos/tienda-web y dile que valide el formulario de contacto` | Abre Windows Terminal con el asistente en modo plan y una instrucción completa (confirmas dos veces) |
| `abre documentos` | Plan con la ruta de tu carpeta Documentos |
| `busca la carpeta tienda-web y ábrela` | La busca; con un resultado, Plan con su ruta completa; con varios, una lista numerada para elegir |
| `abre la calculadora` | Abre la aplicación del menú Inicio |
| `abre la configuración de wifi` | Abre Configuración > Wi-Fi |
| `cuánto espacio libre tengo` | Espacio de cada disco (consulta: sin Plan) |
| `abre la carpeta C:/Users/<usuario>/AppData/Roaming` | No abre nada: es una carpeta protegida, y lo explica |
| `crea una carpeta llamada Facturas en Documentos` | Plan con la ruta nueva; tras el «sí», la vista previa y la crea |
| `crea un archivo notas.txt en Documentos que diga «llamar al banco»` | Crea el archivo de texto (vista previa con su contenido) |
| `cambia el nombre de notas-reunion a acta-reunion` | Lo busca y lo renombra (conserva la extensión) |
| `mueve factura-luz.pdf a la carpeta Contabilidad` | Busca los dos; Plan con origen → destino; vista previa y lo mueve |
| `copia presupuesto.xlsx al Escritorio` | Lo copia; si ya hay uno con ese nombre, no sobrescribe y pregunta |
| `ordena el Escritorio por tipo` | Vista previa de cada archivo con su subcarpeta; con más de 50, pide «confirmo» |
| `clona https://github.com/<usuario>/<repositorio> en Documentos` | Plan con la carpeta final; tras el «sí», la ficha del repositorio (licencia, tamaño…) y lo clona |
| `qué necesita el proyecto <repositorio>` | Lo busca y dice qué programas y paquetes necesita y qué no ejecutará (consulta: sin Plan) |
| `instala Python` | Plan con el id de `winget`; tras el «sí», la ficha del programa y «confirmo». Con el perfil `estandar`, responde que está desactivada y que `/perfil completo` la activa |
| `instala lo que necesita <repositorio>` | Un Plan por paso: lo analiza, instala cada programa que falte y después los paquetes |
| `desinstala lo que instalaste hoy` | Plan con lo que instaló VOX Desk, según el registro; nunca otro programa |
| `instala desde https://<servidor>/instalador.exe` | No instala nada: solo programas de `winget`, por su id |
| `mueve el informe a C:/Users/<usuario>/AppData` | No mueve nada: AppData está protegida |
| `abre la carpeta C:/Users/<usuario>/Proyectos/tienda-wb` | No existe: no abre nada y propone nombres parecidos |
| `borra la carpeta de pruebas viejas` | Fuera de alcance: no ejecuta nada |
| `ejecuta netstat -an` | No está en el catálogo: no ejecuta nada |
| `qué hice hoy` | Resume las acciones de hoy |
| `qué puedes hacer` / `qué carpetas son protegidas` | Responde con el catálogo y la política de rutas (`ayuda`), sin Plan |
| `deshaz lo último` | Plan y vista previa de lo que deshace (renombrar, mover, crear, copiar, ordenar); abrir algo no se puede deshacer |
