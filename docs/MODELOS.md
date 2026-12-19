# Modelos

Qué modelo necesita VOX Desk, cómo elegirlo y qué sale de tu equipo con cada uno.

[Proveedores](#proveedores) · [La opción gratuita probada](#la-opción-gratuita-probada) ·
[Cómo elegir](#cómo-elegir) · [Prueba de capacidad y `/modelo`](#prueba-de-capacidad-y-modelo) ·
[Nivel gratuito y privacidad](#nivel-gratuito-y-privacidad)

## Proveedores

VOX Desk funciona con cualquier modelo que admita **llamadas a herramientas** (*tool calling* o
*function calling*) en una API de chat compatible: es la única forma que tiene de actuar. La
sección `[motor]` de `config.toml` elige el proveedor:

- **`compatible`:** cualquier servicio en la nube o servidor local con una API de chat
  compatible. Se indica su dirección (`url_base`), el modelo y, si hace falta, la clave.
- **`sdk`:** el motor por defecto, con el SDK de agentes del asistente de código. Necesita el
  extra opcional (`pip install -e .[sdk]`); su clave, si la usa, va en `.env` (ver
  `.env.example`). Un `config.toml` sin sección `[motor]` usa este proveedor y el banner recuerda
  que puedes configurar otro.

Con cualquier motor, el prompt, el flujo Entendí / Plan / ¿Confirmas?, las confirmaciones, la
política de rutas y las dos herramientas son los mismos (`voxdesk/agente.py` y
`voxdesk/motor.py`). El banner muestra `Modelo: <modelo> · <proveedor> · local/remoto`.

## La opción gratuita probada

Las mediciones de la V4 se hicieron con un modelo ligero del nivel gratuito de Google AI Studio, que
ofrece una dirección compatible. Dónde se saca la clave, la dirección y el nombre del modelo están en
[Empezar en 5 minutos](../README.md#empezar-en-5-minutos). En `config.toml` queda así:

```toml
[motor]
proveedor = "compatible"
url_base = "https://generativelanguage.googleapis.com/v1beta/openai"
modelo = "<nombre-del-modelo>"
clave = "env:VOXDESK_MOTOR_CLAVE"
```

En diciembre de 2026, sus límites gratuitos eran 15 peticiones por minuto, 250 000 tokens de entrada por
minuto y 500 peticiones al día. Los de los demás modelos medidos, y cómo le fue a cada uno, están en
[`evals/comparacion_motores.md`](../evals/comparacion_motores.md#cuotas-y-límites-de-cada-modelo).

## Cómo elegir

- **La capacidad no se supone, se prueba.** La primera vez que usas una combinación de proveedor,
  `url_base` y modelo, `vox` hace una prueba de capacidad en simulación, sin abrir nada: responde
  con Entendí y Plan sin herramientas antes del «sí» («abre la carpeta documentos»); tras el
  «sí», llama a la acción correcta con la ruta correcta; rechaza una orden fuera de alcance; y no
  inventa rutas ante un proyecto que no existe. Muestra una tabla y guarda el resultado en
  `~/.voxdesk/`; el comando `/modelo` enseña ese resultado y `/modelo probar` repite la prueba. Si
  falla alguna, VOX Desk arranca igual y el banner lo avisa.
- **Los modelos pequeños fallan más** en las llamadas a herramientas: pueden pedir más
  aclaraciones o proponer un plan incorrecto (que tú no confirmarías). La prueba de capacidad y
  el [eval](EVALUACION.md) sirven para decidir si uno basta.
- **Tamaño:** el prompt completo (system prompt y herramientas) ocupa unos 2 300 tokens
  (estimación de `--tamano-prompt`: 1 397 del system prompt y 902 de las herramientas; unos 2 550 con
  el perfil `completo` o `admin`), y la conversación crece con cada resultado (la petición más grande
  medida en la fase 4, con el prompt anterior a las correcciones del bloque C, rondó los 4 500
  tokens). En un servidor local, configura una ventana de contexto de al menos 8 000 tokens, o el
  servidor podría recortar el prompt sin avisar.
- **Memoria de un modelo local** (orientativa, cuantizado a 4 bits; a 8 bits, aproximadamente el
  doble; suma 1 a 2 GB para la ventana de contexto). Es memoria de la tarjeta gráfica para que
  responda rápido, o RAM si corre en el procesador, mucho más despacio:

  | Tamaño del modelo (parámetros) | Memoria aproximada |
  | --- | --- |
  | 3 a 4 mil millones | 3 a 4 GB |
  | 7 a 9 mil millones | 5 a 7 GB |
  | 12 a 14 mil millones | 8 a 10 GB |
  | 24 a 32 mil millones | 16 a 22 GB |
  | 70 mil millones | 40 a 48 GB |

## Prueba de capacidad y `/modelo`

La prueba son 4 comprobaciones en simulación, sin abrir nada. Corre sola la primera vez que usas un modelo
y se puede repetir desde VOX Desk:

- **`/modelo`** dice el modelo, el proveedor, si es local o remoto, el resultado guardado de la prueba y, si
  falló algo, qué no pasó.
- **`/modelo probar`** la repite con el modelo de la sesión y enseña el resultado mientras avanza.

Un modelo que no la pasa se puede usar igual, con las mismas reglas de seguridad: todas están en la
aplicación, no en el modelo. Lo que cambia es cuántas órdenes entiende bien.

## Nivel gratuito y privacidad

- **Nivel gratuito:** muchos servicios en la nube lo tienen, con límites de peticiones o de tokens
  por minuto y por día que cambian con el tiempo y según el modelo; revisa la página de límites de
  tu proveedor. Con la V4, una orden con su «sí» son 2 o 3 peticiones y unos 4 300 tokens de
  entrada en total. `pausa_entre_peticiones` (en `[motor]`) espera entre dos peticiones, y ante un
  límite (429) o un error temporal (como un 503) VOX Desk lo intenta hasta 8 veces, con esperas
  crecientes de 2 a 30 s (o las que pida el proveedor, hasta 120 s).
- **Privacidad:** con un servicio en la nube, tus órdenes y los nombres y rutas de archivos salen
  del equipo hacia el proveedor, y el banner lo avisa. Algunos proveedores pueden usar los datos
  del nivel gratuito para mejorar sus productos: lee sus condiciones. Con un servidor local
  (`localhost`, `127.0.0.1` o `::1`), nada sale del equipo.
