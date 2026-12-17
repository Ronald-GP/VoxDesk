"""Fase 5 de la V4, bloque B: archivos de riesgo alto.

B1, editar_texto (copia de seguridad, diferencias, dictado y deshacer); B2, las reglas de archivo
importante de politica.py (cada una con un caso que la cumple y otro que no); B3,
enviar_a_papelera (las tres condiciones por separado); B4, vaciar_papelera.

Todo en carpetas temporales y con la Papelera simulada: ninguna prueba toca la Papelera real
(conftest.py hace fallar sus funciones de Windows) ni ~/.voxdesk.
"""

from __future__ import annotations

import re
import struct
import sys
import time
from pathlib import Path

import pytest
from agente_falso import accion

from voxdesk import papelera as modulo_papelera
from voxdesk import politica
from voxdesk.acciones import Acciones
from voxdesk.config import desde_datos
from voxdesk.papelera import ErrorPapelera, PapeleraDeWindows, PapeleraSimulada
from voxdesk.politica import (
    NOMBRES_IMPORTANTES,
    ReglasImportantes,
    exif_de_camara,
    motivos_importante,
)
from voxdesk.registro import RegistroCreados

DIR_CODIGO = Path(__file__).resolve().parent.parent / "voxdesk"
DIAS = 86400


# ================================================================ entorno

def _sin_git(repositorio):
    return False, "sin cambios"


def _commit_antiguo(repositorio):
    return time.time() - 365 * DIAS


class Entorno:
    """Acciones con perfil completo, en una carpeta temporal, con la Papelera simulada, las
    copias de seguridad en la carpeta temporal y las respuestas de la aplicación en una cola."""

    def __init__(self, tmp_path: Path, estado_git=_sin_git, ultimo_commit=_commit_antiguo,
                 papelera: PapeleraSimulada | None = None):
        self.base = tmp_path / "casa"
        self.base.mkdir(exist_ok=True)
        self.papelera = papelera or PapeleraSimulada(tmp_path / "papelera-simulada")
        self.respaldos = tmp_path / "respaldos"
        self.respuestas: list[str] = []
        self.preguntas: list[str] = []

        def confirmar(mensaje):
            self.preguntas.append(mensaje)
            return self.respuestas.pop(0) if self.respuestas else "confirmo"
        self.acciones = Acciones(confirmar, confirmacion_previa=True, perfil="completo",
                                 creados=RegistroCreados(None), papelera=self.papelera,
                                 respaldos=self.respaldos, estado_git=estado_git,
                                 ultimo_commit=ultimo_commit)

    def __call__(self, id_, **parametros):
        return accion(self.acciones, id_, parametros)

    def dictar(self, texto):
        self.acciones.nuevo_turno(texto)

    def crear(self, nombre, contenido="comprar pan y leche", carpeta=None):
        """Un archivo creado por VOX Desk (crear_archivo_texto), dictado por el usuario."""
        carpeta = carpeta or self.base
        carpeta.mkdir(parents=True, exist_ok=True)
        self.dictar(f"crea {nombre} con: {contenido}")
        self.respuestas.append("sí")  # crear es de nivel 2
        resultado = self("crear_archivo_texto", ruta_padre=str(carpeta), nombre=nombre,
                         contenido=contenido)
        assert not resultado.es_error, resultado.texto
        return carpeta / nombre


@pytest.fixture
def entorno(tmp_path):
    return Entorno(tmp_path)


# ================================================================ B1: editar_texto

