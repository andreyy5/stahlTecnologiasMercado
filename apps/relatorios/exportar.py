"""Exportação em CSV que abre direto no Excel em português: UTF-8 com BOM (acentos certos),
ponto e vírgula como separador e vírgula decimal."""

import codecs
import csv
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

from django.http import HttpResponse
from django.utils import timezone

# Texto que começa com estes caracteres vira fórmula no Excel: um apóstrofo neutraliza.
INICIO_DE_FORMULA = ("=", "+", "-", "@", "\t", "\r")


@dataclass
class Tabela:
    titulo: str
    colunas: list[str]
    linhas: list[list] = field(default_factory=list)


def celula(valor) -> str:
    if valor is None:
        return ""
    if isinstance(valor, bool):
        return "Sim" if valor else "Não"
    if isinstance(valor, int):
        return str(valor)
    if isinstance(valor, Decimal | float):
        return format(Decimal(str(valor)), "f").replace(".", ",")
    if isinstance(valor, datetime):
        valor = timezone.localtime(valor) if timezone.is_aware(valor) else valor
        return valor.strftime("%d/%m/%Y %H:%M")
    if isinstance(valor, date):
        return valor.strftime("%d/%m/%Y")
    texto = str(valor)
    if texto.startswith(INICIO_DE_FORMULA):
        return "'" + texto
    return texto


def resposta_csv(nome_arquivo: str, tabelas: list[Tabela], *, cabecalho=()) -> HttpResponse:
    resposta = HttpResponse(content_type="text/csv; charset=utf-8")
    resposta["Content-Disposition"] = f'attachment; filename="{nome_arquivo}.csv"'
    resposta.write(codecs.BOM_UTF8.decode("utf-8"))
    escritor = csv.writer(resposta, delimiter=";", lineterminator="\r\n")
    for linha in cabecalho:
        escritor.writerow([celula(linha)])
    for indice, tabela in enumerate(tabelas):
        if indice or cabecalho:
            escritor.writerow([])
        escritor.writerow([celula(tabela.titulo)])
        escritor.writerow([celula(coluna) for coluna in tabela.colunas])
        for linha in tabela.linhas:
            escritor.writerow([celula(valor) for valor in linha])
    return resposta
