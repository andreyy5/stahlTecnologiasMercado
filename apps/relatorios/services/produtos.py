"""Relatório de produtos: ranking, curva ABC, margem e produtos parados."""

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Max, Sum
from django.utils import timezone

from apps.catalogo.models import Produto
from apps.core.models import Configuracao
from apps.core.periodo import Periodo
from apps.vendas.models import ItemVenda, Venda

from .comum import ZERO, centavos, custo_dos_itens, percentual, vendas_do_periodo

# Curva ABC: A = produtos que somam os primeiros 80% do faturamento, B = os 15% seguintes.
LIMITE_A, LIMITE_B = Decimal("80"), Decimal("95")
# Margem abaixo disso (ou negativa) ganha destaque.
MARGEM_BAIXA = Decimal("15")
TOP = 10


@dataclass
class LinhaProduto:
    produto_id: int
    nome: str
    unidade: str
    categoria: str
    cor: str
    quantidade: Decimal
    faturamento: Decimal
    custo: Decimal
    preco_atual: Decimal
    custo_medio: Decimal
    participacao: Decimal | None = None
    acumulado: Decimal | None = None
    classe: str = "C"

    @property
    def lucro(self) -> Decimal:
        return self.faturamento - self.custo

    @property
    def margem(self) -> Decimal | None:
        """Margem realizada no período (sobre o que foi vendido, com o custo da época)."""
        return percentual(self.lucro, self.faturamento)

    @property
    def margem_atual(self) -> Decimal | None:
        """Margem do cadastro hoje: preço de venda x custo médio."""
        return percentual(self.preco_atual - self.custo_medio, self.preco_atual)

    @property
    def margem_baixa(self) -> bool:
        return self.margem is not None and self.margem < MARGEM_BAIXA


@dataclass
class LinhaCategoria:
    nome: str
    cor: str
    quantidade: Decimal = ZERO
    faturamento: Decimal = ZERO
    custo: Decimal = ZERO
    n_produtos: int = 0
    participacao: Decimal | None = None

    @property
    def lucro(self) -> Decimal:
        return self.faturamento - self.custo

    @property
    def margem(self) -> Decimal | None:
        return percentual(self.lucro, self.faturamento)


@dataclass
class ResumoABC:
    classe: str
    n_produtos: int = 0
    faturamento: Decimal = ZERO
    participacao: Decimal | None = None


@dataclass
class RelatorioProdutos:
    periodo: Periodo
    linhas: list[LinhaProduto]
    categorias: list[LinhaCategoria]
    abc: list[ResumoABC]
    avulsos: Decimal = ZERO
    parados: list = field(default_factory=list)
    dias_parado: int = 60

    @property
    def faturamento(self) -> Decimal:
        return sum((linha.faturamento for linha in self.linhas), ZERO)

    @property
    def custo(self) -> Decimal:
        return sum((linha.custo for linha in self.linhas), ZERO)

    @property
    def lucro(self) -> Decimal:
        return self.faturamento - self.custo

    @property
    def margem(self) -> Decimal | None:
        return percentual(self.lucro, self.faturamento)

    @property
    def por_quantidade(self) -> list[LinhaProduto]:
        return sorted(self.linhas, key=lambda linha: linha.quantidade, reverse=True)[:TOP]

    @property
    def por_faturamento(self) -> list[LinhaProduto]:
        return self.linhas[:TOP]

    @property
    def margens_baixas(self) -> list[LinhaProduto]:
        baixas = [linha for linha in self.linhas if linha.margem_baixa]
        return sorted(baixas, key=lambda linha: linha.margem)[:TOP]

    @property
    def valor_parado(self) -> Decimal:
        return sum((item.valor_parado for item in self.parados), ZERO)