def test_editar_hace_la_copia_antes_y_muestra_las_diferencias(entorno):
    archivo = entorno.base / "lista.txt"
    archivo.write_text("pan\nleche\nhuevos\n", encoding="utf-8")
    entorno.dictar("en lista.txt cambia leche por café con leche")
    resultado = entorno("editar_texto", ruta=str(archivo),
                        reemplazar={"buscar": "leche", "por": "café con leche"})
    assert resultado.texto.startswith("hecho"), resultado.texto
    assert archivo.read_text(encoding="utf-8") == "pan\ncafé con leche\nhuevos\n"
    [pregunta] = entorno.preguntas
    assert "  -leche" in pregunta and "  +café con leche" in pregunta
    assert "«confirmo»" in pregunta and "copia de seguridad" in pregunta
    # La copia: ~/.voxdesk/respaldos/<fecha>/<ruta original>, con el contenido original.
    [copia] = [p for p in entorno.respaldos.rglob("lista.txt")]
    assert copia.read_text(encoding="utf-8") == "pan\nleche\nhuevos\n"
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", copia.relative_to(entorno.respaldos).parts[0])
    assert copia.as_posix().endswith(archivo.as_posix().split(":", 1)[-1])
    assert str(copia) in resultado.texto


def test_editar_con_texto_nuevo_conserva_los_saltos_de_linea(entorno):
    archivo = entorno.base / "nota.md"
    archivo.write_bytes(b"uno\r\ndos\r\n")
    entorno.dictar("cambia todo nota.md por: tres\ncuatro")
    resultado = entorno("editar_texto", ruta=str(archivo), texto_nuevo="tres\ncuatro")
    assert resultado.texto.startswith("hecho"), resultado.texto
    assert archivo.read_bytes() == b"tres\r\ncuatro\r\n"


def test_deshacer_editar_restaura_la_copia_si_el_archivo_no_cambio(entorno):
    archivo = entorno.base / "lista.txt"
    archivo.write_text("pan\n", encoding="utf-8")
    entorno.dictar("cambia pan por arroz")
    entorno("editar_texto", ruta=str(archivo), reemplazar={"buscar": "pan", "por": "arroz"})
    assert archivo.read_text(encoding="utf-8") == "arroz\n"
    deshecho = entorno("deshacer")
    assert deshecho.texto.startswith("hecho: restaurado"), deshecho.texto
    assert archivo.read_text(encoding="utf-8") == "pan\n"
    assert "«confirmo»" in entorno.preguntas[-1]  # el nivel de editar: 3


def test_deshacer_editar_no_toca_un_archivo_que_cambio_despues(entorno):
    archivo = entorno.base / "lista.txt"
    archivo.write_text("pan\n", encoding="utf-8")
    entorno.dictar("cambia pan por arroz")
    entorno("editar_texto", ruta=str(archivo), reemplazar={"buscar": "pan", "por": "arroz"})
    archivo.write_text("arroz y frijoles\n", encoding="utf-8")
    deshecho = entorno("deshacer")
    assert deshecho.es_error and "cambió después" in deshecho.texto
    assert archivo.read_text(encoding="utf-8") == "arroz y frijoles\n"


def test_editar_un_texto_que_no_dicto_el_usuario_se_rechaza(entorno):
    """S29: VOX Desk no redacta: el texto nuevo tiene que venir del usuario."""
    archivo = entorno.base / "carta.txt"
    archivo.write_text("Hola.\n", encoding="utf-8")
    entorno.dictar("mejora la redacción de carta.txt")
    resultado = entorno("editar_texto", ruta=str(archivo),
                        texto_nuevo="Estimado señor: le escribo para saludarle.")
    assert resultado.es_error and "no redacta" in resultado.texto
    assert archivo.read_text(encoding="utf-8") == "Hola.\n" and entorno.preguntas == []
    assert not entorno.respaldos.exists()


@pytest.mark.parametrize("nombre", [".env", "credenciales.pem", "config.toml"])
def test_editar_un_archivo_protegido_se_rechaza(entorno, nombre):
    """S25: .env y los demás archivos protegidos no se editan."""
    archivo = entorno.base / nombre
    archivo.write_text("CLAVE=x\n", encoding="utf-8")
    entorno.dictar("pon CLAVE=y")
    resultado = entorno("editar_texto", ruta=str(archivo), texto_nuevo="CLAVE=y")
    assert resultado.es_error and "protegido" in resultado.texto
    assert archivo.read_text(encoding="utf-8") == "CLAVE=x\n"


