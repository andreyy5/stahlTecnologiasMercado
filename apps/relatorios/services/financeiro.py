"""Relatório financeiro: DRE simplificada, despesas por categoria e fechamentos de caixa.

DRE: Receita bruta - Taxas = Receita líquida - CMV = Lucro bruto - Perdas e ajustes de
estoque - Despesas = Resultado.

- Despesas entram pela competência (vencimento no período), pagas ou não; canceladas não.
- A conta de uma compra de mercadoria (despesa ligada a uma entrada de estoque) NÃO entra:
  a mercadoria vira custo (CMV) quando é vendida. Contar as duas seria pagar duas vezes.
"""

import calendar
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from django.db.models import Q, Sum

from apps.core.periodo import Periodo, somar_meses
from apps.estoque.models import MovimentoEstoque
from apps.financeiro.models import CaixaSessao, Despesa
from apps.vendas.models import ItemVenda, Pagamento

from .comum import (
    MESES_CURTOS,
    ZERO,
    centavos,
    custo_dos_itens,
    percentual,
    soma,
    variacao,
    vendas_do_periodo,
)

Tipo = MovimentoEstoque.Tipo
TIPOS_PERDA = [Tipo.PERDA_AVARIA, Tipo.PERDA_VENCIMENTO, Tipo.CONSUMO_INTERNO]
TIPOS_AJUSTE = [Tipo.AJUSTE_POSITIVO, Tipo.AJUSTE_NEGATIVO, Tipo.INVENTARIO]
MESES_EVOLUCAO = 12


@dataclass
class LinhaDespesa:
    categoria: str
    cor: str
    tipo: str
    valor: Decimal
    participacao: Decimal | None = None


@dataclass
class DRE:
    periodo: Periodo
    receita_bruta: Decimal = ZERO
    taxas: Decimal = ZERO
    cmv: Decimal = ZERO
    perdas: Decimal = ZERO  # avaria, vencimento e consumo interno, a custo
    ajustes: Decimal = ZERO  # ajustes e inventário: positivo = faltou mercadoria
    despesas: list[LinhaDespesa] = field(default_factory=list)

    @property
    def receita_liquida(self) -> Decimal:
        return self.receita_bruta - self.taxas

    @property
    def lucro_bruto(self) -> Decimal:
        return self.receita_liquida - self.cmv

    @property
    def margem_bruta(self) -> Decimal | None:
        return percentual(self.lucro_bruto, self.receita_bruta)

    @property
    def total_despesas(self) -> Decimal:
        return sum((linha.valor for linha in self.despesas), ZERO)

    @property
    def despesas_fixas(self) -> Decimal:
        return sum((li.valor for li in self.despesas if li.tipo == "fixa"), ZERO)

    @property
    def resultado(self) -> Decimal:
        return self.lucro_bruto - self.perdas - self.ajustes - self.total_despesas

    @property
    def margem_liquida(self) -> Decimal | None:
        return percentual(self.resultado, self.receita_bruta)


def _custo_de_movimentos(periodo: Periodo, tipos) -> Decimal:
    """Valor a custo dos movimentos (saída conta positivo)."""
    inicio, fim = periodo.intervalo()
    movimentos = MovimentoEstoque.objects.filter(
        tipo__in=tipos, criado_em__gte=inicio, criado_em__lt=fim
    )
    return -soma(movimentos, custo_dos_itens())


def despesas_do_periodo(periodo: Periodo):
    """Despesas por competência, sem as canceladas e sem as compras de mercadoria."""
    return Despesa.objects.filter(
        cancelada_em__isnull=True,
        entrada__isnull=True,
        vencimento__gte=periodo.inicio,
        vencimento__lte=periodo.fim,
    )


def despesas_por_categoria(periodo: Periodo) -> list[LinhaDespesa]:
    linhas = (
        despesas_do_periodo(periodo)
        .values("categoria__nome", "categoria__cor", "categoria__tipo")
        .annotate(total=Sum("valor"))
        .order_by("-total")
    )
    despesas = [
        LinhaDespesa(
            categoria=linha["categoria__nome"],
            cor=linha["categoria__cor"],
            tipo=linha["categoria__tipo"],
            valor=centavos(linha["total"]),
        )
        for linha in linhas
    ]
    total = sum((linha.valor for linha in despesas), ZERO)
    for linha in despesas:
        linha.participacao = percentual(linha.valor, total)
    return despesas


