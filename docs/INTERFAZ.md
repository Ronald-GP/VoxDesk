# Interfaz

Qué se ve, qué teclas y comandos hay y cómo ajustar el logo.

[Qué se ve](#qué-se-ve) · [Usar VOX Desk](#usar-vox-desk) ·
[Comandos de la aplicación](#comandos-de-la-aplicación) ·
[Opciones de arranque](#opciones-de-arranque) · [Copiar y desplazar](#copiar-y-desplazar) ·
[La sección `[interfaz]`](#la-sección-interfaz-campo-a-campo) ·
[Cambiar el logo sin reiniciar](#cambiar-el-logo-sin-reiniciar-logo) ·
[Terminales compatibles](#terminales-compatibles) · [Fluidez y consumo](#fluidez-y-consumo)

## Qué se ve

`vox` abre una interfaz a pantalla completa. De arriba abajo:

- **Cabecera:** el logo, el nombre con la versión, el modelo, el perfil, si el motor es remoto o
  local y la carpeta de trabajo.
- **Transcripción:** primero, los avisos del arranque en gris; después, cada orden y su respuesta.
  Mientras VOX Desk responde, muestra «…pensando». Guarda las últimas 5 000 líneas.
- **Caja de entrada:** las órdenes y las confirmaciones. Con una orden en curso no admite texto,
  salvo que la aplicación pida una confirmación: entonces indica qué espera (`sí / no` o
  `confirmo`).
- **Línea de estado:** el perfil, `/comando`, `/exit` y Esc
  («perfil estandar · /comando · /exit · Esc cancelar»; si no cabe, una versión más corta), si hay
  un Plan esperando tu «sí» y, al apagar o reiniciar, la cuenta atrás. Con `/logo medir on`, también
  la fluidez del logo.

### Los estados del logo

El logo dice qué está haciendo VOX Desk:

| Estado | Cuándo |
| --- | --- |
| Reposo | Espera una orden |
| Pensando | El modelo está respondiendo |
| Ejecutando | Hay una acción en marcha |
| Esperando | Te toca contestar: un Plan, una pregunta o una confirmación |

El logo es «Trazo»: una V a medio escribir con un cursor. Sus archivos están en
[`docs/identidad/`](identidad/): `logo-trazo.svg` (fijo) y `logo-trazo-animado.svg`, la coreografía de
arranque en bucle (5 s), que es la que se ve al principio del README. El nombre y el logo no están cubiertos por la licencia MIT del código:
[MARCA.md](MARCA.md).

### La marca de las órdenes

Cada orden tuya lleva delante el logo en pequeño, para distinguirla de las
respuestas. Con `marca = 2` ocupa dos filas. Donde el logo no puede ser una imagen, la marca es
`V▮` (o `V_`).

## Usar VOX Desk

`vox` (o `.\.venv\Scripts\python.exe -m voxdesk`) y escribe una orden. VOX Desk responde con
«Entendí / Plan / ¿Confirmas?»: contesta `sí` para ejecutar, `no` para cancelar o di qué cambiar.
Esc cancela lo que esté en curso, `/comando` lista los comandos y `/exit` termina. Hay ejemplos en
[Ejemplos de órdenes](ACCIONES.md#ejemplos-de-órdenes).

| Tecla | Qué hace |
| --- | --- |
| Esc o Ctrl+C | Cancela lo que esté en curso: la confirmación que se te pide, la orden, el texto a medio escribir o el Plan que espera tu «sí». Nunca cierra VOX Desk |
| Re Pág, Av Pág, flechas arriba y abajo | Desplazan la transcripción |
| Fin | Vuelve al final; a partir de ahí, la transcripción vuelve a seguir lo nuevo |
| `/exit` y Entrar | Cierra VOX Desk y deja la terminal como estaba |

**Al cancelar una orden**, una acción que ya está en marcha termina (no se corta a medias), pero no
empieza ninguna más ni se vuelve a llamar al modelo. La transcripción muestra «(Cancelado.)» y, si
alguna acción llegó a ejecutarse, «Se hizo: …» con cada una. Si lo que descartas es un Plan que
esperaba tu «sí», muestra «(Plan descartado.)». Un «sí» posterior no confirma nada de lo cancelado.

## Comandos de la aplicación

Una línea que empieza por `/` es un comando de VOX Desk: no se envía al modelo, no entra en la
conversación y no es una acción. Funcionan igual en la interfaz y en la consola clásica. `/comando`
los lista, una línea cada uno:

```text
Comandos de VOX Desk (no los recibe el modelo):
  /comando                    esta lista
  /logo [opciones] [guardar]  el logo: sin opciones, cómo está y qué admite
  /modelo [probar]            el modelo y su capacidad; probar repite la prueba
  /niveles                    qué permite cada nivel y dónde acaba tu perfil
  /perfil [nombre] [guardar]  tu perfil y qué permite; con un nombre, lo cambia
  /exit                       sale de VOX Desk
```

| Comando | Qué hace |
| --- | --- |
| `/comando` | La lista de arriba |
| `/logo` | La sección `[interfaz]` de esta sesión y lo que admite cada opción |
| `/logo <opciones>` | Cambia el logo hasta que cierres VOX Desk y recompone la cabecera al momento, sin repetir la animación de arranque. Varias opciones en la misma línea: `/logo imagen niveles 16 filas 5` (ver [Cambiar el logo sin reiniciar](#cambiar-el-logo-sin-reiniciar-logo)) |
| `/logo <opciones> guardar` | Además, escribe en la sección `[interfaz]` de `config.toml` lo que cambiaste y deja el resto del archivo igual, comentarios incluidos |
| `/modelo` | El modelo, el proveedor, si es local o remoto y el resultado guardado de la [prueba de capacidad](MODELOS.md#cómo-elegir) |
| `/modelo probar` | Repite la prueba de capacidad (4 comprobaciones en simulación, sin abrir nada) y enseña el resultado en la transcripción mientras avanza |
| `/niveles` | Las acciones por nivel, de 0 a 4, con la confirmación que pide cada uno, los niveles de cada perfil y una marca donde acaba el tuyo |
| `/perfil` | Un menú con los cuatro perfiles y el tuyo marcado. Si lo siguiente que escribes es `1`, `2` o `3` (o `3 guardar`), cambia a ese perfil; cualquier otra cosa cierra el menú y se atiende como siempre |
| `/perfil lectura`, `/perfil estandar`, `/perfil completo` | Lo mismo que `/perfil 1`, `/perfil 2` y `/perfil 3`. Cambia de perfil hasta que cierres VOX Desk. Subir pide «confirmo» por teclado; bajar, no. Un Plan sin contestar deja de valer |
| `/perfil <nombre> guardar` | Además, escribe esa línea en `config.toml` y deja el resto del archivo igual |
| `/exit` | Cierra VOX Desk |

`/perfil admin` (o `4` en el menú) no lo activa a propósito: ese perfil se activa editando
`config.toml` a mano. Un valor de `/logo` que no vale («/logo filas 9») se avisa en gris y no cambia
nada. En la consola clásica no hay cabecera: `/logo` solo enseña la configuración y, con `guardar`,
la escribe. Lo que VOX Desk sabe hacer no es un comando: pregúntaselo («qué puedes hacer»; es la
acción `ayuda`).

## Opciones de arranque

Solo dos: `vox` abre la interfaz a pantalla completa y `vox --clasico`
la consola de siempre, línea a línea. Con cualquier otra opción VOX Desk dice cuál no conoce y no
arranca; `vox --help` enseña las que hay. Lo demás se hace desde dentro, con los
[comandos de la aplicación](#comandos-de-la-aplicación): el logo con `/logo` y la prueba de
capacidad con `/modelo probar`.

**Consola clásica.** `vox --clasico`, o `modo = "clasica"` en `config.toml`, abre la consola de
siempre, línea a línea. También se usa, sin preguntar, cuando la entrada o la salida no son una
terminal. Los permisos, las confirmaciones y el registro son los mismos en las dos.

## Copiar y desplazar

VOX Desk no captura el ratón, así que seleccionar y copiar son los de tu
terminal: arrastra para seleccionar y copia con Ctrl+Mayús+C, con Ctrl+C mientras haya texto
seleccionado (Windows Terminal y VS Code) o con el botón derecho en Windows Terminal. Solo se puede
seleccionar lo que se ve: para copiar algo anterior, desplaza antes la transcripción. La rueda del
ratón la mueve en las terminales que la convierten en flechas (modo de desplazamiento alternativo,
que VOX Desk activa al abrir y desactiva al cerrar); en las demás, usa el teclado.

## La sección `[interfaz]`, campo a campo

La sección `[interfaz]` de `config.toml`, con sus valores por defecto:

```toml
[interfaz]
modo = "completa" # completa | clasica: la consola línea a línea
logo = "auto"     # auto | imagen | texto | ascii | linea | ninguno
animacion = true  # false: fotograma final sin animación
tinta = "auto"    # auto (según el fondo de la terminal) | un color "#rrggbb"
niveles = 8       # 8 | 16: tonos entre fondo y tinta en la paleta Sixel
filas = 4         # 4 | 5 | 6: alto del logo en filas de texto
marca = 1         # 1 | 2: alto de la marca de cada orden, en filas de texto
medir = false     # true: fps y procesador en la línea de estado
```

El logo es una imagen si la terminal dice que admite Sixel y, si no, texto; `linea` lo deja en una
línea y `ninguno` lo quita. `niveles`, `filas` y `marca` solo cambian la imagen; el logo en texto
ocupa siempre tres líneas. En la terminal de VS Code hay que activar
`terminal.integrated.enableImages`.

| Campo | Valores | Qué hace |
| --- | --- | --- |
| `modo` | `completa`, `clasica` | La interfaz a pantalla completa o la consola línea a línea. Solo se cambia en el archivo |
| `logo` | `auto` | Imagen si la terminal dice que admite Sixel; si no, texto |
| | `imagen` | Imagen aunque la terminal no lo diga (nunca sin terminal ni con `NO_COLOR`) |
| | `texto`, `ascii` | Tres líneas de texto; con `ascii`, solo caracteres ASCII |
| | `linea`, `ninguno` | En una línea, o sin logo |
| `animacion` | `true`, `false` | Con `false`, el logo se queda en su fotograma final |
| `tinta` | `auto`, `"#rrggbb"` | El color de la imagen. `auto` usa `#1d1d1f` si el fondo de la terminal es claro (luminancia relativa mayor que 0,5) y `#e6e6e6` si es oscuro o no se sabe |
| `niveles` | `8`, `16` | Tonos de la imagen, del fondo a la tinta. Con 16 los bordes son más suaves y cada fotograma ocupa más |
| `filas` | `4`, `5`, `6` | Alto de la imagen. Ocupa el doble de columnas, y el texto de la cabecera empieza en la columna 11, 13 o 15. La cabecera crece a costa de la transcripción |
| `marca` | `1`, `2` | Alto del logo que va delante de cada orden. Con 1, la orden empieza en la columna 4; con 2, en la 6 y con una línea en blanco debajo |
| `medir` | `false`, `true` | Enseña la fluidez en la línea de estado |

Con menos de 60 columnas, el logo va en una línea. Un valor que no vale se cambia por el de por defecto,
con un aviso.

## Cambiar el logo sin reiniciar: `/logo`

`/logo` enseña estos valores, salvo `modo`, y lo que admite cada
uno; con opciones los cambia para la sesión y la cabecera se recompone al momento, sin repetir la
animación de arranque. Se pueden dar varias en una línea:

```text
/logo auto | imagen | texto | ascii | linea | ninguno
/logo animacion on | off
/logo niveles 8 | 16
/logo filas 4 | 5 | 6
/logo marca 1 | 2
/logo tinta auto | #rrggbb
/logo medir on | off
/logo imagen niveles 16 filas 5 guardar
```

Con `guardar` al final, lo que cambiaste en la sesión queda escrito en `[interfaz]`; el resto de
`config.toml` no cambia. La imagen solo se vuelve a calcular si cambian `niveles`, `filas`, `marca`
o `tinta` (unas décimas de segundo); cambiar de versión del logo, la animación o el medidor es
inmediato.

## Terminales compatibles

| Terminal | El logo |
| --- | --- |
| Windows Terminal 1.22 o posterior | Como imagen |
| Terminal de VS Code | Como imagen, si se activa `terminal.integrated.enableImages` |
| Cualquier otra | Como imagen si dice que admite Sixel; si no, en texto (`V▮` en la marca de las órdenes, o `V_` si la codificación no tiene esos caracteres) |

`/logo` dice cómo se está viendo («Se ve: imagen»). Todo lo demás (órdenes, confirmaciones, comandos y
teclas) es igual en todas. Sin una terminal, con la entrada o la salida redirigidas, se usa la consola
clásica.

## Fluidez y consumo

`/logo medir on` (o `medir = true`) enseña abajo, antes de la carpeta, la media de los
últimos 2 s de los fotogramas por segundo del logo y del uso de procesador de VOX Desk (de un
núcleo; no incluye el de la terminal): por ejemplo, «30 fps · 1,2 % CPU». Empieza en «midiendo…» y
se oculta si la ventana es demasiado estrecha. Con `animacion = false` o sin logo da 0 fps: no hay
animación.

Medido en una pseudoconsola de Windows, en ciclos de procesador y en tanto por ciento de un núcleo, siempre
a 30 fotogramas por segundo:

| Estado | Consumo |
| --- | --- |
| Reposo | 0,98 % |
| Esperando | 1,25 % |
| Pensando | 1,59 % |
| Ejecutando | 1,46 % |
| Con `animacion = false` | 0,77 % |

Con 16 niveles o 6 filas el consumo no cambia de forma medible; cada fotograma ocupa más (de 1 177 a 2 279
bytes de media en «ejecutando»). Cómo se midió está en `CAMBIOS_V4.md`
([Consumo de procesador](../CAMBIOS_V4.md#consumo-de-procesador)).
