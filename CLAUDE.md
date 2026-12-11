# Reglas de desarrollo para Claude Code

Este archivo contiene solo reglas para trabajar en el código de este repositorio. No es el
prompt de VOX Desk: ese está en `conocimiento/PROMPT.md`.

1. No modificar `conocimiento/`, `versiones/` ni los resultados ya generados en
   `evals/resultados/` sin permiso explícito del usuario. Esto incluye cambios de formato,
   de finales de línea o arreglos de avisos del linter.
2. No cambiar las entradas ni los resultados esperados de `evals/*.json` (`turnos`,
   `turno_confirmacion`, `proyectos_extra`, `esperado`).
3. Commits sin firma de Claude: sin `Co-Authored-By`, sin "Generated with Claude Code" y sin
   enlaces de sesión.
4. Ejecutar `pytest` antes de cada commit.