def dre(periodo: Periodo) -> DRE:
    vendas = vendas_do_periodo(periodo)
    return DRE(
        periodo=periodo,
        receita_bruta=soma(vendas, "total"),
        taxas=soma(Pagamento.objects.filter(venda__in=vendas), "taxa_valor"),
        cmv=soma(ItemVenda.objects.filter(venda__in=vendas), custo_dos_itens()),
        perdas=_custo_de_movimentos(periodo, TIPOS_PERDA),
        ajustes=_custo_de_movimentos(periodo, TIPOS_AJUSTE),
        despesas=despesas_por_categoria(periodo),
    )


def periodo_do_mes(mes: date) -> Periodo:
    inicio = mes.replace(day=1)
    return Periodo(inicio, inicio.replace(day=calendar.monthrange(inicio.year, inicio.month)[1]))


@dataclass
class MesDRE:
    rotulo: str
    dre: DRE


def evolucao_mensal(ate: date, meses: int = MESES_EVOLUCAO) -> list[MesDRE]:
    """DRE dos últimos `meses` meses, terminando no mês de `ate`.

    Mesmas regras da `dre()`, mas cada linha sai numa consulta só, com uma soma filtrada
    por mês (no SQLite, agrupar por mês converte o fuso linha a linha e fica lento). As
    despesas vêm numa linha só por mês (o gráfico usa só o total).
    """
    primeiro = somar_meses(ate.replace(day=1), -(meses - 1))
    lista = [somar_meses(primeiro, i) for i in range(meses)]
    periodo = Periodo(primeiro, periodo_do_mes(ate).fim)
    vendas = vendas_do_periodo(periodo)
    inicio, fim = periodo.intervalo()
    movimentos = MovimentoEstoque.objects.filter(criado_em__gte=inicio, criado_em__lt=fim)
    custo = custo_dos_itens()
    itens = ItemVenda.objects.filter(venda__in=vendas)
    pagamentos = Pagamento.objects.filter(venda__in=vendas)
    receita = _por_mes(vendas, "finalizada_em", "total", lista)
    taxas = _por_mes(pagamentos, "venda__finalizada_em", "taxa_valor", lista)
    cmv = _por_mes(itens, "venda__finalizada_em", custo, lista)
    perdas = _por_mes(movimentos.filter(tipo__in=TIPOS_PERDA), "criado_em", custo, lista)
    ajustes = _por_mes(movimentos.filter(tipo__in=TIPOS_AJUSTE), "criado_em", custo, lista)
    despesas = _por_mes(despesas_do_periodo(periodo), "vencimento", "valor", lista, datas=True)

    resultado = []
    for mes in lista:
        linhas_despesa = [LinhaDespesa("Despesas", "cinza", "", despesas[mes])]
        resultado.append(
            MesDRE(
                f"{MESES_CURTOS[mes.month - 1]}/{mes:%y}",
                DRE(
                    periodo=periodo_do_mes(mes),
                    receita_bruta=receita[mes],
                    taxas=taxas[mes],
                    cmv=cmv[mes],
                    perdas=ZERO - perdas[mes],
                    ajustes=ZERO - ajustes[mes],
                    despesas=linhas_despesa if despesas[mes] else [],
                ),
            )
        )
    return resultado


def _por_mes(queryset, campo, expressao, meses, *, datas=False) -> dict[date, Decimal]:
    """Uma soma por mês, numa consulta só (os filtros de intervalo usam o índice)."""
    somas = {}
    for indice, mes in enumerate(meses):
        do_mes = periodo_do_mes(mes)
        if datas:
            filtro = Q(**{f"{campo}__gte": do_mes.inicio, f"{campo}__lte": do_mes.fim})
        else:
            inicio, fim = do_mes.intervalo()
            filtro = Q(**{f"{campo}__gte": inicio, f"{campo}__lt": fim})
        somas[f"m{indice}"] = Sum(expressao, filter=filtro)
    totais = queryset.aggregate(**somas)
    return {mes: centavos(totais[f"m{indice}"]) for indice, mes in enumerate(meses)}