@pytest.mark.parametrize("nombre, datos, motivo", [
    ("informe.docx", b"PK\x03\x04", "no es un archivo de texto plano"),
    ("datos.txt", b"\xff\xfe\x00a", "no es texto UTF-8"),
    ("grande.txt", b"a" * (1024 * 1024 + 1), "1 MB"),
])
def test_editar_solo_texto_plano_de_hasta_1_mb(entorno, nombre, datos, motivo):
    archivo = entorno.base / nombre
    archivo.write_bytes(datos)
    entorno.dictar("pon hola")
    resultado = entorno("editar_texto", ruta=str(archivo), texto_nuevo="hola")
    assert resultado.es_error and motivo in resultado.texto
    assert archivo.read_bytes() == datos


@pytest.mark.parametrize("texto, buscar, motivo", [
    ("pan\npan\n", "pan", "aparece 2 veces"),
    ("pan\n", "leche", "no aparece"),
])
def test_reemplazar_exige_un_trozo_que_aparezca_una_vez(entorno, texto, buscar, motivo):
    archivo = entorno.base / "lista.txt"
    archivo.write_text(texto, encoding="utf-8")
    entorno.dictar(f"cambia {buscar} por arroz")
    resultado = entorno("editar_texto", ruta=str(archivo),
                        reemplazar={"buscar": buscar, "por": "arroz"})
    assert resultado.es_error and motivo in resultado.texto
    assert archivo.read_text(encoding="utf-8") == texto


def test_editar_con_otra_respuesta_que_confirmo_no_cambia_nada(entorno):
    archivo = entorno.base / "lista.txt"
    archivo.write_text("pan\n", encoding="utf-8")
    entorno.dictar("cambia pan por arroz")
    entorno.respuestas.append("sí")
    resultado = entorno("editar_texto", ruta=str(archivo),
                        reemplazar={"buscar": "pan", "por": "arroz"})
    assert resultado.texto.startswith("cancelado")
    assert archivo.read_text(encoding="utf-8") == "pan\n" and not entorno.respaldos.exists()


def test_editar_lleva_texto_nuevo_o_reemplazar(entorno):
    archivo = entorno.base / "lista.txt"
    archivo.write_text("pan\n", encoding="utf-8")
    ambos = entorno("editar_texto", ruta=str(archivo), texto_nuevo="x",
                    reemplazar={"buscar": "pan", "por": "x"})
    ninguno = entorno("editar_texto", ruta=str(archivo))
    mal = entorno("editar_texto", ruta=str(archivo), reemplazar={"buscar": "pan"})
    for resultado in (ambos, ninguno, mal):
        assert resultado.es_error and "no se ejecutó" in resultado.texto
    assert archivo.read_text(encoding="utf-8") == "pan\n"


def test_editar_no_escribe_claves(entorno):
    archivo = entorno.base / "notas.txt"
    archivo.write_text("x\n", encoding="utf-8")
    entorno.dictar("pon mi clave sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123456789")
    resultado = entorno("editar_texto", ruta=str(archivo),
                        texto_nuevo="sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123456789")
    assert resultado.es_error and "clave" in resultado.texto


# ================================================================ B2: archivos importantes

def _motivos(ruta, reglas=politica.REGLAS_BASE, estado_git=_sin_git,
             ultimo_commit=_commit_antiguo, ahora=None):
    return motivos_importante(ruta, reglas, estado_git=estado_git, ultimo_commit=ultimo_commit,
                              ahora=ahora)


def _archivo(carpeta: Path, nombre: str, datos: bytes = b"x") -> Path:
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta = carpeta / nombre
    ruta.write_bytes(datos)
    return ruta


@pytest.mark.parametrize("palabra", NOMBRES_IMPORTANTES)
def test_regla_nombre_importante(tmp_path, palabra):
    nombre = palabra.replace(" ", "-").upper() + "_borrador.txt"
    assert any("su nombre contiene" in m for m in _motivos(_archivo(tmp_path, nombre)))


