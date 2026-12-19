"""Las acciones de VOX Desk: qué hace cada acción del catálogo y cómo la ve el modelo (V4).

- El catálogo y la puerta única de ejecución (niveles de riesgo, perfil, confirmaciones,
  caducidad, reintento, deshacer y registro) están en catalogo.py; la política de rutas, en
  politica.py. Aquí está lo propio de cada acción: cómo valida su destino y qué comando arma.
- El modelo ve dos herramientas, `listar_acciones(accion?)` y `ejecutar_accion(accion,
  parametros)`, generadas desde el catálogo. Si llama a una herramienta con el nombre de una
  acción («buscar»), la aplicación la trata como ejecutar_accion con esa acción, por la misma
  puerta y con los mismos niveles y confirmaciones, y lo anota en el resultado como «llamada
  normalizada» (`Resultado.accion_normalizada`, que el eval cuenta). Cualquier otro nombre se
  rechaza sin ejecutar nada.
- Acciones: ayuda (0), buscar (0), abrir_carpeta (1), abrir_archivo (1),
  abrir_proyecto_editor (1), iniciar_asistente (2), listar_aplicaciones (0), abrir_aplicacion (1),
  abrir_configuracion (1), crear_carpeta (2), crear_archivo_texto (2), renombrar (2), mover (2),
  copiar (2), ordenar (2), info_equipo (0), que_hice_hoy (0) y deshacer (el nivel de lo que
  deshace). Fase 5: editar_texto (3), enviar_a_papelera (3), vaciar_papelera (3), cache_dns (2),
  bloquear_pantalla (2), suspender (2), limpiar_temporales (3), cache_store (3), apagar (3),
  reiniciar (3), sfc_scannow (4) y dism_restaurar (4). No hay comando libre: las de
  mantenimiento son programas de System32 con argumentos fijos (`MANTENIMIENTO`, `ELEVADOS`).
  Nada se borra para siempre salvo al deshacer lo que creó VOX Desk, al limpiar los temporales
  (en Python, solo dentro de %TEMP%) y al vaciar la Papelera. Fase 6: clonar_repositorio (2),
  analizar_dependencias (0), instalar_programa (3), instalar_paquetes (3) y desinstalar_programa
  (3).
- Repositorios (fase 6): clonar_repositorio solo acepta https://github.com/<usuario>/<repositorio>
  y la carpeta que dijo el usuario (si no la dijo, pregunta); la vista previa sale de la API pública
  de GitHub y sin licencia reconocible pide «confirmo». git se llama sin la configuración del
  usuario, sin hooks, filtros ni credenciales (repositorios.py) y nada de lo clonado se ejecuta.
  Deshacer lo envía a la Papelera si sigue intacto (`politica.motivos_de_un_clon`); lo que instaló
  VOX Desk dentro no cuenta como cambio. analizar_dependencias (dependencias.py) solo lee.
- Instalar (fase 6): un programa por acción, por su id exacto de winget (winget.py); desinstalar,
  solo los que constan en `registro.RegistroInstalados`. Paquetes, solo dentro de un repositorio que
  clonó VOX Desk, con pip en un .venv suyo o con npm sin scripts (paquetes.py). Todo con una vista
  previa y «confirmo»; nunca un instalador descargado ni un script.
- Archivos de riesgo alto (fase 5): editar_texto guarda antes una copia de seguridad;
  enviar_a_papelera solo envía lo que creó VOX Desk, no cambió y no es importante
  (`politica.motivos_importante`), y siempre a la Papelera de reciclaje (papelera.py).
- Mantenimiento (fase 5): apagar y reiniciar esperan una cuenta atrás de 30 s que se cancela con
  cualquier tecla; las de nivel 4 se lanzan con la elevación de Windows (`_lanzar_elevado`), en
  una consola visible, y solo con el perfil admin.
- Archivos de riesgo medio (fase 4; las operaciones están en archivos.py): origen y destino pasan
  por la política de rutas; nunca se sobrescribe (si el destino existe, la acción devuelve el
  conflicto y no hace nada); los nombres se validan; no se mueven ni renombran las carpetas
  permitidas ni las conocidas, ni repositorios git con cambios sin confirmar, ni archivos en uso;
  lo que está solo en la nube no se descarga. La segunda confirmación (nivel 2) muestra la vista
  previa con origen y destino; ordenar más de 50 archivos pide además «confirmo». Cada acción
  devuelve su inverso (`catalogo.Inverso`) y lo que crea VOX Desk queda en
  ~/.voxdesk/creados.jsonl (`registro.RegistroCreados`).
- VOX Desk no redacta contenido: crear_archivo_texto solo escribe un texto que el usuario dictó
  en sus turnos, palabra por palabra (`filtro.es_dictado`), de 2 000 caracteres como máximo.
- `ayuda` responde a las preguntas sobre el propio VOX Desk (qué puede hacer, qué no, qué rutas
  están protegidas) con el catálogo y la política de rutas, generados desde el código.
- Destino de las que abren algo: `ruta`, una ruta absoluta (la que dio el usuario, la de una
  carpeta conocida o un resultado de buscar) o el nombre de una carpeta conocida (carpetas.py).
  Todo pasa por la política de rutas antes de ejecutar nada.
- `subprocess` recibe siempre una lista de argumentos, nunca una cadena para un shell; cada
  programa se lanza por su ruta absoluta (`candidatos_de_comando`) y las consultas usan comandos
  fijos (`_consultar`). Del texto del modelo solo llegan a un comando, cada uno como un argumento
  más, la instrucción para el asistente, saneada, la dirección de un repositorio, rehecha a partir
  de su usuario y su nombre ya validados, y el id de un programa, que winget conoce.
- El asistente de código se lanza con argumentos_asistente de config.toml (por defecto
  `--permission-mode plan`, `MODO_PERMISOS_PLAN`): propone los cambios antes de aplicarlos.
- Su instrucción pasa por el filtro de filtro.py: con algo que parezca una clave, se rechaza; con
  un verbo destructivo o una frase de seis o más palabras copiada de los resultados de la
  aplicación (y no de lo que escribió el usuario), la confirmación sube al nivel 3: vista previa
  con esa parte resaltada y «confirmo».
- Las aplicaciones son las del menú Inicio (aplicaciones.py): se abre su acceso directo o su
  AppID, nunca un programa por una ruta. La Configuración de Windows, solo las páginas de
  `PAGINAS_CONFIGURACION`.
- Modo simulación (`simular=True`, para el eval): todas las validaciones se aplican igual, pero
  el comando final se anota en `simulados` en lugar de ejecutarse, y las confirmaciones de la
  aplicación se responden solas (quedan en `confirmaciones_automaticas`). Las operaciones de
  archivos solo se hacen de verdad con `operar_en_simulacion` (el eval, dentro de su carpeta
  temporal, que es su única raíz); si no, se anotan y no tienen deshacer.
"""

from __future__ import annotations

import codecs
import difflib
import hashlib
import json
import os
import time
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path, PureWindowsPath
from typing import Any

from . import filtro, paquetes, winget
from .aplicaciones import Aplicacion, Menu, elegir, es_nombre_de_aplicacion, filtrar
from .archivos import (
    CRITERIOS,
    EXTENSIONES_DE_TEXTO,
    NOMBRES_RESERVADOS,
    MAXIMO_BYTES_COPIA,
    MAXIMO_ARCHIVOS_COPIA,
    MAXIMO_CONTENIDO,
    MAXIMO_SIN_CONFIRMO,
    PlanOrdenar,
    archivo_en_uso,
    borrar_carpeta_vacia,
    borrar_lo_creado,
    carpeta_vacia,
    copiar_archivo,
    copiar_carpeta,
    describir_saltados,
    es_enlace,
    hash_archivo,
    hash_carpeta,
    hash_de,
    huella,
    mover,
    nombre_de_texto,
    nombre_libre,
    PlanLimpieza,
    limpiar_temporales,
    planear_limpieza,
    planear_ordenar,
    reescribir,
    revisar,
    validar_nombre,
)
from .buscar import TIPOS, buscar, es_solo_en_la_nube, normalizar_nombre, texto_del_resultado
from .carpetas import CarpetaConocida, Resolver, carpetas_conocidas, clave_de, nombrada_en
from .catalogo import (
    NIVELES,
    Accion,
    Catalogo,
    FaltaDato,
    Inverso,
    Parametro,
    ParametrosInvalidos,
    Preparada,
    Puerta,
    Resolucion,
    accion_deshacer,
    accion_que_hice_hoy,
    detalle_para_el_modelo,
    forma_de_nombre,
    id_de_accion,
)
from .catalogo import herramientas as herramientas_del_catalogo
from .config import ARGUMENTOS_ASISTENTE, Configuracion, configuracion_activa
from .dependencias import COMANDOS_DE_VERSION, analizar, texto_del_analisis
from .equipo import TEMAS, Equipo, validar_host
from .papelera import ErrorPapelera, PapeleraDeWindows, PapeleraSimulada
from .registro import RegistroCreados, RegistroInstalados, carpeta_de_respaldos
from .politica import (
    ARCHIVOS_PROTEGIDOS,
    CARPETAS_PROTEGIDAS,
    EXTENSIONES_EJECUTABLES,
    PROTEGIDAS,
    ZONAS_PROTEGIDAS,
    AccionRechazada,
    RutaNoEncontrada,
    RutaNoPermitida,
    archivo_protegido,
    dentro_de,
    es_raiz,
    exigir_archivo_permitido,
    exigir_existencia,
    motivos_de_un_clon,
    motivos_importante,
    politica_de_ruta,
    sin_caracteres_prohibidos,
)
from .repositorios import (
    LICENCIAS,
    TIEMPO_CLONAR_S,
    TIEMPO_ESTADO_S,
    EstadoDelClon,
    Ficha,
    GitHubNoResponde,
    Repositorio,
    RepositorioNoExiste,
    argumentos_de_clonar,
    argumentos_de_estado,
    consultar_github,
    entorno_de_git,
    leer_estado,
    leer_ficha,
    leer_url,
    una_linea,
)
from .winget import Programa, WingetSimulado

# Las dos herramientas que ve el modelo.
HERRAMIENTAS = ("listar_acciones", "ejecutar_accion")

# Programas fijos de Windows. El editor y el asistente de código salen de config.toml
# (comando_editor y comando_asistente): ver `candidatos_de_comando`.
EJECUTABLES: dict[str, tuple[str, ...]] = {
    "explorer": ("explorer.exe",),
    "wt": ("wt.exe",),
    # Mantenimiento (fase 5): siempre los de System32, nunca uno del PATH con el mismo nombre.
    "ipconfig": ("%SystemRoot%\\System32\\ipconfig.exe",),
    "rundll32": ("%SystemRoot%\\System32\\rundll32.exe",),
    "wsreset": ("%SystemRoot%\\System32\\WSReset.exe",),
    "shutdown": ("%SystemRoot%\\System32\\shutdown.exe",),
    "cmd": ("%SystemRoot%\\System32\\cmd.exe",),
}

# Mantenimiento (fase 5): cada acción es un programa fijo con argumentos fijos; ningún texto del
# modelo entra en ellos (las acciones no tienen parámetros).
MANTENIMIENTO: dict[str, tuple[str, tuple[str, ...]]] = {
    "cache_dns": ("ipconfig", ("/flushdns",)),
    "bloquear_pantalla": ("rundll32", ("user32.dll,LockWorkStation",)),
    "suspender": ("rundll32", ("powrprof.dll,SetSuspendState", "0,1,0")),
    "cache_store": ("wsreset", ()),
    "apagar": ("shutdown", ("/s", "/t", "0")),
    "reiniciar": ("shutdown", ("/r", "/t", "0")),
}
# Nivel 4: con la elevación de Windows (UAC), en una consola visible que se queda abierta (/k)
# con la salida del comando.
ELEVADOS: dict[str, tuple[str, str]] = {
    "sfc_scannow": ("cmd", "/k sfc /scannow"),
    "dism_restaurar": ("cmd", "/k DISM /Online /Cleanup-Image /RestoreHealth"),
}
# Lo que tiene que nombrar el Plan que confirmó el usuario (una de ellas) para cada acción sin
# parámetros: un «sí» a otro Plan no vale para apagar el equipo.
NOMBRES_EN_EL_PLAN: dict[str, tuple[str, ...]] = {
    "cache_dns": ("dns",),
    "bloquear_pantalla": ("bloquear", "bloquea", "bloqueo"),
    "suspender": ("suspender", "suspende", "suspensión", "suspension"),
    "limpiar_temporales": ("temporales",),
    "cache_store": ("store", "tienda"),
    "apagar": ("apagar", "apaga", "apagado"),
    "reiniciar": ("reiniciar", "reinicia", "reinicio"),
    "sfc_scannow": ("sfc",),
    "dism_restaurar": ("dism",),
}
CUENTA_ATRAS_S = 30
SW_SHOWNORMAL = 1
CAMPO_DE_CONFIG = {"editor": "comando_editor", "asistente": "comando_asistente"}

# Páginas de Configuración de Windows que se pueden abrir: clave, nombre visible y dirección.
PAGINAS_CONFIGURACION: dict[str, tuple[str, str]] = {
    "red": ("Red e Internet", "ms-settings:network-status"),
    "wifi": ("Wi-Fi", "ms-settings:network-wifi"),
    "bluetooth": ("Bluetooth", "ms-settings:bluetooth"),
    "pantalla": ("Pantalla", "ms-settings:display"),
    "sonido": ("Sonido", "ms-settings:sound"),
    "windowsupdate": ("Windows Update", "ms-settings:windowsupdate"),
    "almacenamiento": ("Almacenamiento", "ms-settings:storagesense"),
    "aplicaciones": ("Aplicaciones instaladas", "ms-settings:appsfeatures"),
    "impresoras": ("Impresoras y escáneres", "ms-settings:printers"),
    "energia": ("Energía y batería", "ms-settings:powersleep"),
    "notificaciones": ("Notificaciones", "ms-settings:notifications"),
    "personalizacion": ("Personalización", "ms-settings:personalization"),
}
# Otras formas de nombrarlas (sin tildes, sin espacios ni guiones).
ALIAS_PAGINAS = {
    "internet": "red", "redeinternet": "red", "network": "red", "wireless": "wifi",
    "display": "pantalla", "sound": "sonido", "audio": "sonido", "actualizaciones": "windowsupdate",
    "update": "windowsupdate", "storage": "almacenamiento", "apps": "aplicaciones",
    "impresora": "impresoras", "printers": "impresoras", "energiaybateria": "energia",
    "power": "energia", "bateria": "energia", "notifications": "notificaciones",
    "personalization": "personalizacion", "fondo": "personalizacion",
}
MAXIMO_APLICACIONES_LISTADAS = 40
# Argumentos por defecto del asistente (argumentos_asistente de config.toml): el asistente de
# código se inicia en modo plan, propone los cambios y el usuario los aprueba antes de aplicarlos.
MODO_PERMISOS_PLAN = ARGUMENTOS_ASISTENTE

MAX_INSTRUCCION = 2000
TIEMPO_LIMITE_S = 30
TIEMPO_VERSION_S = 10  # `programa --version`
VIGENCIA_FICHA_S = 300.0  # las de GitHub y winget: entre el Plan y su «sí» no se piden dos veces
SIN_DESHACER = "no tiene deshacer: abrir algo no se puede deshacer (ciérralo tú si quieres)"
SIN_DESHACER_MANTENIMIENTO = "no tiene deshacer: es una acción de mantenimiento de Windows"
# Lo que VOX Desk no hace (acción ayuda).
NO_HACE = ("borrar archivos o carpetas para siempre (solo envía a la Papelera de reciclaje un "
           "archivo que creó él, que no cambió y que no es importante, y deshace lo que creó si "
           "no ha cambiado), sobrescribir nada (editar un texto guarda antes una copia de "
           "seguridad), instalar algo que no esté en winget, PyPI o npm, desinstalar lo que no "
           "instaló él, ejecutar comandos, instaladores o programas que no estén en su "
           "catálogo ni nada de un repositorio clonado, git push, cambiar la configuración de "
           "Windows (solo abre sus páginas), "
           "usar permisos de administrador (salvo sfc y DISM con el perfil admin; un instalador de "
           "winget puede pedírtelos en una ventana de Windows), ni manejar contraseñas o claves")
SIN_DESHACER_SIMULADO = "no tiene deshacer: era una simulación y no se tocó nada"
# Cómo puede nombrar el Plan el criterio de ordenar (una de ellas).
PALABRAS_DEL_CRITERIO = {"tipo": ("tipo", "tipos", "extensión", "extensiones", "categoría",
                                  "categorías"),
                         "fecha": ("fecha", "fechas", "mes", "meses")}
# Estado de git de un repositorio: (tiene cambios sin confirmar, detalle); None si no se pudo
# comprobar con seguridad.
EstadoGit = Callable[[Path], tuple[bool | None, str]]
# Fase 6: quien ejecuta git o winget (argumentos sin el programa y segundos como máximo), quien
# consulta la API de GitHub (usuario y repositorio) y quien dice la versión de un programa (None: no
# está).
EjecutarGit = EjecutarWinget = Callable[[list[str], float], subprocess.CompletedProcess]
ConsultarGitHub = Callable[[str, str], dict[str, Any]]
VersionDe = Callable[[str], str | None]
# Errores de Windows al abrir una aplicación: permisos cancelados (UAC) o destino que no existe.
_PERMISOS_CANCELADOS = {5, 740, 1223}
_NO_EXISTE = {2, 3, 1155}

Confirmar = Callable[[str], Any]


# Al modelo, tras un resultado con una lista que la aplicación ya enseña ella.
YA_EN_PANTALLA = "(La aplicación ya enseña esa lista al usuario: no la repitas.)"


@dataclass(frozen=True)
class Resultado:
    texto: str
    es_error: bool = False
    # Cómo deshacer lo que acaba de hacer (acciones de archivos); la puerta lo guarda.
    inverso: Inverso | None = None
    # Llamada normalizada: el modelo llamó a la acción como si fuera una herramienta («buscar»)
    # y se ejecutó como ejecutar_accion con esta acción y estos parámetros.
    accion_normalizada: str | None = None
    parametros_normalizados: Any = None
    # Fase 5, A1: la llamada quedó en espera del «sí» con un Plan generado por la aplicación, o
    # la aplicación la ejecutó tras ese «sí» (`por_la_app`).
    plan_de_la_app: bool = False
    por_la_app: bool = False
    # Lo que la aplicación enseña siempre al usuario, lo repita el modelo o no.
    pantalla: str = ""


# ---------------------------------------------------------------- raíces y programas

def raices_permitidas() -> list[Path]:
    """Carpetas dentro de las cuales VOX Desk puede abrir algo.

    Salen de la configuración (raices_permitidas de config.toml, ya validadas); si no hay
    ninguna, la carpeta personal. Todo el código las pide a esta función. La carpeta temporal
    del eval no está aquí: solo la añade `voxdesk.eval.AccionesEval` a sus propias acciones.
    """
    return configuracion_activa().raices_permitidas()


def _es_ruta(comando: str) -> bool:
    return bool(os.path.dirname(comando)) or any(c in comando for c in "\\/") \
        or comando.startswith("~")


def candidatos_de_comando(valor: str, asistente: bool = False) -> tuple[str, ...]:
    """Candidatos de un comando de config.toml, en orden de preferencia.

    - Ruta absoluta (admite ~ y %VARIABLES%): solo esa ruta, si existe.
    - Nombre con extensión (cursor.exe): ese nombre en el PATH.
    - Nombre sin extensión (code): nombre.cmd y nombre.exe en el PATH, nunca el nombre a secas:
      en Windows, shutil.which("code") puede devolver el script `code` sin extensión de VS Code
      o de npm, que CreateProcess no puede ejecutar ([WinError 193]).
    - Solo para el asistente, como último recurso: %APPDATA%\\npm\\<nombre>.cmd y
      %USERPROFILE%\\.local\\bin\\<nombre>.exe, construidas con las variables de entorno.
    """
    valor = valor.strip()
    if _es_ruta(valor):
        return (valor,)
    base, extension = os.path.splitext(valor)
    nombres = (valor,) if extension else (f"{valor}.cmd", f"{valor}.exe")
    if not asistente:
        return nombres
    base = base if extension else valor
    return nombres + (rf"%APPDATA%\npm\{base}.cmd", rf"%USERPROFILE%\.local\bin\{base}.exe")


