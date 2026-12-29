"""Leitura limitada de entradas ZIP para evitar zip bombs."""

import zipfile


class ZipLimiteError(ValueError):
    """Arquivo ZIP acima dos limites seguros de tamanho ou quantidade."""


def validar_zip_seguro(
    zf: zipfile.ZipFile,
    *,
    max_entradas: int,
    max_entrada_bytes: int,
    max_total_bytes: int,
) -> tuple[list[zipfile.ZipInfo], int]:
    """Valida a quantidade e o tamanho declarado das entradas antes de ler."""
    infos = [
        info
        for info in zf.infolist()
        if not info.is_dir() and not info.filename.startswith("__MACOSX/")
    ]
    if len(infos) > max_entradas:
        raise ZipLimiteError(
            f"ZIP contém {len(infos)} arquivos; o limite é {max_entradas}."
        )
    total = 0
    for info in infos:
        if info.file_size > max_entrada_bytes:
            raise ZipLimiteError(
                f"Arquivo interno '{info.filename}' excede o limite de "
                f"{max_entrada_bytes // (1024 * 1024)} MB."
            )
        total += info.file_size
        if total > max_total_bytes:
            raise ZipLimiteError(
                "Conteúdo descompactado do ZIP excede o limite seguro de "
                f"{max_total_bytes // (1024 * 1024)} MB."
            )
    return infos, total


def ler_zip_entry_limitado(
    zf: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    *,
    acumulado: int,
    max_entrada_bytes: int,
    max_total_bytes: int,
) -> tuple[bytes, int]:
    """Lê uma entrada ZIP em blocos, conferindo o tamanho real descompactado."""
    if info.file_size > max_entrada_bytes:
        raise ZipLimiteError(
            f"Arquivo interno '{info.filename}' excede o limite de "
            f"{max_entrada_bytes // (1024 * 1024)} MB."
        )
    buf = bytearray()
    lidos = 0
    with zf.open(info, "r") as stream:
        while True:
            chunk = stream.read(65536)
            if not chunk:
                break
            lidos += len(chunk)
            if lidos > max_entrada_bytes or (acumulado + lidos) > max_total_bytes:
                raise ZipLimiteError(
                    "Conteúdo descompactado do ZIP excede o limite seguro "
                    "(proteção contra zip bomb)."
                )
            buf.extend(chunk)
    return bytes(buf), acumulado + lidos