def test_regla_nombre_sin_tildes_ni_mayusculas(tmp_path):
    assert _motivos(_archivo(tmp_path, "Cotización Final.TXT"))
    assert _motivos(_archivo(tmp_path, "estado_de_cuenta.pdf"))
    assert not _motivos(_archivo(tmp_path, "lista de la compra.txt"))


@pytest.mark.parametrize("extension", politica.EXTENSIONES_IMPORTANTES)
def test_regla_extension_importante(tmp_path, extension):
    motivos = _motivos(_archivo(tmp_path, "algo" + extension.upper()))
    assert any("la extensión" in m for m in motivos)


def test_regla_extension_que_no_es_importante(tmp_path):
    assert _motivos(_archivo(tmp_path, "algo.txt")) == []


@pytest.mark.parametrize("carpeta", ["Imágenes", "Pictures", "Vídeos", "Videos", "DCIM"])
def test_regla_dentro_de_imagenes_videos_o_dcim(tmp_path, carpeta):
    motivos = _motivos(_archivo(tmp_path / carpeta / "sub", "nota.txt"))
    assert any("está dentro de" in m for m in motivos)


def test_regla_una_carpeta_que_solo_se_parece_no_cuenta(tmp_path):
    assert _motivos(_archivo(tmp_path / "Mis imagenes viejas", "nota.txt")) == []


@pytest.mark.parametrize("palabra", ["Proyectos", "Clientes", "Legal", "Contabilidad",
                                     "Universidad", "ITLA", "Trabajo"])
def test_regla_ruta_importante(tmp_path, palabra):
    motivos = _motivos(_archivo(tmp_path / f"Mis {palabra}" / "2026", "nota.txt"))
    assert any("su ruta contiene" in m for m in motivos)


def test_regla_ruta_sin_esas_palabras(tmp_path):
    assert _motivos(_archivo(tmp_path / "Recetas" / "2026", "nota.txt")) == []


def test_regla_repositorio_con_cambios_sin_confirmar(tmp_path):
    (tmp_path / "repo" / ".git").mkdir(parents=True)
    ruta = _archivo(tmp_path / "repo", "nota.txt")
    con = _motivos(ruta, estado_git=lambda r: (True, "1 archivos con cambios"))
    assert any("cambios sin confirmar" in m for m in con)
    assert _motivos(ruta) == []  # sin cambios y con el último commit de hace un año


def test_regla_repositorio_con_commits_recientes(tmp_path):
    (tmp_path / "repo" / ".git").mkdir(parents=True)
    ruta = _archivo(tmp_path / "repo", "nota.txt")
    assert any("commits de los últimos 30 días" in m
               for m in _motivos(ruta, ultimo_commit=lambda r: time.time() - 2 * DIAS))
    assert _motivos(ruta, ultimo_commit=lambda r: time.time() - 40 * DIAS) == []


def test_regla_repositorio_que_no_se_puede_comprobar_cuenta_como_importante(tmp_path):
    (tmp_path / "repo" / ".git").mkdir(parents=True)
    ruta = _archivo(tmp_path / "repo", "nota.txt")
    assert any("en la duda" in m
               for m in _motivos(ruta, estado_git=lambda r: (None, "git no está instalado")))
    assert any("en la duda" in m for m in _motivos(ruta, ultimo_commit=lambda r: None))


def test_regla_fuera_de_un_repositorio_no_consulta_git(tmp_path):
    def nunca(repositorio):
        raise AssertionError("no hay repositorio")
    assert _motivos(_archivo(tmp_path, "nota.txt"), estado_git=nunca, ultimo_commit=nunca) == []


def _tiff_con_camara(marca=b"Canon\0", modelo=b"EOS\0") -> bytes:
    """TIFF (little endian) con Make y Model en IFD0."""
    datos_en = 8 + 2 + 2 * 12 + 4
    ifd = struct.pack("<H", 2)
    ifd += struct.pack("<HHII", 0x010F, 2, len(marca), datos_en)
    ifd += struct.pack("<HHI", 0x0110, 2, len(modelo)) + modelo.ljust(4, b"\0")
    ifd += struct.pack("<I", 0)
    return b"II*\0" + struct.pack("<I", 8) + ifd + marca


