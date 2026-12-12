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

## Convenciones

- **Alias**: todas las formas en que el usuario nombra el proyecto al dictar (incluye errores
  de transcripción frecuentes).
- **Archivo principal**: el archivo que normalmente se abre primero.
- **Notas para Claude Code**: contexto que VOX Desk debe añadir a cualquier instrucción de
  programación sobre ese proyecto (lenguaje, framework, qué no tocar).

---

## Proyectos

### Calculadora solar
- **Alias:** calculadora, la calculadora, calculadora solar, calculadora sedeste, app de dimensionamiento
- **Ruta:** `C:/Users/sedes/Proyectos/Python/Calculadora solar`
- **Descripción:** Calculadora de dimensionamiento de sistemas fotovoltaicos (híbrido y On-Grid), empaquetada como APK Android.
- **Archivo principal:** `index.html`
- **Notas para Claude Code:** Proyecto web en HTML y JavaScript (no es Python); el archivo principal es `index.html`. No modificar las fórmulas de cálculo sin que el usuario lo pida expresamente; mostrar los cambios antes de aplicarlos.

### VOX Desk
- **Alias:** vox, vox desk, el asistente, voxdesk
- **Ruta:** `C:/Users/sedes/OneDrive/Desktop/Taller Ingeniería de prompts/voxdesk`
- **Descripción:** Este mismo agente (prototipo del Hito 2 del Taller de Ingeniería en Prompts).
- **Archivo principal:** `CLAUDE.md`
- **Notas para Claude Code:** Solo editar los archivos de `conocimiento/` cuando el usuario lo pida.

### Taller de Ingeniería en Prompts
- **Alias:** taller, carpeta del taller, tareas del itla, el curso
- **Ruta:** `C:/Users/sedes/OneDrive/Desktop/Taller Ingeniería de prompts`
- **Descripción:** Documentos y entregas del taller (Hito 1, Hito 2, presentaciones del docente).
- **Archivo principal:** `Hito 1 Proyecto Final VOX Desk.pdf`
- **Notas para Claude Code:** Carpeta de documentos, no de código. Abrir, no modificar.

### (Plantilla — copia y completa)
- **Alias:**
- **Ruta:** `C:/...`
- **Descripción:**
- **Archivo principal:**
- **Notas para Claude Code:**

---

## Rutinas

### Inicio de jornada de programación
- **Alias:** inicio de jornada, empezar a programar, arranca el día
- **Pasos:** abrir el proyecto indicado en VS Code → abrir el terminal integrado → iniciar Claude Code sin instrucción (el usuario la dicta después).
