"""Relatórios: funções de consulta puras (recebem o período, devolvem dataclasses).

Não há models neste app. As telas só chamam estas funções e mostram o resultado.
"""

from .clientes import relatorio_clientes
from .estoque import cobertura, relatorio_estoque
from .financeiro import dre, relatorio_financeiro
from .produtos import relatorio_produtos
from .projecoes import relatorio_projecoes
from .vendas import relatorio_vendas, resumo_vendas

__all__ = [
    "cobertura",
    "dre",
    "relatorio_clientes",
    "relatorio_estoque",
    "relatorio_financeiro",
    "relatorio_produtos",
    "relatorio_projecoes",
    "relatorio_vendas",
    "resumo_vendas",
]
