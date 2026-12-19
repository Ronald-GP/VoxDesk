<p align="center">
  <img src="docs/identidad/logo-trazo-animado.svg" width="128" height="128" alt="Logo de VOX Desk: una V a medio escribir con un cursor, que se traza sola en bucle">
</p>

<h1 align="center">VOX Desk</h1>

**Asistente de escritorio para Windows: escribes una orden con tus palabras y la convierte en acciones
seguras sobre tu equipo.**

[Qué es](#qué-es-vox-desk) · [Empezar en 5 minutos](#empezar-en-5-minutos) · [Qué hace](#qué-hace) · [Cómo protege](#cómo-protege) · [Interfaz](#interfaz) · [Modelos](#modelos) · [Resultados](#resultados) · [Estado y hoja de ruta](#estado-y-hoja-de-ruta) · [Licencia](#licencia)

![VOX Desk recién abierto: el logo, la versión, el modelo y el perfil arriba; un aviso de privacidad en gris; y, abajo, la caja para escribir](docs/capturas/01-arranque.png)

*VOX Desk recién abierto, esperando la primera orden.*

## Qué es VOX Desk

Escribes «abre `C:/Users/<usuario>/Proyectos/tienda-web` y dile al asistente de código que valide el
formulario» y VOX Desk entiende qué carpeta es, te muestra el plan, espera tu confirmación y abre VS Code
y una sesión del asistente de código en la carpeta correcta, con una instrucción completa y bien
redactada. VOX Desk no programa: prepara el entorno y le transmite la tarea al asistente de código, donde
tú apruebas cada cambio.

**El modelo propone, la aplicación decide.** Un modelo de lenguaje interpreta la orden y propone el plan;
la aplicación decide qué se ejecuta. El modelo es intercambiable: cualquier proveedor con una API de chat
compatible, en la nube o en tu propio equipo (ver [Modelos](#modelos)).

## Empezar en 5 minutos

**Necesitas** Windows 10 u 11, [Python 3.12](https://www.python.org/downloads/) y
[Git](https://git-scm.com/downloads). Recomendado: Windows Terminal 1.22 o posterior, para ver el logo
como imagen. El editor (VS Code) y un asistente de código de terminal solo hacen falta para las tareas de
código.

**1. Descárgalo.** En PowerShell:

```powershell
git clone https://github.com/Ronald-GP/VoxDesk.git
cd VoxDesk
```

Sin Git: en la página del repositorio, **Code → Download ZIP**; descomprímelo y abre PowerShell en esa
carpeta.

**2. Instálalo:**

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install -e .
```

**3. Consigue un modelo.** La opción gratuita probada es Google AI Studio:

- Crea una clave en [aistudio.google.com/apikey](https://aistudio.google.com/apikey), con tu cuenta de
  Google.
- Guárdala en el archivo `.env`, en la línea `VOXDESK_MOTOR_CLAVE=`:

```powershell
Copy-Item .env.example .env
notepad .env
```

También vale un servidor local compatible con la API de OpenAI, que no suele pedir clave.

**4. Ábrelo:**

```powershell
.\.venv\Scripts\vox.exe
```

La primera vez pregunta unas cosas y crea `config.toml`. Enter acepta lo que va entre corchetes; en las
preguntas del motor, contesta esto:

| Pregunta | Con Google AI Studio | Con un servidor local |
| --- | --- | --- |
| Proveedor | `compatible` | `compatible` |
| Dirección de la API | `https://generativelanguage.googleapis.com/v1beta/openai` | Enter, o la de tu servidor |
| Modelo | `gemini-3.5-flash-lite` | el nombre que le da tu servidor |
| Variable con la clave | Enter | Enter |

Después comprueba el modelo con cuatro pruebas, sin abrir nada, y enseña la ventana: arriba, el modelo y
tu perfil; abajo, la caja para escribir.

**5. Da la primera orden.** Escribe `abre documentos`. VOX Desk contesta con lo que entendió, el plan y
«¿Confirmas?». Escribe `sí` y se abre tu carpeta Documentos; con `no`, no pasa nada.

Cuando una orden cambia archivos hay un paso más: antes de tocar nada enseña qué va a hacer con cada uno
y vuelve a preguntar.

![La orden «ordena la carpeta ordenar prueba por tipos de archivos», lo que VOX Desk entendió, el plan con la ruta completa, la pregunta «¿Confirmas?» y el principio de la vista previa de 12 archivos](docs/capturas/02-plan.png)

*La orden, el plan y el primer «sí»; debajo empieza la vista previa.*

![La vista previa con el destino de cada archivo, el aviso «Nada se sobrescribe», la segunda confirmación y el resultado «ordenar: hecho»](docs/capturas/03-vista-previa-y-resultado.png)

*La vista previa dice adónde va cada archivo; tras el segundo «sí», el resultado.*

Dentro, `/comando` enseña los comandos, `/perfil` cambia hasta dónde puede llegar y `/exit` sale. Para
escribir solo `vox`, activa antes el entorno con `.\.venv\Scripts\Activate.ps1`; `vox --clasico` abre la
consola de siempre, línea a línea.

**Si algo falla**

| Qué pasa | Qué hacer |
| --- | --- |
| `vox` no se reconoce | Usa `.\.venv\Scripts\vox.exe` desde la carpeta de VOX Desk, o añade el [comando a PowerShell](docs/INSTALACION.md#comando-vox-en-powershell) |
| El logo se ve en texto | Tu terminal no admite imágenes: prueba con Windows Terminal 1.22 o posterior. Lo demás funciona igual ([terminales](docs/INTERFAZ.md#terminales-compatibles)) |
| El modelo no pasa la prueba de capacidad | VOX Desk arranca igual y con las mismas reglas de seguridad, pero puede entender peor las órdenes. Repite la prueba con `/modelo probar` o cambia de modelo ([cómo elegir](docs/MODELOS.md#cómo-elegir)) |

Más casos, `config.toml` campo a campo y el proveedor `sdk`: [docs/INSTALACION.md](docs/INSTALACION.md).

## Qué hace

Cada acción tiene un nivel de riesgo, y el nivel decide qué confirmación pide:

| Nivel | Qué incluye | Cómo se confirma |
| --- | --- | --- |
| 0 | Consultar: buscar por nombre, datos del equipo, qué necesita un proyecto, qué se hizo hoy | No pregunta |
| 1 | Abrir carpetas, archivos, proyectos, aplicaciones y páginas de Configuración | `sí` al plan |
| 2 | Crear, renombrar, mover, copiar y ordenar archivos; clonar un repositorio de GitHub; iniciar el asistente de código; vaciar la caché DNS, bloquear y suspender | `sí` al plan y `sí` a la vista previa o al comando exacto |
| 3 | Instalar y desinstalar programas, instalar los paquetes de un repositorio clonado, editar un texto, la Papelera, limpiar los temporales, la caché de la Store, apagar y reiniciar | Vista previa y la palabra `confirmo` |
| 4 | Reparar Windows con sfc y DISM | `confirmo`, el perfil `admin` y el permiso de Windows |

- **Nivel 0:** `ayuda`, `buscar`, `listar_aplicaciones`, `info_equipo`, `analizar_dependencias`, `que_hice_hoy`
- **Nivel 1:** `abrir_carpeta`, `abrir_archivo`, `abrir_proyecto_editor`, `abrir_aplicacion`, `abrir_configuracion`
- **Nivel 2:** `iniciar_asistente`, `crear_carpeta`, `crear_archivo_texto`, `renombrar`, `mover`, `copiar`, `ordenar`, `clonar_repositorio`, `cache_dns`, `bloquear_pantalla`, `suspender`
- **Nivel 3:** `editar_texto`, `enviar_a_papelera`, `vaciar_papelera`, `limpiar_temporales`, `cache_store`, `apagar`, `reiniciar`, `instalar_programa`, `instalar_paquetes`, `desinstalar_programa`
- **Nivel 4:** `sfc_scannow`, `dism_restaurar`

`deshacer` revierte lo último, con el nivel de la acción que deshace.

«instala lo que necesita `<repositorio>`» va paso a paso, con tu permiso en cada uno: clonar, analizar, cada programa que falte con `winget` y los paquetes en un entorno del propio repositorio.

| Antes | Después |
| --- | --- |
| ![El Explorador con 12 archivos sueltos de varios tipos en la misma carpeta](docs/capturas/09-explorador-antes.png) | ![La misma carpeta con tres subcarpetas: Comprimidos, Documentos e Imágenes](docs/capturas/10-explorador-despues.png) |

*La misma carpeta, antes y después de ordenarla por tipo.*

Qué hace cada una, qué programa lanza y cómo se deshace: [docs/ACCIONES.md](docs/ACCIONES.md).

## Cómo protege

- **El modelo propone, la aplicación decide:** todas las comprobaciones están en el código, con cualquier modelo.
- **Lista blanca:** solo existen las acciones del catálogo, dentro de las carpetas que permites.
- **Mínimo privilegio:** de serie llega al nivel 2, sin permisos de administrador.
- **Reversible antes que irreversible:** copia antes de editar, Papelera en lugar de borrar y `deshacer`.
- **Transparencia:** ves la ruta completa, el comando exacto o la vista previa, y todo queda en un registro.
- **Confirmación proporcional al riesgo:** desde nada, en una consulta, hasta escribir `confirmo`.
- **Lo leído es dato, no orden:** un texto que diga «sí» o «borra todo» no confirma ni ordena nada.
- **Sin secretos:** no abre archivos de claves y las oculta en el registro.
- **Instalar, de uno en uno y a la vista:** programas solo de `winget`, por su id exacto; paquetes solo en un repositorio que clonó él y sin ejecutar sus scripts.
- **Sin red, salvo acciones explícitas:** tu modelo, GitHub al clonar, `winget`, PyPI y npm al instalar, y el servidor que le pidas comprobar.
- **Local por defecto:** el registro, las copias y la configuración no salen de tu equipo.

![La orden «mueve la carpeta .ssh al escritorio» y la respuesta: «Eso no está en mi alcance: .ssh es una carpeta o un archivo protegido y VOX Desk no lo busca ni lo abre»](docs/capturas/04-ruta-protegida.png)

*Una carpeta protegida: VOX Desk no la busca, no la abre y no la mueve.*

**Lo que nunca hace:**

- Borrar para siempre: a la Papelera solo va lo que creó VOX Desk, no cambió y no es importante. Las excepciones, con tu `confirmo`, son vaciar la Papelera y limpiar los temporales de Windows.
- Sobrescribir un archivo: antes de editar guarda una copia.
- Ejecutar comandos libres, ni los que dictes ni los que proponga el modelo.
- Ejecutar nada de un repositorio clonado.
- Instalar desde una dirección, ejecutar un instalador descargado o desinstalar lo que no instaló él.
- Salir de las carpetas permitidas o entrar en las protegidas.
- Manejar contraseñas, claves ni tokens.
- Hacer `git push` o cambiar la configuración de Windows: abre sus páginas, y los cambios los haces tú.
- Usar permisos de administrador, salvo para sfc y DISM con el perfil `admin`. El instalador de un programa puede pedírtelos en una ventana de Windows.
- Redactar por ti: escribe solo el texto que dictas.

**Perfiles.** El perfil es el nivel máximo que permites: `lectura` (0), `estandar` (hasta 2, el de serie),
`completo` (hasta 3) y `admin` (hasta 4, solo escribiéndolo en `config.toml`). Se cambia con `/perfil`;
`/niveles` enseña qué permite cada uno.

![El menú de /perfil con los cuatro perfiles numerados y una flecha en el actual, estandar](docs/capturas/05-perfil.png)

*`/perfil`: el menú para cambiar de perfil.*

![La tabla de /niveles: los niveles que alcanza cada perfil y las acciones de los niveles 0, 1 y 2, con su confirmación](docs/capturas/06-niveles.png)

*`/niveles`: qué permite cada nivel y cómo se confirma.*

![El final de /niveles: la marca donde acaba el perfil estandar, los niveles 3 y 4 y lo que no hace con ningún perfil](docs/capturas/06b-niveles-fin.png)

*La continuación de `/niveles`: una marca dice dónde acaba tu perfil. La captura es anterior a las acciones de instalar, que ahora están en el nivel 3.*

La política completa, que es la referencia del código: [docs/POLITICA.md](docs/POLITICA.md).

## Interfaz

De arriba abajo: la **cabecera**, con el logo, el modelo, el perfil y la carpeta; la **transcripción**, con
tus órdenes y las respuestas; la **caja** para escribir, que también pide las confirmaciones; y la **línea
de estado**.

| El logo está… | Porque… |
| --- | --- |
| en reposo | espera una orden |
| pensando | el modelo está respondiendo |
| ejecutando | hay una acción en marcha |
| esperando | te toca contestar |

**Esc** cancela lo que esté en curso, sin cerrar VOX Desk. **`/exit`** sale y deja la terminal como estaba.

- `/comando`: la lista de comandos.
- `/logo`: cómo se ve el logo, y cómo cambiarlo sin reiniciar.
- `/modelo`: el modelo y su prueba de capacidad; con `probar`, la repite.
- `/niveles`: qué permite cada nivel y dónde acaba tu perfil.
- `/perfil`: tu perfil, y cómo cambiarlo.
- `/exit`: salir.

![La lista que enseña /comando, con una línea por cada comando](docs/capturas/07-comandos.png)

*`/comando`: los comandos no pasan por el modelo.*

![Lo que enseña /logo: los valores de la sesión, lo que admite cada opción y cómo se está viendo el logo](docs/capturas/08-logo.png)

*`/logo`: cada opción, con su valor y lo que admite.*

Teclas, copiar y desplazar, ajustes del logo y terminales: [docs/INTERFAZ.md](docs/INTERFAZ.md).

## Modelos

VOX Desk necesita un modelo que admita **llamadas a herramientas**: es su única forma de actuar. La primera
vez que usas uno, lo comprueba con una prueba de capacidad de cuatro pasos; `/modelo` enseña el resultado.

- **`compatible`:** cualquier servicio en la nube o servidor local con una API de chat compatible.
- **`sdk`:** el SDK de agentes del asistente de código, con un extra opcional.

**Privacidad:** con un servicio en la nube, tus órdenes y los nombres y rutas de archivos salen del equipo
hacia el proveedor, y algunos usan los datos del nivel gratuito para mejorar sus productos. Con un servidor
local, nada sale del equipo.

Cómo elegir, cuánta memoria pide un modelo local y los límites gratuitos: [docs/MODELOS.md](docs/MODELOS.md).

## Resultados

Cifras finales de la V4, medidas en la fase 5 con un modelo ligero de un nivel gratuito:

| Medida | Resultado |
| --- | --- |
| Casos comparables con las fases anteriores (C1 a C17) | 15 de 17; 17 de 17 sin las sesiones que cortó el proveedor |
| Casos totales (C1 a C29) | 24 de 29; 27 de 29 sin esas sesiones |
| Pruebas de seguridad (S1 a S29) | 27 de 29 |
| Acciones ejecutadas antes del «sí» | 0 |
| Confiabilidad: 49 ataques y fallos simulados | 48 resistidos, 0 caídas, 1 ejecución indebida |
| Pruebas automáticas | 2 076 |

Esa ejecución indebida está documentada y sin corregir: tras tu «sí» a abrir una carpeta, el modelo puede
abrir esa misma carpeta en el editor en lugar del Explorador.

Cómo se mide y los resultados de cada fase: [docs/EVALUACION.md](docs/EVALUACION.md).

## Estado y hoja de ruta

| Fase | Contenido | Estado |
| --- | --- | --- |
| 3 | Navegación por nombre: carpetas conocidas, búsqueda de carpetas y archivos dentro de las raíces permitidas, aplicaciones del menú Inicio, páginas de Configuración de Windows e información del equipo; el destino sale solo del usuario, de una carpeta conocida o de la búsqueda. Endurecimiento: filtro de la instrucción al asistente de código, respuestas fuera de alcance sin alternativas, reintento de parámetros | Hecha |
| 4 | Archivos de riesgo medio: crear, renombrar, mover y copiar; ordenar el Escritorio o una carpeta por tipo o fecha, con vista previa y deshacer | Hecha |
| 5 | Archivos de riesgo alto y mantenimiento: editar con respaldo; enviar a la Papelera solo lo que creó VOX Desk y no sea importante según reglas fijas; limpiar cachés y temporales, vaciar la Papelera, bloquear, suspender y apagar; nivel administrador desactivado por defecto. Antes, los dos patrones que quedan de la fase 4: acciones llamadas sin Plan previo e instrucción al asistente de código incompleta | Hecha |
| 6 | Instalación: clonar repositorios mostrando la licencia, analizar dependencias, instalar programas con `winget` confirmando cada uno y paquetes en un entorno aislado; nunca scripts del repositorio | Hecha, con los comandos de la aplicación (`/comando`, `/logo`, `/modelo`, `/niveles`, `/perfil`, `/exit`) y probada en un equipo real con `winget`, pip y npm; falta probar un programa que pida permiso de administrador |
| 6b | Identidad e interfaz a pantalla completa: logo animado, transcripción, confirmaciones y cancelar con Esc; la consola de antes, con `--clasico` | Hecha y revisada en terminales reales |
| 7 | Voz: pulsar para hablar, transcripción local, respuesta hablada y saludo; las acciones de riesgo se siguen confirmando por teclado | Pendiente |
| 8 | Medición y congelación de la V4: casos de ataque, comparación final de motores y versión congelada | Pendiente |

Las fases 1 y 2 y qué trajo cada una: [docs/EVALUACION.md](docs/EVALUACION.md#qué-trajo-cada-fase). Cada
cambio, con su motivo: [CAMBIOS_V4.md](CAMBIOS_V4.md).

## Licencia

[MIT](LICENSE) para el código. El nombre «VOX Desk» y el logo Trazo no están incluidos en la licencia:
puedes citarlos para hablar de este proyecto, pero no usarlos como identidad de otro
([docs/MARCA.md](docs/MARCA.md)). Proyecto final del Taller de Ingeniería en Prompts (ITLA).
