# Guía de proyectos del usuario

> Favoritos de VOX Desk (opcional): alias cortos para rutas que usas mucho, una entrada por
> proyecto. No hace falta registrar nada: VOX Desk también abre la carpeta o el archivo cuya
> ruta absoluta le indiques, si la aplicación la permite (por ahora, dentro de tu carpeta
> personal y fuera de AppData y de las carpetas de credenciales). Con un alias de esta lista no
> tienes que dictar la ruta. Las rutas de esta lista deben existir y cumplir la misma regla.
> En Windows, usa barras `/` o dobles `\\`; las rutas con espacios van entre comillas en los
> comandos, VOX Desk ya lo hace.
>
> Cómo obtener una ruta: en el Explorador de archivos, clic derecho sobre la carpeta →
> "Copiar como ruta de acceso".
>
> Las entradas de este archivo son ejemplos. Para tus favoritos, copia este archivo como
> `proyectos.local.md` en esta misma carpeta (git lo ignora) y edítalo: si existe, VOX Desk lo
> usa en lugar de este.

## Convenciones

- **Alias**: todas las formas en que el usuario nombra el proyecto al dictar (incluye errores
  de transcripción frecuentes).
- **Archivo principal**: el archivo que normalmente se abre primero.
- **Notas para el asistente de código**: contexto que VOX Desk debe añadir a cualquier instrucción de
  programación sobre ese proyecto (lenguaje, framework, qué no tocar).

---

## Proyectos

### Mi web
- **Alias:** mi-web, mi web, la web
- **Ruta:** `C:/Users/<usuario>/Proyectos/mi-web`
- **Descripción:** Sitio web de ejemplo.
- **Archivo principal:** `index.html`
- **Notas para el asistente de código:** Proyecto web en HTML y JavaScript; el archivo principal es `index.html`. No modificar el diseño sin que el usuario lo pida expresamente; mostrar los cambios antes de aplicarlos.

### Mi app
- **Alias:** mi-app, mi app, la app
- **Ruta:** `C:/Users/<usuario>/Proyectos/mi-app`
- **Descripción:** Aplicación de ejemplo en Python.
- **Archivo principal:** `main.py`
- **Notas para el asistente de código:** Proyecto en Python. No modificar las pruebas sin que el usuario lo pida; mostrar los cambios antes de aplicarlos.

### (Plantilla — copia y completa)
- **Alias:**
- **Ruta:** `C:/...`
- **Descripción:**
- **Archivo principal:**
- **Notas para el asistente de código:**

---

## Rutinas

### Inicio de jornada de programación
- **Alias:** inicio de jornada, empezar a programar, arranca el día
- **Pasos:** abrir el proyecto indicado en VS Code → abrir el terminal integrado → iniciar el asistente de código sin instrucción (el usuario la dicta después).
