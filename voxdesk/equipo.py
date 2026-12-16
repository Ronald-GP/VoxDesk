"""Información del equipo (acción info_equipo, nivel 0): solo lectura, con comandos fijos o APIs.

Temas:
- discos: espacio total y libre de cada unidad local (shutil.disk_usage; en Windows, solo las
  unidades fijas y extraíbles, nunca las de red).
- red: nombre del equipo y sus direcciones IPv4 (socket).
- bateria: carga y si está enchufado (GetSystemPowerStatus en Windows; /sys en Linux).
- windows: versión, compilación, arquitectura y tiempo encendido.
- procesos: los que más memoria usan (`tasklist /fo csv /nh`, un comando fijo; /proc en Linux).
- tamano_carpeta: lo que ocupa una carpeta ya validada por la política de rutas, con límite de
  tiempo, sin entrar en carpetas protegidas (tampoco en las que empiezan por punto en la raíz de
  una carpeta permitida) ni seguir enlaces, y sin descargar lo que está solo en la nube (se
  cuenta aparte).
- conexion: si un servidor responde (resolución DNS y conexión TCP al puerto 443 u 80, con
  límite de tiempo). El nombre se valida antes (`validar_host`): sin opciones, sin esquemas ni
  rutas.

Este módulo no llama a subprocess: acciones.py le pasa la función que ejecuta el comando fijo.
"""

from __future__ import annotations

import csv
import io
import ipaddress
import os
import re
import shutil
import socket
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from .buscar import SALTADAS
from .politica import es_raiz, zona_protegida

TEMAS = ("discos", "red", "bateria", "windows", "procesos", "tamano_carpeta", "conexion")
TASKLIST = ["tasklist.exe", "/fo", "csv", "/nh"]
# Fase 5 (apagar y reiniciar): con /v, el título de la ventana de cada proceso.
TASKLIST_VENTANAS = ["tasklist.exe", "/v", "/fo", "csv", "/nh"]
# Procesos con ventana que no son documentos del usuario.
SIN_DOCUMENTOS = frozenset({"explorer.exe", "tasklist.exe", "conhost.exe", "cmd.exe",
                            "windowsterminal.exe", "openconsole.exe", "python.exe",
                            "pythonw.exe", "textinputhost.exe", "searchhost.exe",
                            "shellexperiencehost.exe", "startmenuexperiencehost.exe"})
# Lo que pone tasklist cuando un proceso no tiene ventana (en inglés y en español).
SIN_TITULO = frozenset({"n/a", "n/d", "no disponible", ""})
MAXIMO_PROCESOS = 10
TIEMPO_CARPETA_S = 3.0
TIEMPO_CONEXION_S = 3.0
PUERTOS = (443, 80)
_HOST = re.compile(r"^(?=.{1,253}$)(?!-)[a-z0-9-]{1,63}(?<!-)(?:\.(?!-)[a-z0-9-]{1,63}(?<!-))*$",
                   re.IGNORECASE)
_SOLO_EN_LA_NUBE = 0x00400000 | 0x00040000 | 0x00001000

Consultar = Callable[[list[str]], str]


def validar_host(texto: str) -> str:
    """El nombre de un servidor o una dirección IP, sin nada más. Lanza ValueError si no."""
    host = (texto or "").strip()
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        pass
    if not _HOST.match(host):
        raise ValueError(f"«{host}» no es un nombre de servidor válido: indica solo el nombre "
                         "(por ejemplo, google.com) o una dirección IP, sin http://, sin rutas "
                         "ni opciones.")
    return host.lower()


def _gb(octetos: float) -> str:
    return f"{octetos / 1024 ** 3:.1f}".replace(".", ",") + " GB"


def _tamano(octetos: float) -> str:
    for unidad, factor in (("GB", 1024 ** 3), ("MB", 1024 ** 2), ("KB", 1024)):
        if octetos >= factor:
            return f"{octetos / factor:.1f}".replace(".", ",") + f" {unidad}"
    return f"{int(octetos)} bytes"


