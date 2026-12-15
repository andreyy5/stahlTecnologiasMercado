"""Utilitários de texto usados em buscas e importações."""

import unicodedata


def normalizar_busca(texto) -> str:
    """Texto para comparação em buscas: minúsculo, sem acento e com espaços simples.

    'Água  Mineral 500ml' -> 'agua mineral 500ml'. Funciona igual no SQLite e no Postgres,
    porque a comparação é feita contra um campo já normalizado (ex.: Produto.nome_busca).
    """
    decomposto = unicodedata.normalize("NFKD", str(texto or ""))
    sem_acento = "".join(c for c in decomposto if not unicodedata.combining(c))
    return " ".join(sem_acento.casefold().split())


def limpar_espacos(texto) -> str:
    """Remove espaços nas pontas e troca sequências de espaços por um só."""
    return " ".join(str(texto or "").split())