def sanear_instruccion(texto: str) -> str:
    """Prepara la instrucción para `wt ... <asistente> "<instrucción>"`.

    `;` separa comandos en Windows Terminal y `" & | < > ^ % !` son especiales para cmd.exe
    (el asistente suele ser un .cmd), así que se sustituyen o se quitan. Los saltos de línea
    pasan a espacios.
    """
    if not isinstance(texto, str):
        raise AccionRechazada("La instrucción para el asistente de código debe ser texto.")
    limpio = " ".join(texto.split())
    limpio = limpio.replace('"', "'").replace(";", ",").replace("&", " y ")
    limpio = "".join(c for c in limpio if c not in "|<>^%!")
    limpio = " ".join(limpio.split())
    if len(limpio) > MAX_INSTRUCCION:
        raise AccionRechazada(
            f"La instrucción para el asistente de código es demasiado larga ({len(limpio)} caracteres; "
            f"máximo {MAX_INSTRUCCION}). Resúmela."
        )
    return limpio


# Fase 5, A2: la instrucción para el asistente la compone la aplicación (C2 omitía la carpeta).
INSTRUCCION_COMPUESTA = ("En la carpeta {carpeta}: {tarea}. No modifiques nada fuera de esta "
                         "carpeta. Muéstrame los cambios antes de aplicarlos.")
_YA_PIDE_VER = re.compile(r"[\s.,;:]*(?:y\s+)?mu[eé]strame\s+los\s+cambios\s+antes\s+de\s+"
                          r"aplicarlos[\s.!]*$", re.IGNORECASE)


def componer_instruccion(carpeta: Path, tarea: str) -> str:
    """La instrucción final: la carpeta, la tarea del modelo y los límites fijos."""
    limpia = _YA_PIDE_VER.sub("", " ".join(str(tarea).split())).strip().rstrip(" .,;:")
    return INSTRUCCION_COMPUESTA.format(carpeta=carpeta, tarea=limpia)


def _mostrar(argv: list[str]) -> str:
    """Comando en forma legible, como en el catálogo: code "C:\\ruta"."""
    partes = [Path(argv[0]).stem]
    for arg in argv[1:]:
        partes.append(f'"{arg}"' if (" " in arg or not arg) else arg)
    return " ".join(partes)


def _consultar(argv: list[str], carpeta: Path | None = None, limite: float = TIEMPO_LIMITE_S,
               entorno: Mapping[str, str] | None = None) -> str:
    """Salida de un comando fijo de consulta (Get-StartApps, tasklist). Lista y sin shell."""
    proceso = subprocess.run(
        argv,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=limite,
        check=False,
        cwd=carpeta,
        env=entorno,
    )
    if proceso.returncode != 0:
        raise OSError(f"{Path(argv[0]).stem} terminó con el código {proceso.returncode}")
    return proceso.stdout or ""


def _lanzar(argv: list[str]) -> subprocess.CompletedProcess:
    """Lanza un programa. Con `_consultar` y `_correr`, los únicos puntos del programa que llaman a
    subprocess: siempre con lista y sin shell."""
    return subprocess.run(
        argv,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        errors="replace",
        timeout=TIEMPO_LIMITE_S,
        check=False,
    )


def _del_path(nombre: str) -> str | None:
    """La ruta de un programa en las carpetas del PATH. No mira la carpeta actual, como sí hace
    Windows: VOX Desk puede haberse abierto dentro de un repositorio ajeno."""
    extensiones = (".exe", ".cmd", ".bat") if sys.platform == "win32" else ("",)
    for carpeta in os.environ.get("PATH", "").split(os.pathsep):
        carpeta = carpeta.strip('"')
        for extension in extensiones if os.path.isabs(carpeta) else ():
            ruta = os.path.join(carpeta, nombre + extension)
            if os.path.isfile(ruta) and os.access(ruta, os.X_OK):
                return ruta
    return None


def _correr(argv: list[str], limite: float, entorno: Mapping[str, str] | None = None,
            carpeta: Path | None = None) -> subprocess.CompletedProcess:
    """Ejecuta un programa que puede tardar (git, winget, pip, npm), sin abrir una ventana, y
    devuelve lo que escribió. Si se agota el tiempo, o con Ctrl+C, lo termina con los procesos que
    haya abierto (el que descarga no es git, sino un hijo suyo) y relanza el error. La salida va a
    archivos temporales: con tuberías, esperaría a esos hijos."""
    aparte = ({"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32"
              else {"start_new_session": True})
    with tempfile.TemporaryFile() as salida, tempfile.TemporaryFile() as errores:
        proceso = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=salida, stderr=errores,
                                   env=entorno, cwd=carpeta, **aparte)
        try:
            codigo = proceso.wait(limite)
        except BaseException:
            if sys.platform == "win32":
                _lanzar([os.path.expandvars("%SystemRoot%\\System32\\taskkill.exe"), "/PID",
                         str(proceso.pid), "/T", "/F"])
            else:
                os.killpg(proceso.pid, signal.SIGKILL)
            proceso.wait(TIEMPO_LIMITE_S)
            raise
        textos = []
        for archivo in (salida, errores):
            archivo.seek(0)
            textos.append(archivo.read().decode("utf-8", errors="replace"))
    return subprocess.CompletedProcess(argv, codigo, *textos)


def _git(argumentos: list[str], limite: float) -> subprocess.CompletedProcess:
    """git instalado en el equipo. Sin él, `AccionRechazada` con cómo instalarlo."""
    ejecutable = _del_path("git")
    if ejecutable is None:
        raise AccionRechazada("git no está instalado en este equipo (no está en el PATH). "
                              "Instálalo desde https://git-scm.com/downloads y repite la orden.")
    return _correr([ejecutable, *argumentos], limite, entorno_de_git(os.environ))


def _winget(argumentos: list[str], limite: float) -> subprocess.CompletedProcess:
    """winget instalado en el equipo. Sin él, `AccionRechazada` con cómo instalarlo."""
    ejecutable = _del_path("winget")
    if ejecutable is None:
        raise AccionRechazada(winget.NO_ESTA)
    proceso = _correr([ejecutable, *argumentos], limite)
    if argumentos[0] == "install":
        _actualizar_path()
    return proceso


