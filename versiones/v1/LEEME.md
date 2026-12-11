# VOX Desk — V1 congelada

- **Fecha:** 2026-12-11
- **Hito:** cierre del Hito 2 (prototipo) / inicio del Hito 3 (evaluación y seguridad)

## Archivos copiados

Copias exactas, sin modificar, de la base de conocimiento del agente en el momento de congelar
la V1:

| Archivo en esta carpeta | Origen |
|---|---|
| `PROMPT.md` | `conocimiento/PROMPT.md` (prompt principal del agente) |
| `proyectos.md` | `conocimiento/proyectos.md` (proyectos registrados y rutinas) |
| `acciones.md` | `conocimiento/acciones.md` (catálogo de acciones permitidas) |

**Renombrado por seguridad:** el prompt principal se llamaba `CLAUDE.md` y se renombró a
`PROMPT.md` (aquí y en `conocimiento/`) antes de publicar el repositorio. Claude Code carga
automáticamente los `CLAUDE.md` de las carpetas en las que trabaja, y con ese nombre se
habría convertido en VOX Desk al trabajar en el repositorio. **El contenido no cambió:** es
idéntico, byte a byte, al de la V1.

La aplicación no lee esta carpeta: usa siempre los archivos de `conocimiento/`. Esta copia
sirve para comparar versiones posteriores del prompt con la V1.

## Pruebas

`python -m pytest` en Windows 11 con Python 3.12.0: **124 pruebas pasan**, 0 fallan.

Tras el renombrado a `PROMPT.md`, antes del primer commit: **126 pruebas pasan**, 0 fallan
(dos pruebas nuevas comprueban que el prompt se lee de `PROMPT.md` y que no queda ningún
`CLAUDE.md` en `conocimiento/` ni en `versiones/`).