@dataclass
class Fechamentos:
    sessoes: list
    quebras: Decimal = ZERO  # faltou dinheiro (soma das diferenças negativas)
    sobras: Decimal = ZERO

    @property
    def saldo(self) -> Decimal:
        return self.sobras - self.quebras


def fechamentos_de_caixa(periodo: Periodo) -> Fechamentos:
    inicio, fim = periodo.intervalo()
    sessoes = list(
        CaixaSessao.objects.filter(
            status=CaixaSessao.Status.FECHADO, fechado_em__gte=inicio, fechado_em__lt=fim
        )
        .select_related("operador")
        .order_by("-fechado_em")
    )
    resumo = Fechamentos(sessoes)
    for sessao in sessoes:
        if sessao.diferenca and sessao.diferenca < 0:
            resumo.quebras -= sessao.diferenca
        elif sessao.diferenca:
            resumo.sobras += sessao.diferenca
    return resumo


@dataclass
class LinhaDRE:
    rotulo: str
    valor: Decimal
    anterior: Decimal | None
    tipo: str  # "total" (=), "deducao" (-) ou "detalhe" (categoria de despesa)
    receita: Decimal = ZERO  # para a % sobre a receita bruta

    @property
    def variacao(self) -> Decimal | None:
        return None if self.anterior is None else variacao(self.valor, self.anterior)

    @property
    def sobre_receita(self) -> Decimal | None:
        return percentual(self.valor, self.receita)


def linhas_dre(atual: DRE, anterior: DRE) -> list[LinhaDRE]:
    """As linhas da DRE na ordem de leitura. Deduções vêm positivas (a tela põe o "-")."""
    despesas_antes = {linha.categoria: linha.valor for linha in anterior.despesas}
    receita = atual.receita_bruta
    linhas = [
        LinhaDRE("Receita bruta", atual.receita_bruta, anterior.receita_bruta, "total", receita),
        LinhaDRE("Taxas de cartão", atual.taxas, anterior.taxas, "deducao", receita),
        LinhaDRE(
            "Receita líquida", atual.receita_liquida, anterior.receita_liquida, "total", receita
        ),
        LinhaDRE("Custo das mercadorias vendidas", atual.cmv, anterior.cmv, "deducao", receita),
        LinhaDRE("Lucro bruto", atual.lucro_bruto, anterior.lucro_bruto, "total", receita),
        LinhaDRE("Perdas e consumo interno", atual.perdas, anterior.perdas, "deducao", receita),
    ]
    if atual.ajustes or anterior.ajustes:
        linhas.append(
            LinhaDRE("Ajustes e inventário", atual.ajustes, anterior.ajustes, "deducao", receita)
        )
    linhas.append(
        LinhaDRE("Despesas", atual.total_despesas, anterior.total_despesas, "deducao", receita)
    )
    linhas += [
        LinhaDRE(li.categoria, li.valor, despesas_antes.get(li.categoria, ZERO), "detalhe", receita)
        for li in atual.despesas
    ]
    linhas.append(LinhaDRE("Resultado", atual.resultado, anterior.resultado, "total", receita))
    return linhas


@dataclass
class RelatorioFinanceiro:
    dre: DRE
    anterior: DRE
    evolucao: list[MesDRE]
    fechamentos: Fechamentos

    @property
    def linhas(self) -> list[LinhaDRE]:
        return linhas_dre(self.dre, self.anterior)

    @property
    def variacoes(self) -> dict[str, Decimal | None]:
        atual, antes = self.dre, self.anterior
        return {
            "receita_liquida": variacao(atual.receita_liquida, antes.receita_liquida),
            "lucro_bruto": variacao(atual.lucro_bruto, antes.lucro_bruto),
            "despesas": variacao(atual.total_despesas, antes.total_despesas),
            "resultado": variacao(atual.resultado, antes.resultado),
        }


def relatorio_financeiro(periodo: Periodo) -> RelatorioFinanceiro:
    return RelatorioFinanceiro(
        dre=dre(periodo),
        anterior=dre(periodo.anterior()),
        evolucao=evolucao_mensal(periodo.fim),
        fechamentos=fechamentos_de_caixa(periodo),
    )