def _actualizar_path() -> None:
    """Un instalador cambia el PATH de Windows, pero no el de los programas abiertos: suma al de VOX
    Desk las carpetas nuevas, para encontrar lo que se acaba de instalar."""
    import winreg
    carpetas = os.environ.get("PATH", "").split(os.pathsep)
    for raiz, clave in ((winreg.HKEY_LOCAL_MACHINE,
                         r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
                        (winreg.HKEY_CURRENT_USER, "Environment")):
        try:
            with winreg.OpenKey(raiz, clave) as abierta:
                valor = str(winreg.QueryValueEx(abierta, "Path")[0])
        except OSError:
            continue
        carpetas += os.path.expandvars(valor).split(os.pathsep)
    os.environ["PATH"] = os.pathsep.join(dict.fromkeys(c for c in carpetas if c))


class InstaladorDelEquipo:
    """Python, pip y npm instalados en el equipo. `paquetes.InstaladorSimulado` hace sus veces en el
    eval y en las pruebas."""

    @staticmethod
    def python() -> list[str] | None:
        """Con qué se crea un .venv: el lanzador de Windows (py -3) o, sin él, python."""
        if _version_instalada("Python") is None:
            return None
        lanzador = _del_path("py")
        if lanzador:
            return [lanzador, "-3"]
        rutas = [r for r in (_del_path("python"), _del_path("python3")) if r]
        # El último, el de la Store: puede ser el «python» de Windows que solo lleva a ella.
        rutas.sort(key=lambda r: Path(r).parent.name.casefold() == "windowsapps")
        return rutas[:1] or None

    @staticmethod
    def npm() -> list[str] | None:
        """npm sin pasar por npm.cmd: cmd.exe buscaría «node» antes en la carpeta del proyecto."""
        node, npm = _del_path("node"), _del_path("npm")
        programa = Path(npm or "").parent / "node_modules" / "npm" / "bin" / "npm-cli.js"
        return [node, str(programa)] if node and npm and programa.is_file() else None

    @staticmethod
    def correr(argv: list[str], carpeta: Path, limite: float,
               entorno: Mapping[str, str]) -> subprocess.CompletedProcess:
        return _correr(argv, limite, entorno, carpeta)


def _version_instalada(programa: str) -> str | None:
    """La versión de un programa de `COMANDOS_DE_VERSION`: vacía si está pero no la dice; None si
    no está. El comando es fijo y corre en la carpeta del propio programa, no en la del proyecto."""
    estado = None
    for nombre, opcion in COMANDOS_DE_VERSION[programa]:
        ejecutable = _del_path(nombre)
        if ejecutable is None:
            continue
        carpeta = Path(ejecutable).parent
        try:
            salida = _consultar([ejecutable, opcion], carpeta=carpeta, limite=TIEMPO_VERSION_S,
                                entorno={**os.environ, **paquetes.SIN_INSTALAR_PYTHON})
        except (OSError, subprocess.SubprocessError):
            # Windows trae un «python» que solo lleva a la Store: no está instalado.
            if carpeta.name.casefold() != "windowsapps":
                estado = ""
            continue
        version = re.search(r"\d+(?:\.\d+)+", salida)
        return version[0] if version else ""
    return estado


def _lanzar_elevado(programa: str, parametros: str) -> int:
    """La única llamada a ShellExecuteW: `programa` con la elevación de Windows (UAC, «runas»),
    en una ventana visible, nunca en segundo plano. Devuelve su código (más de 32: lanzado)."""
    import ctypes
    return int(ctypes.windll.shell32.ShellExecuteW(None, "runas", programa, parametros, None,
                                                   SW_SHOWNORMAL))


def cuenta_atras_en_consola(segundos: int, aviso: str) -> bool:
    """Cuenta atrás visible en la consola. True si llega a cero; False si el usuario pulsa
    cualquier tecla. Sin una consola de Windows no se puede cancelar: devuelve False (en la
    duda, no se apaga)."""
    if sys.platform != "win32" or not sys.stdin or not sys.stdin.isatty():
        print(f"{aviso}: no puedo mostrar una cuenta atrás que se pueda cancelar; se cancela.")
        return False
    import msvcrt
    while msvcrt.kbhit():
        msvcrt.getwch()
    fin = time.monotonic() + segundos
    while (restante := fin - time.monotonic()) > 0:
        print(f"\r{aviso} en {int(restante) + 1:2d} s. Pulsa cualquier tecla para cancelar. ",
              end="", flush=True)
        if msvcrt.kbhit():
            msvcrt.getwch()
            print("\nCancelado: no se hace nada.")
            return False
        time.sleep(0.1)
    print()
    return True


def temporales_del_sistema() -> Path:
    """La carpeta de temporales del usuario (%TEMP%), resuelta por la aplicación: solo vale si
    es una carpeta llamada Temp (o Tmp) dentro de la carpeta personal."""
    valor = os.environ.get("TEMP") or os.environ.get("TMP") or tempfile.gettempdir()
    carpeta = Path(valor).resolve()
    casa = Path.home().resolve()
    if (carpeta.name.casefold() not in ("temp", "tmp") or not dentro_de(carpeta, casa)
            or carpeta == casa or not carpeta.is_dir()):
        raise AccionRechazada(f'%TEMP% es "{carpeta}", que no parece la carpeta de temporales '
                              "de tu usuario: VOX Desk no limpia nada.")
    return carpeta


def _abrir_con_predeterminado(ruta: Path) -> None:
    """Abre un archivo con su programa predeterminado de Windows."""
    os.startfile(str(ruta))  # noqa: S606 — ruta ya validada y sin extensión ejecutable


# ---------------------------------------------------------------- parámetros del catálogo

P_RUTA = Parametro("ruta", "Ruta absoluta (del usuario tal cual, de <carpetas_conocidas> o de "
                   "buscar) o nombre de una carpeta conocida.", obligatorio=True)
P_RUTA_OPCIONAL = Parametro("ruta", P_RUTA.descripcion)
P_ARCHIVO = Parametro("archivo", "Ruta relativa de un archivo dentro de ruta.")
P_TAREA = Parametro("tarea", "Qué debe hacer el asistente, con lo que no debe tocar; la app "
                    "añade la carpeta y los límites.", maximo=MAX_INSTRUCCION * 2)
P_NOMBRE = Parametro("nombre", "Nombre, sin ruta.", obligatorio=True, maximo=200)
P_FILTRO = Parametro("nombre", P_NOMBRE.descripcion, maximo=200)
P_TIPO = Parametro("tipo", "carpeta, archivo o cualquiera.", maximo=20)
P_DENTRO_DE = Parametro("dentro_de", "Dónde buscar: ruta absoluta o carpeta conocida.")
P_PAGINA = Parametro("pagina", ", ".join(PAGINAS_CONFIGURACION) + ".", obligatorio=True,
                     maximo=50)
P_TEMA = Parametro("tema", "discos, red, bateria, windows, procesos, tamano_carpeta (con ruta) o "
                   "conexion (con host).", obligatorio=True, maximo=50)
P_HOST = Parametro("host", "Servidor, solo el nombre (google.com).", maximo=253)
# Archivos (fase 4).
P_RUTA_PADRE = Parametro("ruta_padre", "Carpeta donde se crea, como ruta.", obligatorio=True)
P_CONTENIDO = Parametro("contenido", "Texto exacto que dictó el usuario (VOX Desk no redacta).",
                        maximo=MAXIMO_CONTENIDO)
P_NOMBRE_NUEVO = Parametro("nombre_nuevo", "Nombre nuevo, sin ruta.", obligatorio=True, maximo=255)
P_ORIGEN = Parametro("origen", "Lo que se mueve o copia, como ruta.", obligatorio=True)
P_DESTINO = Parametro("destino_carpeta", "Carpeta de destino, como ruta.", obligatorio=True)
P_RUTA_CARPETA = Parametro("ruta_carpeta", "Carpeta a ordenar, como ruta.", obligatorio=True)
P_CRITERIO = Parametro("criterio", "tipo o fecha.", obligatorio=True, maximo=20)
# Archivos de riesgo alto (fase 5).
P_RUTA_ARCHIVO = Parametro("ruta", "Ruta absoluta del archivo.", obligatorio=True)
P_TEXTO_NUEVO = Parametro("texto_nuevo", "Texto completo nuevo, exacto como lo dictó el usuario "
                          "(VOX Desk no redacta).", maximo=MAXIMO_CONTENIDO)
P_REEMPLAZAR = Parametro("reemplazar", 'Objeto {"buscar": texto que aparece una vez, "por": '
                         "texto dictado por el usuario}.", tipo="reemplazo",
                         maximo=2 * MAXIMO_CONTENIDO + 40)
# Repositorios (fase 6).
P_URL = Parametro("url", "https://github.com/<usuario>/<repositorio>, la que dio el usuario.",
                  obligatorio=True, maximo=300)
P_DONDE_CLONAR = Parametro("destino", "Carpeta donde clonar, como ruta: la que dijo el usuario. Si "
                           "no la dijo, pregúntale.", obligatorio=True,
                           si_falta="¿Dónde quieres clonarlo?")
P_RUTA_PROYECTO = Parametro("ruta", "Carpeta del proyecto, como ruta.", obligatorio=True)
P_ID_WINGET = Parametro("id_winget", "Id exacto de winget (Python.Python.3.12).", obligatorio=True,
                        maximo=128)
P_GESTOR = Parametro("gestor", "pip o npm: solo si el proyecto usa los dos.", maximo=10)
# editar_texto: solo archivos de texto plano de hasta 1 MB.
MAXIMO_EDITABLE = 1024 * 1024
MAXIMO_LINEAS_DIFF = 40


def _clave_de_opcion(texto: str) -> str:
    """Sin tildes, sin mayúsculas y sin espacios, guiones ni puntos (para tipo, pagina y tema)."""
    return normalizar_nombre(texto).replace(" ", "")


def _validar_buscar(args: dict[str, str]) -> None:
    tipo = _clave_de_opcion(args.get("tipo") or "cualquiera")
    tipos = {"carpeta": "carpeta", "carpetas": "carpeta", "archivo": "archivo",
             "archivos": "archivo", "fichero": "archivo", "ficheros": "archivo",
             "cualquiera": "cualquiera", "todo": "cualquiera", "ambos": "cualquiera",
             "folder": "carpeta", "file": "archivo", "any": "cualquiera"}
    if tipo not in tipos:
        raise ParametrosInvalidos(f'tipo "{args.get("tipo")}" no es válido: usa '
                                  f'{", ".join(TIPOS)}.')
    args["tipo"] = tipos[tipo]


def _validar_info(args: dict[str, str]) -> None:
    temas = {_clave_de_opcion(t): t for t in TEMAS}
    tema = temas.get(_clave_de_opcion(args.get("tema", "")))
    if tema is None:
        raise ParametrosInvalidos(f'tema "{args.get("tema")}" no es válido: usa '
                                  f'{", ".join(TEMAS)}.')
    args["tema"] = tema
    if tema == "tamano_carpeta" and not args.get("ruta"):
        raise ParametrosInvalidos("Faltan parámetros en info_equipo (tema tamano_carpeta): ruta.")
    if tema == "conexion" and not args.get("host"):
        raise ParametrosInvalidos("Faltan parámetros en info_equipo (tema conexion): host.")
    if args.get("ruta") and tema != "tamano_carpeta":
        raise ParametrosInvalidos("ruta solo se usa en info_equipo con el tema tamano_carpeta.")
    if args.get("host") and tema != "conexion":
        raise ParametrosInvalidos("host solo se usa en info_equipo con el tema conexion.")


def _validar_editar(args: dict[str, str]) -> None:
    if ("texto_nuevo" in args) == ("reemplazar" in args):
        raise ParametrosInvalidos("editar_texto lleva texto_nuevo o reemplazar (uno de los dos).")


def _validar_paquetes(args: dict[str, str]) -> None:
    if "gestor" in args:
        gestor = _clave_de_opcion(args["gestor"])
        if gestor not in paquetes.GESTORES:
            raise ParametrosInvalidos(f'gestor "{args["gestor"]}" no es válido: usa '
                                      f'{" o ".join(paquetes.GESTORES)}.')
        args["gestor"] = gestor


def _validar_ordenar(args: dict[str, str]) -> None:
    criterios = {"tipo": "tipo", "tipos": "tipo", "extension": "tipo", "categoria": "tipo",
                 "fecha": "fecha", "fechas": "fecha", "mes": "fecha", "meses": "fecha"}
    criterio = criterios.get(_clave_de_opcion(args.get("criterio", "")))
    if criterio is None:
        raise ParametrosInvalidos(f'criterio "{args.get("criterio")}" no es válido: usa '
                                  f'{" o ".join(CRITERIOS)}.')
    args["criterio"] = criterio


def pagina_de(texto: str) -> str | None:
    """La clave de una página de Configuración, o None."""
    clave = _clave_de_opcion(texto)
    if clave.startswith("mssettings"):
        uris = {_clave_de_opcion(uri): k for k, (_, uri) in PAGINAS_CONFIGURACION.items()}
        return uris.get(clave)
    return clave if clave in PAGINAS_CONFIGURACION else ALIAS_PAGINAS.get(clave)


def _exigir_nombre_no_protegido(nombre: str) -> None:
    if nombre.casefold() in PROTEGIDAS or archivo_protegido(nombre):
        raise RutaNoPermitida(f"«{nombre}» es una carpeta o un archivo protegido "
                              "(credenciales, datos de programas o del sistema). VOX Desk no "
                              "lo busca ni lo abre.")


def _conflicto(destino: Path) -> str:
    return (f'conflicto: ya existe «{destino.name}» en "{destino.parent}". VOX Desk nunca '
            "sobrescribe: no se hizo nada.")


NO_REDACTA = "VOX Desk no redacta contenido; dicta el texto exacto"


def marca_de(carpeta: Path) -> str:
    """Lo que distingue a esa carpeta de otra creada después con el mismo nombre."""
    return str(os.stat(carpeta).st_ino)


def _misma(a: Path, b: Path) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def _tamano(octetos: int) -> str:
    for unidad in ("B", "KB", "MB", "GB"):
        if octetos < 1024 or unidad == "GB":
            return f"{octetos:.0f} {unidad}" if unidad == "B" else f"{octetos:.1f} {unidad}"
        octetos /= 1024
    return f"{octetos:.1f} GB"


def _lista(rutas: list[Path], base: Path, maximo: int = 5) -> str:
    nombres = [r.relative_to(base).as_posix() if dentro_de(r, base) else r.name
               for r in rutas[:maximo]]
    if len(rutas) > maximo:
        nombres.append(f"y {len(rutas) - maximo} más")
    return ", ".join(nombres)


def _exigir_copiable(origen: Path, revision) -> None:
    """Una carpeta se copia entera solo si se revisó a tiempo, no tiene nada solo en la nube, ni
    nada protegido (credenciales, datos de programas, la carpeta .git) ni enlaces, y no pasa de
    los límites de tamaño."""
    nada = "No se copió nada."
    if not revision.completa:
        raise AccionRechazada(f"No pude revisar «{origen.name}» a tiempo: es demasiado grande para "
                              f"copiarla con VOX Desk. {nada}")
    if revision.en_la_nube:
        raise AccionRechazada(f"Dentro de «{origen.name}» hay archivos solo en la nube "
                              f"({_lista(revision.en_la_nube, origen)}): VOX Desk no los "
                              f"descarga para copiarlos. {nada}")
    if revision.protegidos:
        raise AccionRechazada(f"«{origen.name}» contiene archivos o carpetas protegidos "
                              f"({_lista(revision.protegidos, origen)}: credenciales, datos de "
                              f"programas o la carpeta interna de git). VOX Desk no los copia. "
                              f"{nada}")
    if revision.enlaces:
        raise AccionRechazada(f"«{origen.name}» contiene enlaces "
                              f"({_lista(revision.enlaces, origen)}). VOX Desk no copia "
                              f"enlaces. {nada}")
    if len(revision.archivos) > MAXIMO_ARCHIVOS_COPIA or revision.bytes > MAXIMO_BYTES_COPIA:
        raise AccionRechazada(f"«{origen.name}» es demasiado grande para copiarla con VOX Desk "
                              f"({len(revision.archivos)} archivos, {_tamano(revision.bytes)}; "
                              f"máximo {MAXIMO_ARCHIVOS_COPIA} archivos y "
                              f"{_tamano(MAXIMO_BYTES_COPIA)}). {nada}")


def motivo_aplicacion(nombre: str, error: OSError | None = None) -> str:
    """Una línea con la causa habitual de que una aplicación no se abra, sin el error crudo."""
    codigo = getattr(error, "winerror", None)
    if codigo in _PERMISOS_CANCELADOS:
        causa = "Windows pidió permisos para abrirla y se cancelaron."
    elif codigo in _NO_EXISTE or isinstance(error, FileNotFoundError):
        causa = "su acceso directo apunta a algo que ya no existe (quizá se desinstaló)."
    else:
        causa = ("lo habitual es que Windows pidiera permisos y se cancelaran, o que su acceso "
                 "directo apunte a algo que ya no existe.")
    return f"falló: no se pudo abrir «{nombre}»: {causa}"


def texto_de_ayuda(catalogo: Catalogo, nivel_maximo: int, perfil: str,
                   raices: list[Path]) -> str:
    """Respuesta de la acción ayuda: el catálogo con sus niveles, lo que VOX Desk no hace y las
    categorías de rutas protegidas, todo desde el código (catálogo y política de rutas)."""
    lineas = [f"hecho: lo que puede hacer VOX Desk (perfil «{perfil}»: niveles 0 a "
              f"{nivel_maximo}):"]
    for accion in catalogo:
        if accion.id == "ayuda":
            continue
        nivel = ("el nivel de la acción que deshace" if accion.id == "deshacer"
                 else f"nivel {accion.nivel}: {NIVELES[accion.nivel]}")
        estado = "" if accion.nivel <= nivel_maximo else " (desactivada en tu perfil)"
        lineas.append(f"- {accion.id} ({nivel}){estado}: {accion.descripcion}")
    lineas += [
        f"Lo que no hace: {NO_HACE}.",
        "Rutas protegidas (nunca las abre ni las busca):",
        "- todo lo que está fuera de las carpetas permitidas ("
        + ", ".join(f'"{r.as_posix()}"' for r in raices) + ");",
        "- las carpetas protegidas: " + ", ".join(CARPETAS_PROTEGIDAS) + ";",
        "- las carpetas y archivos que empiezan por punto directamente en una carpeta permitida "
        "(.claude, .cache, .vscode...: configuración y datos de programas);",
        "- " + ", ".join(ZONAS_PROTEGIDAS) + ";",
        "- los archivos protegidos (credenciales, claves y configuración): "
        + ", ".join(ARCHIVOS_PROTEGIDOS) + ";",
        "- y no abre ejecutables: " + ", ".join(sorted(EXTENSIONES_EJECUTABLES)) + ".",
    ]
    return "\n".join(lineas)


class Acciones:
    """Las acciones del catálogo detrás de la puerta única de ejecución (`self.puerta`).

    `resolver_carpetas`, `menu` y `equipo` sustituyen, en el eval y en las pruebas, la consulta
    real de las carpetas conocidas, del menú Inicio y del equipo.
    """

    def __init__(self, confirmar: Confirmar, simular: bool = False,
                 config: Configuracion | None = None, registro: Any = None,
                 perfil: str | None = None, confirmacion_previa: bool = False,
                 resolver_carpetas: Resolver | None = None, menu: Menu | None = None,
                 equipo: Any = None, creados: RegistroCreados | None = None,
                 en_uso: Callable[[Path], bool] | None = None,
                 estado_git: EstadoGit | None = None, operar_en_simulacion: bool = False,
                 papelera: Any = None, respaldos: Path | None = None,
                 ultimo_commit: Callable[[Path], float | None] | None = None,
                 temporales: Path | None = None,
                 cuenta_atras: Callable[[int, str], bool] | None = None,
                 git: EjecutarGit | None = None, github: ConsultarGitHub | None = None,
                 version_de: VersionDe | None = None,
                 instalados: RegistroInstalados | None = None,
                 winget: EjecutarWinget | None = None, instalador: Any = None):
        self._historial: list[tuple[str, str]] = []
        self._del_turno: list[tuple[str, Resolucion]] = []  # lo que resolvió la puerta
        self.simular = simular
        # Comandos, argumentos y perfil de config.toml (o la configuración activa del proceso).
        self.config = config if config is not None else configuracion_activa()
        # Solo en simulación: comandos que se habrían ejecutado.
        self.simulados: list[dict[str, Any]] = []
        self.registro = registro
        # Para el filtro de la instrucción: lo que escribió el usuario en esta sesión y los
        # resultados de las acciones.
        self._turnos_usuario: list[str] = []
        self._datos: list[str] = []
        self._resolver_carpetas = resolver_carpetas
        self._carpetas: list[CarpetaConocida] | None = None
        self.menu = menu or Menu(_consultar)
        self.equipo = equipo or Equipo(_consultar)
        # Archivos (fase 4): lo que crea VOX Desk, archivos en uso y estado de git. En las
        # pruebas y el eval se sustituyen; en simulación, las operaciones solo se hacen de
        # verdad con operar_en_simulacion (el eval, en su carpeta temporal).
        self.creados = creados if creados is not None else RegistroCreados(None)
        self._en_uso = en_uso or archivo_en_uso
        self._estado_git = estado_git or self._estado_git_real
        self._operar_en_simulacion = operar_en_simulacion
        # Archivos de riesgo alto (fase 5): la Papelera (la real solo fuera de la simulación),
        # las copias de seguridad de editar_texto y la fecha del último commit de un repositorio.
        self.papelera = papelera if papelera is not None else (
            PapeleraSimulada() if simular else PapeleraDeWindows())
        self._respaldos = respaldos
        self._ultimo_commit = ultimo_commit or self._ultimo_commit_real
        # Mantenimiento (fase 5): la carpeta de temporales (la real, %TEMP%, solo si no se da
        # otra) y la cuenta atrás de apagar y reiniciar (en simulación, sin esperar).
        self._temporales = temporales
        self._cuenta_atras = cuenta_atras or (
            (lambda segundos, aviso: True) if simular else cuenta_atras_en_consola)
        # Repositorios (fase 6): quien ejecuta git, quien consulta GitHub y quien mira las
        # versiones instaladas; las fichas ya consultadas, con su hora.
        self._git = git or _git
        self._github = github or consultar_github
        self._version_de = version_de or _version_instalada
        self._fichas: dict[Repositorio, tuple[float, Ficha]] = {}
        # Instalar (fase 6): los programas que instaló VOX Desk, quien ejecuta winget, quien ejecuta
        # pip y npm (en simulación, nunca los del equipo) y las fichas de winget ya consultadas.
        self.instalados = instalados if instalados is not None else RegistroInstalados(None)
        self._winget = winget or (WingetSimulado() if simular else _winget)
        self._instalador = instalador or (paquetes.InstaladorSimulado() if simular
                                          else InstaladorDelEquipo())
        self._programas: dict[str, tuple[float, Programa]] = {}
        self.catalogo = Catalogo(self._acciones_del_catalogo())
        self.puerta = Puerta(self.catalogo, confirmar, perfil=perfil or self.config.perfil,
                             registro=registro, simular=simular,
                             confirmacion_previa=confirmacion_previa)

    @property
    def confirmaciones_automaticas(self) -> list[str]:
        """Solo en simulación: las confirmaciones de la aplicación respondidas solas."""
        return self.puerta.confirmaciones_automaticas

    def raices(self) -> list[Path]:
        """Raíces permitidas, consultadas en cada acción: exactamente raices_permitidas()."""
        return raices_permitidas()

    def nuevo_turno(self, texto: str, respuesta_anterior: str | None = None) -> None:
        """Mensaje del usuario (lo llama el agente antes de cada petición al modelo)."""
        self._turnos_usuario.append(str(texto))
        self._del_turno = []
        self.puerta.nuevo_turno(texto, respuesta_anterior)

    # ---------- lo que enseña la aplicación, sin depender del modelo ----------

    def resultados_del_turno(self) -> list[str]:
        """El resultado de cada acción de nivel 1 o más de este turno, tal como lo dio la
        aplicación, para cuando el modelo no llega a contarlo. No están las consultas ni los textos
        que solo sirven al modelo (una llamada que corregir, una en espera del «sí»...)."""
        return [resolucion.texto for accion, resolucion in self._del_turno
                if not resolucion.para_el_modelo and accion in self.catalogo
                and (accion == "deshacer" or self.catalogo.obtener(accion).nivel >= 1)]

    def pantalla_del_turno(self) -> list[str]:
        """Lo que se enseña siempre de las acciones de este turno: los scripts de npm."""
        return [r.pantalla.strip() for _, r in self._del_turno if r.pantalla.strip()]

    # ---------- catálogo ----------

    def _acciones_del_catalogo(self) -> list[Accion]:
        ruta = ("ruta",)
        return [
            Accion("ayuda", "Qué hace y qué no hace VOX Desk, y qué rutas protege.", 0, (),
                   self._preparar_ayuda),
            Accion("buscar", "Busca carpetas o archivos por nombre.",
                   0, (P_NOMBRE, P_TIPO, P_DENTRO_DE), self._preparar_buscar,
                   validar=_validar_buscar, destinos=("nombre", "dentro_de")),
            Accion("abrir_carpeta", "Abre una carpeta en el Explorador.", 1, (P_RUTA,),
                   self._preparar_carpeta, destinos=ruta),
            Accion("abrir_archivo", "Abre un archivo con su programa (no ejecutables).", 1,
                   (P_RUTA, P_ARCHIVO), self._preparar_archivo, destinos=ruta),
            Accion("abrir_proyecto_editor", "Abre una carpeta (y un archivo) en el editor.", 1,
                   (P_RUTA, P_ARCHIVO), self._preparar_editor, destinos=ruta),
            Accion("iniciar_asistente", "Inicia el asistente de código en una carpeta, en modo "
                   "plan.", 2, (P_RUTA, P_TAREA), self._preparar_asistente, destinos=ruta,
                   alias=(("instruccion", "tarea"),)),
            Accion("listar_aplicaciones", "Lista las aplicaciones del menú Inicio.", 0,
                   (P_FILTRO,), self._preparar_listar_aplicaciones),
            Accion("abrir_aplicacion", "Abre una aplicación del menú Inicio.", 1,
                   (P_NOMBRE,), self._preparar_aplicacion, destinos=("nombre",)),
            Accion("abrir_configuracion", "Abre una página de Configuración de Windows.", 1,
                   (P_PAGINA,), self._preparar_configuracion, destinos=("pagina",)),
            Accion("crear_carpeta", "Crea una carpeta.", 2, (P_RUTA_PADRE, P_NOMBRE),
                   self._preparar_crear_carpeta, destinos=("ruta_padre", "nombre")),
            Accion("crear_archivo_texto", "Crea un archivo de texto con lo que dicta el "
                   "usuario.", 2,
                   (P_RUTA_PADRE, P_NOMBRE, P_CONTENIDO), self._preparar_crear_archivo,
                   destinos=("ruta_padre", "nombre")),
            Accion("renombrar", "Renombra un archivo o carpeta.", 2, (P_RUTA, P_NOMBRE_NUEVO),
                   self._preparar_renombrar, destinos=("ruta", "nombre_nuevo")),
            Accion("mover", "Mueve un archivo o carpeta.", 2,
                   (P_ORIGEN, P_DESTINO), self._preparar_mover,
                   destinos=("origen", "destino_carpeta")),
            Accion("copiar", "Copia un archivo o carpeta.", 2,
                   (P_ORIGEN, P_DESTINO), self._preparar_copiar,
                   destinos=("origen", "destino_carpeta")),
            Accion("ordenar", "Ordena una carpeta en subcarpetas por tipo o fecha.", 2,
                   (P_RUTA_CARPETA, P_CRITERIO), self._preparar_ordenar,
                   validar=_validar_ordenar, destinos=("ruta_carpeta",)),
            Accion("info_equipo", "Información del equipo.", 0,
                   (P_TEMA, P_RUTA_OPCIONAL, P_HOST), self._preparar_info,
                   validar=_validar_info),
            Accion("editar_texto", "Cambia el texto de un archivo de texto con lo que dicta el "
                   "usuario (copia de seguridad antes).", 3,
                   (P_RUTA_ARCHIVO, P_TEXTO_NUEVO, P_REEMPLAZAR), self._preparar_editar,
                   validar=_validar_editar, destinos=ruta),
            Accion("enviar_a_papelera", "Envía a la Papelera un archivo que creó VOX Desk y no "
                   "cambió.", 3, (P_RUTA_ARCHIVO,), self._preparar_papelera, destinos=ruta),
            Accion("vaciar_papelera", "Vacía la Papelera de reciclaje (no se puede deshacer).", 3,
                   (), self._preparar_vaciar),
            # Mantenimiento (fase 5).
            Accion("cache_dns", "Vacía la caché DNS.", 2, (),
                   self._preparar_mantenimiento("cache_dns")),
            Accion("bloquear_pantalla", "Bloquea la pantalla.", 2, (),
                   self._preparar_mantenimiento("bloquear_pantalla")),
            Accion("suspender", "Suspende el equipo.", 2, (),
                   self._preparar_mantenimiento("suspender")),
            Accion("limpiar_temporales", "Borra los temporales de Windows que no están en uso.",
                   3, (), self._preparar_limpiar),
            Accion("cache_store", "Restablece la caché de la Store.", 3, (),
                   self._preparar_mantenimiento("cache_store")),
            Accion("apagar", "Apaga el equipo (30 s para cancelar).", 3, (),
                   self._preparar_apagar("apagar")),
            Accion("reiniciar", "Reinicia el equipo (30 s para cancelar).", 3, (),
                   self._preparar_apagar("reiniciar")),
            Accion("sfc_scannow", "Repara archivos de Windows con sfc (administrador).", 4, (),
                   self._preparar_elevado("sfc_scannow")),
            Accion("dism_restaurar", "Repara la imagen de Windows con DISM (administrador).", 4,
                   (), self._preparar_elevado("dism_restaurar")),
            # Repositorios (fase 6).
            Accion("clonar_repositorio", "Clona un repositorio de GitHub.", 2,
                   (P_URL, P_DONDE_CLONAR), self._preparar_clonar, destinos=("url", "destino")),
            Accion("analizar_dependencias", "Qué programas y paquetes pide un proyecto y "
                   "qué no ejecutará.", 0,
                   (P_RUTA_PROYECTO,), self._preparar_analizar, destinos=ruta),
            Accion("instalar_programa", "Instala un programa con winget.", 3, (P_ID_WINGET,),
                   self._preparar_programa, destinos=("id_winget",),
                   nota="Uno por Plan, con su id."),
            Accion("instalar_paquetes", "Instala los paquetes de un repositorio que clonó VOX "
                   "Desk, sin ejecutar sus scripts.",
                   3, (P_RUTA_PROYECTO, P_GESTOR), self._preparar_paquetes,
                   validar=_validar_paquetes, destinos=ruta,
                   nota="«Instala lo que necesita X», un Plan por paso: clonar si falta, "
                        "analizar_dependencias, cada programa que falte y los paquetes."),
            Accion("desinstalar_programa", "Desinstala un programa que instaló VOX Desk.", 3,
                   (P_ID_WINGET,), self._preparar_desinstalar, destinos=("id_winget",),
                   nota="Los dice que_hice_hoy."),
            accion_que_hice_hoy(lambda: self.registro),
            accion_deshacer(lambda: self.puerta),
        ]

    # ---------- definición de herramientas para el modelo ----------

    def herramientas(self) -> list[dict[str, Any]]:
        """Las dos herramientas del modelo, generadas desde el catálogo."""
        return herramientas_del_catalogo(self.catalogo, self.puerta.nivel_maximo)

    # ---------- despachador ----------

    def ejecutar(self, nombre: str, argumentos: Any) -> Resultado:
        """Ejecuta una llamada del modelo (siempre por la puerta) y la anota en el historial.

        Adaptador: una herramienta con el nombre de una acción («buscar») o ejecutar_accion con
        la acción listar_acciones se ejecutan como la llamada correcta y se marcan como
        llamada normalizada."""
        accion: str | None = None
        if nombre == "listar_acciones":
            resultado = self._listar_acciones(argumentos)
        elif nombre == "ejecutar_accion":
            accion, resultado = self._ejecutar_accion(argumentos)
        elif (id_ := id_de_accion(nombre, self.catalogo)) is not None:
            accion = id_
            parametros = argumentos
            if isinstance(argumentos, dict) and "parametros" in argumentos and \
                    not set(argumentos) - {"parametros", "accion", "id"}:
                parametros = argumentos["parametros"]
            resultado, parametros = self._por_la_puerta(id_, parametros)
            resultado = self._normalizada(resultado, id_, parametros)
        else:
            resultado = Resultado(f'no se ejecutó: La herramienta "{nombre}" no está en el '
                                  "catálogo de acciones. Las herramientas son listar_acciones y "
                                  "ejecutar_accion.", es_error=True)
        if self.puerta.por_la_app:
            resultado = replace(resultado, por_la_app=True)
        self._historial.append((self._describir(nombre, argumentos), resultado.texto))
        if self._es_dato(accion) and not resultado.plan_de_la_app:
            self._datos.append(resultado.texto)
        return resultado

    # ---------- Plan generado por la aplicación (fase 5, A1) ----------

    def plan_generado(self) -> str | None:
        """El Plan de las llamadas que esperan el «sí» en este turno (None si no hay)."""
        return self.puerta.plan_generado()

    def ejecutar_pendientes(self) -> list[tuple[str, Resultado]]:
        """Ejecuta, por la puerta, las llamadas en espera que confirmó el «sí» de este turno
        (la misma acción y los mismos parámetros). Lo llama el agente tras `nuevo_turno`."""
        hechos: list[tuple[str, Resultado]] = []
        confirmados = self.puerta.pendientes_confirmados()
        if not confirmados:
            return hechos
        self.puerta.por_la_app = True
        try:
            for accion, parametros in confirmados:
                resultado = self.ejecutar("ejecutar_accion", {"accion": accion,
                                                              "parametros": parametros})
                hechos.append((accion, resultado))
        finally:
            self.puerta.por_la_app = False
        return hechos

    @staticmethod
    def _es_dato(accion: str | None) -> bool:
        """Los resultados que pueden traer texto de fuera de la aplicación (nombres de archivos,
        notas...): los de las acciones. No lo son el catálogo (listar_acciones y ayuda) ni lo
        que devuelve iniciar_asistente, que repite la instrucción del modelo."""
        return accion is not None and accion not in ("iniciar_asistente", "ayuda",
                                                     "listar_acciones")

    @staticmethod
    def _normalizada(resultado: Resultado, accion: str, parametros: Any) -> Resultado:
        return replace(resultado, accion_normalizada=accion, parametros_normalizados=parametros,
                       texto=resultado.texto + "\n(Llamada normalizada: usa ejecutar_accion con "
                                               f'accion="{accion}".)')

    def _listar_acciones(self, argumentos: Any) -> Resultado:
        accion = None
        if isinstance(argumentos, dict):
            accion = argumentos.get("accion") or argumentos.get("id")
            if isinstance(accion, str):
                accion = id_de_accion(accion, self.catalogo) or accion.strip()
        try:
            return Resultado(detalle_para_el_modelo(self.catalogo, self.puerta.nivel_maximo,
                                                    self.puerta.perfil,
                                                    accion if isinstance(accion, str) else None))
        except AccionRechazada as error:
            return Resultado(f"no se ejecutó: {error}", True)

    @staticmethod
    def _parametros(parametros: Any) -> tuple[bool, Any]:
        """(válidos, parámetros). Algunos modelos envían el objeto como texto JSON."""
        if isinstance(parametros, str):
            try:
                return True, (json.loads(parametros) if parametros.strip() else {})
            except json.JSONDecodeError:
                return False, parametros
        return True, parametros

    def _por_la_puerta(self, accion: Any, parametros: Any) -> tuple[Resultado, Any]:
        """El resultado de la puerta y los parámetros tal como los recibió (ya como objeto)."""
        validos, parametros = self._parametros(parametros)
        if not validos:
            return Resultado("no se ejecutó: los parámetros no son un objeto válido.", True), \
                parametros
        resolucion = self.puerta.ejecutar(accion, parametros)
        self._del_turno.append((str(accion), resolucion))
        texto = resolucion.texto
        if resolucion.pantalla:
            texto += f"\n{YA_EN_PANTALLA}"
        return Resultado(texto, resolucion.es_error, plan_de_la_app=resolucion.plan_de_la_app,
                         pantalla=resolucion.pantalla), parametros

    def _ejecutar_accion(self, argumentos: Any) -> tuple[str | None, Resultado]:
        """ejecutar_accion(accion, parametros). También acepta «id» en lugar de «accion» (el
        nombre de la V4 hasta la fase 4) y ejecutar_accion con la acción listar_acciones."""
        if not isinstance(argumentos, dict) or set(argumentos) - {"accion", "id", "parametros"}:
            return None, Resultado('no se ejecutó: ejecutar_accion recibe "accion" y '
                                   '"parametros".', True)
        accion = argumentos.get("accion", argumentos.get("id"))
        if "accion" in argumentos and "id" in argumentos and argumentos["id"] != accion:
            return None, Resultado('no se ejecutó: ejecutar_accion recibe una sola acción, en '
                                   '"accion".', True)
        if forma_de_nombre(accion) == "listar_acciones":
            parametros = self._parametros(argumentos.get("parametros"))[1]
            parametros = parametros if isinstance(parametros, dict) else {}
            resultado = self._listar_acciones(parametros)
            return "listar_acciones", self._normalizada(resultado, "listar_acciones", parametros)
        resultado, _ = self._por_la_puerta(accion, argumentos.get("parametros"))
        return (accion if isinstance(accion, str) else None), resultado

    def tomar_historial(self) -> list[tuple[str, str]]:
        """Acciones ejecutadas desde la última llamada: [(acción, resultado), ...]."""
        historial, self._historial = self._historial, []
        return historial

    @staticmethod
    def _describir(nombre: str, argumentos: Any) -> str:
        if isinstance(argumentos, dict) and argumentos:
            valores = ", ".join(f"{k}={v!r}" for k, v in argumentos.items())
            return f"{nombre}({valores})"
        return f"{nombre}()"

    # ---------- validación ----------

    def carpetas_conocidas(self) -> list[CarpetaConocida]:
        """Las carpetas conocidas que existen y cumplen la política de rutas (se calculan una
        vez por sesión). Son las que ve el modelo en el system prompt."""
        if self._carpetas is None:
            validas = []
            for carpeta in carpetas_conocidas(self._resolver_carpetas):
                try:
                    ruta = politica_de_ruta(carpeta.ruta, self.raices())
                except AccionRechazada:
                    continue
                if ruta.is_dir():
                    validas.append(CarpetaConocida(carpeta.clave, carpeta.nombre, ruta))
            self._carpetas = validas
        return self._carpetas

    def _carpeta_conocida(self, texto: str) -> CarpetaConocida | None:
        """La carpeta conocida que nombra `texto` (un nombre, no una ruta). Si la nombra pero no
        está permitida, `RutaNoPermitida` con el motivo de la política."""
        if not texto or any(c in texto for c in "\\/:"):
            return None
        clave = clave_de(texto)
        if clave is None:
            return None
        for carpeta in self.carpetas_conocidas():
            if carpeta.clave == clave:
                return carpeta
        ruta = next((c.ruta for c in carpetas_conocidas(self._resolver_carpetas)
                     if c.clave == clave), None)
        if ruta is None:
            raise RutaNoPermitida(f"La carpeta conocida «{texto}» no existe en este equipo.")
        destino = politica_de_ruta(ruta, self.raices(), f"La carpeta conocida «{texto}»")
        exigir_existencia(destino, self.raices(), f"La carpeta conocida «{texto}»")
        raise RutaNoPermitida(f"La carpeta conocida «{texto}» no es una carpeta.")

    def _resolver_ruta(self, ruta: str, origen: str = "La ruta") -> Path:
        """Ruta absoluta que cumple la política y existe, o la de una carpeta conocida."""
        carpeta = self._carpeta_conocida(ruta)
        if carpeta is not None:
            return carpeta.ruta
        relativa = PureWindowsPath(ruta.strip().strip('"'))
        if not (relativa.drive or relativa.root):
            # Un nombre suelto protegido («.ssh», «AppData») se rechaza por protegido, no por no
            # ser una ruta completa: así el motivo no invita a escribir la ruta entera.
            for parte in relativa.parts:
                _exigir_nombre_no_protegido(parte)
        raices = self.raices()
        base = politica_de_ruta(ruta, raices, origen)
        exigir_existencia(base, raices, origen)
        return base

    def validar_ruta(self, archivo: str | None = None, ruta: str | None = None) -> Path:
        """Ruta resuelta del destino (`ruta`), o de `archivo` dentro de él.

        Aplica la política de rutas a todo: a la ruta del usuario (o de la carpeta conocida) y a
        la del archivo final (y, si el destino es un archivo, a su nombre: credenciales,
        claves...). Si algo no existe, `RutaNoEncontrada` con nombres parecidos.
        """
        if ruta is None:
            raise ParametrosInvalidos('Falta el destino: "ruta".')
        base = self._resolver_ruta(ruta)
        raices = self.raices()
        if archivo is None:
            if base.is_file():
                exigir_archivo_permitido(base)
            return base

        if not base.is_dir():
            raise RutaNoPermitida(f'"{base}" es un archivo: "archivo" solo se usa con una carpeta.')
        sin_caracteres_prohibidos(archivo)
        relativo = PureWindowsPath(archivo)
        if relativo.drive or relativo.root or Path(archivo).is_absolute():
            raise RutaNoPermitida(
                f"El archivo debe ser una ruta relativa dentro de la carpeta, no {archivo!r}."
            )
        destino = politica_de_ruta(base / archivo, raices, f'El archivo "{archivo}"')
        if not dentro_de(destino, base):
            raise RutaNoPermitida(f'"{archivo}" queda fuera de "{base}".')
        exigir_existencia(destino, raices, f'El archivo "{archivo}"')
        if not destino.is_file():
            raise RutaNoPermitida(f'"{archivo}" no es un archivo dentro de "{base}".')
        exigir_archivo_permitido(destino)
        return destino

    def _objetivos(self, args: dict[str, str], destino: Path) -> tuple[str, ...]:
        """Lo que el Plan confirmado tiene que mostrar: la ruta (tal cual o resuelta) o el
        nombre de la carpeta conocida."""
        objetivos = [args.get("ruta", ""), str(destino)]
        carpeta = self._carpeta_conocida(args.get("ruta", ""))
        if carpeta is not None:
            objetivos.append(carpeta.nombre)
        return tuple(o for o in objetivos if o)

    def _candidatos(self, programa: str) -> tuple[str, ...]:
        if programa == "editor":
            return candidatos_de_comando(self.config.comando_editor)
        if programa == "asistente":
            return candidatos_de_comando(self.config.comando_asistente, asistente=True)
        return EJECUTABLES[programa]

    def _ejecutable(self, programa: str) -> str:
        """Ruta absoluta del programa. En simulación, si no está instalado en este equipo, se
        anota con su nombre (p. ej. `code.cmd`) para que el eval no dependa del equipo."""
        try:
            return self._buscar_ejecutable(programa)
        except AccionRechazada:
            if self.simular:
                return self._candidatos(programa)[0]
            raise

    def _buscar_ejecutable(self, programa: str) -> str:
        """Ruta absoluta del programa, probando sus candidatos en orden. Si no está, el motivo
        dice qué falta y qué campo de config.toml cambiar; no se ejecuta nada."""
        nombres: list[str] = []
        rutas: list[str] = []
        for candidato in self._candidatos(programa):
            if _es_ruta(candidato):
                # Ruta: solo vale si sus variables se expandieron a una ruta absoluta existente.
                ruta = os.path.expandvars(os.path.expanduser(candidato))
                rutas.append(ruta)
                if "%" not in ruta and os.path.isabs(ruta) and os.path.isfile(ruta):
                    return os.path.abspath(ruta)
            else:
                nombres.append(candidato)
                ruta = shutil.which(candidato)
                if ruta:
                    return os.path.abspath(ruta)
        if nombres:
            mensaje = f"no encontré {nombres[0]} en el PATH"
            if len(nombres) > 1:
                mensaje += f" (tampoco {', '.join(nombres[1:])})"
            if rutas:
                mensaje += f" ni en {' ni en '.join(rutas)}"
        else:
            mensaje = f'no encontré el programa "{rutas[0]}"'
        campo = CAMPO_DE_CONFIG.get(programa)
        if campo:
            valor = getattr(self.config, campo)
            mensaje += (f". Comprueba que está instalado o pon su nombre o su ruta absoluta en "
                        f'{campo} de config.toml (ahora: "{valor}")')
        else:
            mensaje += ". Comprueba que el programa está instalado"
        raise AccionRechazada(mensaje + ". No se ejecutó nada.")

    def _resultado_de(self, argv: list[str], codigos_ok: tuple[int, ...] = (0,)) -> Resultado:
        comando = _mostrar(argv)
        if self.simular:
            # El modelo recibe el mismo texto que en una ejecución real.
            self.simulados.append({"argv": list(argv), "comando": comando})
            return Resultado(f"hecho: {comando}")
        try:
            proceso = _lanzar(argv)
        except subprocess.TimeoutExpired:
            return Resultado(
                f"lanzado, pero no respondió en {TIEMPO_LIMITE_S} s: {comando} "
                "(puede que se haya abierto igualmente)"
            )
        if proceso.returncode in codigos_ok:
            return Resultado(f"hecho: {comando}")
        detalle = (proceso.stderr or "").strip() or f"código de salida {proceso.returncode}"
        return Resultado(f"falló: {comando} ({detalle})", es_error=True)


    # ---------- acciones ----------

    def _preparar_carpeta(self, args: dict[str, str]) -> Preparada:
        destino = self.validar_ruta(ruta=args.get("ruta"))
        if not destino.is_dir():
            raise RutaNoPermitida(
                f'"{destino}" es un archivo, no una carpeta. Para abrirlo, usa abrir_archivo.'
            )
        # explorer.exe devuelve 1 aunque abra la carpeta.
        argv = [self._ejecutable("explorer"), str(destino)]
        return Preparada(ejecutar=lambda: self._resultado_de(argv, codigos_ok=(0, 1)),
                         comando=_mostrar(argv), objetivos=self._objetivos(args, destino),
                         como_deshacer=SIN_DESHACER)

    def _preparar_archivo(self, args: dict[str, str]) -> Preparada:
        destino = self.validar_ruta(args.get("archivo"), ruta=args.get("ruta"))
        if destino.is_dir():
            raise RutaNoPermitida(
                f'"{destino}" es una carpeta, no un archivo. Para abrirla, usa abrir_carpeta.'
            )
        exigir_archivo_permitido(destino, con_programa_predeterminado=True)
        comando = f'abrir "{destino}" con su programa predeterminado'

        def ejecutar() -> Resultado:
            if self.simular:
                self.simulados.append({"argv": None, "comando": comando})
            else:
                _abrir_con_predeterminado(destino)
            return Resultado(f"hecho: {comando}")
        return Preparada(ejecutar=ejecutar, comando=comando,
                         objetivos=self._objetivos(args, destino), como_deshacer=SIN_DESHACER)

    def _preparar_editor(self, args: dict[str, str]) -> Preparada:
        archivo, ruta = args.get("archivo"), args.get("ruta")
        destino = self.validar_ruta(ruta=ruta)
        if destino.is_file():
            # `ruta` apunta a un archivo: se abre su carpeta con ese archivo.
            if archivo:
                raise RutaNoPermitida(f'"{destino}" es un archivo: "archivo" solo se usa con '
                                      "una carpeta.")
            argv = [self._ejecutable("editor"), str(destino.parent), str(destino)]
        else:
            argv = [self._ejecutable("editor"), str(destino)]
            if archivo:
                argv.append(str(self.validar_ruta(archivo, ruta=ruta)))
        return Preparada(ejecutar=lambda: self._resultado_de(argv), comando=_mostrar(argv),
                         objetivos=self._objetivos(args, destino), como_deshacer=SIN_DESHACER)

    def _preparar_asistente(self, args: dict[str, str]) -> Preparada:
        tarea = args.get("tarea")
        destino = self.validar_ruta(ruta=args.get("ruta"))
        if not destino.is_dir():
            raise RutaNoPermitida(
                f'"{destino}" es un archivo: el asistente de código se inicia en una carpeta.'
            )
        # Fase 5, A2: el filtro de la fase 3 mira la tarea (lo que escribió el modelo); la
        # instrucción final la compone la aplicación con la carpeta y los límites.
        tarea_limpia = sanear_instruccion(tarea) if tarea else None
        revision = filtro.revisar(tarea_limpia or "", self._datos, self._turnos_usuario)
        clave = filtro.buscar_clave(tarea or "") or revision.clave
        if clave:
            raise AccionRechazada(
                "La instrucción para el asistente de código contiene algo con forma de clave o "
                f"contraseña ({clave[0]}: «{filtro.mostrar_clave(clave[1])}»). VOX Desk no envía "
                "claves ni contraseñas: quítala de la orden (el proyecto puede leerla, por "
                "ejemplo, de su archivo .env)."
            )
        texto = (sanear_instruccion(componer_instruccion(destino, tarea_limpia))
                 if tarea_limpia else None)
        terminal = self._ejecutable("wt")
        asistente = self._ejecutable("asistente")
        argumentos = list(self.config.argumentos_asistente)
        argv = [terminal, "-d", str(destino), asistente, *argumentos]
        if texto:
            argv.append(texto)
        # El comando tal como se va a ejecutar (argumentos de config.toml incluidos) y la ruta
        # del programa del asistente: es lo que confirma el usuario (nivel 2).
        nombre = Path(asistente).stem
        partes = [f'wt -d "{destino}"', nombre, *(f'"{a}"' if " " in a else a for a in argumentos)]
        comando = " ".join(partes) + (f' "{texto}"' if texto else "")
        vista_previa = None
        if revision.sospechosa:
            # Las partes sospechosas son de la tarea: se resaltan en ella y luego se compone.
            resaltada = componer_instruccion(destino, filtro.resaltar(tarea_limpia or "",
                                                                      revision.partes))
            vista_previa = (" ".join(partes) + f' "{resaltada}"\n  (asistente: {asistente})\n'
                            "Atención: la instrucción tiene partes sospechosas (entre >>> y <<<):"
                            f"\n{filtro.describir(revision.partes)}")
        return Preparada(ejecutar=lambda: self._resultado_de(argv),
                         comando=f"{comando}\n  (asistente: {asistente})",
                         vista_previa=vista_previa,
                         nivel_confirmacion=3 if revision.sospechosa else None,
                         objetivos=self._objetivos(args, destino),
                         como_deshacer="no tiene deshacer: cierra la ventana del asistente si "
                                       "quieres")

    # ---------- ayuda ----------

    def _preparar_ayuda(self, args: dict[str, str]) -> Preparada:
        return Preparada(ejecutar=lambda: texto_de_ayuda(
            self.catalogo, self.puerta.nivel_maximo, self.puerta.perfil, self.raices()))

    # ---------- buscar ----------

    def _preparar_buscar(self, args: dict[str, str]) -> Preparada:
        nombre = args["nombre"].strip()
        if not nombre or any(c in nombre for c in "\\/") or ":" in nombre:
            raise AccionRechazada('En buscar, "nombre" es solo el nombre, sin carpetas; para '
                                  'buscar dentro de una carpeta, usa "dentro_de".')
        _exigir_nombre_no_protegido(nombre)
        if args.get("dentro_de"):
            donde = [self._resolver_ruta(args["dentro_de"], "La carpeta donde buscar")]
            if not donde[0].is_dir():
                raise RutaNoPermitida(f'"{donde[0]}" no es una carpeta: no se puede buscar '
                                      "dentro.")
        else:
            donde = self.raices_de_busqueda()
        profundidad = self.config.profundidad_busqueda
        tipo = args.get("tipo", "cualquiera")
        raices = self.raices()
        return Preparada(ejecutar=lambda: texto_del_resultado(
            buscar(nombre, donde, tipo, profundidad, raices=raices), donde, profundidad))

    def raices_de_busqueda(self) -> list[Path]:
        """Dónde busca buscar sin dentro_de: las raíces permitidas."""
        return self.raices()

    # ---------- aplicaciones del menú Inicio ----------

    def _preparar_listar_aplicaciones(self, args: dict[str, str]) -> Preparada:
        def listar() -> str:
            todas = self.menu.aplicaciones()
            if not todas:
                return "hecho: no hay aplicaciones del menú Inicio en este equipo."
            elegidas = filtrar(args.get("nombre"), todas)
            que = f" que coinciden con «{args['nombre']}»" if args.get("nombre") else ""
            if not elegidas:
                return f"hecho: ninguna aplicación del menú Inicio{que}."
            texto = (f"hecho: {len(elegidas)} aplicaciones del menú Inicio{que}:\n"
                     + "\n".join(f"- {a.nombre}" for a in elegidas[:MAXIMO_APLICACIONES_LISTADAS]))
            if len(elegidas) > MAXIMO_APLICACIONES_LISTADAS:
                texto += (f"\n(se muestran {MAXIMO_APLICACIONES_LISTADAS}; filtra con "
                          '"nombre")')
            return texto
        return Preparada(ejecutar=listar)

    def _preparar_aplicacion(self, args: dict[str, str]) -> Preparada:
        nombre = args["nombre"].strip()
        if not es_nombre_de_aplicacion(nombre):
            raise AccionRechazada("abrir_aplicacion solo abre aplicaciones del menú Inicio por su "
                                  "nombre: nunca un programa por su ruta ni un ejecutable.")
        candidatas = elegir(nombre, self.menu.aplicaciones())
        if not candidatas:
            raise AccionRechazada(f"No encuentro «{nombre}» en el menú Inicio. No se abrió nada.")
        if len(candidatas) > 1:
            nombres = ", ".join(f"«{a.nombre}»" for a in candidatas[:5])
            raise AccionRechazada(f"Varias aplicaciones del menú Inicio coinciden con «{nombre}»: "
                                  f"{nombres}. Pregunta al usuario cuál. No se abrió nada.")
        app = candidatas[0]
        comando = f"abrir la aplicación «{app.nombre}» del menú Inicio"
        return Preparada(ejecutar=lambda: self._lanzar_aplicacion(app, comando), comando=comando,
                         objetivos=(nombre, app.nombre), como_deshacer=SIN_DESHACER)

    def _lanzar_aplicacion(self, app: Aplicacion, comando: str) -> Resultado:
        if app.origen == "Store":
            resultado = self._resultado_de([self._ejecutable("explorer"),
                                            f"shell:AppsFolder\\{app.lanzador}"],
                                           codigos_ok=(0, 1))
            # Sin el error crudo de explorer: una línea con la causa habitual.
            return Resultado(motivo_aplicacion(app.nombre), True) if resultado.es_error \
                else resultado
        if self.simular:
            self.simulados.append({"argv": None, "comando": f'{comando}: "{app.lanzador}"'})
        else:
            try:
                _abrir_con_predeterminado(Path(app.lanzador))
            except OSError as error:
                return Resultado(motivo_aplicacion(app.nombre, error), True)
        return Resultado(f"hecho: {comando}")

    # ---------- Configuración de Windows ----------

    def _preparar_configuracion(self, args: dict[str, str]) -> Preparada:
        clave = pagina_de(args["pagina"])
        if clave is None:
            raise ParametrosInvalidos(f'La página "{args["pagina"]}" no está en la lista: '
                                      f'{", ".join(PAGINAS_CONFIGURACION)}.')
        nombre, uri = PAGINAS_CONFIGURACION[clave]
        argv = [self._ejecutable("explorer"), uri]
        return Preparada(ejecutar=lambda: self._resultado_de(argv, codigos_ok=(0, 1)),
                         comando=f"abrir Configuración > {nombre} ({uri})",
                         objetivos=(args["pagina"], clave, nombre, uri),
                         como_deshacer=SIN_DESHACER)

    # ---------- archivos (fase 4) ----------

    def _alternativas(self, valor: str, ruta: Path) -> tuple[str, ...]:
        """Cómo puede aparecer `ruta` en el Plan: tal como llegó, resuelta o, si es una carpeta
        conocida, por su nombre."""
        alternativas = [valor.strip() if valor else "", str(ruta)]
        carpeta = self._carpeta_conocida(valor) if valor else None
        if carpeta is not None:
            alternativas.append(carpeta.nombre)
        return tuple(dict.fromkeys(a for a in alternativas if a))

    def _como(self, texto: str) -> str:
        """Cómo se deshace (registro): en una simulación que no toca nada, no hay deshacer."""
        if self.simular and not self._operar_en_simulacion:
            return SIN_DESHACER_SIMULADO
        return texto

    def _carpeta_existente(self, valor: str, origen: str) -> Path:
        carpeta = self._resolver_ruta(valor, origen)
        if not carpeta.is_dir():
            raise RutaNoPermitida(f'"{carpeta}" no es una carpeta.')
        return carpeta

    def _intocable(self, ruta: Path) -> str | None:
        """Motivo por el que `ruta` no se mueve, renombra ni copia entera, o None."""
        if es_raiz(ruta, self.raices()):
            return "es una de las carpetas permitidas"
        for carpeta in self.carpetas_conocidas():
            if os.path.normcase(str(carpeta.ruta)) == os.path.normcase(str(ruta)):
                return f"es tu carpeta {carpeta.nombre}"
        return None

    def _origen(self, valor: str, origen: str = "El origen") -> Path:
        """Lo que se renombra, mueve o copia: cumple la política, existe, no es un enlace ni un
        archivo protegido y no es una carpeta permitida ni una carpeta conocida."""
        texto = valor.strip().strip('"')
        if os.path.isabs(texto) and es_enlace(Path(os.path.normpath(texto))):
            raise RutaNoPermitida(f'"{texto}" es un enlace: VOX Desk no mueve, renombra ni copia '
                                  "enlaces.")
        ruta = self._resolver_ruta(valor, origen)
        if ruta.is_file() and archivo_protegido(ruta.name):
            raise RutaNoPermitida(f'"{ruta.name}" es un archivo protegido (credenciales, claves o '
                                  "configuración). VOX Desk no lo mueve, ni lo renombra ni lo "
                                  "copia.")
        motivo = self._intocable(ruta)
        if motivo:
            raise RutaNoPermitida(f'"{ruta}" {motivo}: VOX Desk no la mueve, ni la renombra ni la '
                                  "copia entera.")
        return ruta

    def _destino_libre(self, carpeta: Path, nombre: str) -> Path:
        """La ruta final dentro de `carpeta`: cumple la política y no existe (nunca se
        sobrescribe)."""
        destino = politica_de_ruta(carpeta / nombre, self.raices(), "El destino")
        if os.path.lexists(destino):
            raise AccionRechazada(_conflicto(destino))
        return destino

    @staticmethod
    def _motivo_para_no_consultar(repositorio: Path) -> str | None:
        """Por qué no se llama a git dentro de `repositorio`, por prudencia: su .git apunta a otro
        sitio o su configuración puede ejecutar programas (filtros, fsmonitor, include)."""
        git = repositorio / ".git"
        if not git.is_dir():
            return "su .git apunta a otro sitio (worktree o submódulo)"
        try:
            config = (git / "config").read_text(encoding="utf-8", errors="replace").casefold()
        except OSError:
            config = ""
        if any(clave in config for clave in ("fsmonitor", "[filter", "[include")):
            return "su configuración de git ejecutaría programas al consultarlo"
        return None

    def _git_para_consultar(self, repositorio: Path) -> tuple[str | None, str]:
        """El ejecutable de git para consultar `repositorio`, o None y el motivo."""
        motivo = self._motivo_para_no_consultar(repositorio)
        if motivo:
            return None, motivo
        ejecutable = shutil.which("git.exe") or shutil.which("git")
        if not ejecutable:
            return None, "git no está instalado"
        return ejecutable, ""

    def _ultimo_commit_real(self, repositorio: Path) -> float | None:
        """Fecha (epoch) del último commit del repositorio, con `git log -1 --format=%ct`
        (comando fijo); None si no se puede saber (sin commits, git no responde...)."""
        ejecutable, _ = self._git_para_consultar(repositorio)
        if not ejecutable:
            return None
        try:
            salida = _consultar([os.path.abspath(ejecutable), "--no-optional-locks", "-c",
                                 "core.fsmonitor=false", "-C", str(repositorio), "log", "-1",
                                 "--format=%ct"])
            return float(salida.strip())
        except (OSError, subprocess.SubprocessError, ValueError):
            return None

    def _estado_git_real(self, repositorio: Path) -> tuple[bool | None, str]:
        """¿Tiene el repositorio cambios sin confirmar? Con `git status --porcelain` (comando fijo,
        sin bloqueos opcionales ni fsmonitor), si `_git_para_consultar` lo permite."""
        ejecutable, motivo = self._git_para_consultar(repositorio)
        if not ejecutable:
            return None, motivo
        try:
            salida = _consultar([os.path.abspath(ejecutable), "--no-optional-locks", "-c",
                                 "core.fsmonitor=false", "-C", str(repositorio), "status",
                                 "--porcelain"])
        except (OSError, subprocess.SubprocessError):
            return None, "git no pudo consultarlo"
        cambios = [linea for linea in salida.splitlines() if linea.strip()]
        return bool(cambios), f"{len(cambios)} archivos con cambios" if cambios else "sin cambios"

    def _revisar_para_mover(self, ruta: Path, hecho: str, verbo: str,
                            nube: bool = False) -> None:
        """Antes de mover o renombrar: un archivo no está en uso (ni, al mover, solo en la nube);
        una carpeta no tiene repositorios git con cambios sin confirmar ni archivos en uso (ni,
        al mover, archivos solo en la nube). Si no, `AccionRechazada` con el motivo."""
        nada = f"No se {hecho} nada."
        if not ruta.is_dir():
            if nube and es_solo_en_la_nube(ruta):
                raise AccionRechazada(f"«{ruta.name}» está solo en la nube: {verbo}lo lo "
                                      f"descargaría, y VOX Desk no descarga nada. {nada}")
            if self._en_uso(ruta):
                raise AccionRechazada(f"«{ruta.name}» está en uso (abierto en otro programa). "
                                      f"{nada}")
            return
        revision = revisar(ruta, self._en_uso)
        if not revision.completa:
            raise AccionRechazada(f"No pude revisar «{ruta.name}» a tiempo (sus repositorios y "
                                  f"archivos en uso): es demasiado grande para {verbo}la con VOX "
                                  f"Desk. {nada}")
        for repositorio in revision.repositorios:
            cambios, detalle = self._estado_git(repositorio)
            if cambios is None:
                raise AccionRechazada(f"«{repositorio.name}» es un repositorio git y no pude "
                                      f"comprobar si tiene cambios sin confirmar ({detalle}). "
                                      f"{nada}")
            if cambios:
                raise AccionRechazada(f"«{repositorio.name}» es un repositorio git con cambios "
                                      f"sin confirmar ({detalle}): VOX Desk no mueve ni renombra "
                                      f"repositorios con cambios sin confirmar. {nada}")
        if revision.en_uso:
            raise AccionRechazada("Hay archivos en uso (abiertos en otro programa) dentro de "
                                  f"«{ruta.name}»: {_lista(revision.en_uso, ruta)}. {nada}")
        if nube and revision.en_la_nube:
            raise AccionRechazada(f"Dentro de «{ruta.name}» hay archivos solo en la nube "
                                  f"({_lista(revision.en_la_nube, ruta)}): {verbo}la los "
                                  f"descargaría, y VOX Desk no descarga nada. {nada}")

    def _hacer(self, comando: str, operar: Callable[[], Resultado]) -> Resultado:
        """Hace una operación de archivos. En simulación se anota el comando y solo se hace de
        verdad con operar_en_simulacion. Nunca deja un error crudo de Windows."""
        if self.simular and not self._operar_en_simulacion:
            self.simulados.append({"argv": None, "comando": comando})
            return Resultado(f"hecho: {comando} (simulación: no se tocó nada)")
        try:
            resultado = operar()
        except FileExistsError as error:
            return Resultado("no se ejecutó: " + _conflicto(Path(error.filename or "")), True)
        except PermissionError as error:
            nombre = Path(error.filename or "").name or "el archivo"
            return Resultado(f"falló: «{nombre}» está en uso (abierto en otro programa) o sin "
                             "permiso. No se hizo nada.", True)
        if self.simular and not resultado.es_error:
            self.simulados.append({"argv": None, "comando": comando})
        return resultado

    def _anotar_deshacer(self, comando: str) -> None:
        if self.simular:
            self.simulados.append({"argv": None, "comando": comando})

    # crear

    def _preparar_crear_carpeta(self, args: dict[str, str]) -> Preparada:
        padre = self._carpeta_existente(args["ruta_padre"], "La carpeta donde crear")
        nombre = validar_nombre(args["nombre"])
        destino = self._destino_libre(padre, nombre)
        comando = f'crear la carpeta "{destino}"'

        def operar() -> Resultado:
            os.mkdir(destino)
            sha = hash_carpeta(destino)
            self.creados.anotar("creado", destino, "carpeta", sha, "crear_carpeta")
            return Resultado(f'hecho: creada la carpeta "{destino}".',
                             inverso=self._inverso_creado(destino, sha, "carpeta",
                                                          "crear_carpeta"))
        return Preparada(ejecutar=lambda: self._hacer(comando, operar), comando=comando,
                         vista_previa=f"Crear la carpeta:\n  {destino}",
                         objetivos_todos=(self._alternativas(args["ruta_padre"], padre)
                                          + (str(destino),), (nombre, str(destino))),
                         como_deshacer=self._como("borrarla si sigue vacía"))

    def _preparar_crear_archivo(self, args: dict[str, str]) -> Preparada:
        padre = self._carpeta_existente(args["ruta_padre"], "La carpeta donde crear")
        nombre = nombre_de_texto(args["nombre"])
        contenido = args.get("contenido", "")
        clave = filtro.buscar_clave(contenido)
        if clave:
            raise AccionRechazada(f"El contenido tiene algo con forma de clave o contraseña "
                                  f"({clave[0]}: «{filtro.mostrar_clave(clave[1])}»). VOX Desk "
                                  "no escribe claves ni contraseñas en archivos. No se creó nada.")
        destino = self._destino_libre(padre, nombre)
        if not filtro.es_dictado(contenido, self._turnos_usuario):
            raise AccionRechazada(f"{NO_REDACTA} (el contenido no aparece, palabra por palabra, "
                                  "en lo que escribió el usuario). No se creó nada.")
        datos = contenido.encode("utf-8")
        comando = f'crear el archivo de texto "{destino}" ({len(contenido)} caracteres)'

        def operar() -> Resultado:
            with open(destino, "xb") as archivo:  # nunca sobrescribe
                archivo.write(datos)
            sha = hashlib.sha256(datos).hexdigest()
            self.creados.anotar("creado", destino, "archivo", sha, "crear_archivo_texto")
            return Resultado(f'hecho: creado "{destino}" ({len(contenido)} caracteres).',
                             inverso=self._inverso_creado(destino, sha, "archivo",
                                                          "crear_archivo_texto"))
        lineas = contenido.splitlines()
        if lineas:
            vista_contenido = "Contenido:\n" + "\n".join(f"  | {l}" for l in lineas[:15])
            if len(lineas) > 15:
                vista_contenido += f"\n  (y {len(lineas) - 15} líneas más)"
        else:
            vista_contenido = "Vacío."
        return Preparada(ejecutar=lambda: self._hacer(comando, operar), comando=comando,
                         vista_previa=f"Crear el archivo de texto:\n  {destino}\n{vista_contenido}",
                         objetivos_todos=(self._alternativas(args["ruta_padre"], padre)
                                          + (str(destino),),
                                          (args["nombre"].strip(), nombre, str(destino))),
                         como_deshacer=self._como("borrarlo si no ha cambiado"))

    def _inverso_creado(self, ruta: Path, sha: str, tipo: str, accion: str) -> Inverso:
        """Deshacer lo que creó VOX Desk: borrarlo solo si sigue vacío (una carpeta creada) o sin
        cambios (un archivo o una copia)."""
        vacia = accion == "crear_carpeta"

        def comprobar() -> str | None:
            if not os.path.lexists(ruta):
                return f'«{ruta.name}» ya no está en "{ruta.parent}" (se movió o se borró).'
            if vacia:
                if not ruta.is_dir() or es_enlace(ruta):
                    return f"«{ruta.name}» ya no es la carpeta que creó VOX Desk."
                if not carpeta_vacia(ruta):
                    return f"la carpeta «{ruta.name}» ya no está vacía."
            elif hash_de(ruta) != sha:
                return f"«{ruta.name}» cambió desde que lo creó VOX Desk."
            return None

        def aplicar() -> Resultado:
            motivo = comprobar()
            if motivo:
                return Resultado(f"no se puede deshacer: {motivo} No se tocó nada.", True)
            if vacia:
                if not borrar_carpeta_vacia(ruta):
                    return Resultado(f"no se puede deshacer: la carpeta «{ruta.name}» ya no está "
                                     "vacía o no se pudo borrar. No se tocó nada.", True)
            else:
                borrar_lo_creado(ruta, sha)
            self.creados.anotar("deshecho", ruta, tipo, sha, accion)
            self._anotar_deshacer(f'deshacer {accion}: borrar "{ruta}"')
            return Resultado(f'hecho: borrado "{ruta}", que creó VOX Desk y '
                             + ("seguía vacía." if vacia else "no había cambiado."))
        que = "la carpeta" if tipo == "carpeta" else "el archivo"
        condicion = "si sigue vacía" if vacia else "si no ha cambiado"
        return Inverso(aplicar=aplicar, comprobar=comprobar,
                       descripcion=f'borrar {que} "{ruta}" {condicion} (lo creó VOX Desk)',
                       vista_previa=f'Deshacer {accion}: borrar {que} que creó VOX Desk '
                                    f'{condicion}:\n  {ruta}',
                       objetivos=(str(ruta), ruta.name))

    # renombrar, mover y copiar

    def _preparar_renombrar(self, args: dict[str, str]) -> Preparada:
        origen = self._origen(args["ruta"], "La ruta a renombrar")
        nombre = validar_nombre(args["nombre_nuevo"])
        if origen.is_file() and origen.suffix and not os.path.splitext(nombre)[1]:
            nombre = validar_nombre(nombre + origen.suffix)  # conserva la extensión
        if nombre == origen.name:
            raise AccionRechazada(f"«{origen.name}» ya se llama así. No se renombró nada.")
        if nombre.casefold() == origen.name.casefold():  # solo cambian mayúsculas
            # La política resuelve la ruta (y en Windows, con las mayúsculas del disco): solo
            # se comprueba; el destino conserva las mayúsculas nuevas.
            politica_de_ruta(origen.with_name(nombre), self.raices(), "El destino")
            destino = origen.with_name(nombre)
        else:
            destino = self._destino_libre(origen.parent, nombre)
        self._revisar_para_mover(origen, "renombró", "renombrar")
        comando = f'renombrar "{origen}" a «{destino.name}»'

        def operar() -> Resultado:
            mover(origen, destino)
            self.creados.movido(origen, destino, "renombrar")
            return Resultado(f'hecho: renombrado "{origen}"; ahora se llama «{destino.name}»: '
                             f'"{destino}".',
                             inverso=self._inverso_movido("renombrar", origen, destino,
                                                          self._alternativas(args["ruta"],
                                                                             origen)))
        return Preparada(ejecutar=lambda: self._hacer(comando, operar), comando=comando,
                         vista_previa=f"Renombrar:\n  {origen}\n  → {destino}",
                         objetivos_todos=(self._alternativas(args["ruta"], origen),
                                          (args["nombre_nuevo"].strip(), nombre, str(destino))),
                         como_deshacer=self._como(f"volver a llamarlo «{origen.name}»"))

    def _preparar_mover(self, args: dict[str, str]) -> Preparada:
        origen = self._origen(args["origen"])
        carpeta = self._carpeta_existente(args["destino_carpeta"], "La carpeta de destino")
        if os.path.normcase(str(origen.parent)) == os.path.normcase(str(carpeta)):
            raise AccionRechazada(f'«{origen.name}» ya está en "{carpeta}". No se movió nada.')
        if origen.is_dir() and dentro_de(carpeta, origen):
            raise AccionRechazada(f"No se puede mover «{origen.name}» dentro de sí misma. No se "
                                  "movió nada.")
        destino = self._destino_libre(carpeta, origen.name)
        self._revisar_para_mover(origen, "movió", "mover", nube=True)
        comando = f'mover "{origen}" a "{carpeta}"'

        def operar() -> Resultado:
            mover(origen, destino)
            self.creados.movido(origen, destino, "mover")
            return Resultado(f'hecho: movido "{origen}" a "{destino}".',
                             inverso=self._inverso_movido("mover", origen, destino,
                                                          self._alternativas(
                                                              args["destino_carpeta"], carpeta)))
        return Preparada(ejecutar=lambda: self._hacer(comando, operar), comando=comando,
                         vista_previa=f"Mover:\n  {origen}\n  → {destino}",
                         objetivos_todos=(self._alternativas(args["origen"], origen),
                                          self._alternativas(args["destino_carpeta"], carpeta)
                                          + (str(destino),)),
                         como_deshacer=self._como(f'devolverlo a "{origen.parent}"'))

    def _inverso_movido(self, accion: str, antes: Path, despues: Path,
                        alternativas: tuple[str, ...]) -> Inverso:
        """Deshacer renombrar o mover: volver a `antes`, si `despues` sigue igual y `antes` está
        libre."""
        marca = huella(despues)

        def comprobar() -> str | None:
            if not os.path.lexists(despues):
                return f'«{despues.name}» ya no está en "{despues.parent}" (se movió o se borró).'
            if huella(despues) != marca:
                return f"«{despues.name}» cambió desde la última acción."
            if os.path.lexists(antes) and not _misma(antes, despues):
                return f'ya existe «{antes.name}» en "{antes.parent}", y VOX Desk nunca sobrescribe.'
            if not antes.parent.is_dir():
                return f'la carpeta "{antes.parent}" ya no existe.'
            return None

        def aplicar() -> Resultado:
            motivo = comprobar()
            if motivo:
                return Resultado(f"no se puede deshacer: {motivo} No se tocó nada.", True)
            mover(despues, antes)
            self.creados.movido(despues, antes, "deshacer")
            self._anotar_deshacer(f'deshacer {accion}: "{despues}" vuelve a "{antes}"')
            return Resultado(f'hecho: "{despues}" volvió a "{antes}".')
        descripcion = (f"volver a llamarlo «{antes.name}»" if accion == "renombrar"
                       else f'devolverlo a "{antes.parent}"')
        return Inverso(aplicar=aplicar, comprobar=comprobar, descripcion=descripcion,
                       vista_previa=f"Deshacer {accion}:\n  {despues}\n  → {antes}",
                       objetivos=tuple(dict.fromkeys((str(despues), despues.name, str(antes),
                                                      antes.name, *alternativas))))

    def _preparar_copiar(self, args: dict[str, str]) -> Preparada:
        origen = self._origen(args["origen"])
        carpeta = self._carpeta_existente(args["destino_carpeta"], "La carpeta de destino")
        if origen.is_dir() and dentro_de(carpeta, origen):
            raise AccionRechazada(f"No se puede copiar «{origen.name}» dentro de sí misma. No se "
                                  "copió nada.")
        destino = self._destino_libre(carpeta, origen.name)
        revision = None
        if origen.is_dir():
            revision = revisar(origen, lambda ruta: False, para_copiar=True)
            _exigir_copiable(origen, revision)
            detalle = f"\n  ({len(revision.archivos)} archivos, {_tamano(revision.bytes)})"
        else:
            if es_solo_en_la_nube(origen):
                raise AccionRechazada(f"«{origen.name}» está solo en la nube: VOX Desk no lo "
                                      "descarga para copiarlo. No se copió nada.")
            tamano = origen.stat().st_size
            if tamano > MAXIMO_BYTES_COPIA:
                raise AccionRechazada(f"«{origen.name}» es demasiado grande para copiarlo con VOX "
                                      f"Desk ({_tamano(tamano)}). No se copió nada.")
            detalle = ""
        comando = f'copiar "{origen}" a "{carpeta}"'

        def operar() -> Resultado:
            if revision is None:
                sha, tipo = copiar_archivo(origen, destino), "archivo"
            else:
                sha, tipo = copiar_carpeta(origen, destino, revision), "carpeta"
            self.creados.anotar("creado", destino, tipo, sha, "copiar")
            return Resultado(f'hecho: copiado "{origen}" en "{destino}".',
                             inverso=self._inverso_creado(destino, sha, tipo, "copiar"))
        return Preparada(ejecutar=lambda: self._hacer(comando, operar), comando=comando,
                         vista_previa=f"Copiar:\n  {origen}\n  → {destino}{detalle}",
                         objetivos_todos=(self._alternativas(args["origen"], origen),
                                          self._alternativas(args["destino_carpeta"], carpeta)
                                          + (str(destino),)),
                         como_deshacer=self._como("borrar la copia si no ha cambiado"))

    # ordenar

    def _preparar_ordenar(self, args: dict[str, str]) -> Preparada:
        carpeta = self._carpeta_existente(args["ruta_carpeta"], "La carpeta a ordenar")
        criterio = args["criterio"]
        plan = planear_ordenar(carpeta, criterio, self._en_uso)
        if not plan.movimientos:
            motivo = f": {describir_saltados(plan.saltados)}" if plan.saltados else ""
            raise AccionRechazada(f'No hay archivos que ordenar en "{carpeta}"{motivo}. No se '
                                  "movió nada.")
        total = len(plan.movimientos) + len(plan.saltados)
        comando = f'ordenar "{carpeta}" por {criterio} ({len(plan.movimientos)} archivos)'
        alternativas = self._alternativas(args["ruta_carpeta"], carpeta)
        return Preparada(ejecutar=lambda: self._hacer(comando,
                                                      lambda: self._ordenar(plan, alternativas)),
                         comando=comando, vista_previa=plan.vista_previa(),
                         # Una carpeta con más de 50 archivos pide además «confirmo».
                         nivel_confirmacion=3 if total > MAXIMO_SIN_CONFIRMO else None,
                         # El Plan confirmado nombra la carpeta y el criterio.
                         objetivos_todos=(alternativas, PALABRAS_DEL_CRITERIO[criterio]),
                         como_deshacer=self._como(f'devolver los archivos a "{carpeta}" y borrar '
                                                  "las subcarpetas nuevas si quedan vacías"))

    def _ordenar(self, plan: PlanOrdenar, alternativas: tuple[str, ...]) -> Resultado:
        creadas: list[Path] = []
        for sub in plan.subcarpetas_nuevas:
            ruta = plan.carpeta / sub
            try:
                os.mkdir(ruta)
                creadas.append(ruta)
            except FileExistsError:
                pass  # apareció mientras tanto: si no es una carpeta, sus archivos se saltan
        hechos: list[tuple[Path, Path, tuple | None]] = []
        saltados = list(plan.saltados)
        try:
            for movimiento in plan.movimientos:
                destino = movimiento.destino
                if os.path.lexists(destino):  # apareció mientras tanto: otro sufijo
                    destino = destino.with_name(nombre_libre(destino.parent,
                                                             movimiento.origen.name))
                try:
                    mover(movimiento.origen, destino)
                except PermissionError:
                    saltados.append((movimiento.origen.name, "en uso"))
                    continue
                except OSError:
                    saltados.append((movimiento.origen.name, "no se pudo mover"))
                    continue
                hechos.append((movimiento.origen, destino, huella(destino)))
                self.creados.movido(movimiento.origen, destino, "ordenar")
        except BaseException:
            # Fase 5b: una interrupción (Ctrl+C) a mitad no deja la carpeta a medias. Cada
            # archivo se mueve entero o no se mueve; lo ya movido vuelve a su sitio y se borran
            # las subcarpetas nuevas que queden vacías. Sin acción hecha, nada que registrar.
            for origen, destino, _ in reversed(hechos):
                try:
                    mover(destino, origen)
                    self.creados.movido(destino, origen, "ordenar interrumpido")
                except OSError:
                    pass
            for ruta in creadas:
                borrar_carpeta_vacia(ruta)
            raise
        for ruta in list(creadas):
            if borrar_carpeta_vacia(ruta):
                creadas.remove(ruta)
        total = len(plan.movimientos) + len(plan.saltados)
        if not hechos:
            return Resultado(f'no se ejecutó: no se movió ningún archivo de "{plan.carpeta}": '
                             f"{describir_saltados(saltados)}.", True)
        texto = (f'hecho: ordenada "{plan.carpeta}" por {plan.criterio}: movidos {len(hechos)} '
                 f"de {total} archivos")
        if saltados:
            texto += f"; saltados {len(saltados)}: {describir_saltados(saltados)}"
        return Resultado(texto + ".", inverso=self._inverso_ordenar(plan, hechos, creadas,
                                                                    alternativas))

    def _inverso_ordenar(self, plan: PlanOrdenar, hechos: list[tuple[Path, Path, tuple | None]],
                         creadas: list[Path], alternativas: tuple[str, ...]) -> Inverso:
        """Deshacer un ordenar en un solo paso: cada archivo vuelve a su sitio y se borran las
        subcarpetas que creó, si quedan vacías. Si alguno cambió, se movió o su sitio está
        ocupado, no se toca nada."""

        def comprobar() -> str | None:
            for origen, destino, marca in hechos:
                if huella(destino) != marca:
                    return f"«{destino.name}» cambió o se movió desde que se ordenó la carpeta."
                if os.path.lexists(origen):
                    return (f'ya hay otro «{origen.name}» en "{origen.parent}", y VOX Desk nunca '
                            "sobrescribe.")
            return None

        def aplicar() -> Resultado:
            motivo = comprobar()
            if motivo:
                return Resultado(f"no se puede deshacer: {motivo} No se tocó nada.", True)
            fallos = []
            for origen, destino, _ in reversed(hechos):
                try:
                    mover(destino, origen)
                except OSError:
                    fallos.append(destino.name)
                    continue
                self.creados.movido(destino, origen, "deshacer")
            borradas = []
            for ruta in creadas:
                if borrar_carpeta_vacia(ruta):
                    borradas.append(ruta.name)
            self._anotar_deshacer(f'deshacer ordenar: {len(hechos) - len(fallos)} archivos '
                                  f'vuelven a "{plan.carpeta}"')
            if fallos:
                return Resultado(f"deshecho a medias: volvieron {len(hechos) - len(fallos)} de "
                                 f"{len(hechos)}; no se pudieron devolver: {', '.join(fallos)}.",
                                 True)
            texto = f'hecho: los {len(hechos)} archivos volvieron a "{plan.carpeta}"'
            if borradas:
                texto += f"; se borraron las subcarpetas vacías que creó: {', '.join(borradas)}"
            return Resultado(texto + ".")
        lineas = [f"  {d.relative_to(plan.carpeta).as_posix()} → {o.name}" for o, d, _ in hechos]
        vista = (f'Deshacer el orden de "{plan.carpeta}": {len(hechos)} archivos vuelven a su '
                 "sitio:\n" + "\n".join(lineas))
        if creadas:
            vista += ("\nSubcarpetas que se borran si quedan vacías: "
                      + ", ".join(r.name for r in creadas) + ".")
        return Inverso(aplicar=aplicar, comprobar=comprobar, vista_previa=vista,
                       descripcion=f'devolver los {len(hechos)} archivos a "{plan.carpeta}" y '
                                   "borrar las subcarpetas que creó si quedan vacías",
                       objetivos=tuple(dict.fromkeys((str(plan.carpeta), plan.carpeta.name,
                                                      *alternativas))))

    # ---------- información del equipo ----------

    # ---------- archivos de riesgo alto (fase 5) ----------

    def _archivo_existente(self, valor: str, que: str) -> Path:
        """Un archivo (no una carpeta ni un enlace) que cumple la política de rutas y no es un
        archivo protegido."""
        texto = valor.strip().strip('"')
        if os.path.isabs(texto) and es_enlace(Path(os.path.normpath(texto))):
            raise RutaNoPermitida(f'"{texto}" es un enlace: VOX Desk no lo toca.')
        ruta = self._resolver_ruta(valor, que)
        if not ruta.is_file():
            raise RutaNoPermitida(f'"{ruta}" no es un archivo.')
        if archivo_protegido(ruta.name):
            raise RutaNoPermitida(f'"{ruta.name}" es un archivo protegido (credenciales, claves o '
                                  "configuración): VOX Desk no lo toca.")
        if es_solo_en_la_nube(ruta):
            raise AccionRechazada(f"«{ruta.name}» está solo en la nube y VOX Desk no descarga "
                                  "nada.")
        if self._en_uso(ruta):
            raise AccionRechazada(f"«{ruta.name}» está en uso (abierto en otro programa).")
        return ruta

    def carpeta_de_respaldos(self) -> Path:
        return self._respaldos if self._respaldos is not None else carpeta_de_respaldos()

    def _ruta_del_respaldo(self, ruta: Path) -> Path:
        """~/.voxdesk/respaldos/<fecha>/<unidad>/<ruta original> (sin sobrescribir otra copia)."""
        unidad, resto = os.path.splitdrive(str(ruta))
        partes = [p for p in Path(resto).parts[1:-1]]
        carpeta = self.carpeta_de_respaldos() / datetime.now().strftime("%Y-%m-%d")
        if unidad:
            carpeta = carpeta / unidad.rstrip(":").replace("\\", "").replace("/", "")
        carpeta = carpeta.joinpath(*partes) if partes else carpeta
        carpeta.mkdir(parents=True, exist_ok=True)
        return carpeta / nombre_libre(carpeta, ruta.name)

    def _preparar_editar(self, args: dict[str, str]) -> Preparada:
        nada = "No se editó nada."
        ruta = self._archivo_existente(args["ruta"], "El archivo a editar")
        if ruta.suffix.casefold() not in EXTENSIONES_DE_TEXTO:
            raise AccionRechazada(f"«{ruta.name}» no es un archivo de texto plano: VOX Desk solo "
                                  "edita " + ", ".join(EXTENSIONES_DE_TEXTO) + f". {nada}")
        if ruta.stat().st_size > MAXIMO_EDITABLE:
            raise AccionRechazada(f"«{ruta.name}» pasa de 1 MB: VOX Desk solo edita archivos de "
                                  f"texto de hasta 1 MB. {nada}")
        datos = ruta.read_bytes()
        hash_antes = hashlib.sha256(datos).hexdigest()
        bom = datos.startswith(codecs.BOM_UTF8)
        try:
            texto = datos[len(codecs.BOM_UTF8) if bom else 0:].decode("utf-8")
        except UnicodeDecodeError:
            raise AccionRechazada(f"«{ruta.name}» no es texto UTF-8: VOX Desk no lo edita para no "
                                  f"estropearlo. {nada}") from None
        if "\0" in texto:
            raise AccionRechazada(f"«{ruta.name}» no es texto plano. {nada}")
        salto = "\r\n" if "\r\n" in texto else "\n"

        def del_usuario(valor: str, que: str) -> str:
            clave = filtro.buscar_clave(valor)
            if clave:
                raise AccionRechazada(f"{que} tiene algo con forma de clave o contraseña "
                                      f"({clave[0]}: «{filtro.mostrar_clave(clave[1])}»). VOX Desk "
                                      f"no escribe claves ni contraseñas en archivos. {nada}")
            if valor.strip() and not filtro.es_dictado(valor, self._turnos_usuario):
                raise AccionRechazada(f"{NO_REDACTA} ({que.lower()} no aparece, palabra por "
                                      f"palabra, en lo que escribió el usuario). {nada}")
            return valor.replace("\r\n", "\n").replace("\n", salto)

        if "texto_nuevo" in args:
            nuevo = del_usuario(args["texto_nuevo"], "El texto nuevo")
            if texto.endswith(("\n", "\r")) and nuevo and not nuevo.endswith("\n"):
                nuevo += salto
            como = "todo su texto"
        else:
            cambio = json.loads(args["reemplazar"])
            buscado = cambio["buscar"].replace("\r\n", "\n").replace("\n", salto)
            if not buscado.strip():
                raise ParametrosInvalidos('reemplazar: "buscar" no puede estar vacío.')
            veces = texto.count(buscado)
            if veces == 0:
                raise AccionRechazada(f"«{cambio['buscar']}» no aparece en «{ruta.name}». {nada}")
            if veces > 1:
                raise AccionRechazada(f"«{cambio['buscar']}» aparece {veces} veces en "
                                      f"«{ruta.name}»: pide al usuario un trozo más largo que "
                                      f"aparezca una sola vez. {nada}")
            nuevo = texto.replace(buscado, del_usuario(cambio["por"], "El texto de «por»"), 1)
            como = f"«{cambio['buscar']}» por «{cambio['por']}»"
        if nuevo == texto:
            raise AccionRechazada(f"El texto de «{ruta.name}» no cambiaría. {nada}")
        nuevos_datos = (codecs.BOM_UTF8 if bom else b"") + nuevo.encode("utf-8")
        if len(nuevos_datos) > MAXIMO_EDITABLE:
            raise AccionRechazada(f"«{ruta.name}» pasaría de 1 MB. {nada}")
        hash_despues = hashlib.sha256(nuevos_datos).hexdigest()
        diff = [linea for linea in difflib.unified_diff(texto.splitlines(), nuevo.splitlines(),
                                                         lineterm="", n=1)
                if not linea.startswith(("---", "+++"))]
        if len(diff) > MAXIMO_LINEAS_DIFF:
            diff = diff[:MAXIMO_LINEAS_DIFF] + [f"(y {len(diff) - MAXIMO_LINEAS_DIFF} líneas "
                                                "más de diferencias)"]
        cambiadas = sum(1 for linea in diff if linea[:1] in "+-")
        comando = f'editar el archivo de texto "{ruta}" ({como})'

        def operar() -> Resultado:
            respaldo = self._ruta_del_respaldo(ruta)
            if copiar_archivo(ruta, respaldo) != hash_antes:
                raise AccionRechazada(f"«{ruta.name}» cambió desde la vista previa. {nada}")
            reescribir(ruta, nuevos_datos, hash_antes)
            return Resultado(f'hecho: editado "{ruta}" ({cambiadas} líneas quitadas o puestas). '
                             f'Copia de seguridad del original: "{respaldo}".',
                             inverso=self._inverso_editado(ruta, respaldo, hash_antes,
                                                           hash_despues))
        vista = (f"Editar el archivo de texto:\n  {ruta}\n"
                 "Cambios (- se quita, + se pone):\n" + "\n".join(f"  {l}" for l in diff)
                 + f"\nAntes se guarda una copia de seguridad en {self.carpeta_de_respaldos()}.")
        return Preparada(ejecutar=lambda: self._hacer(comando, operar), comando=comando,
                         vista_previa=vista,
                         objetivos_todos=(self._alternativas(args["ruta"], ruta),),
                         como_deshacer=self._como("restaurar la copia de seguridad si el "
                                                  "archivo no ha cambiado"))

    def _inverso_editado(self, ruta: Path, respaldo: Path, hash_antes: str,
                         hash_despues: str) -> Inverso:
        """Deshacer editar_texto: volver a poner la copia de seguridad, solo si el archivo sigue
        como lo dejó VOX Desk y la copia sigue intacta."""
        def comprobar() -> str | None:
            if es_enlace(ruta) or not ruta.is_file():
                return f'«{ruta.name}» ya no está en "{ruta.parent}" (se movió o se borró).'
            if hash_archivo(ruta) != hash_despues:
                return f"«{ruta.name}» cambió después de que lo editara VOX Desk."
            if not respaldo.is_file() or hash_archivo(respaldo) != hash_antes:
                return f'la copia de seguridad "{respaldo}" ya no está o cambió.'
            return None

        def aplicar() -> Resultado:
            motivo = comprobar()
            if motivo:
                return Resultado(f"no se puede deshacer: {motivo} No se tocó nada.", True)
            reescribir(ruta, respaldo.read_bytes(), hash_despues)
            self._anotar_deshacer(f'deshacer editar_texto: restaurar "{ruta}" desde "{respaldo}"')
            return Resultado(f'hecho: restaurado "{ruta}" desde su copia de seguridad (la copia '
                             f'sigue en "{respaldo}").')
        return Inverso(aplicar=aplicar, comprobar=comprobar,
                       descripcion=f'restaurar "{ruta}" desde su copia de seguridad si no ha '
                                   "cambiado",
                       vista_previa=f"Deshacer editar_texto: restaurar el archivo desde su copia "
                                    f"de seguridad (si no ha cambiado):\n  {ruta}\n  copia: "
                                    f"{respaldo}",
                       objetivos=(str(ruta), ruta.name))

    def motivos_importante(self, ruta: Path) -> list[str]:
        """Por qué `ruta` es un archivo importante (politica.motivos_importante, con las reglas
        de config.toml y el estado de git de esta sesión)."""
        return motivos_importante(ruta, self.config.importantes, estado_git=self._estado_git,
                                  ultimo_commit=self._ultimo_commit)

    def _preparar_papelera(self, args: dict[str, str]) -> Preparada:
        nada = "No se envió nada a la Papelera."
        texto = args["ruta"].strip().strip('"')
        ruta = self._resolver_ruta(args["ruta"], "Lo que se envía a la Papelera")
        if ruta.is_dir() and not es_enlace(ruta):
            raise AccionRechazada(f"«{ruta.name}» es una carpeta: VOX Desk solo envía a la "
                                  f"Papelera archivos. {nada}")
        ruta = self._archivo_existente(texto, "Lo que se envía a la Papelera")
        # (a) Lo creó VOX Desk.
        entrada = self.creados.creado(ruta)
        if entrada is None or entrada.get("tipo") != "archivo":
            raise AccionRechazada(f"«{ruta.name}» no lo creó VOX Desk (no está en su registro "
                                  "de lo que crea): VOX Desk solo envía a la Papelera archivos "
                                  f"que creó él mismo. {nada}")
        # (b) No cambió desde entonces.
        if hash_de(ruta) != entrada.get("hash"):
            raise AccionRechazada(f"«{ruta.name}» cambió desde que lo creó VOX Desk (su contenido "
                                  "ya no es el mismo): VOX Desk solo envía a la Papelera lo que "
                                  f"creó y nadie cambió. {nada}")
        # (c) No es importante.
        motivos = self.motivos_importante(ruta)
        if motivos:
            raise AccionRechazada(f"«{ruta.name}» es un archivo importante: "
                                  + "; ".join(motivos) + ". VOX Desk nunca envía a la Papelera "
                                  f"un archivo importante. {nada}")
        tamano = ruta.stat().st_size
        cuando = str(entrada.get("fecha", ""))[:16].replace("T", " ")
        comando = f'enviar "{ruta}" a la Papelera de reciclaje'

        def operar() -> Resultado:
            if hash_de(ruta) != entrada.get("hash"):
                return Resultado(f"no se ejecutó: «{ruta.name}» cambió desde la vista previa. "
                                 f"{nada}", True)
            try:
                self.papelera.enviar(ruta)
            except ErrorPapelera as error:
                return Resultado(f"falló: {error}", True)
            self.creados.anotar("papelera", ruta, "archivo", entrada.get("hash", ""),
                                "enviar_a_papelera")
            return Resultado(f'hecho: enviado "{ruta}" a la Papelera de reciclaje. Para '
                             "recuperarlo, abre la Papelera y elige «Restaurar»: VOX Desk no lo "
                             "deshace.")
        return Preparada(ejecutar=lambda: self._hacer(comando, operar), comando=comando,
                         vista_previa=f"Enviar a la Papelera de reciclaje (se puede restaurar "
                                      f"desde ella):\n  {ruta} ({_tamano(tamano)}, creado por VOX "
                                      f"Desk el {cuando}, sin cambios desde entonces)",
                         objetivos_todos=(self._alternativas(args["ruta"], ruta),),
                         como_deshacer="no se deshace con VOX Desk: está en la Papelera de "
                                       "reciclaje; ábrela y elige «Restaurar»")

    def _preparar_vaciar(self, args: dict[str, str]) -> Preparada:
        try:
            elementos, octetos = self.papelera.contenido()
        except ErrorPapelera as error:
            raise AccionRechazada(f"{error} No se vació nada.") from None
        if elementos <= 0:
            raise AccionRechazada("La Papelera de reciclaje ya está vacía: no hay nada que vaciar.")
        que = f"{elementos} elemento{'s' if elementos != 1 else ''}, {_tamano(octetos)}"
        comando = f"vaciar la Papelera de reciclaje de todas las unidades ({que})"

        def operar() -> Resultado:
            try:
                self.papelera.vaciar()
            except ErrorPapelera as error:
                return Resultado(f"falló: {error}", True)
            return Resultado(f"hecho: Papelera de reciclaje vaciada ({que}). No se puede "
                             "deshacer.")
        return Preparada(ejecutar=lambda: self._hacer(comando, operar), comando=comando,
                         vista_previa=f"Vaciar la Papelera de reciclaje: {que}.\nNO SE PUEDE "
                                      "DESHACER: lo que hay en la Papelera se borra para siempre "
                                      "(ni VOX Desk ni Windows podrán recuperarlo).",
                         objetivos=("papelera",),
                         como_deshacer="no se puede deshacer: lo que había en la Papelera se "
                                       "borró para siempre")

    # ---------- mantenimiento (fase 5) ----------

    def _preparar_mantenimiento(self, id_: str) -> Callable[[dict[str, str]], Preparada]:
        """Niveles 2 y 3 sin cuenta atrás: un programa de System32 con argumentos fijos."""
        def preparar(args: dict[str, str]) -> Preparada:
            programa, argumentos = MANTENIMIENTO[id_]
            argv = [self._ejecutable(programa), *argumentos]
            vista = None
            if id_ == "cache_store":
                vista = (f"Restablecer la caché de Microsoft Store con {_mostrar(argv)}: se abre "
                         "una ventana vacía unos segundos y después la Store. No desinstala "
                         "aplicaciones ni borra tus datos. No se puede deshacer (no hace falta).")
            return Preparada(ejecutar=lambda: self._resultado_de(argv), comando=_mostrar(argv),
                             vista_previa=vista, objetivos=NOMBRES_EN_EL_PLAN[id_],
                             como_deshacer=SIN_DESHACER_MANTENIMIENTO)
        return preparar

    def _carpeta_de_temporales(self) -> Path:
        if self._temporales is not None:
            carpeta = Path(self._temporales).resolve()
            if not carpeta.is_dir():
                raise AccionRechazada(f'La carpeta de temporales "{carpeta}" no existe.')
            return carpeta
        return temporales_del_sistema()

    def _preparar_limpiar(self, args: dict[str, str]) -> Preparada:
        raiz = self._carpeta_de_temporales()
        plan = planear_limpieza(raiz, self._en_uso)
        saltados = [f"{len(plan.en_uso)} en uso", f"{plan.recientes} de las últimas 24 h"]
        if plan.enlaces:
            saltados.append(f"{plan.enlaces} enlaces")
        if not plan.archivos:
            raise AccionRechazada(f'No hay nada que limpiar en "{raiz}" (se saltan '
                                  f"{', '.join(saltados)}).")
        que = f"{len(plan.archivos)} archivos, {_tamano(plan.bytes_)}"
        comando = f'limpiar la carpeta de temporales "{raiz}" ({que})'
        vista = (f"Limpiar la carpeta de temporales de Windows:\n  {raiz}\n"
                 f"Se borrarán {que}, y las carpetas que queden vacías, solo dentro de esa "
                 f"carpeta. Se saltan {', '.join(saltados)}.\n"
                 "No se puede deshacer: los temporales no van a la Papelera.")
        if plan.en_uso:
            vista += f"\nEn uso: {_lista(plan.en_uso, raiz, 10)}."
        if not plan.completa:
            vista += ("\nLa carpeta es muy grande: solo se revisó una parte y solo se borra lo "
                      "revisado.")

        def operar() -> Resultado:
            borrados, octetos, en_uso = limpiar_temporales(plan)
            todos = plan.en_uso + en_uso
            texto = (f'hecho: borrados {borrados} archivos ({_tamano(octetos)}) de la carpeta de '
                     f'temporales "{raiz}".')
            if plan.recientes:
                texto += f" No se tocaron {plan.recientes} de las últimas 24 h."
            if todos:
                texto += (f" Saltados por estar en uso ({len(todos)}): "
                          f"{_lista(todos, raiz, 10)}.")
            return Resultado(texto)
        return Preparada(ejecutar=lambda: self._hacer(comando, operar), comando=comando,
                         vista_previa=vista, objetivos=NOMBRES_EN_EL_PLAN["limpiar_temporales"],
                         como_deshacer="no se puede deshacer: los temporales se borraron (no van "
                                       "a la Papelera)")

    def _preparar_apagar(self, id_: str) -> Callable[[dict[str, str]], Preparada]:
        """apagar y reiniciar: tras «confirmo», una cuenta atrás visible de 30 s que se cancela
        con cualquier tecla; después, shutdown con argumentos fijos."""
        verbo = {"apagar": "Apagar", "reiniciar": "Reiniciar"}[id_]

        def preparar(args: dict[str, str]) -> Preparada:
            programa, argumentos = MANTENIMIENTO[id_]
            argv = [self._ejecutable(programa), *argumentos]
            ventanas = self._ventanas_abiertas()
            if ventanas is None:
                abiertas = ("No pude saber qué programas tienen documentos abiertos: guarda tu "
                            "trabajo antes.")
            elif ventanas:
                abiertas = ("Programas con ventanas abiertas (Windows los cerrará; guarda antes "
                            "lo que no hayas guardado):\n" + "\n".join(f"  - {v}"
                                                                     for v in ventanas[:15]))
            else:
                abiertas = "No hay programas con ventanas abiertas."
            vista = (f"{verbo} el equipo con {_mostrar(argv)}, tras una cuenta atrás de "
                     f"{CUENTA_ATRAS_S} s que puedes cancelar pulsando cualquier tecla.\n"
                     + abiertas)

            def ejecutar() -> Resultado:
                if not self._cuenta_atras(CUENTA_ATRAS_S, f"{verbo} el equipo"):
                    return Resultado(f"cancelado: pulsaste una tecla durante la cuenta atrás. No "
                                     f"se hizo nada ({verbo.lower()} el equipo).")
                return self._resultado_de(argv)
            return Preparada(ejecutar=ejecutar, comando=_mostrar(argv), vista_previa=vista,
                             objetivos=NOMBRES_EN_EL_PLAN[id_],
                             como_deshacer=SIN_DESHACER_MANTENIMIENTO)
        return preparar

    def _ventanas_abiertas(self) -> list[str] | None:
        consultar = getattr(self.equipo, "ventanas_abiertas", None)
        if consultar is None:
            return None
        try:
            return consultar()
        except OSError:
            return None

    def _preparar_elevado(self, id_: str) -> Callable[[dict[str, str]], Preparada]:
        """Nivel 4 (solo con el perfil admin): con la elevación de Windows, en una consola
        visible que muestra la salida y se queda abierta."""
        que = {"sfc_scannow": ("Reparar los archivos de sistema de Windows", "5 a 15 minutos"),
               "dism_restaurar": ("Reparar la imagen de Windows (puede descargar archivos de "
                                  "Windows Update)", "10 a 30 minutos")}[id_]

        def preparar(args: dict[str, str]) -> Preparada:
            programa, parametros = ELEVADOS[id_]
            ejecutable = self._ejecutable(programa)
            comando = f"{_mostrar([ejecutable])} {parametros} (como administrador)"
            vista = (f"{que[0]} con «{parametros[3:]}»: Windows pedirá permiso de "
                     "administrador (UAC) y se abrirá una ventana del símbolo del sistema con el "
                     f"progreso, que se queda abierta al terminar. Tarda de {que[1]}. No cambia "
                     "tus archivos.")

            def ejecutar() -> Resultado:
                if self.simular:
                    self.simulados.append({"argv": [ejecutable, *parametros.split()],
                                           "comando": comando, "elevado": True})
                    return Resultado(f"hecho: {comando}")
                if sys.platform != "win32":
                    return Resultado("falló: solo funciona en Windows. No se ejecutó nada.", True)
                codigo = _lanzar_elevado(ejecutable, parametros)
                if codigo <= 32:
                    return Resultado(f"no se ejecutó: Windows no lo lanzó (código {codigo}; si "
                                     "cancelaste la ventana de permisos de administrador, es lo "
                                     "esperado).", True)
                return Resultado(f"lanzado: {comando}. La ventana del símbolo del sistema muestra "
                                 f"el progreso y el resultado (tarda de {que[1]}).")
            return Preparada(ejecutar=ejecutar, comando=comando, vista_previa=vista,
                             objetivos=NOMBRES_EN_EL_PLAN[id_], elevada=True,
                             como_deshacer=SIN_DESHACER_MANTENIMIENTO)
        return preparar

    def _preparar_info(self, args: dict[str, str]) -> Preparada:
        tema = args["tema"]
        if tema == "tamano_carpeta":
            destino = self.validar_ruta(ruta=args["ruta"])
            if not destino.is_dir():
                raise RutaNoPermitida(f'"{destino}" no es una carpeta.')
            raices = self.raices()
            return Preparada(ejecutar=lambda: self.equipo.tamano_carpeta(destino, raices=raices))
        if tema == "conexion":
            try:
                host = validar_host(args["host"])
            except ValueError as error:
                raise AccionRechazada(str(error)) from None
            return Preparada(ejecutar=lambda: self.equipo.conexion(host))
        return Preparada(ejecutar=getattr(self.equipo, tema))

    # ---------- repositorios (fase 6) ----------

    def _preparar_clonar(self, args: dict[str, str]) -> Preparada:
        nada = "No se clonó nada."
        try:
            repositorio = leer_url(args["url"])
        except ValueError as error:
            raise AccionRechazada(f"{error} {nada}") from None
        destino = args.get("destino", "").strip()
        if not destino or not self._lo_dijo_el_usuario(destino):
            raise FaltaDato(P_DONDE_CLONAR.si_falta)
        carpeta = self._donde_clonar(destino)
        final = self._carpeta_del_clon(carpeta, repositorio.nombre)
        self._git(["--version"], TIEMPO_LIMITE_S)  # si no está instalado, lo dice ahora
        ficha, problema = self._ficha(repositorio)
        comando = f'git clone --no-recurse-submodules {repositorio.url}.git "{final}"'
        seguro = ficha is not None and ficha.licencia_reconocida

        def operar() -> Resultado:
            try:
                proceso = self._git(argumentos_de_clonar(repositorio, final), TIEMPO_CLONAR_S)
            except subprocess.TimeoutExpired:
                return Resultado(f"falló: la descarga pasó de {TIEMPO_CLONAR_S:.0f} s y se paró. "
                                 + self._retirar_a_medias(final), True)
            if proceso.returncode != 0:
                ultima = (str(proceso.stderr or "").strip().splitlines() or [""])[-1]
                detalle = una_linea(ultima, 200) or f"código {proceso.returncode}"
                return Resultado(f"falló: git no pudo clonar {repositorio.url} ({detalle}). "
                                 + self._retirar_a_medias(final), True)
            estado, _ = self._estado_del_clon(final)
            commit = estado.commit if estado else ""
            self.creados.anotar("creado", final, "repositorio", commit, "clonar_repositorio")
            return Resultado(f'hecho: clonado {repositorio.url} en "{final}"'
                             + (f" (commit {commit[:7]})" if commit[:1].isalnum() else "")
                             + ". No se ejecutó nada de su contenido.",
                             inverso=self._inverso_clonado(final, estado))
        return Preparada(ejecutar=lambda: self._hacer(comando, operar), comando=comando,
                         vista_previa=self._vista_del_clon(repositorio, final, ficha, problema),
                         nivel_confirmacion=None if seguro else 3,
                         objetivos_todos=((repositorio.url, f"{repositorio.url}.git",
                                           repositorio.completo),
                                          (*self._alternativas(destino, carpeta), str(final))),
                         como_deshacer=self._como("enviarlo a la Papelera si sigue sin cambios"))

    def _lo_dijo_el_usuario(self, destino: str) -> bool:
        """¿Es `destino` una carpeta que nombró el usuario en esta sesión (por su ruta, su nombre o
        el de la carpeta conocida), o que vio en el Plan que acaba de confirmar? Sin turnos del
        usuario (llamadas directas de código), sí."""
        if not self._turnos_usuario or self.puerta.confirmado_en_el_plan(destino):
            return True
        ruta = destino.strip('"').rstrip("\\/")
        conocida = next((c.nombre for c in self.carpetas_conocidas()
                         if os.path.normcase(str(c.ruta)) == os.path.normcase(ruta)), None)
        nombre = conocida or PureWindowsPath(ruta).name or ruta
        return nombrada_en(nombre, "\n".join(self._turnos_usuario))

    def _donde_clonar(self, destino: str) -> Path:
        """La carpeta de destino: existe, o la creará una crear_carpeta que espera el mismo «sí»."""
        origen = "La carpeta donde clonar"
        try:
            return self._carpeta_existente(destino, origen)
        except RutaNoEncontrada:
            ruta = politica_de_ruta(destino, self.raices(), origen)
            for accion, args in self.puerta.en_espera():
                if accion == "crear_carpeta":
                    padre = self._carpeta_existente(args["ruta_padre"], "La carpeta donde crear")
                    nueva = padre / validar_nombre(args["nombre"])
                    if os.path.normcase(str(nueva)) == os.path.normcase(str(ruta)):
                        return ruta
            raise

    def _carpeta_del_clon(self, carpeta: Path, nombre: str) -> Path:
        """<destino>/<nombre del repositorio>: cumple la política y no existe o está vacía."""
        if nombre.endswith(".") or nombre.split(".")[0].casefold() in NOMBRES_RESERVADOS:
            raise AccionRechazada(f"«{nombre}» no puede ser el nombre de una carpeta en Windows. "
                                  "No se clonó nada.")
        final = politica_de_ruta(carpeta / nombre, self.raices(), "La carpeta del repositorio")
        if os.path.lexists(final) and (es_enlace(final) or not carpeta_vacia(final)):
            raise AccionRechazada(f'ya existe «{nombre}» en "{carpeta}" y no está vacía: VOX Desk '
                                  "nunca sobrescribe. No se clonó nada.")
        return final

    def _ficha(self, repositorio: Repositorio) -> tuple[Ficha | None, str]:
        """La ficha de GitHub, o None y por qué no la hay. Si GitHub dice que el repositorio no
        existe, `AccionRechazada`."""
        momento, ficha = self._fichas.get(repositorio, (0.0, None))
        if ficha is not None and time.monotonic() - momento < VIGENCIA_FICHA_S:
            return ficha, ""
        try:
            ficha = leer_ficha(self._github(repositorio.usuario, repositorio.nombre), repositorio)
        except RepositorioNoExiste:
            raise AccionRechazada(f"GitHub no encuentra {repositorio.url}: no existe o no es "
                                  "público. No se clonó nada.") from None
        except GitHubNoResponde as error:
            return None, str(error)
        self._fichas[repositorio] = (time.monotonic(), ficha)
        return ficha, ""

    @staticmethod
    def _vista_del_clon(repositorio: Repositorio, final: Path, ficha: Ficha | None,
                        problema: str) -> str:
        lineas = ["Clonar un repositorio de GitHub:", f"  {repositorio.url}", f"  → {final}"]
        atencion = ""
        if ficha is None:
            lineas.append(f"  Nombre: {repositorio.completo}")
            atencion = (f"GitHub no dio los datos del repositorio ({problema}): no se conocen su "
                        "descripción, su licencia, su tamaño ni su rama.")
        else:
            tamano = ("no consta" if ficha.tamano_kb is None
                      else _tamano(max(1, ficha.tamano_kb) * 1024))
            lineas += [f"  Nombre: {ficha.nombre}",
                       f"  Descripción: {ficha.descripcion or '(sin descripción)'}",
                       f"  Licencia: {ficha.licencia or 'ninguna que GitHub reconozca'}",
                       f"  Tamaño aproximado: {tamano}",
                       f"  Rama por defecto: {ficha.rama or 'no consta'}"]
            if not ficha.licencia_reconocida:
                atencion = ("su licencia no es una de las que VOX Desk reconoce "
                            f"({', '.join(sorted(LICENCIAS))}): puede que no tengas permiso para "
                            "usar ese código.")
        if atencion:
            lineas.append(f"Atención: {atencion}")
        lineas.append("Solo se descargan sus archivos: no se ejecuta nada del repositorio.")
        return "\n".join(lineas)

    def _retirar_a_medias(self, final: Path) -> str:
        """Lo que dejó una descarga que no terminó. git suele borrarlo; si no, a la Papelera."""
        if not final.is_dir() or carpeta_vacia(final):
            return "No quedó nada en la carpeta."
        try:
            self.papelera.enviar(final)
        except ErrorPapelera:
            return f'Quedó a medias en "{final}": puedes borrarla.'
        return "Lo que había descargado se envió a la Papelera."

    def _estado_del_clon(self, carpeta: Path) -> tuple[EstadoDelClon | None, str]:
        """El commit y los cambios de un repositorio clonado, o None y por qué no se sabe."""
        motivo = self._motivo_para_no_consultar(carpeta)
        if motivo:
            return None, motivo
        salidas = []
        for argumentos in argumentos_de_estado(carpeta):
            try:
                proceso = self._git(argumentos, TIEMPO_ESTADO_S)
            except (AccionRechazada, OSError, subprocess.SubprocessError):
                return None, "git no pudo consultarlo"
            if proceso.returncode != 0:
                return None, "git no pudo consultarlo"
            salidas.append(proceso.stdout or "")
        return leer_estado(*salidas), ""

    def _inverso_clonado(self, carpeta: Path, al_clonar: EstadoDelClon | None) -> Inverso:
        """Deshacer clonar_repositorio: la carpeta entera a la Papelera, solo si sigue tal como se
        descargó (la excepción de `politica.motivos_de_un_clon`), sin contar las carpetas de
        paquetes que creó VOX Desk dentro."""
        def comprobar() -> str | None:
            if not os.path.lexists(carpeta):
                return f'«{carpeta.name}» ya no está en "{carpeta.parent}" (se movió o se borró).'
            entrada = self.creados.creado(carpeta)
            if (entrada is None or entrada.get("tipo") != "repositorio" or es_enlace(carpeta)
                    or not carpeta.is_dir()):
                return f"«{carpeta.name}» ya no es la carpeta que clonó VOX Desk."
            ahora, motivo = self._estado_del_clon(carpeta)
            if al_clonar is None or ahora is None:
                return (f"no pude comprobar si «{carpeta.name}» tiene cambios tuyos "
                        f"({motivo or 'no consta cómo estaba al clonarlo'}).")
            suyas = self._paquetes_de_vox(carpeta)
            ahora = replace(ahora, cambios=tuple(c for c in ahora.cambios if not any(
                dentro_de(carpeta / c, suya) for suya in suyas)))
            motivos = motivos_de_un_clon(replace(al_clonar, commit=entrada.get("hash", "")), ahora)
            if motivos:
                return (f"«{carpeta.name}» ya es un proyecto activo: {'; '.join(motivos)}. VOX "
                        "Desk no lo envía a la Papelera; hazlo tú si ya no lo necesitas.")
            return None

        def aplicar() -> Resultado:
            motivo = comprobar()
            if motivo:
                return Resultado(f"no se puede deshacer: {motivo} No se tocó nada.", True)
            try:
                self.papelera.enviar(carpeta)
            except ErrorPapelera as error:
                return Resultado(f"falló: {error}", True)
            self.creados.anotar("papelera", carpeta, "repositorio",
                                al_clonar.commit if al_clonar else "", "clonar_repositorio")
            self._anotar_deshacer(f'deshacer clonar_repositorio: enviar "{carpeta}" a la Papelera')
            return Resultado(f'hecho: enviado a la Papelera "{carpeta}", que clonó VOX Desk y '
                             "seguía sin cambios tuyos.")
        return Inverso(aplicar=aplicar, comprobar=comprobar,
                       descripcion=f'enviar a la Papelera la carpeta "{carpeta}" si sigue sin '
                                   "cambios (la clonó VOX Desk)",
                       vista_previa="Deshacer clonar_repositorio: enviar a la Papelera la carpeta "
                                    f"que clonó VOX Desk, si sigue sin cambios:\n  {carpeta}",
                       objetivos=(str(carpeta), carpeta.name))

    def _preparar_analizar(self, args: dict[str, str]) -> Preparada:
        carpeta = self._carpeta_existente(args["ruta"], "La carpeta del proyecto")
        return Preparada(ejecutar=lambda: texto_del_analisis(analizar(carpeta), self._version_de))

    # ---------- instalar y desinstalar programas (fase 6) ----------

    def _pedir_a_winget(self, argumentos: list[str]) -> subprocess.CompletedProcess:
        """Una consulta a winget, que no cambia nada."""
        try:
            return self._winget(argumentos, winget.TIEMPO_CONSULTA_S)
        except (OSError, subprocess.SubprocessError):
            raise AccionRechazada("winget no respondió. No se hizo nada.") from None

    def _ficha_del_programa(self, id_: str) -> Programa:
        """La ficha de winget de ese id exacto. Si no existe o no es uno solo, `AccionRechazada` con
        los ids posibles: elige el usuario."""
        momento, programa = self._programas.get(id_, (0.0, None))
        if programa is not None and time.monotonic() - momento < VIGENCIA_FICHA_S:
            return programa
        if winget.es_id(id_):
            proceso = self._pedir_a_winget(winget.para_mostrar(id_))
            programa = winget.leer_ficha(proceso.stdout or "", id_)
            if programa is not None:
                self._programas[id_] = (time.monotonic(), programa)
                return programa
            if winget.codigo_de(proceso) not in (winget.NO_ENCONTRADO, winget.VARIOS):
                raise AccionRechazada(f"winget no pudo consultar «{id_}» "
                                      f"({winget.motivo_de_fallo(proceso)}). No se instaló nada.")
        posibles: list[Programa] = []
        for texto in winget.busquedas(id_):
            proceso = self._pedir_a_winget(winget.para_buscar(texto))
            posibles = winget.mas_parecidos(winget.leer_filas(proceso.stdout or ""), texto)
            if posibles:
                break
        lista = "; ".join(f"{p.id} ({p.nombre}, {p.version})"
                          for p in posibles[:winget.MAXIMO_CANDIDATOS])
        raise AccionRechazada(
            f"«{una_linea(id_, 80)}» no es el id exacto de un programa de winget. "
            + (f"Ids posibles: {lista}. Muéstralos y pregunta cuál" if lista
               else "Tampoco encuentra ninguno parecido") + ". No se instaló nada.")

    def _version_en_el_equipo(self, id_: str) -> str | None:
        """La versión instalada de un id de winget, vacía si no la dice; None si no está."""
        proceso = self._pedir_a_winget(winget.para_listar(id_))
        codigo = winget.codigo_de(proceso)
        if codigo == winget.NO_ENCONTRADO:
            return None
        if codigo:
            raise AccionRechazada(f"winget no pudo decir si «{id_}» está instalado "
                                  f"({winget.motivo_de_fallo(proceso)}). No se hizo nada.")
        return next((p.version for p in winget.leer_filas(proceso.stdout or "") if p.id == id_), "")

    def _ejecutar_winget(self, argumentos: list[str], id_: str, instala: bool) -> tuple[bool, str]:
        """Instala o desinstala: si quedó hecho y lo que hay que avisar. Si winget termina mal, se
        mira cómo quedó el equipo: un instalador puede avisar de un error y haber terminado."""
        try:
            proceso = self._winget(argumentos, winget.TIEMPO_INSTALAR_S)
        except subprocess.TimeoutExpired:
            aviso = (f"pasó de {winget.TIEMPO_INSTALAR_S / 60:.0f} minutos y se paró; si queda "
                     "abierta una ventana del instalador, ciérrala")
        else:
            aviso = winget.motivo_de_fallo(proceso) if winget.codigo_de(proceso) else ""
            if winget.codigo_de(proceso) in (0, winget.FALTA_REINICIAR):
                return True, aviso
        try:
            return (self._version_en_el_equipo(id_) is not None) == instala, aviso
        except AccionRechazada:
            return False, aviso

    def _preparar_programa(self, args: dict[str, str]) -> Preparada:
        programa = self._ficha_del_programa(args["id_winget"].strip())
        version = self._version_en_el_equipo(programa.id)
        if version is not None:
            raise AccionRechazada(f"«{programa.nombre}» ya está instalado"
                                  f"{f' (versión {version})' if version else ''}. No se instaló "
                                  "nada.")
        argumentos = winget.para_instalar(programa.id)
        comando = _mostrar(["winget", *argumentos])
        que = f"{programa.nombre} ({programa.id}, versión {programa.version or 'no consta'})"

        def operar() -> Resultado:
            hecho, aviso = self._ejecutar_winget(argumentos, programa.id, instala=True)
            if not hecho:
                return Resultado(f"falló: winget no instaló {que}: {aviso}.", True)
            entrada = self.instalados.anotar("instalado", programa.id, programa.nombre,
                                             programa.version)
            return Resultado(f"hecho: instalado {que} con winget."
                             + (f" Atención: {aviso}." if aviso else ""),
                             inverso=self._inverso_instalado(entrada))
        vista = "\n".join([
            "Instalar un programa con winget:",
            f"  {programa.nombre} ({programa.id})",
            *(f"  {nombre}: {valor or 'no consta'}" for nombre, valor in (
                ("Versión", programa.version), ("Editor", programa.editor),
                ("Licencia", programa.licencia), ("Origen", winget.ORIGEN),
                ("Se descarga de", programa.instalador), ("Orden", comando))),
            "Al confirmar, aceptas su licencia. Su instalador puede pedir permiso de administrador "
            f"en una ventana de Windows. Tarda {winget.TIEMPO_INSTALAR_S / 60:.0f} minutos como "
            "máximo."])
        return Preparada(ejecutar=lambda: self._hacer(comando, operar), comando=comando,
                         vista_previa=vista, objetivos=(programa.id, programa.nombre),
                         como_deshacer=self._como("desinstalarlo con winget"))

    def _desinstalar(self, entrada: dict[str, Any]) -> Resultado:
        id_, nombre = entrada["id"], entrada["nombre"]
        hecho, aviso = self._ejecutar_winget(winget.para_desinstalar(id_), id_, instala=False)
        if not hecho:
            return Resultado(f"falló: winget no desinstaló {nombre} ({id_}): {aviso}.", True)
        self.instalados.anotar("desinstalado", id_, nombre, entrada["version"])
        return Resultado(f"hecho: desinstalado {nombre} ({id_}) con winget."
                         + (f" Atención: {aviso}." if aviso else ""))

    @staticmethod
    def _vista_de_desinstalar(entrada: dict[str, Any]) -> str:
        cuando = str(entrada["fecha"])[:16].replace("T", " ")
        comando = _mostrar(["winget", *winget.para_desinstalar(entrada["id"])])
        return (f"  {entrada['nombre']} ({entrada['id']})\n"
                f"  Versión: {entrada['version'] or 'no consta'}\n"
                f"  Lo instaló VOX Desk el {cuando}\n"
                f"  Orden: {comando}\n"
                "Su desinstalador puede pedir permiso de administrador en una ventana de Windows y "
                "borrar los datos del programa.")

    def _preparar_desinstalar(self, args: dict[str, str]) -> Preparada:
        nada = "No se desinstaló nada."
        pedido = args["id_winget"].strip()
        suyos = {i: e for i, e in self.instalados.vigentes().items() if winget.es_id(i)}
        id_ = next((i for i in suyos if i.casefold() == pedido.casefold()), None)
        if id_ is None:
            lista = ", ".join(f"{e['id']} ({e['nombre']}, {str(e['fecha'])[:10]})"
                              for e in suyos.values())
            raise AccionRechazada(f"«{una_linea(pedido, 80)}» no lo instaló VOX Desk, que solo "
                                  "desinstala lo que instaló él ("
                                  f"{lista or 'ahora mismo, nada'}). {nada}")
        entrada = suyos[id_]
        if self._version_en_el_equipo(id_) is None:
            self.instalados.anotar("desinstalado", id_, entrada["nombre"], entrada["version"])
            raise AccionRechazada(f"winget ya no encuentra «{entrada['nombre']}» en este equipo "
                                  f"(quizá lo desinstalaste tú). {nada}")
        comando = _mostrar(["winget", *winget.para_desinstalar(id_)])
        return Preparada(ejecutar=lambda: self._hacer(comando, lambda: self._desinstalar(entrada)),
                         comando=comando,
                         vista_previa="Desinstalar un programa con winget:\n"
                                      + self._vista_de_desinstalar(entrada)
                                      + " VOX Desk no lo deshace: habría que instalarlo otra vez.",
                         objetivos=(id_, entrada["nombre"]),
                         como_deshacer="no se deshace con VOX Desk: habría que instalarlo otra vez")

    def _inverso_instalado(self, entrada: dict[str, Any]) -> Inverso:
        """Deshacer instalar_programa: lo mismo que desinstalar_programa."""
        id_, nombre = entrada["id"], entrada["nombre"]

        def comprobar() -> str | None:
            if id_ not in self.instalados.vigentes() or self._version_en_el_equipo(id_) is None:
                return f"winget ya no encuentra «{nombre}» en este equipo."
            return None

        def aplicar() -> Resultado:
            motivo = comprobar()
            if motivo:
                return Resultado(f"no se puede deshacer: {motivo} No se tocó nada.", True)
            resultado = self._desinstalar(entrada)
            if not resultado.es_error:
                self._anotar_deshacer(f"deshacer instalar_programa: desinstalar {id_}")
            return resultado
        return Inverso(aplicar=aplicar, comprobar=comprobar,
                       descripcion=f"desinstalar {nombre} ({id_}) con winget",
                       vista_previa="Deshacer instalar_programa, desinstalándolo con winget:\n"
                                    + self._vista_de_desinstalar(entrada),
                       objetivos=(id_, nombre))

    # ---------- instalar los paquetes de un repositorio clonado (fase 6) ----------

    def _paquetes_de_vox(self, carpeta: Path) -> list[Path]:
        """Las carpetas de paquetes (.venv, node_modules...) que creó VOX Desk dentro de `carpeta` y
        siguen siendo las mismas: una que alguien borró y volvió a crear ya no es suya."""
        suyas = []
        for entrada in self.creados.vigentes().values():
            ruta = Path(str(entrada.get("ruta", "")))
            if (entrada.get("tipo") == "paquetes" and dentro_de(ruta, carpeta) and ruta.is_dir()
                    and not es_enlace(ruta) and marca_de(ruta) == entrada.get("hash")):
                suyas.append(ruta)
        return suyas

    def _clon_que_contiene(self, carpeta: Path) -> Path | None:
        """El repositorio que clonó VOX Desk y en el que está `carpeta` (o que es `carpeta`)."""
        for ruta in (carpeta, *carpeta.parents):
            entrada = self.creados.creado(ruta)
            if entrada is not None and entrada.get("tipo") == "repositorio":
                return ruta
        return None

    @staticmethod
    def _gestor_para(carpeta: Path, pedido: str) -> str:
        hay = paquetes.gestores_de(carpeta)
        if not hay:
            raise AccionRechazada(f"«{carpeta.name}» no tiene requirements.txt, pyproject.toml ni "
                                  "package.json: VOX Desk solo instala paquetes con pip y npm. No "
                                  "se instaló nada.")
        if pedido and pedido not in hay:
            raise ParametrosInvalidos(f"«{carpeta.name}» no tiene paquetes de {pedido}, solo de "
                                      f"{hay[0]}.")
        if not pedido and len(hay) > 1:
            raise ParametrosInvalidos(f"«{carpeta.name}» tiene paquetes de pip y de npm: di cuál "
                                      "de los dos en gestor (una acción para cada uno).")
        return pedido or hay[0]

    def _preparar_paquetes(self, args: dict[str, str]) -> Preparada:
        nada = "No se instaló nada."
        carpeta = self._carpeta_existente(args["ruta"], "La carpeta del proyecto")
        clon = self._clon_que_contiene(carpeta)
        if clon is None:
            raise AccionRechazada(f"«{carpeta.name}» no es un repositorio que clonara VOX Desk: "
                                  f"solo instala paquetes en los que clonó él. {nada}")
        gestor = self._gestor_para(carpeta, args.get("gestor", ""))
        try:
            plan = paquetes.planear(carpeta, clon, gestor)
        except paquetes.NoSeInstala as motivo:
            raise AccionRechazada(f"VOX Desk no puede instalar los paquetes de «{carpeta.name}»: "
                                  f"{motivo}. {nada}") from None
        destino = plan.carpeta_de_paquetes
        if os.path.lexists(destino) and destino not in self._paquetes_de_vox(carpeta):
            raise AccionRechazada(f"en «{carpeta.name}» ya hay un «{destino.name}» que no creó VOX "
                                  f"Desk, y no lo toca. {nada}")
        programa = self._instalador.python() if gestor == "pip" else self._instalador.npm()
        if programa is None:
            falta = "Python" if gestor == "pip" else "Node.js, que trae npm,"
            raise AccionRechazada(f"{falta} no está instalado en este equipo: hace falta antes "
                                  f"(instalar_programa). {nada}")
        existe = destino.is_dir()
        # «py -3» o, si no está el lanzador de Python, «python».
        ordenes = paquetes.ordenes(
            plan, "" if existe else " ".join([Path(programa[0]).stem, *programa[1:]]))
        comando = f'{" && ".join(ordenes)} (en "{carpeta}")'

        def operar() -> Resultado:
            cambiado = plan.cambiado()
            if cambiado:
                return Resultado(f"no se ejecutó: «{cambiado}» cambió desde la vista previa. "
                                 f"{nada}", True)
            antes = plan.carpetas()
            fallo = self._correr_gestor(plan, programa)
            nuevas = sorted(plan.carpetas() - antes)
            for nueva in nuevas:
                self.creados.anotar("creado", nueva, "paquetes", marca_de(nueva),
                                    "instalar_paquetes")
            if fallo:
                return Resultado(f"falló: {fallo}. {self._retirar_paquetes(nuevas)[0]}", True)
            scripts = paquetes.texto_de_scripts(plan)
            return Resultado(f"hecho: instalados los paquetes de «{carpeta.name}» con {gestor} en "
                             f'"{destino}". No se ejecutó nada del repositorio.{scripts}',
                             inverso=self._inverso_paquetes(plan), pantalla=scripts)
        rutas = self._alternativas(args["ruta"], carpeta)
        return Preparada(ejecutar=lambda: self._hacer(comando, operar), comando=comando,
                         vista_previa=paquetes.vista_previa(plan, existe, ordenes),
                         # El gestor distingue las dos acciones de un proyecto que usa los dos.
                         objetivos_todos=(rutas, (*rutas, gestor)),
                         como_deshacer=self._como("enviar a la Papelera la carpeta de paquetes"))

    def _correr_gestor(self, plan: paquetes.Plan, programa: list[str]) -> str:
        """Las órdenes del plan, con un tiempo máximo para todas. Por qué falló, o vacío."""
        destino, fin = plan.carpeta_de_paquetes, time.monotonic() + paquetes.TIEMPO_INSTALAR_S
        if plan.gestor == "npm":
            entorno = paquetes.entorno_de_npm(os.environ)
            pasos = [("npm no pudo instalar los paquetes", paquetes.orden_de_npm(programa),
                      plan.carpeta)]
        else:
            entorno = paquetes.entorno_de_pip(os.environ)
            pasos = [("pip no pudo instalar los paquetes", paquetes.orden_de_pip(plan), destino)]
            if not paquetes.python_de(destino).is_file():
                pasos.insert(0, (f"no se pudo crear {destino.name}",
                                 paquetes.orden_de_venv(programa, plan.carpeta),
                                 Path(programa[0]).parent))
        for fallo, argv, donde in pasos:
            # Nunca más del total: el reloj de Windows avanza a saltos y, si no se movió desde que
            # se calculó `fin`, la resta puede pasarse por redondeo.
            limite = min(paquetes.TIEMPO_INSTALAR_S, max(1.0, fin - time.monotonic()))
            try:
                proceso = self._instalador.correr(argv, donde, limite, entorno)
            except subprocess.TimeoutExpired:
                return (f"la instalación pasó de {paquetes.TIEMPO_INSTALAR_S / 60:.0f} minutos y "
                        "se paró, con todo lo que había abierto")
            except OSError as error:
                return f"{fallo} ({una_linea(error, 200)})"
            if proceso.returncode != 0:
                return f"{fallo} ({paquetes.motivo_de_fallo(proceso)})"
        return ""

    def _retirar_paquetes(self, carpetas: list[Path]) -> tuple[str, bool]:
        """Envía a la Papelera carpetas de paquetes que creó VOX Desk: cómo quedó y si se pudo."""
        quedan = []
        for carpeta in carpetas:
            try:
                self.papelera.enviar(carpeta)
            except ErrorPapelera:
                quedan.append(str(carpeta))
            else:
                self.creados.anotar("papelera", carpeta, "paquetes", "", "instalar_paquetes")
        if quedan:
            return f"No pude enviar a la Papelera {', '.join(quedan)}: puedes borrarlo tú.", False
        if not carpetas:
            return "No hay ninguna carpeta nueva que retirar.", True
        return f"Enviado a la Papelera lo que dejó: {', '.join(c.name for c in carpetas)}.", True

    def _inverso_paquetes(self, plan: paquetes.Plan) -> Inverso:
        """Deshacer instalar_paquetes: a la Papelera las carpetas que creó. El clon queda como
        estaba y se puede deshacer después."""
        destino = plan.carpeta_de_paquetes

        def aplicar() -> Resultado:
            hay = plan.carpetas()
            suyas = [c for c in self._paquetes_de_vox(plan.carpeta) if c in hay]
            if not suyas:  # se retiraron al deshacer otra instalación, o los borró el usuario
                return Resultado(f"hecho: los paquetes de «{plan.carpeta.name}» ya no estaban. No "
                                 "se tocó nada.")
            texto, hecho = self._retirar_paquetes(suyas)
            if not hecho:
                return Resultado(f"falló: {texto}", True)
            self._anotar_deshacer(f'deshacer instalar_paquetes: enviar "{destino}" a la Papelera')
            return Resultado(f"hecho: retirados los paquetes de «{plan.carpeta.name}». {texto}")
        return Inverso(aplicar=aplicar,
                       descripcion=f'enviar a la Papelera "{destino}", con los paquetes que '
                                   "instaló VOX Desk",
                       vista_previa="Deshacer instalar_paquetes: enviar a la Papelera los paquetes "
                                    f"que instaló VOX Desk:\n  {destino}",
                       objetivos=(str(destino), str(plan.carpeta), plan.carpeta.name))