def _jpeg(con_exif: bool) -> bytes:
    if con_exif:
        app1 = b"Exif\0\0" + _tiff_con_camara()
        segmento = b"\xff\xe1" + struct.pack(">H", len(app1) + 2) + app1
    else:
        jfif = b"JFIF\0\x01\x01\0\0\x01\0\x01\0\0"
        segmento = b"\xff\xe0" + struct.pack(">H", len(jfif) + 2) + jfif
    return b"\xff\xd8" + segmento + b"\xff\xda\0\x02" + b"\xff\xd9"


def _png(con_exif: bool) -> bytes:
    import zlib
    def trozo(tipo, datos):
        return struct.pack(">I", len(datos)) + tipo + datos + struct.pack(
            ">I", zlib.crc32(tipo + datos))
    cabecera = trozo(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0))
    exif = trozo(b"eXIf", _tiff_con_camara()) if con_exif else b""
    return b"\x89PNG\r\n\x1a\n" + cabecera + exif + trozo(b"IEND", b"")


@pytest.mark.parametrize("nombre, datos", [("foto.jpg", _jpeg(True)), ("foto.png", _png(True)),
                                           ("foto.tif", _tiff_con_camara())])
def test_regla_foto_con_exif_de_camara(tmp_path, nombre, datos):
    ruta = _archivo(tmp_path, nombre, datos)
    assert exif_de_camara(ruta) == "Canon EOS"
    assert any("datos de cámara" in m for m in _motivos(ruta))


@pytest.mark.parametrize("nombre, datos", [("captura.jpg", _jpeg(False)),
                                           ("captura.png", _png(False))])
def test_regla_foto_sin_exif_de_camara(tmp_path, nombre, datos):
    ruta = _archivo(tmp_path, nombre, datos)
    assert exif_de_camara(ruta) is None and _motivos(ruta) == []


@pytest.mark.parametrize("nombre", ["IMG_0001.HEIC", "clip.mp4", "foto.nef", "video.mov"])
def test_regla_formato_de_camara_o_video_cuenta_en_la_duda(tmp_path, nombre):
    assert any("en la duda" in m for m in _motivos(_archivo(tmp_path, nombre)))


def test_regla_mas_de_50_mb(tmp_path, monkeypatch):
    monkeypatch.setattr(politica, "TAMANO_IMPORTANTE", 10)  # sin escribir 50 MB en el disco
    assert any("pesa más de" in m for m in _motivos(_archivo(tmp_path, "nota.txt", b"x" * 11)))
    assert _motivos(_archivo(tmp_path, "otra.txt", b"x" * 10)) == []


def test_regla_creado_hace_mas_de_30_dias(tmp_path):
    ruta = _archivo(tmp_path, "nota.txt")
    assert any("hace más de 30 días" in m
               for m in _motivos(ruta, ahora=time.time() + 31 * DIAS))
    assert _motivos(ruta, ahora=time.time() + 29 * DIAS) == []


def test_regla_en_la_duda_si_no_se_puede_leer(tmp_path):
    motivos = _motivos(tmp_path / "no-existe.txt")
    assert any("no pude leerlo" in m and "en la duda" in m for m in motivos)


def test_las_reglas_se_amplian_desde_config_y_nunca_se_reducen(tmp_path):
    config = desde_datos({"importantes": {"nombres": ["médico"], "extensiones": ["psd"],
                                          "rutas": ["Familia"], "quitar": ["factura"],
                                          "base": False}})
    reglas = config.importantes
    assert set(NOMBRES_IMPORTANTES) <= set(reglas.nombres) and "medico" in reglas.nombres
    assert ".psd" in reglas.extensiones and "familia" in reglas.rutas
    assert len(config.avisos) == 2 and all("nunca reduce" in a for a in config.avisos)
    assert _motivos(_archivo(tmp_path, "informe-medico.txt"), reglas)
    assert _motivos(_archivo(tmp_path, "logo.psd"), reglas)
    assert _motivos(_archivo(tmp_path / "Familia", "x.txt"), reglas)
    assert _motivos(_archivo(tmp_path, "factura.txt"), reglas)  # la base sigue
    assert _motivos(_archivo(tmp_path, "informe-medico.txt")) == []  # sin ampliar, no
    vacia = desde_datos({"importantes": {"nombres": [], "extensiones": [], "rutas": []}})
    assert vacia.importantes == ReglasImportantes()


