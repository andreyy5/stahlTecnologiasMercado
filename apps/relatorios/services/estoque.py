"""Relatório de estoque: posição valorizada, movimentos por tipo, perdas, giro e cobertura."""

import math
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Count, DecimalField, ExpressionWrapper, F, Sum
from django.utils import timezone

from apps.catalogo.models import Produto
from apps.core.periodo import Periodo
from apps.estoque.models import MovimentoEstoque
from apps.vendas.models import ItemVenda

from .comum import ZERO, centavos, custo_dos_itens, percentual, soma, vendas_do_periodo

Tipo = MovimentoEstoque.Tipo
TIPOS_AVARIA_VENCIMENTO = [Tipo.PERDA_AVARIA, Tipo.PERDA_VENCIMENTO]
# Média de vendas para a cobertura e a previsão de ruptura: últimos 30 dias.
DIAS_BASE = 30
# Cobertura curta: menos que isso de estoque merece atenção.
COBERTURA_CURTA = 7


def _valor(campo_preco: str):
    return ExpressionWrapper(
        F("estoque_atual") * F(campo_preco),
        output_field=DecimalField(max_digits=24, decimal_places=7),
    )


@dataclass
class PosicaoCategoria:
    nome: str
    cor: str
    n_produtos: int
    a_custo: Decimal
    a_venda: Decimal

    @property
    def margem_potencial(self) -> Decimal:
        return self.a_venda - self.a_custo


@dataclass
class Posicao:
    categorias: list[PosicaoCategoria]
    n_negativos: int = 0

    @property
    def a_custo(self) -> Decimal:
        return sum((cat.a_custo for cat in self.categorias), ZERO)

    @property
    def a_venda(self) -> Decimal:
        return sum((cat.a_venda for cat in self.categorias), ZERO)

    @property
    def n_produtos(self) -> int:
        return sum(cat.n_produtos for cat in self.categorias)


def posicao_estoque() -> Posicao:
    """Estoque de hoje (produtos ativos com saldo positivo), a custo médio e a preço de venda."""
    linhas = (
        Produto.objects.ativos()
        .filter(estoque_atual__gt=0)
        .values("categoria__nome", "categoria__cor")
        .annotate(n=Count("pk"), custo=Sum(_valor("custo_medio")), venda=Sum(_valor("preco_venda")))
        .order_by("-custo")
    )
    return Posicao(
        categorias=[
            PosicaoCategoria(
                nome=linha["categoria__nome"] or "Sem categoria",
                cor=linha["categoria__cor"] or "cinza",
                n_produtos=linha["n"],
                a_custo=centavos(linha["custo"]),
                a_venda=centavos(linha["venda"]),
            )
            for linha in linhas
        ],
        n_negativos=Produto.objects.ativos().filter(estoque_atual__lt=0).count(),
    )


@dataclass
class LinhaMovimento:
    tipo: str
    rotulo: str
    n: int
    quantidade: Decimal  # com sinal: + entrou, - saiu
    valor: Decimal  # a custo, com o mesmo sinal

    @property
    def entrada(self) -> bool:
        return self.quantidade > 0


def movimentos_por_tipo(periodo: Periodo) -> list[LinhaMovimento]:
    inicio, fim = periodo.intervalo()
    linhas = (
        MovimentoEstoque.objects.filter(criado_em__gte=inicio, criado_em__lt=fim)
        .values("tipo")
        .annotate(n=Count("pk"), qtd=Sum("quantidade"), valor=Sum(custo_dos_itens()))
        .order_by("tipo")
    )
    rotulos = dict(Tipo.choices)
    movimentos = [
        LinhaMovimento(
            tipo=linha["tipo"],
            rotulo=rotulos.get(linha["tipo"], linha["tipo"]),
            n=linha["n"],
            quantidade=linha["qtd"],
            valor=centavos(linha["valor"]),
        )
        for linha in linhas
    ]
    return sorted(movimentos, key=lambda mov: abs(mov.valor), reverse=True)


@dataclass
class Cobertura:
    produto: Produto
    vendido: Decimal  # quantidade vendida nos últimos DIAS_BASE dias
    media_diaria: Decimal
    dias: Decimal | None  # quantos dias o estoque dura nesse ritmo
    acaba_em: date | None

    @property
    def esgotado(self) -> bool:
        return self.produto.estoque_atual <= 0

    @property
    def curta(self) -> bool:
        return self.dias is not None and self.dias < COBERTURA_CURTA


def cobertura(*, hoje: date | None = None, dias_base: int = DIAS_BASE) -> list[Cobertura]:
    """Para cada produto ativo vendido nos últimos `dias_base` dias: média diária e dias de
    estoque (saldo ÷ média). Do que acaba primeiro para o que dura mais."""
    hoje = hoje or timezone.localdate()
    janela = Periodo(hoje - timedelta(days=dias_base - 1), hoje)
    vendidos = dict(
        ItemVenda.objects.filter(venda__in=vendas_do_periodo(janela), produto__isnull=False)
        .values("produto_id")
        .annotate(qtd=Sum("quantidade"))
        .values_list("produto_id", "qtd")
    )
    produtos = Produto.objects.ativos().filter(pk__in=vendidos).select_related("categoria")
    linhas = []
    for produto in produtos:
        vendido = vendidos[produto.pk]
        media = vendido / dias_base
        if media <= 0:
            continue
        dias = max(produto.estoque_atual, ZERO) / media
        linhas.append(
            Cobertura(
                produto=produto,
                vendido=vendido,
                media_diaria=media.quantize(Decimal("0.01")),
                dias=dias.quantize(Decimal("0.1")),
                acaba_em=hoje + timedelta(days=math.floor(dias)),
            )
        )
    linhas.sort(key=lambda linha: (linha.dias, -linha.media_diaria))
    return linhas


@dataclass
class RelatorioEstoque:
    periodo: Periodo
    posicao: Posicao
    movimentos: list[LinhaMovimento]
    perdas: Decimal
    faturamento: Decimal
    cmv: Decimal
    cobertura: list[Cobertura] = field(default_factory=list)

    @property
    def perdas_pct(self) -> Decimal | None:
        return percentual(self.perdas, self.faturamento)

    @property
    def giro(self) -> Decimal | None:
        """Quantas vezes o estoque (a custo) "girou" no período: CMV ÷ estoque a custo."""
        if not self.posicao.a_custo:
            return None
        return (self.cmv / self.posicao.a_custo).quantize(Decimal("0.01"))

    @property
    def cobertura_media(self) -> Decimal | None:
        """Dias de estoque no ritmo do período: estoque a custo ÷ CMV médio diário."""
        if not self.cmv:
            return None
        return (self.posicao.a_custo / (self.cmv / self.periodo.dias)).quantize(Decimal("0.1"))

    @property
    def curtas(self) -> list[Cobertura]:
        return [linha for linha in self.cobertura if linha.curta or linha.esgotado]


def relatorio_estoque(periodo: Periodo) -> RelatorioEstoque:
    inicio, fim = periodo.intervalo()
    vendas = vendas_do_periodo(periodo)
    perdas = MovimentoEstoque.objects.filter(
        tipo__in=TIPOS_AVARIA_VENCIMENTO, criado_em__gte=inicio, criado_em__lt=fim
    )
    return RelatorioEstoque(
        periodo=periodo,
        posicao=posicao_estoque(),
        movimentos=movimentos_por_tipo(periodo),
        perdas=-soma(perdas, custo_dos_itens()),
        faturamento=soma(vendas, "total"),
        cmv=soma(ItemVenda.objects.filter(venda__in=vendas), custo_dos_itens()),
        cobertura=cobertura(),
    )
