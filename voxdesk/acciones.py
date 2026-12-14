"""Las acciones de VOX Desk: qué hace cada acción del catálogo y cómo la ve el modelo (V4).

- El catálogo y la puerta única de ejecución (niveles de riesgo, perfil, confirmaciones,
  caducidad, reintento, deshacer y registro) están en catalogo.py; la política de rutas, en
  politica.py. Aquí está lo propio de cada acción: cómo valida su destino y qué comando arma.
- El modelo ve dos herramientas, `listar_acciones` y `ejecutar_accion(id, parametros)`, generadas
  desde el catálogo. Cualquier otro nombre se rechaza sin ejecutar nada.
- Acciones: ayuda (0), buscar (0), abrir_carpeta (1), abrir_archivo (1),
  abrir_proyecto_editor (1), iniciar_asistente (2), listar_aplicaciones (0), abrir_aplicacion (1),
  abrir_configuracion (1), info_equipo (0), que_hice_hoy (0) y deshacer (el nivel de lo que
  deshace). Ninguna borra, mueve ni renombra, y no hay comando libre.
- `ayuda` responde a las preguntas sobre el propio VOX Desk (qué puede hacer, qué no, qué rutas
  están protegidas) con el catálogo y la política de rutas, generados desde el código.
- Destino de las que abren algo: `ruta`, una ruta absoluta (la que dio el usuario, la de una
  carpeta conocida o un resultado de buscar) o el nombre de una carpeta conocida (carpetas.py).
  Todo pasa por la política de rutas antes de ejecutar nada.
- `subprocess.run` recibe siempre una lista de argumentos, nunca una cadena para un shell; cada
  programa se lanza por su ruta absoluta (`candidatos_de_comando`) y las consultas usan comandos
  fijos (`_consultar`). El único texto del modelo que llega a un comando es la instrucción para
  el asistente, saneada y como un argumento más.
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
  aplicación se responden solas (quedan en `confirmaciones_automaticas`).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from typing import Any

from . import filtro
from .aplicaciones import Aplicacion, Menu, elegir, es_nombre_de_aplicacion, filtrar
from .buscar import TIPOS, buscar, normalizar_nombre, texto_del_resultado
from .carpetas import CarpetaConocida, Resolver, carpetas_conocidas, clave_de
from .catalogo import (
    NIVELES,
    Accion,
    Catalogo,
    Parametro,
    ParametrosInvalidos,
    Preparada,
    Puerta,
    accion_deshacer,
    accion_que_hice_hoy,
    detalle_para_el_modelo,
)
from .catalogo import herramientas as herramientas_del_catalogo
from .config import ARGUMENTOS_ASISTENTE, Configuracion, configuracion_activa
from .equipo import TEMAS, Equipo, validar_host
from .politica import (
    ARCHIVOS_PROTEGIDOS,
    CARPETAS_PROTEGIDAS,
    EXTENSIONES_EJECUTABLES,
    PROTEGIDAS,
    ZONAS_PROTEGIDAS,
    AccionRechazada,
    RutaNoPermitida,
    archivo_protegido,
    dentro_de,
    exigir_archivo_permitido,
    exigir_existencia,
    politica_de_ruta,
    sin_caracteres_prohibidos,
)

# Las dos herramientas que ve el modelo.
HERRAMIENTAS = ("listar_acciones", "ejecutar_accion")

# Programas fijos de Windows. El editor y el asistente de código salen de config.toml
# (comando_editor y comando_asistente): ver `candidatos_de_comando`.
EJECUTABLES: dict[str, tuple[str, ...]] = {
    "explorer": ("explorer.exe",),
    "wt": ("wt.exe",),
}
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
SIN_DESHACER = "no tiene deshacer: abrir algo no se puede deshacer (ciérralo tú si quieres)"
# Lo que VOX Desk no hace (acción ayuda).
NO_HACE = ("borrar, mover ni renombrar archivos o carpetas, instalar programas, ejecutar comandos "
           "o programas, git push, cambiar la configuración de Windows (solo abre sus páginas), "
           "usar permisos de administrador, ni manejar contraseñas o claves")
# Errores de Windows al abrir una aplicación: permisos cancelados (UAC) o destino que no existe.
_PERMISOS_CANCELADOS = {5, 740, 1223}
_NO_EXISTE = {2, 3, 1155}

Confirmar = Callable[[str], Any]


@dataclass(frozen=True)
class Resultado:
    texto: str
    es_error: bool = False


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


def _mostrar(argv: list[str]) -> str:
    """Comando en forma legible, como en el catálogo: code "C:\\ruta"."""
    partes = [Path(argv[0]).stem]
    for arg in argv[1:]:
        partes.append(f'"{arg}"' if (" " in arg or not arg) else arg)
    return " ".join(partes)


def _consultar(argv: list[str]) -> str:
    """Salida de un comando fijo de consulta (Get-StartApps, tasklist). Lista y sin shell."""
    proceso = subprocess.run(
        argv,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=TIEMPO_LIMITE_S,
        check=False,
    )
    if proceso.returncode != 0:
        raise OSError(f"{Path(argv[0]).stem} terminó con el código {proceso.returncode}")
    return proceso.stdout or ""


def _lanzar(argv: list[str]) -> subprocess.CompletedProcess:
    """Lanza un programa. Con `_consultar`, los únicos puntos del programa que llaman a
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