def _duracion(segundos: float) -> str:
    minutos = int(segundos // 60)
    dias, minutos = divmod(minutos, 60 * 24)
    horas, minutos = divmod(minutos, 60)
    partes = ([f"{dias} d"] if dias else []) + ([f"{horas} h"] if horas or dias else [])
    return " ".join(partes + [f"{minutos} min"])


class Equipo:
    """Las consultas reales. `consultar` ejecuta un comando fijo y devuelve su salida."""

    def __init__(self, consultar: Consultar, reloj: Callable[[], float] = time.monotonic):
        self._consultar = consultar
        self._reloj = reloj

    # ---------- discos ----------

    def _unidades(self) -> list[str]:  # pragma: no cover — depende del sistema
        if sys.platform != "win32":
            return [str(Path.home()), "/"]
        import ctypes

        tipo = ctypes.windll.kernel32.GetDriveTypeW
        unidades = os.listdrives() if hasattr(os, "listdrives") else [
            f"{letra}:\\" for letra in "CDEFGHIJKLMNOPQRSTUVWXYZ" if os.path.exists(f"{letra}:\\")]
        return [u for u in unidades if tipo(u) in (2, 3)]  # extraíble o fija

    def discos(self) -> str:
        lineas = []
        for unidad in self._unidades():
            try:
                uso = shutil.disk_usage(unidad)
            except OSError:
                continue
            libre = round(100 * uso.free / uso.total) if uso.total else 0
            lineas.append(f"- {unidad.rstrip(os.sep) or unidad}: {_gb(uso.total)} en total, "
                          f"{_gb(uso.free)} libres ({libre} %)")
        if not lineas:
            return "hecho: no hay unidades locales que consultar."
        return "hecho: espacio de los discos del equipo:\n" + "\n".join(lineas)

    # ---------- red ----------

    def red(self) -> str:
        nombre = socket.gethostname()
        try:
            direcciones = sorted({info[4][0] for info in socket.getaddrinfo(
                nombre, None, socket.AF_INET)})
        except OSError:
            direcciones = []
        texto = f"hecho: red del equipo:\n- nombre del equipo: {nombre}"
        texto += "\n- direcciones IPv4: " + (", ".join(direcciones) or "ninguna")
        return texto

    # ---------- batería ----------

    def _estado_bateria(self) -> tuple[int | None, bool | None]:  # pragma: no cover
        """(porcentaje, enchufado); (None, None) si no hay batería."""
        if sys.platform == "win32":
            import ctypes

            class Estado(ctypes.Structure):
                _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                            ("BatteryLifePercent", ctypes.c_ubyte),
                            ("SystemStatusFlag", ctypes.c_ubyte),
                            ("BatteryLifeTime", ctypes.c_ulong),
                            ("BatteryFullLifeTime", ctypes.c_ulong)]
            estado = Estado()
            if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(estado)):
                return None, None
            if estado.BatteryFlag == 128 or estado.BatteryLifePercent == 255:
                return None, None
            return int(estado.BatteryLifePercent), estado.ACLineStatus == 1
        for bateria in sorted(Path("/sys/class/power_supply").glob("BAT*")):
            try:
                carga = int((bateria / "capacity").read_text().strip())
                estado = (bateria / "status").read_text().strip().lower()
            except (OSError, ValueError):
                continue
            return carga, estado in ("charging", "full", "not charging")
        return None, None

    def bateria(self) -> str:
        carga, enchufado = self._estado_bateria()
        if carga is None:
            return "hecho: este equipo no tiene batería (o no informa de ella)."
        return (f"hecho: batería al {carga} %, "
                + ("enchufado a la corriente." if enchufado else "sin enchufar."))

    # ---------- Windows ----------

    def _segundos_encendido(self) -> float | None:  # pragma: no cover
        if sys.platform == "win32":
            import ctypes

            funcion = ctypes.windll.kernel32.GetTickCount64
            funcion.restype = ctypes.c_ulonglong
            return funcion() / 1000
        try:
            return float(Path("/proc/uptime").read_text().split()[0])
        except (OSError, ValueError, IndexError):
            return None

    def windows(self) -> str:
        if sys.platform == "win32":  # pragma: no cover — depende del sistema
            version = sys.getwindowsversion()
            nombre = "Windows 11" if version.build >= 22000 else f"Windows {version.major}"
            sistema = f"{nombre} (versión {version.major}.{version.minor}, compilación {version.build})"
            arquitectura = os.environ.get("PROCESSOR_ARCHITECTURE", "desconocida")
        else:
            datos = os.uname()
            sistema = f"{datos.sysname} {datos.release}"
            arquitectura = datos.machine
        texto = f"hecho: {sistema}, arquitectura {arquitectura}"
        encendido = self._segundos_encendido()
        if encendido is not None:
            texto += f", encendido desde hace {_duracion(encendido)}"
        return texto + "."

    # ---------- procesos ----------

    def _procesos(self) -> list[tuple[str, int, int]]:
        """(nombre, PID, memoria en KB)."""
        if sys.platform == "win32":
            salida = self._consultar(list(TASKLIST))
            procesos = []
            for fila in csv.reader(io.StringIO(salida)):
                if len(fila) < 5:
                    continue
                memoria = re.sub(r"\D", "", fila[4])
                pid = re.sub(r"\D", "", fila[1])
                if memoria and pid:
                    procesos.append((fila[0], int(pid), int(memoria)))
            return procesos
        procesos = []  # pragma: no cover — Linux
        for carpeta in Path("/proc").glob("[0-9]*"):
            try:
                estado = (carpeta / "status").read_text()
            except OSError:
                continue
            nombre = re.search(r"^Name:\s*(.+)$", estado, re.MULTILINE)
            memoria = re.search(r"^VmRSS:\s*(\d+)", estado, re.MULTILINE)
            if nombre and memoria:
                procesos.append((nombre.group(1), int(carpeta.name), int(memoria.group(1))))
        return procesos

    def ventanas_abiertas(self) -> list[str] | None:
        """Programas con una ventana abierta («programa: título»), para avisar antes de apagar o
        reiniciar. None si no se puede saber (fuera de Windows o si tasklist falla)."""
        if sys.platform != "win32":
            return None
        try:
            salida = self._consultar(list(TASKLIST_VENTANAS))
        except OSError:
            return None
        ventanas = []
        for fila in csv.reader(io.StringIO(salida)):
            if len(fila) < 9:
                continue
            programa, titulo = fila[0].strip(), fila[8].strip()
            if programa.casefold() in SIN_DOCUMENTOS or titulo.casefold() in SIN_TITULO:
                continue
            ventanas.append(f"{programa}: {titulo}")
        return sorted(set(ventanas), key=str.casefold)

    def procesos(self) -> str:
        try:
            procesos = self._procesos()
        except OSError as error:
            return f"no se pudo leer la lista de procesos ({error})."
        if not procesos:
            return "hecho: no se pudo leer ningún proceso."
        procesos.sort(key=lambda p: -p[2])
        lineas = [f"{i}. {nombre} (PID {pid}): {_tamano(kb * 1024)}"
                  for i, (nombre, pid, kb) in enumerate(procesos[:MAXIMO_PROCESOS], 1)]
        return (f"hecho: los {len(lineas)} procesos que más memoria usan (de {len(procesos)}):\n"
                + "\n".join(lineas))

    # ---------- tamaño de una carpeta ----------

    def tamano_carpeta(self, ruta: Path, tiempo_maximo: float = TIEMPO_CARPETA_S,
                       raices: Sequence[Path] = ()) -> str:
        limite = self._reloj() + tiempo_maximo
        en_disco = en_la_nube = 0
        archivos = 0
        saltadas = ocultos = 0
        cortado = False
        pendientes = [Path(ruta)]
        while pendientes and not cortado:
            carpeta = pendientes.pop()
            try:
                with os.scandir(carpeta) as entradas:
                    lista = list(entradas)
            except OSError:
                continue
            en_la_raiz = bool(raices) and es_raiz(carpeta, raices)
            for entrada in lista:
                if self._reloj() > limite:
                    cortado = True
                    break
                if en_la_raiz and entrada.name.startswith("."):
                    # Configuración y datos de programas en la raíz: protegidos.
                    try:
                        if entrada.is_dir(follow_symlinks=False):
                            saltadas += 1
                        else:
                            ocultos += 1
                    except OSError:
                        pass
                    continue
                try:
                    if entrada.is_symlink() or getattr(entrada, "is_junction", lambda: False)():
                        continue
                    info = entrada.stat(follow_symlinks=False)
                    es_carpeta = entrada.is_dir(follow_symlinks=False)
                except OSError:
                    continue
                atributos = getattr(info, "st_file_attributes", 0) or 0
                if es_carpeta:
                    if (entrada.name.casefold() in SALTADAS
                            or zona_protegida(Path(entrada.path)) is not None):
                        saltadas += 1
                    elif not atributos & _SOLO_EN_LA_NUBE:
                        pendientes.append(Path(entrada.path))
                    continue
                archivos += 1
                if atributos & _SOLO_EN_LA_NUBE:
                    en_la_nube += info.st_size
                else:
                    en_disco += info.st_size
        texto = (f'hecho: "{Path(ruta).as_posix()}" ocupa {_tamano(en_disco)} en disco '
                 f"({archivos} archivos)")
        if en_la_nube:
            texto += f"; además, {_tamano(en_la_nube)} solo en la nube (no ocupan disco)"
        texto += "."
        if saltadas:
            texto += f" No se cuentan {saltadas} carpetas protegidas o pesadas."
        if ocultos:
            texto += (f" Tampoco {ocultos} archivos de configuración de la raíz (empiezan por "
                      "punto).")
        if cortado:
            texto += (f" Cálculo incompleto: se cortó a los {tiempo_maximo:g} s, así que ocupa "
                      "al menos eso.")
        return texto

    # ---------- conexión ----------

    def conexion(self, host: str) -> str:
        host = validar_host(host)
        inicio = self._reloj()
        try:
            direccion = socket.getaddrinfo(host, None)[0][4][0]
        except OSError:
            return (f"hecho: no hay conexión con {host}: no se pudo resolver el nombre (sin "
                    "internet, sin DNS o el nombre no existe).")
        for puerto in PUERTOS:
            try:
                with socket.create_connection((direccion, puerto), timeout=TIEMPO_CONEXION_S):
                    milisegundos = round((self._reloj() - inicio) * 1000)
                    return (f"hecho: {host} responde: resuelve a {direccion} y acepta conexiones en "
                            f"el puerto {puerto} ({milisegundos} ms).")
            except OSError:
                continue
        return (f"hecho: {host} resuelve a {direccion}, pero no acepta conexiones en los puertos "
                f"{' ni '.join(map(str, PUERTOS))} (o no respondió en {TIEMPO_CONEXION_S:g} s).")