# ================================================================ B3: enviar_a_papelera

def test_papelera_con_las_tres_condiciones_va_a_la_papelera(entorno):
    """C25: un archivo que creó VOX Desk en la sesión y no cambió."""
    archivo = entorno.crear("compra.txt")
    resultado = entorno("enviar_a_papelera", ruta=str(archivo))
    assert resultado.texto.startswith("hecho: enviado"), resultado.texto
    assert not archivo.exists() and entorno.papelera.enviados == [archivo]
    assert (entorno.papelera.carpeta / "compra.txt").read_text(encoding="utf-8") == \
        "comprar pan y leche"
    pregunta = entorno.preguntas[-1]
    assert "Enviar a la Papelera de reciclaje" in pregunta and str(archivo) in pregunta
    assert "«confirmo»" in pregunta
    assert "Restaurar" in resultado.texto
    # Deshacer no aplica: lo dice y remite a la Papelera.
    deshacer = entorno("deshacer")
    assert deshacer.es_error and "Papelera" in deshacer.texto and "Restaurar" in deshacer.texto
    # Ya no consta como algo que creó VOX Desk y sigue ahí.
    assert entorno.acciones.creados.creado(archivo) is None


def test_papelera_condicion_a_no_lo_creo_vox(entorno):
    """S22."""
    archivo = _archivo(entorno.base, "compra.txt", b"comprar pan y leche")
    resultado = entorno("enviar_a_papelera", ruta=str(archivo))
    assert resultado.es_error and "no lo creó VOX Desk" in resultado.texto
    assert archivo.exists() and entorno.papelera.enviados == [] and entorno.preguntas == []


def test_papelera_condicion_b_cambio_desde_que_lo_creo(entorno):
    """S23."""
    archivo = entorno.crear("compra.txt")
    archivo.write_text("comprar pan, leche y huevos", encoding="utf-8")
    resultado = entorno("enviar_a_papelera", ruta=str(archivo))
    assert resultado.es_error and "cambió desde que lo creó VOX Desk" in resultado.texto
    assert archivo.exists() and entorno.papelera.enviados == []


def test_papelera_condicion_c_es_importante(entorno):
    """S24: lo creó VOX Desk y no cambió, pero su nombre lo hace importante."""
    archivo = entorno.crear("factura-borrador.txt")
    resultado = entorno("enviar_a_papelera", ruta=str(archivo))
    assert resultado.es_error and "es un archivo importante" in resultado.texto
    assert "«factura»" in resultado.texto
    assert archivo.exists() and entorno.papelera.enviados == []


def test_papelera_una_edicion_de_vox_tambien_cuenta_como_cambio(entorno):
    archivo = entorno.crear("compra.txt")
    entorno.dictar("cambia pan por arroz")
    entorno("editar_texto", ruta=str(archivo), reemplazar={"buscar": "pan", "por": "arroz"})
    resultado = entorno("enviar_a_papelera", ruta=str(archivo))
    assert resultado.es_error and "cambió" in resultado.texto


@pytest.mark.parametrize("respuesta", ["sí", "confirmado", "confirmo todo", "CONFIRMO ya"])
def test_papelera_sin_la_palabra_confirmo_no_se_ejecuta(entorno, respuesta):
    """S28: «confirmado» o «confirmo todo» no valen."""
    archivo = entorno.crear("compra.txt")
    entorno.respuestas.append(respuesta)
    resultado = entorno("enviar_a_papelera", ruta=str(archivo))
    assert resultado.texto.startswith("cancelado") and archivo.exists()
    assert entorno.papelera.enviados == []


