"""Imagem do produto: reduzida e convertida para WebP antes de ir para o disco."""

import io
import uuid

from django.core.files.base import ContentFile
from PIL import Image, ImageOps

LADO_MAXIMO = 600
QUALIDADE_WEBP = 82


def preparar_imagem(arquivo) -> ContentFile:
    """Corrige a rotação da foto do celular, reduz para no máximo 600 px e salva em WebP.

    Uma foto de 4 MB do celular vira algo perto de 30 KB, o que deixa a lista e o PDV leves.
    """
    arquivo.seek(0)
    with Image.open(arquivo) as original:
        imagem = ImageOps.exif_transpose(original)
        imagem.thumbnail((LADO_MAXIMO, LADO_MAXIMO), Image.Resampling.LANCZOS)
        if imagem.mode not in ("RGB", "RGBA"):
            imagem = imagem.convert("RGBA" if "transparency" in imagem.info else "RGB")
        saida = io.BytesIO()
        imagem.save(saida, format="WEBP", quality=QUALIDADE_WEBP, method=4)
    return ContentFile(saida.getvalue(), name=f"{uuid.uuid4().hex}.webp")