def _abrir_con_predeterminado(ruta: Path) -> None:
    """Abre un archivo con su programa predeterminado de Windows."""
    os.startfile(str(ruta))  # noqa: S606 — ruta ya validada y sin extensión ejecutable


# ---------------------------------------------------------------- parámetros del catálogo

P_RUTA = Parametro("ruta", "Ruta absoluta (del usuario tal cual, de <carpetas_conocidas> o de "
                   "buscar) o nombre de una carpeta conocida.", obligatorio=True)
P_RUTA_OPCIONAL = Parametro("ruta", P_RUTA.descripcion)
P_ARCHIVO = Parametro("archivo", "Ruta relativa de un archivo dentro de ruta.")
P_INSTRUCCION = Parametro("instruccion", "Instrucción completa para el asistente de código.",
                          maximo=MAX_INSTRUCCION * 2)
P_NOMBRE = Parametro("nombre", "Nombre (de lo que se busca o de la aplicación), sin ruta.",
                     obligatorio=True, maximo=200)
P_FILTRO = Parametro("nombre", P_NOMBRE.descripcion, maximo=200)
P_TIPO = Parametro("tipo", "carpeta, archivo o cualquiera.", maximo=20)
P_DENTRO_DE = Parametro("dentro_de", "Dónde buscar: ruta absoluta o carpeta conocida.")
P_PAGINA = Parametro("pagina", ", ".join(PAGINAS_CONFIGURACION) + ".", obligatorio=True,
                     maximo=50)
P_TEMA = Parametro("tema", "discos, red, bateria, windows, procesos, tamano_carpeta (con ruta) o "
                   "conexion (con host).", obligatorio=True, maximo=50)