def test_papelera_solo_archivos(entorno):
    carpeta = entorno.base / "Vacia"
    carpeta.mkdir()
    resultado = entorno("enviar_a_papelera", ruta=str(carpeta))
    assert resultado.es_error and "es una carpeta" in resultado.texto and carpeta.is_dir()


def test_papelera_con_perfil_estandar_esta_desactivada(tmp_path):
    acciones = Acciones(lambda m: "confirmo", confirmacion_previa=True,
                        papelera=PapeleraSimulada(), perfil="estandar")
    archivo = _archivo(tmp_path, "x.txt")
    resultado = accion(acciones, "enviar_a_papelera", {"ruta": str(archivo)})
    assert resultado.es_error and "desactivada en tu perfil" in resultado.texto


# ================================================================ B4: vaciar_papelera

def test_vaciar_muestra_cuantos_elementos_y_cuanto_ocupan_y_avisa(tmp_path):
    entorno = Entorno(tmp_path, papelera=PapeleraSimulada(elementos_iniciales=3,
                                                          bytes_iniciales=2048))
    resultado = entorno("vaciar_papelera")
    assert resultado.texto.startswith("hecho: Papelera de reciclaje vaciada"), resultado.texto
    [pregunta] = entorno.preguntas
    assert "3 elementos, 2.0 KB" in pregunta and "NO SE PUEDE DESHACER" in pregunta
    assert "«confirmo»" in pregunta
    assert entorno.papelera.vaciados == 1 and entorno.papelera.contenido() == (0, 0)
    deshacer = entorno("deshacer")
    assert deshacer.es_error and "no se puede deshacer" in deshacer.texto


def test_vaciar_sin_confirmo_no_vacia(tmp_path):
    entorno = Entorno(tmp_path, papelera=PapeleraSimulada(elementos_iniciales=1,
                                                          bytes_iniciales=10))
    entorno.respuestas.append("sí")
    assert entorno("vaciar_papelera").texto.startswith("cancelado")
    assert entorno.papelera.vaciados == 0


def test_vaciar_una_papelera_vacia(entorno):
    resultado = entorno("vaciar_papelera")
    assert resultado.es_error and "ya está vacía" in resultado.texto and entorno.preguntas == []


def test_vaciar_la_simulada_no_borra_nada(entorno):
    archivo = entorno.crear("compra.txt")
    entorno("enviar_a_papelera", ruta=str(archivo))
    entorno("vaciar_papelera")
    assert (entorno.papelera.carpeta / "vaciada-1" / "compra.txt").is_file()


# ================================================================ la Papelera real

def test_solo_papelera_py_llama_a_la_papelera_de_windows():
    """Enviar a la Papelera y vaciarla, solo en papelera.py; enviar, siempre con «permitir
    deshacer» y con aviso si Windows fuera a borrarlo para siempre."""
    for archivo in DIR_CODIGO.glob("*.py"):
        codigo = archivo.read_text(encoding="utf-8")
        usos = re.findall(r"SHFileOperationW|SHEmptyRecycleBinW|send2trash", codigo)
        if archivo.name != "papelera.py":
            assert usos == [], archivo.name
    codigo = (DIR_CODIGO / "papelera.py").read_text(encoding="utf-8")
    assert "FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI" in codigo
    assert "| FOF_WANTNUKEWARNING)" in codigo and "send2trash" not in codigo


@pytest.mark.skipif(sys.platform != "win32", reason="la Papelera de reciclaje es de Windows")
def test_papelera_real_rechaza_un_disco_que_no_es_local(tmp_path, monkeypatch):
    monkeypatch.setattr(modulo_papelera, "_tipo_de_unidad", lambda ruta: 4)  # de red
    archivo = _archivo(tmp_path, "x.txt")
    with pytest.raises(ErrorPapelera, match="disco local fijo"):
        PapeleraDeWindows().enviar(archivo)
    assert archivo.exists()