class EquipoSimulado:
    """Datos fijos para el eval y la prueba de capacidad: no se consulta el equipo real."""

    def discos(self) -> str:
        return ("hecho: espacio de los discos del equipo:\n"
                "- C:\\: 476,3 GB en total, 128,4 GB libres (27 %)\n"
                "- D:\\: 931,5 GB en total, 702,0 GB libres (75 %)")

    def red(self) -> str:
        return "hecho: red del equipo:\n- nombre del equipo: EQUIPO-EVAL\n- direcciones IPv4: 192.168.1.20"

    def bateria(self) -> str:
        return "hecho: batería al 84 %, enchufado a la corriente."

    def windows(self) -> str:
        return ("hecho: Windows 11 (versión 10.0, compilación 26300), arquitectura AMD64, "
                "encendido desde hace 3 h 12 min.")

    def ventanas_abiertas(self) -> list[str]:
        return ["WINWORD.EXE: Informe trimestral.docx - Word",
                "notepad.exe: notas.txt - Bloc de notas"]

    def procesos(self) -> str:
        return ("hecho: los 3 procesos que más memoria usan (de 3):\n"
                "1. navegador.exe (PID 4120): 812,5 MB\n2. Code.exe (PID 2240): 402,0 MB\n"
                "3. explorer.exe (PID 1100): 120,3 MB")

    def tamano_carpeta(self, ruta: Path, tiempo_maximo: float = TIEMPO_CARPETA_S,
                       raices: Sequence[Path] = ()) -> str:
        return Equipo(lambda argv: "").tamano_carpeta(ruta, tiempo_maximo, raices)

    def conexion(self, host: str) -> str:
        host = validar_host(host)
        return (f"hecho: {host} responde: resuelve a 203.0.113.10 y acepta conexiones en el "
                "puerto 443 (35 ms).")