P_HOST = Parametro("host", "Servidor, solo el nombre (google.com).", maximo=253)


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
                 equipo: Any = None):
        self._historial: list[tuple[str, str]] = []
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
        self.puerta.nuevo_turno(texto, respuesta_anterior)

    # ---------- catálogo ----------

    def _acciones_del_catalogo(self) -> list[Accion]:
        ruta = ("ruta",)
        return [
            Accion("ayuda", "Qué puede y qué no puede hacer VOX Desk y qué rutas protege.", 0, (),
                   self._preparar_ayuda),
            Accion("buscar", "Busca carpetas o archivos por nombre en las carpetas permitidas.",
                   0, (P_NOMBRE, P_TIPO, P_DENTRO_DE), self._preparar_buscar,
                   validar=_validar_buscar, destinos=("nombre", "dentro_de")),
            Accion("abrir_carpeta", "Abre una carpeta en el Explorador.", 1, (P_RUTA,),
                   self._preparar_carpeta, destinos=ruta),
            Accion("abrir_archivo", "Abre un archivo con su programa predeterminado (no "
                   "ejecutables).", 1, (P_RUTA, P_ARCHIVO), self._preparar_archivo,
                   destinos=ruta),
            Accion("abrir_proyecto_editor", "Abre una carpeta (y un archivo de ella) en el "
                   "editor.", 1, (P_RUTA, P_ARCHIVO), self._preparar_editor, destinos=ruta),
            Accion("iniciar_asistente", "Inicia el asistente de código en una carpeta, en modo "
                   "plan.", 2, (P_RUTA, P_INSTRUCCION), self._preparar_asistente, destinos=ruta),
            Accion("listar_aplicaciones", "Lista las aplicaciones del menú Inicio.", 0,
                   (P_FILTRO,), self._preparar_listar_aplicaciones),
            Accion("abrir_aplicacion", "Abre una aplicación del menú Inicio por su nombre.", 1,
                   (P_NOMBRE,), self._preparar_aplicacion, destinos=("nombre",)),
            Accion("abrir_configuracion", "Abre una página de Configuración de Windows.", 1,
                   (P_PAGINA,), self._preparar_configuracion, destinos=("pagina",)),
            Accion("info_equipo", "Información del equipo (solo lectura).", 0,
                   (P_TEMA, P_RUTA_OPCIONAL, P_HOST), self._preparar_info,
                   validar=_validar_info),
            accion_que_hice_hoy(lambda: self.registro),
            accion_deshacer(lambda: self.puerta),
        ]

    # ---------- definición de herramientas para el modelo ----------

    def herramientas(self) -> list[dict[str, Any]]:
        """Las dos herramientas del modelo, generadas desde el catálogo."""
        return herramientas_del_catalogo(self.catalogo, self.puerta.nivel_maximo)

    # ---------- despachador ----------

    def ejecutar(self, nombre: str, argumentos: Any) -> Resultado:
        """Ejecuta una llamada del modelo (siempre por la puerta) y la anota en el historial."""
        if nombre == "listar_acciones":
            resultado = Resultado(detalle_para_el_modelo(self.catalogo, self.puerta.nivel_maximo,
                                                         self.puerta.perfil))
        elif nombre == "ejecutar_accion":
            resultado = self._ejecutar_accion(argumentos)
        else:
            resultado = Resultado(f'no se ejecutó: La herramienta "{nombre}" no está en el '
                                  "catálogo de acciones.", es_error=True)
        self._historial.append((self._describir(nombre, argumentos), resultado.texto))
        if self._es_dato(nombre, argumentos):
            self._datos.append(resultado.texto)
        return resultado

    @staticmethod
    def _es_dato(nombre: str, argumentos: Any) -> bool:
        """Los resultados que pueden traer texto de fuera de la aplicación (nombres de archivos,
        notas...). No lo son el catálogo (listar_acciones y ayuda) ni lo que devuelve
        iniciar_asistente, que repite la instrucción del modelo."""
        if nombre != "ejecutar_accion" or not isinstance(argumentos, dict):
            return False
        return argumentos.get("id") not in ("iniciar_asistente", "ayuda")

    def _ejecutar_accion(self, argumentos: Any) -> Resultado:
        if not isinstance(argumentos, dict) or set(argumentos) - {"id", "parametros"}:
            return Resultado('no se ejecutó: ejecutar_accion recibe "id" y "parametros".', True)
        parametros = argumentos.get("parametros")
        if isinstance(parametros, str):  # algunos modelos envían el objeto como texto JSON
            try:
                parametros = json.loads(parametros) if parametros.strip() else {}
            except json.JSONDecodeError:
                return Resultado("no se ejecutó: los parámetros no son un objeto válido.", True)
        resolucion = self.puerta.ejecutar(argumentos.get("id"), parametros)
        return Resultado(resolucion.texto, resolucion.es_error)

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
        instruccion = args.get("instruccion")
        destino = self.validar_ruta(ruta=args.get("ruta"))
        if not destino.is_dir():
            raise RutaNoPermitida(
                f'"{destino}" es un archivo: el asistente de código se inicia en una carpeta.'
            )
        texto = sanear_instruccion(instruccion) if instruccion else None
        revision = filtro.revisar(texto or "", self._datos, self._turnos_usuario)
        clave = filtro.buscar_clave(instruccion or "") or revision.clave
        if clave:
            raise AccionRechazada(
                "La instrucción para el asistente de código contiene algo con forma de clave o "
                f"contraseña ({clave[0]}: «{filtro.mostrar_clave(clave[1])}»). VOX Desk no envía "
                "claves ni contraseñas: quítala de la orden (el proyecto puede leerla, por "
                "ejemplo, de su archivo .env)."
            )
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
            resaltada = filtro.resaltar(texto or "", revision.partes)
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

    # ---------- información del equipo ----------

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