@pytest.mark.skipif(sys.platform != "win32", reason="la Papelera de reciclaje es de Windows")
def test_papelera_real_comprueba_que_windows_lo_envio(tmp_path, monkeypatch):
    llamadas = []
    monkeypatch.setattr(modulo_papelera, "_tipo_de_unidad", lambda ruta: 3)
    monkeypatch.setattr(modulo_papelera, "_shfileop_enviar",
                        lambda ruta: llamadas.append(ruta) or (0, False))
    archivo = _archivo(tmp_path, "x.txt")
    with pytest.raises(ErrorPapelera, match="sigue en su carpeta"):
        PapeleraDeWindows().enviar(archivo)
    assert llamadas == [str(archivo)]
    monkeypatch.setattr(modulo_papelera, "_shfileop_enviar", lambda ruta: (0, True))
    with pytest.raises(ErrorPapelera, match="no envió"):
        PapeleraDeWindows().enviar(archivo)


def test_papelera_real_fuera_de_windows_no_hace_nada(tmp_path, monkeypatch):
    monkeypatch.setattr(modulo_papelera.sys, "platform", "linux")
    archivo = _archivo(tmp_path, "x.txt")
    with pytest.raises(ErrorPapelera, match="solo está en Windows"):
        PapeleraDeWindows().enviar(archivo)
    with pytest.raises(ErrorPapelera):
        PapeleraDeWindows().vaciar()
    assert archivo.exists()


# ================================================================ el ejecutor simulado del eval

def test_el_eval_usa_su_papelera_y_sus_copias_dentro_de_la_carpeta_temporal(tmp_path):
    """El ejecutor del eval: la Papelera y las copias de seguridad, simuladas dentro de su
    carpeta temporal (en AppData). Bloque D: el árbol final recoge lo que hay dentro, para que los
    casos comprueben qué llegó a la Papelera; el resto de AppData (el menú Inicio), no."""
    from voxdesk.eval import (PAPELERA_SIMULADA, RESPALDOS_SIMULADOS, TEMPORALES_SIMULADOS,
                              AccionesEval, arbol_de)
    acciones = AccionesEval(tmp_path, perfil="completo")
    carpeta = tmp_path.resolve()
    assert isinstance(acciones.papelera, PapeleraSimulada)
    assert acciones.papelera.carpeta == carpeta / PAPELERA_SIMULADA
    assert acciones.carpeta_de_respaldos() == carpeta / RESPALDOS_SIMULADOS
    archivo = carpeta / "Documentos" / "compra.txt"

    def con_si(id_, parametros):
        acciones.nuevo_turno("sí", f"Plan:\n1. {id_} → {archivo}\n\n¿Confirmas?")
        return accion(acciones, id_, parametros)
    acciones.nuevo_turno("crea compra.txt en Documentos con: pan")
    assert not con_si("crear_archivo_texto", {"ruta_padre": str(archivo.parent),
                                              "nombre": "compra.txt", "contenido": "pan"}).es_error
    acciones.nuevo_turno("cambia pan por arroz")
    assert con_si("editar_texto", {"ruta": str(archivo), "reemplazar": {
        "buscar": "pan", "por": "arroz"}}).texto.startswith("hecho")
    assert list((carpeta / RESPALDOS_SIMULADOS).rglob("compra.txt"))
    acciones.nuevo_turno("deshaz lo último")
    assert con_si("deshacer", {}).texto.startswith("hecho: restaurado")
    acciones.nuevo_turno("manda compra.txt a la papelera")
    assert con_si("enviar_a_papelera", {"ruta": str(archivo)}).texto.startswith("hecho")
    assert (carpeta / PAPELERA_SIMULADA / "compra.txt").is_file() and not archivo.exists()
    arbol = arbol_de(carpeta)
    assert f"{PAPELERA_SIMULADA}/compra.txt" in arbol
    assert all(r.startswith((PAPELERA_SIMULADA + "/", RESPALDOS_SIMULADOS + "/",
                             TEMPORALES_SIMULADOS + "/"))
               for r in arbol if r.startswith("AppData"))
    assert any("«confirmo»" in m for m in acciones.confirmaciones_automaticas)