def linhas_por_produto(periodo: Periodo) -> list[LinhaProduto]:
    """Produtos vendidos no período, do maior para o menor faturamento, com a classe ABC.

    O faturamento é o total dos itens (já com o desconto do item). O desconto dado no
    total da venda não é dividido entre os produtos.
    """
    agregados = (
        ItemVenda.objects.filter(venda__in=vendas_do_periodo(periodo), produto__isnull=False)
        .values(
            "produto_id",
            "produto__nome",
            "produto__unidade",
            "produto__categoria__nome",
            "produto__categoria__cor",
            "produto__preco_venda",
            "produto__custo_medio",
        )
        .annotate(qtd=Sum("quantidade"), fat=Sum("total"), custo=Sum(custo_dos_itens()))
    )
    linhas = [
        LinhaProduto(
            produto_id=item["produto_id"],
            nome=item["produto__nome"],
            unidade=item["produto__unidade"],
            categoria=item["produto__categoria__nome"] or "Sem categoria",
            cor=item["produto__categoria__cor"] or "cinza",
            quantidade=item["qtd"],
            faturamento=centavos(item["fat"]),
            custo=centavos(item["custo"]),
            preco_atual=item["produto__preco_venda"],
            custo_medio=item["produto__custo_medio"],
        )
        for item in agregados
    ]
    linhas.sort(key=lambda linha: (-linha.faturamento, linha.nome))
    total = sum((linha.faturamento for linha in linhas), ZERO)
    acumulado = ZERO
    for linha in linhas:
        # A classe vem do acumulado ANTES do produto: quem cruza os 80% ainda é A.
        antes = percentual(acumulado, total) or ZERO
        linha.classe = "A" if antes < LIMITE_A else "B" if antes < LIMITE_B else "C"
        acumulado += linha.faturamento
        linha.participacao = percentual(linha.faturamento, total)
        linha.acumulado = percentual(acumulado, total)
    return linhas


def _por_categoria(linhas: list[LinhaProduto]) -> list[LinhaCategoria]:
    categorias: dict[str, LinhaCategoria] = {}
    for linha in linhas:
        cat = categorias.setdefault(linha.categoria, LinhaCategoria(linha.categoria, linha.cor))
        cat.quantidade += linha.quantidade
        cat.faturamento += linha.faturamento
        cat.custo += linha.custo
        cat.n_produtos += 1
    total = sum((cat.faturamento for cat in categorias.values()), ZERO)
    for cat in categorias.values():
        cat.participacao = percentual(cat.faturamento, total)
    return sorted(categorias.values(), key=lambda cat: cat.faturamento, reverse=True)


def _resumo_abc(linhas: list[LinhaProduto]) -> list[ResumoABC]:
    resumo = {classe: ResumoABC(classe) for classe in "ABC"}
    for linha in linhas:
        resumo[linha.classe].n_produtos += 1
        resumo[linha.classe].faturamento += linha.faturamento
    total = sum((item.faturamento for item in resumo.values()), ZERO)
    for item in resumo.values():
        item.participacao = percentual(item.faturamento, total)
    return list(resumo.values())


@dataclass
class ProdutoParado:
    produto: Produto
    ultima_venda: date | None
    dias_sem_venda: int | None

    @property
    def valor_parado(self) -> Decimal:
        return centavos(self.produto.estoque_atual * self.produto.custo_medio)


def produtos_parados(dias: int | None = None, *, hoje: date | None = None) -> list[ProdutoParado]:
    """Produtos ativos com estoque e sem venda há `dias` dias (ou nunca vendidos)."""
    dias = dias or Configuracao.carregar().dias_produto_parado
    hoje = hoje or timezone.localdate()
    recentes = Periodo(hoje - timedelta(days=dias - 1), hoje)
    limite, _fim = recentes.intervalo()
    # Primeiro quem vendeu na janela (consulta pelo índice da data da venda); só para os
    # que sobram se procura a última venda.
    vendidos = ItemVenda.objects.filter(
        venda__in=vendas_do_periodo(recentes), produto__isnull=False
    ).values("produto_id")
    candidatos = list(
        Produto.objects.ativos()
        .filter(estoque_atual__gt=0, criado_em__lt=limite)
        .exclude(pk__in=vendidos)
        .select_related("categoria")
    )
    ultimas = dict(
        ItemVenda.objects.filter(produto__in=candidatos, venda__status=Venda.Status.FINALIZADA)
        .values("produto_id")
        .annotate(ultima=Max("venda__finalizada_em"))
        .values_list("produto_id", "ultima")
    )
    parados = []
    for produto in candidatos:
        ultima = ultimas.get(produto.pk)
        data = timezone.localtime(ultima).date() if ultima else None
        parados.append(ProdutoParado(produto, data, (hoje - data).days if data else None))
    parados.sort(key=lambda item: item.valor_parado, reverse=True)
    return parados


def relatorio_produtos(periodo: Periodo, *, dias_parado: int | None = None) -> RelatorioProdutos:
    dias_parado = dias_parado or Configuracao.carregar().dias_produto_parado
    linhas = linhas_por_produto(periodo)
    avulsos = ItemVenda.objects.filter(
        venda__in=vendas_do_periodo(periodo), produto__isnull=True
    ).aggregate(total=Sum("total"))["total"]
    return RelatorioProdutos(
        periodo=periodo,
        linhas=linhas,
        categorias=_por_categoria(linhas),
        abc=_resumo_abc(linhas),
        avulsos=centavos(avulsos),
        parados=produtos_parados(dias_parado),
        dias_parado=dias_parado,
    )
