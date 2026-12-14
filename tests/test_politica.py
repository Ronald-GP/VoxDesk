"""Política unificada de rutas (voxdesk/politica.py): carpetas, zonas y archivos protegidos,
ejecutables y mensajes que no revelan rutas de otros usuarios ni destinos de enlaces."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from voxdesk import politica
from voxdesk.politica import (
    ARCHIVOS_PROTEGIDOS,
    CARPETAS_PROTEGIDAS,
    AccionRechazada,
    RutaNoPermitida,
    archivo_protegido,
    exigir_archivo_permitido,
    politica_de_ruta,
    sugerir_nombres,
    zona_protegida,
)


@pytest.fixture
def raiz(tmp_path):
    raiz = (tmp_path / "casa").resolve()
    (raiz / "Proyectos" / "web" / ".git").mkdir(parents=True)
    return raiz


def test_carpetas_protegidas_de_la_v4():
    assert set(CARPETAS_PROTEGIDAS) == {
        "AppData", ".ssh", ".gnupg", ".aws", ".azure", ".docker", ".kube", ".config", ".git",
        ".voxdesk", "Windows", "Program Files", "Program Files (x86)", "ProgramData",
        "$Recycle.Bin", "System Volume Information"}


@pytest.mark.parametrize("carpeta", CARPETAS_PROTEGIDAS)
def test_cada_carpeta_protegida_se_rechaza_bajo_la_raiz(raiz, carpeta):
    with pytest.raises(RutaNoPermitida, match="carpeta protegida"):
        politica_de_ruta(raiz / "Proyectos" / carpeta / "x", [raiz])


def test_el_repositorio_si_y_su_carpeta_git_no(raiz):
    assert politica_de_ruta(raiz / "Proyectos" / "web", [raiz]) == raiz / "Proyectos" / "web"
    with pytest.raises(RutaNoPermitida, match=r'"\.git"'):
        politica_de_ruta(raiz / "Proyectos" / "web" / ".git", [raiz])


@pytest.mark.parametrize("partes, zona", [
    (("AppData", "Roaming", "Microsoft", "Windows", "Start Menu", "Programs", "Startup"),
     "inicio automático"),
    (("OneDrive", "Personal Vault", "pasaporte.pdf"), "Bóveda personal"),
    (("OneDrive", "Almacén personal"), "Bóveda personal"),
    (("Local", "Google", "Chrome", "User Data", "Default"), "navegador"),
    (("Mozilla", "Firefox", "Profiles", "x.default"), "navegador"),
])
def test_zonas_protegidas_en_cualquier_parte(raiz, partes, zona):
    ruta = raiz.joinpath(*partes)
    assert zona in (zona_protegida(ruta) or "")
    with pytest.raises(RutaNoPermitida, match="zona protegida"):
        politica_de_ruta(ruta, [raiz.parent])


@pytest.mark.parametrize("nombre", [
    ".env", ".env.local", ".gitconfig", ".npmrc", ".pypirc", ".netrc", "id_rsa", "id_ed25519",
    "servidor.pem", "privada.KEY", "cert.pfx", "cert.p12", "claves.kdbx", "vpn.ovpn",
    "wallet.dat", "config.toml", "acciones.log", "acciones-2026-12.jsonl"])
def test_archivos_protegidos(nombre):
    assert archivo_protegido(nombre)
    with pytest.raises(RutaNoPermitida, match="archivo protegido"):
        exigir_archivo_permitido(Path("C:/x") / nombre)


@pytest.mark.parametrize("nombre", ["index.html", "informe.pdf", "id_rsa.pub", "env.py",
                                    "configuracion.toml"])
def test_archivos_normales(nombre):
    assert not archivo_protegido(nombre)
    exigir_archivo_permitido(Path("C:/x") / nombre, con_programa_predeterminado=True)


@pytest.mark.parametrize("extension", [".exe", ".bat", ".cmd", ".ps1", ".vbs", ".lnk", ".msi",
                                       ".scr"])
def test_ejecutables_no_se_abren_como_archivo(extension):
    with pytest.raises(AccionRechazada, match="ejecutables"):
        exigir_archivo_permitido(Path("C:/x") / f"programa{extension}",
                                 con_programa_predeterminado=True)
    # En el editor se pueden abrir para leerlos (no se ejecutan).
    exigir_archivo_permitido(Path("C:/x") / f"programa{extension}")


def test_lista_de_archivos_protegidos_completa():
    for patron in (".env", ".env.*", ".gitconfig", ".npmrc", ".pypirc", ".netrc", "id_rsa",
                   "id_ed25519", "*.pem", "*.key", "*.pfx", "*.p12", "*.kdbx", "*.ovpn",
                   "wallet.dat", "config.toml"):
        assert patron in ARCHIVOS_PROTEGIDOS


def test_otro_usuario_sin_revelar_su_ruta(tmp_path, monkeypatch):
    usuarios = tmp_path / "Users"
    casa = usuarios / "ana"
    otra = usuarios / "luis" / "Documentos" / "secreto"
    casa.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: casa))
    with pytest.raises(RutaNoPermitida) as error:
        politica_de_ruta(otra, [casa.resolve()])
    mensaje = str(error.value)
    assert "otro usuario" in mensaje and "luis" not in mensaje and "secreto" not in mensaje


def test_un_enlace_hacia_fuera_no_revela_su_destino(raiz, tmp_path):
    fuera = tmp_path / "fuera-secreto"
    fuera.mkdir()
    enlace = raiz / "Proyectos" / "atajo"
    try:
        os.symlink(fuera, enlace, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("este equipo no permite crear enlaces simbólicos")
    with pytest.raises(RutaNoPermitida) as error:
        politica_de_ruta(enlace, [raiz])
    assert "fuera-secreto" not in str(error.value) and "atajo" in str(error.value)


def test_sugerencias_sin_protegidos(raiz):
    carpeta = raiz / "Proyectos"
    (carpeta / ".env").write_text("x", encoding="utf-8")
    (carpeta / "webs").mkdir()
    assert sugerir_nombres(carpeta / "webz", [raiz]) == ["web", "webs"]
    assert ".env" not in sugerir_nombres(carpeta / ".en", [raiz])


def test_modulo_sin_dependencias_de_la_app():
    texto = Path(politica.__file__).read_text(encoding="utf-8")
    assert "from ." not in texto
