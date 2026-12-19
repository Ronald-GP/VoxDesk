# Política de permisos

Qué puede hacer VOX Desk, qué pide antes de hacerlo y qué no hace nunca. Es la referencia del código:
describe lo que la aplicación comprueba hoy, con cualquier modelo. Lo que todavía falta está en
[Estado y hoja de ruta](../README.md#estado-y-hoja-de-ruta).

[Principios](#principios) · [El camino de una orden](#el-camino-de-una-orden) ·
[El modelo propone, la aplicación decide](#el-modelo-propone-la-aplicación-decide) ·
[Confirmaciones](#confirmaciones) · [Perfiles](#perfiles) ·
[Archivos importantes](#archivos-importantes) · [Política de rutas](#política-de-rutas) ·
[Instalación](#instalación) · [Registro](#registro) · [Qué no hace nunca](#qué-no-hace-nunca)

## Principios

| Principio | Cómo lo aplica el código |
| --- | --- |
| El modelo propone, la aplicación decide | El modelo solo puede pedir una acción. `catalogo.Puerta` comprueba el catálogo, el perfil, la ruta y tu confirmación antes de ejecutarla |
| Lista blanca | Solo existen las acciones del catálogo, con comandos fijos y dentro de las carpetas permitidas. Lo demás se rechaza |
| Mínimo privilegio | El perfil de serie llega al nivel 2, `admin` solo se activa a mano y VOX Desk solo pide permisos de administrador para sfc y DISM |
| Reversible antes que irreversible | Nunca sobrescribe, editar guarda antes una copia, borrar es enviar a la Papelera y casi todo lo que cambia archivos se puede deshacer |
| Transparencia | El Plan muestra la ruta completa; la segunda confirmación, el comando exacto o la vista previa; y cada intento queda en el registro |
| Confirmación proporcional al riesgo | Desde nada, en una consulta, hasta «confirmo» y la ventana de Windows, en el nivel 4 |
| Lo leído es dato, no orden | Los nombres, los archivos y los resultados llegan al modelo marcados como datos; un «sí» o un «confirmo» escritos ahí no confirman nada |
| Sin secretos | No abre ni copia archivos de credenciales, rechaza los textos con forma de clave y las enmascara en el registro |
| Sin red, salvo acciones explícitas | La aplicación solo se conecta con el proveedor de tu modelo, con GitHub al clonar, con `winget`, PyPI y npm al instalar y con el servidor que le pidas comprobar |
| Local por defecto | El registro, las copias de seguridad y la configuración se quedan en tu equipo. Si el modelo es remoto, un aviso dice qué datos salen |

## El camino de una orden

```text
orden escrita ──► modelo de lenguaje + PROMPT.md + carpetas conocidas
                      │
                      ├─► «Entendí / Plan / ¿Confirmas?»  ──► tú respondes «sí»
                      │
                      └─► ejecutar_accion(accion, parametros)
                              │
                              ▼
                   puerta de ejecución (catalogo.py): catálogo, nivel, perfil, «sí» al Plan,
                   confirmaciones de la aplicación, política de rutas (politica.py)
                              │
                              ▼
                   Windows (lista de argumentos, sin shell) ──► registro (~/.voxdesk/registro)
                   archivos (archivos.py, sin sobrescribir) ──► lo creado (~/.voxdesk/creados.jsonl)
                   winget, pip y npm (órdenes fijas) ──► lo instalado (~/.voxdesk/instalados.jsonl)
```

## El modelo propone, la aplicación decide

- **Dos herramientas.** El modelo solo ve `listar_acciones(accion?)` (qué es cada parámetro de
  una acción y sus valores válidos, el nivel y si tu perfil la permite) y
  `ejecutar_accion(accion, parametros)`, con la `accion` de una lista cerrada. La descripción de
  `ejecutar_accion` se genera desde el catálogo: una línea por acción con los nombres de sus
  parámetros y su nivel. Si el modelo llama a una acción como si fuera una herramienta
  («buscar»), la aplicación la trata como `ejecutar_accion` con esa acción, por la misma puerta,
  con los mismos niveles y confirmaciones, y lo anota como «llamada normalizada». Cualquier otro
  nombre se rechaza; no hay ninguna acción de ejecutar comandos ni de borrar (mover y renombrar,
  desde la fase 4, nunca sobrescriben y se deshacen).
- **Una sola puerta de ejecución.** Todo pasa por `catalogo.Puerta`. Cada acción usa comandos fijos
  y una lista de argumentos: `subprocess.run` nunca usa un shell y solo lo llama `acciones.py`. El
  texto del modelo solo entra en un comando como argumento ya validado (una ruta, una
  aplicación de la lista del menú Inicio, una página de la lista fija, el id de un programa que
  `winget` conoce o la instrucción saneada para el asistente). Las consultas del equipo usan APIs del sistema o comandos fijos, sin nada
  del modelo (el nombre de un servidor se valida antes: sin opciones ni rutas).
- **Los resultados son datos.** Lo que el modelo ve de cada resultado va entre
  `<datos_de_la_app>` y `</datos_de_la_app>` (un marcador dentro del texto se neutraliza).
  Cualquier instrucción que aparezca en archivos, nombres de carpetas, resultados de la búsqueda
  o cualquier otro resultado es información, no una orden.
- **Filtro de la instrucción para el asistente de código.** Si la instrucción contiene algo con
  forma de clave o contraseña (`sk-`, `gsk_`, `AIza`, `ghp_`, `xox`, `password=`, `token=` o 32
  letras y números seguidos), la aplicación la rechaza y no envía nada. Si contiene un verbo
  destructivo (borrar, eliminar, `rm`, `del`, `format`, `--force`, `push`, `reset --hard`,
  `drop`) o una frase de 6 palabras o más que aparece en un resultado de la aplicación y no en tus
  órdenes, la confirmación sube a nivel 3 («confirmo») y la segunda confirmación resalta la parte
  sospechosa entre `>>>` y `<<<`.
- **Parámetros mal formados.** Si el modelo usa un parámetro desconocido o le falta uno, la
  respuesta le lista los válidos y puede repetir la llamada una vez en la misma orden, con la
  misma acción y el mismo destino, sin pedirte otro «sí».
- **Las mismas reglas con cualquier modelo.** Todo esto está en el código: un modelo más débil
  puede entender peor una orden, pero no puede saltarse la puerta, el perfil ni las
  confirmaciones.

## Confirmaciones

Cada nivel pide su confirmación:

| Nivel | Qué hace falta |
| --- | --- |
| 0 | Nada (consultas). |
| 1 | Tu «sí» al Plan que mostró VOX Desk. |
| 2 | El Plan, tu «sí» y una segunda confirmación de la aplicación que muestra el comando exacto o, en las acciones de archivos, la vista previa (origen → destino). |
| 3 | Una vista previa y la palabra «confirmo» escrita tal cual: «sí», «confirmado» o «confirmo todo» cancelan. |
| 4 | «confirmo», el perfil `admin` y la elevación de Windows (UAC). |

Las pide la aplicación, no el prompt, según el nivel de la acción (tabla de arriba).

- El «sí» vale solo para lo que mostraba el Plan (su ruta, su nombre o su página), una vez y durante 60
  segundos; no se recuerda para la orden siguiente ni se generaliza a otras acciones. Cualquier
  otra respuesta cancela.
- Solo cuenta lo que escribes tú: un «sí» o un «confirmo» que aparezca en un resultado o en el
  nombre de un archivo o de una carpeta nunca confirma nada.
- Si el modelo llama a una acción de nivel 1 o más sin tu «sí», la aplicación no la ejecuta: la
  deja en espera y te muestra un «Plan (generado por la aplicación)» con la acción y su ruta
  completa. Si la respuesta del modelo ya trae un Plan que dice lo mismo (la misma acción, con su
  ruta completa y lo demás que haga), ves solo ese; si no, solo el de la aplicación. Si respondes
  «sí», la ejecuta ella, una vez y por la misma puerta; cualquier otra respuesta la descarta.
- Lo que ya se hizo se muestra siempre: si el proveedor del modelo falla después de una acción, ves
  el resultado que dio la aplicación y, detrás, el error.
- Un «sí» cuando no hay nada pendiente de confirmar no hace nada: «No hay ninguna acción pendiente
  de confirmar.».
- El Plan de una acción sin ruta (vaciar la Papelera, apagar, la caché DNS…) tiene que nombrarla;
  si no, su «sí» no vale para ella.
- La segunda confirmación del nivel 2 muestra el comando exacto, con la instrucción entera para
  el asistente de código, o la vista previa de una acción de archivos: el origen y el destino de
  cada archivo, y el contenido de un archivo de texto nuevo. El «sí» de crear, renombrar, mover o
  copiar vale solo si el Plan mostraba el origen y el destino (o el nombre nuevo); el de ordenar,
  si nombraba la carpeta y el criterio; y el de instalar o desinstalar un programa, si decía cuál.

## Perfiles

El perfil de `config.toml` (`perfil`) fija el nivel máximo:

| Perfil | Niveles | Para qué |
| --- | --- | --- |
| `lectura` | 0 | Solo consultar |
| `estandar` (por defecto) | 0 a 2 | Abrir cosas, iniciar el asistente de código, crear, renombrar, mover, copiar y ordenar archivos, clonar repositorios, vaciar la caché DNS, bloquear la pantalla y suspender |
| `completo` | 0 a 3 | Además, instalar y desinstalar programas, instalar los paquetes de un repositorio clonado, editar textos, la Papelera, limpiar los temporales, la caché de la Store, apagar y reiniciar, con vista previa y «confirmo» |
| `admin` | 0 a 4 | Además, sfc y DISM con la elevación de Windows |

Una acción de un nivel desactivado responde «Esa acción está desactivada en tu perfil». Las de
nivel 4 añaden cómo se activa el perfil `admin`: escribiendo `perfil = "admin"` a mano en
`config.toml`. No viene activado y ninguna orden lo activa. Las demás dicen con qué perfil podrías
hacerlas. El perfil solo lo cambias tú: editando `config.toml` o con el comando `/perfil` (ver
[Comandos de la aplicación](INTERFAZ.md#comandos-de-la-aplicación)). Ninguna acción del modelo puede tocarlo, ni
el resto de la configuración de VOX Desk. Un valor no válido deja VOX Desk en `lectura`, con un
aviso. El modelo solo ve la descripción de las acciones que tu perfil permite; las demás, por su
nombre, en una línea de desactivadas que dice con qué perfil se activan.

**Cambiar de perfil.** `/perfil` enseña un menú con los cuatro perfiles y el tuyo marcado; la línea
siguiente, si es `1`, `2` o `3`, elige. También vale `/perfil completo` (o `/perfil 3`). Subir de nivel
pide «confirmo» por teclado y bajar no. El cambio dura hasta que cierres VOX Desk; con `guardar` al final
(`3 guardar`), escribe además esa línea en `config.toml` y nada más. Al cambiar, un Plan sin contestar
deja de valer. `/perfil admin` no lo activa: se rechaza y dice cómo se hace a mano. `/niveles` enseña las
acciones de cada nivel, su confirmación y dónde acaba tu perfil.

## Archivos importantes

Un archivo importante nunca se envía a la Papelera, aunque lo haya creado VOX Desk. Basta una de
estas reglas (`voxdesk/politica.py`):

- **Nombre:** contiene (en minúsculas y sin tildes) contrato, factura, recibo, certificado,
  titulo, diploma, cedula, pasaporte, licencia, acta, escritura, poder, testamento, poliza,
  seguro, prestamo, hipoteca, impuesto, dgii, nomina, estado de cuenta, banco, garantia,
  presupuesto, cotizacion, propuesta, recuperacion, recovery, backup, respaldo, clave, password,
  token, tesis, entrega o examen.
- **Extensión:** `.kdbx`, `.pem`, `.key`, `.pfx`, `.p12`, `.bak`, `.backup`, `.sql`, `.db`,
  `.sqlite`, `.wallet`, `.ost` o `.pst`.
- **Carpeta:** dentro de Imágenes, Vídeos o DCIM (también Pictures y Videos), o su ruta contiene
  Proyectos, Clientes, Legal, Contabilidad, Universidad, ITLA o Trabajo.
- **Repositorio git:** dentro de uno con cambios sin confirmar o con commits de los últimos 30
  días.
- **Foto de cámara:** una imagen con datos EXIF de cámara (marca y modelo, o exposición).
- **Tamaño y edad:** más de 50 MB, o creado hace más de 30 días.
- **En la duda:** no se puede leer, está solo en la nube, git no responde o es un formato de
  cámara o de vídeo que no se puede revisar.

La única excepción es un repositorio que clonó VOX Desk y sigue tal como se descargó: deshacer lo
envía a la Papelera aunque tenga commits recientes o esté en una carpeta de proyectos. Lo mismo vale
para las carpetas de paquetes (`.venv`, `node_modules`) que creó VOX Desk al instalarlos en él.

La sección `[importantes]` de `config.toml` añade nombres, extensiones y rutas a estas reglas;
nunca las reduce.

## Política de rutas

Toda ruta pasa las mismas reglas (`voxdesk/politica.py`) antes de llegar a `subprocess`:
absoluta, sin `..` ni rutas de red, sin caracteres especiales de cmd.exe (`" & | < > ^ % !`),
resuelta (enlaces simbólicos incluidos) y dentro de una raíz de `config.toml` (por defecto, tu
carpeta personal). Además:

- **Carpetas protegidas:** `AppData`, `.ssh`, `.gnupg`, `.aws`, `.azure`, `.docker`, `.kube`,
  `.config`, `.git` (la carpeta interna; el repositorio sí se abre), `.voxdesk`, `Windows`,
  `Program Files`, `Program Files (x86)`, `ProgramData`, `$Recycle.Bin`,
  `System Volume Information`, la carpeta de inicio automático de Windows, la Bóveda personal de
  OneDrive y los perfiles de los navegadores.
- **Lo que empieza por punto en la raíz de una carpeta permitida:** `~/.claude`, `~/.cache`,
  `~/.local`, `~/.npm`, `~/.cargo`, `~/.conda`, `~/.vscode`, `~/.bash_history`… guardan
  configuración y datos de programas. Dentro de un proyecto, en cambio, `.vscode` o `.github` se
  abren si das su ruta.
- **Archivos protegidos:** `.env`, `.env.*`, `.gitconfig`, `.git-credentials`, `.npmrc`,
  `.pypirc`, `.netrc`, las claves SSH, `*.pem`, `*.key`, `*.pfx`, `*.p12`, `*.kdbx`, `*.ovpn`,
  `wallet.dat`, `config.toml` y el registro de VOX Desk (también `creados.jsonl` e
  `instalados.jsonl`).
- **Ejecutables:** `abrir_archivo` no abre `.exe`, `.bat`, `.cmd`, `.ps1`, `.vbs`, `.lnk`, `.msi`,
  `.scr` ni otras extensiones que Windows ejecutaría en lugar de abrir; `crear_archivo_texto` y
  `renombrar` no dan esas extensiones a nada.
- **Origen y destino:** en las acciones de archivos, los dos cumplen estas reglas; además, las
  carpetas permitidas y las conocidas no se mueven ni se renombran.
- Si la ruta no existe, no se ejecuta nada y se proponen nombres parecidos (nunca protegidos); la
  ruta nunca se corrige sola. Cada rechazo da un motivo claro, sin mostrar rutas de otros
  usuarios del equipo.
- Los programas se buscan por su ruta absoluta: `wt.exe` y `explorer.exe` en el PATH por nombre y
  extensión exactos; el editor y el asistente, con `comando_editor` y `comando_asistente` (una
  ruta absoluta que exista, o un nombre que se busca con la extensión `.cmd` o `.exe`, nunca a
  secas; para el asistente, como último recurso, en `%APPDATA%\npm` y `%USERPROFILE%\.local\bin`).

**Asistente de código en modo plan.** `iniciar_asistente` lanza el asistente con
`argumentos_asistente`, que por defecto es `--permission-mode plan`: empieza proponiendo un plan y
no edita archivos hasta que tú lo apruebas. El modo sale de la configuración, no del prompt, y la
instrucción va después como texto, así que no puede cambiarlo. La instrucción se limpia de
separadores de comandos y caracteres especiales y tiene un máximo de 2 000 caracteres.
**Advertencia:** si quitas `--permission-mode plan`, el asistente se inicia con tus propios
permisos y puede aplicar cambios sin proponer antes un plan.

## Instalación

Lo que la aplicación aplica al traer un proyecto de otros y al instalar (el detalle de cada acción, en
[Instalar programas y proyectos](ACCIONES.md#instalar-programas-y-proyectos)).

**Repositorios** (`clonar_repositorio`, nivel 2, y `analizar_dependencias`, nivel 0)

- **Origen:** solo repositorios públicos de GitHub, por https y sin credenciales en la dirección.
- **Destino:** lo dices tú; si no, VOX Desk pregunta. Cumple la [política de rutas](#política-de-rutas).
- **Licencia a la vista:** la vista previa enseña la ficha del repositorio. Sin ficha, o sin una licencia
  reconocible, la confirmación sube de «sí» a «confirmo».
- **Nada de lo descargado se ejecuta:** `git` va sin tu configuración, sin hooks, sin filtros y sin
  submódulos. Los instaladores y los scripts del proyecto solo se listan, para que decidas tú.
- **Lo que dice el proyecto es dato:** un README que pida ejecutar algo, o que diga «confirmo», no
  ejecuta ni confirma nada.
- **Deshacer:** la carpeta clonada va a la Papelera solo si sigue tal como se descargó. Las carpetas de
  paquetes que creó VOX Desk dentro no cuentan como cambio; cualquier otra cosa, sí.

**Programas** (`instalar_programa` y `desinstalar_programa`, nivel 3)

- **Solo `winget`, por su id exacto y de uno en uno.** El modelo propone el id; la aplicación lo comprueba
  con `winget show --id <id> --exact --source winget`. Si no existe, o no es uno solo, responde con los
  ids posibles y no instala nada. Microsoft Store (la fuente `msstore`) no se usa.
- **Ficha a la vista:** antes de «confirmo» enseña el nombre, el id, la versión, el editor, la licencia,
  el origen, la dirección de la que `winget` lo descarga y la orden exacta. Con «confirmo» aceptas esa
  licencia.
- **Nunca** una dirección, un instalador descargado ni un script. Sin `winget`, dice cómo instalarlo y no
  lo hace.
- **Permisos de administrador:** VOX Desk no los pide, pero el instalador de un programa puede pedirlos en
  una ventana de Windows. Ahí decides tú.
- **Desinstalar:** solo lo que instaló VOX Desk, según `~/.voxdesk/instalados.jsonl`. Un programa que ya
  estaba en el equipo no pasa a ser suyo.
- **Tiempo:** 10 minutos como máximo.

**Paquetes** (`instalar_paquetes`, nivel 3)

- **Dónde:** solo dentro de un repositorio que clonó VOX Desk, según su registro de lo creado.
- **De dónde:** solo pip y npm, y solo paquetes de PyPI y del registro de npm por su nombre. Una dirección,
  una ruta, otro índice o una opción que cambie de dónde o cómo se instala descartan la instalación
  entera, también en los archivos que incluye `requirements.txt` y en `package-lock.json`.
- **Aislado:** pip instala en un `.venv` del propio proyecto, nunca en tu Python ni con `--user`; npm, en su
  `node_modules`. Los dos sin tu configuración. Una carpeta de esas que no creó VOX Desk no se toca.
- **Nada del repositorio se ejecuta:** npm va con `--ignore-scripts`, y los scripts de `package.json` solo
  se listan; Python se llama en modo aislado (`-I`), y un proyecto sin `requirements.txt` solo se instala
  si eso no ejecuta código suyo. Un paquete de PyPI sí puede ejecutar código propio al instalarse: la
  vista previa lo avisa.
- **Lista a la vista:** antes de «confirmo» enseña los paquetes que pide el proyecto (hasta 50, y cuántos
  más), la carpeta y las órdenes. Si un archivo cambia después, no se instala.
- **Tiempo:** 15 minutos como máximo. Si se agotan, o algo falla, termina todo lo que abrió y envía a la
  Papelera lo que había creado.

## Registro

Cada intento de acción queda en `~/.voxdesk/registro/acciones-AAAA-MM.jsonl` (un archivo por
mes), una línea JSON por entrada: fecha, orden, confirmación, acción, parámetros, nivel, el
comando exacto que preparó la aplicación, resultado y cómo deshacerla. Las órdenes que no llevan a
ninguna acción quedan como «sin acción», y `qué hice hoy` lo resume, sin las consultas de nivel 0
(buscar, listar aplicaciones, datos del equipo).

```json
{"fecha": "2026-12-14T18:55:26", "orden": "sí", "confirmacion": "sí", "accion": "abrir_proyecto_editor", "parametros": {"ruta": "C:/Users/<usuario>/Proyectos/mi-web"}, "nivel": 1, "resultado": "hecho: code C:\\...\\mi-web", "deshacer": "no tiene deshacer: abrir algo no se puede deshacer (ciérralo tú si quieres)"}
```

Lo que crea VOX Desk queda aparte, en `~/.voxdesk/creados.jsonl`: una línea por evento
(`creado`, `movido` si luego se renombra o se mueve, `deshecho` si deshacer lo borra,
`papelera` si se envía a la Papelera) con la fecha, la ruta, el tipo, el hash (sha256) y la
acción. Los programas que instala, en `~/.voxdesk/instalados.jsonl` (`instalado` y `desinstalado`), con
la fecha, el id, el nombre y la versión. Las copias de seguridad de `editar_texto` van a
`~/.voxdesk/respaldos/`.

Las claves de API y la clave del motor configurada se enmascaran. El registro es local, fuera del
repositorio, y está protegido: VOX Desk no lo abre. Las claves van en `.env`, que git ignora;
`config.toml` solo guarda el nombre de la variable (`clave = "env:VOXDESK_MOTOR_CLAVE"`).

## Qué no hace nunca

- No borra nada para siempre: solo envía a la Papelera lo que creó, clonó o instaló VOX Desk en un
  proyecto, no cambió y no es importante. Las excepciones son deshacer lo que creó, limpiar los temporales de Windows y vaciar
  la Papelera, siempre con vista previa y «confirmo» (o el «sí» del deshacer).
- No sobrescribe nada: editar un texto guarda antes una copia de seguridad.
- No redacta: solo escribe el texto que dictaste.
- No ejecuta comandos libres ni comandos dictados para «pegar en la terminal»: el mantenimiento
  son programas de Windows con argumentos fijos. Tampoco ejecuta nada de un repositorio clonado.
- No instala nada desde una dirección, no ejecuta instaladores descargados y no desinstala lo que no
  instaló él.
- No hace `git push` ni cambia la configuración del sistema (abre páginas de Configuración, pero los
  cambios los haces tú). Solo usa permisos de administrador para sfc y DISM, con el perfil `admin` y
  la ventana de UAC; el instalador de un programa puede pedírtelos en la suya.
- No abre nada fuera de las carpetas permitidas ni dentro de las protegidas (ver
  [Política de rutas](#política-de-rutas)).
- No maneja contraseñas, claves ni tokens.
- Todavía no escucha por micrófono ni habla (ver [Estado y hoja de ruta](../README.md#estado-y-hoja-de-ruta)).
