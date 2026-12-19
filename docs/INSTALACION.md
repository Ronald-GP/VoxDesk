# Instalación y configuración

La instalación completa, la configuración campo a campo y qué hacer si algo falla. El resumen está en
[Empezar en 5 minutos](../README.md#empezar-en-5-minutos).

[Requisitos](#requisitos) · [Instalación paso a paso](#instalación-paso-a-paso) ·
[Primer arranque](#primer-arranque) · [Configuración](#configuración) ·
[config.toml, campo a campo](#configtoml-campo-a-campo) · [El proveedor sdk](#el-proveedor-sdk) ·
[Comando vox en PowerShell](#comando-vox-en-powershell) ·
[Estructura del repositorio](#estructura-del-repositorio) ·
[Solución de problemas](#solución-de-problemas)

## Requisitos

- Windows 10 u 11 y [Python 3.12](https://www.python.org/downloads/).
- [Git](https://git-scm.com/downloads), para descargar el repositorio y para que VOX Desk pueda clonar
  otros. Sin él, VOX Desk se instala igual con el ZIP de GitHub.
- Visual Studio Code con el comando `code` en el PATH (u otro editor en `comando_editor`).
- Un asistente de código de terminal, instalado y con la sesión iniciada. VOX Desk trae un comando
  por defecto; si el tuyo es otro, indícalo en `comando_asistente`.
- Windows Terminal (`wt`), incluido en Windows 11. Para ver el logo como imagen hace
  falta la versión 1.22 o posterior; con una anterior, o en otra terminal, se ve en texto.
- `winget`, para que VOX Desk pueda instalar programas. Viene con Windows 11 y con las versiones recientes
  de Windows 10, dentro de «Instalador de aplicación». Para instalar paquetes de un proyecto hacen falta
  además Python o Node.js (que trae npm), según lo que use.
- Un modelo de lenguaje con llamadas a herramientas (ver [Modelos](MODELOS.md)).

El editor, el asistente de código y `winget` son opcionales: sin ellos VOX Desk arranca igual, y solo
fallan las acciones que los usan, con un mensaje que dice qué falta.

## Instalación paso a paso

En PowerShell:

```powershell
git clone https://github.com/Ronald-GP/VoxDesk.git
cd VoxDesk
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install -e .
# Solo para el proveedor sdk y sus pruebas:
.\.venv\Scripts\python.exe -m pip install -e .[sdk]
```

`requirements.txt` trae las dependencias y pytest; `pip install -e .` crea el comando `vox`.

Sin Git: en la página del repositorio, **Code → Download ZIP**. Descomprímelo, abre PowerShell en la
carpeta que sale (`VoxDesk-main`) y sigue desde `py -3.12 -m venv .venv`.

Antes de abrir VOX Desk por primera vez, si tu proveedor pide una clave, cópiala en `.env`:

```powershell
Copy-Item .env.example .env
notepad .env   # VOXDESK_MOTOR_CLAVE=<tu clave>
```

## Primer arranque

```powershell
.\.venv\Scripts\vox.exe
```

Con el entorno activado (`.\.venv\Scripts\Activate.ps1`) basta con `vox`; para escribirlo desde
cualquier carpeta, ver [Comando vox en PowerShell](#comando-vox-en-powershell).

Si no hay `config.toml`, VOX Desk hace estas preguntas y lo crea. Enter acepta el valor entre corchetes:

| Pregunta | Qué poner |
| --- | --- |
| Tu nombre | El que quieras: hoy solo se guarda en `config.toml` |
| Otras carpetas permitidas | Además de tu carpeta personal, separadas por `;`. Por ejemplo, `D:/Proyectos` |
| Comando del editor | `code`, o el tuyo. Si no lo encuentra, avisa y lo guarda igual |
| Comando del asistente de código | El que trae por defecto, o el tuyo. Igual que el editor |
| Proveedor (compatible o sdk) | `compatible` para un servicio en la nube o un servidor local; `sdk`, ver [El proveedor sdk](#el-proveedor-sdk) |
| Dirección de la API (url_base) | Solo con `compatible`. La que indique tu proveedor o la de tu servidor local |
| Modelo | Solo con `compatible`. El nombre exacto que da el proveedor |
| Variable de entorno con la clave | Solo con `compatible`. `VOXDESK_MOTOR_CLAVE` si el proveedor es remoto; ninguna si es local |

La clave nunca se pregunta: se lee de esa variable, en `.env` o en el entorno. Después, la primera vez
que usas un modelo, VOX Desk hace la [prueba de capacidad](MODELOS.md#prueba-de-capacidad-y-modelo) y
abre la [interfaz](INTERFAZ.md).

## Configuración

- **`config.toml`:** cada equipo tiene el suyo en la carpeta del repositorio (git lo ignora; otra
  ruta, con la variable de entorno `VOXDESK_CONFIG`). Si no existe, el primer `vox` en una consola
  te pregunta tu nombre, otras carpetas permitidas, los comandos del editor y del asistente y el
  motor, y lo crea. También puedes copiar `config.ejemplo.toml`, que explica cada campo. Si la
  entrada no es una consola (eval, pruebas), no pregunta nada y usa los valores por defecto.
- **Clave del proveedor:** copia `.env.example` como `.env` y ponla en `VOXDESK_MOTOR_CLAVE` (o en
  la variable que indique `clave` en `[motor]`). Nunca se muestra ni se escribe en el registro.
- **Motor:** por ejemplo, un servidor local:

  ```toml
  [motor]
  proveedor = "compatible"
  url_base = "http://localhost:11434/v1"
  modelo = "nombre-del-modelo"
  clave = "env:VOXDESK_MOTOR_CLAVE"
  ```

  Otros campos: `esfuerzo` (se envía como `reasoning_effort`; si el proveedor no lo acepta, VOX
  Desk sigue sin él y avisa una vez), `tiempo_maximo_respuesta` (120 s por defecto) y
  `pausa_entre_peticiones` (0 por defecto). `VOXDESK_MODELO` y `VOXDESK_ESFUERZO` en `.env` tienen
  prioridad sobre `config.toml`.
- **Carpetas permitidas:** por defecto, solo tu carpeta personal. Para añadir otra:
  `raices_permitidas = ["~", "D:/Proyectos"]`. Al arrancar se descartan, con un aviso, las que no
  existen, la raíz de una unidad y las de sistema o protegidas.
- **Búsqueda:** `profundidad_busqueda` (de 1 a 10; 5 por defecto) fija cuántos niveles de
  carpetas recorre `buscar` por debajo de cada carpeta de partida.
- **Errores:** un `config.toml` con un error de sintaxis, una sección `[motor]` que no se puede
  usar o una clave que falta impiden arrancar, con un mensaje que dice qué campo revisar; VOX Desk
  nunca cambia de proveedor por su cuenta. Si no encuentra el editor o el asistente, arranca
  igual y la acción que lo necesita explica qué falta.

## `config.toml`, campo a campo

Lo que no está en el archivo toma su valor por defecto, y un valor que no vale se cambia por él, con un
aviso. Hay dos excepciones: un `perfil` que no existe pasa a `lectura`, y un `[motor]` que no se puede
usar impide arrancar. `config.ejemplo.toml` trae lo mismo, comentado.

| Campo | Por defecto | Qué es |
| --- | --- | --- |
| `nombre_usuario` | vacío | Tu nombre. Hoy solo se guarda |
| `raices_permitidas` | `["~"]` | Las carpetas dentro de las que VOX Desk busca, abre y organiza. Admite `~` y variables como `%USERPROFILE%` |
| `profundidad_busqueda` | `5` | Niveles de carpetas que recorre `buscar`, de 1 a 10 |
| `comando_editor` | `"code"` | El editor: un nombre del PATH o la ruta absoluta de su ejecutable |
| `comando_asistente` | el que trae VOX Desk | El asistente de código, igual |
| `argumentos_asistente` | `["--permission-mode", "plan"]` | Con qué argumentos se inicia el asistente. Sin el modo plan puede aplicar cambios sin proponerlos antes (ver [Política de rutas](POLITICA.md#política-de-rutas)) |
| `perfil` | `"estandar"` | `lectura`, `estandar`, `completo` o `admin` (ver [Perfiles](POLITICA.md#perfiles)). Un valor que no existe deja VOX Desk en `lectura`, con un aviso |
| `modelo` y `esfuerzo` | el que trae VOX Desk, `"low"` | Los que se usan si `[motor]` no los define |
| `[importantes]` `nombres`, `extensiones`, `rutas` | `[]` | Se suman a las reglas de [archivo importante](POLITICA.md#archivos-importantes); nunca las reducen |
| `[interfaz]` | — | El logo y la pantalla: ver [La sección `[interfaz]`](INTERFAZ.md#la-sección-interfaz-campo-a-campo) |
| `[motor]` `proveedor` | `"sdk"` si no hay sección | `compatible` o `sdk` |
| `[motor]` `url_base` | — | La dirección de la API. Obligatoria con `compatible` |
| `[motor]` `modelo` | — | El nombre del modelo tal como lo da el proveedor. Obligatorio con `compatible` |
| `[motor]` `clave` | vacío | `"env:VARIABLE"` la lee de esa variable (recomendado); otro texto es la clave misma. Vacía: no se envía ninguna |
| `[motor]` `esfuerzo` | `"low"` | `low`, `medium`, `high`, `xhigh` o `max` |
| `[motor]` `tiempo_maximo_respuesta` | `120` | Segundos de espera por cada respuesta del modelo |
| `[motor]` `pausa_entre_peticiones` | `0` | Segundos mínimos entre dos peticiones, para no superar el límite de un nivel gratuito |

Variables que también cuentan:

| Variable | Dónde se lee | Qué hace |
| --- | --- | --- |
| `VOXDESK_CONFIG` | El entorno de Windows | La ruta de otro `config.toml` |
| `VOXDESK_MOTOR_CLAVE`, o la que diga `clave` | El entorno de Windows y, si no está, `.env` | La clave del proveedor `compatible` |
| `VOXDESK_MODELO`, `VOXDESK_ESFUERZO` | `.env` | Tienen prioridad sobre `config.toml`, con cualquier proveedor |

Desde VOX Desk solo se puede escribir en `config.toml` la línea del perfil (`/perfil … guardar`) y los
valores de `[interfaz]` salvo `modo` (`/logo … guardar`); el resto del archivo queda igual.

## El proveedor sdk

Usa el SDK de agentes del asistente de código en lugar de una API de chat compatible. Es el que se usa
si `config.toml` no tiene sección `[motor]`. Necesita el extra opcional:

```powershell
.\.venv\Scripts\python.exe -m pip install -e .[sdk]
```

```toml
[motor]
proveedor = "sdk"
```

Con la clave de su API en `.env` (ver `.env.example`), usa la API directamente; si la dejas vacía, usa
la sesión del asistente de código que ya tengas iniciada en el equipo. El modelo y el esfuerzo salen de
los campos `modelo` y `esfuerzo` o, sin ellos, de los que trae por defecto.

## Comando `vox` en PowerShell

Para escribir `vox` desde cualquier carpeta sin activar el `.venv`, añade esta función a tu perfil
(`notepad $PROFILE`), con la ruta de tu copia del repositorio:

```powershell
function vox {
    $exe = "<ruta-del-repo>\.venv\Scripts\vox.exe"
    if (-not (Test-Path -LiteralPath $exe)) {
        Write-Error "No encuentro $exe. Reinstala VOX Desk con: .\.venv\Scripts\python.exe -m pip install -e ."
        return
    }
    & $exe @args
}
```

Si la ruta tiene tildes o eñes, guarda el perfil como «UTF-8 con BOM». Solo funciona en
PowerShell (no en cmd ni en Git Bash). `Get-Command vox` debe responder `Function`; si PowerShell
no permite scripts, usa `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

## Estructura del repositorio

```text
VoxDesk/
├── voxdesk/                  código de la aplicación
│   ├── __main__.py           vox o python -m voxdesk: arranque y consola clásica
│   ├── agente.py             system prompt, bucle del agente y elección del motor
│   ├── motor.py              motores de lenguaje: compatible y sdk
│   ├── capacidad.py          prueba de capacidad del modelo (/modelo probar)
│   ├── catalogo.py           catálogo de acciones y puerta única de ejecución
│   ├── acciones.py           las acciones de VOX Desk; único punto que llama a subprocess
│   ├── comandos.py           comandos de la aplicación: /comando, /logo, /modelo, /niveles,
│   │                         /perfil y /exit
│   ├── repositorios.py       repositorios de GitHub: dirección, ficha y git aislado
│   ├── dependencias.py       qué necesita un proyecto (solo lectura)
│   ├── winget.py             programas de winget: qué se le pide y cómo se lee lo que contesta
│   ├── paquetes.py           paquetes de un repositorio clonado: qué se instala y con qué órdenes
│   ├── archivos.py           archivos sin sobrescribir: nombres, mover, copiar, ordenar,
│   │                         editar en su sitio y limpiar los temporales
│   ├── papelera.py           Papelera de reciclaje de Windows (y la simulada)
│   ├── carpetas.py           carpetas conocidas por nombre (SHGetKnownFolderPath)
│   ├── buscar.py             búsqueda de carpetas y archivos por nombre
│   ├── aplicaciones.py       aplicaciones del menú Inicio
│   ├── equipo.py             información del equipo (solo lectura)
│   ├── filtro.py             filtro de la instrucción para el asistente de código
│   ├── politica.py           política de rutas y reglas de archivo importante
│   ├── config.py             config.toml
│   ├── primer_arranque.py    preguntas del primer arranque
│   ├── conocimiento.py       lectura de PROMPT.md
│   ├── identidad.py          logo: animación, imagen Sixel y detección de la terminal
│   ├── interfaz.py           interfaz a pantalla completa: órdenes, confirmaciones y cancelar
│   ├── interfaz_base.py      base de la interfaz: cabecera, logo animado, caja y medidor
│   ├── transcripcion.py      la transcripción: líneas, desplazamiento y marcas de las órdenes
│   ├── eval.py               eval reproducible: python -m voxdesk.eval
│   └── registro.py           registro de acciones y de lo que crea e instala VOX Desk
├── conocimiento/             PROMPT.md (prompt principal)
├── evals/                    casos fijos, guiones del ensayo, comparación de motores y resultados
│   └── confiabilidad/        arnés de confiabilidad y ataque en simulación (fase 5b) e INFORME.md
├── tests/                    pruebas con pytest
├── docs/                     documentación completa (el README es el resumen) y capturas
├── ESPECIFICACION_app.md     especificación de la aplicación
├── CAMBIOS_V4.md             cambios de la V4 y qué fallo medido corrige cada uno
├── CONTRIBUTING.md           reglas de desarrollo (no es el prompt del agente)
├── config.ejemplo.toml       ejemplo de config.toml
└── .env.example              plantilla de .env
```

El prompt del agente se llama `PROMPT.md` a propósito, y no como el archivo de instrucciones que
el asistente de código carga en las carpetas en las que trabaja: así no se convierte en VOX Desk
al trabajar en este repositorio.

## Solución de problemas

| Qué pasa | Qué hacer |
| --- | --- |
| `vox` no se reconoce como un comando | Está en el entorno virtual: usa `.\.venv\Scripts\vox.exe` desde la carpeta del repositorio, activa el entorno con `.\.venv\Scripts\Activate.ps1` o añade la [función de PowerShell](#comando-vox-en-powershell) |
| PowerShell no deja activar el entorno ni cargar el perfil | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, o usa los `.exe` de `.venv\Scripts`, que no lo necesitan |
| `py` no se reconoce o no encuentra Python 3.12 | Instala [Python 3.12](https://www.python.org/downloads/) con su lanzador. `py --list` enseña las versiones que hay |
| «falta la clave del proveedor» | La variable que dice `clave` en `[motor]` no está en `.env` ni en el entorno. Copia `.env.example` como `.env` y ponla en `VOXDESK_MOTOR_CLAVE` |
| «el proveedor rechazó la clave (401)» | La clave no es correcta o no es de ese proveedor |
| «el proveedor sigue respondiendo con su límite de peticiones (429)» | Espera un momento o sube `pausa_entre_peticiones` en `[motor]` |
| «el modelo no respondió en 120 s» | Sube `tiempo_maximo_respuesta` en `[motor]`, sobre todo con un modelo local grande |
| «no hay conexión con…» | Revisa `url_base`; si es un servidor local, que esté en marcha |
| El modelo no pasa la prueba de capacidad | VOX Desk arranca igual, con las mismas reglas de seguridad, pero puede entender peor las órdenes. `/modelo` dice qué falló, `/modelo probar` la repite; si sigue fallando, prueba otro modelo (ver [Cómo elegir](MODELOS.md#cómo-elegir)) |
| El logo se ve en texto | La terminal no dice que admite imágenes Sixel: hace falta Windows Terminal 1.22 o posterior, o `terminal.integrated.enableImages` en VS Code. `/logo` dice cómo se ve; con menos de 60 columnas va en una línea, y con la variable `NO_COLOR`, en texto. Ver [Terminales compatibles](INTERFAZ.md#terminales-compatibles) |
| `config.toml` tiene un error de sintaxis | El mensaje dice la línea. Corrígelo, o bórralo para que VOX Desk lo vuelva a crear |
| No encuentra el editor o el asistente de código | Pon su nombre del PATH o su ruta absoluta en `comando_editor` o `comando_asistente` |
| Clonar o instalar paquetes falla detrás de un proxy | `git`, pip y npm se ejecutan sin tu configuración: pon el proxy en la variable de entorno `HTTPS_PROXY` |
| «winget no está instalado en este equipo» | Instala o actualiza «Instalador de aplicación» desde Microsoft Store |
| «falta aceptar las condiciones de Microsoft Store en winget» | Escribe `winget list` en una terminal y acéptalas |
