"""Relatório de vendas: faturamento, formas de pagamento, horários de pico e operadores."""

from dataclasses import dataclass, field
from decimal import Decimal

from django.db.models import Count, Q, Sum
from django.db.models.functions import ExtractHour, ExtractIsoWeekDay

from apps.core.periodo import Periodo
from apps.vendas.models import ItemVenda, Pagamento, Venda

from .comum import (
    DIAS_SEMANA,
    ZERO,
    PontoSerie,
    centavos,
    percentual,
    serie_de_vendas,
    soma,
    variacao,
    vendas_do_periodo,
)

LIMITE_LISTAS = 50
# Faixa mínima de horas do mapa de calor (abre antes ou fecha depois? a faixa cresce).
HORA_INICIO, HORA_FIM = 7, 20


@dataclass
class ResumoVendas:
    bruto: Decimal = ZERO
    taxas: Decimal = ZERO
    n_vendas: int = 0
    itens: Decimal = ZERO
    descontos: Decimal = ZERO
    n_canceladas: int = 0
    valor_cancelado: Decimal = ZERO

    @property
    def liquido(self) -> Decimal:
        return self.bruto - self.taxas

    @property
    def ticket_medio(self) -> Decimal:
        return centavos(self.bruto / self.n_vendas) if self.n_vendas else ZERO

    @property
    def itens_por_venda(self) -> Decimal:
        return (self.itens / self.n_vendas).quantize(Decimal("0.1")) if self.n_vendas else ZERO


def resumo_vendas(periodo: Periodo) -> ResumoVendas:
    vendas = vendas_do_periodo(periodo)
    totais = vendas.aggregate(bruto=Sum("total"), n=Count("pk"), descontos=Sum("desconto"))
    inicio, fim = periodo.intervalo()
    canceladas = Venda.objects.filter(
        status=Venda.Status.CANCELADA, finalizada_em__gte=inicio, finalizada_em__lt=fim
    ).aggregate(n=Count("pk"), total=Sum("total"))
    return ResumoVendas(
        bruto=centavos(totais["bruto"]),
        taxas=soma(Pagamento.objects.filter(venda__in=vendas), "taxa_valor"),
        n_vendas=totais["n"],
        itens=ItemVenda.objects.filter(venda__in=vendas).aggregate(q=Sum("quantidade"))["q"]
        or ZERO,
        descontos=centavos(totais["descontos"]),
        n_canceladas=canceladas["n"],
        valor_cancelado=centavos(canceladas["total"]),
    )


@dataclass
class LinhaForma:
    nome: str
    tipo: str
    valor: Decimal
    taxas: Decimal
    liquido: Decimal
    n_vendas: int
    participacao: Decimal | None = None


def vendas_por_forma(periodo: Periodo) -> list[LinhaForma]:
    """O que ficou na venda em cada forma (entregue - troco), taxas e líquido."""
    linhas = (
        Pagamento.objects.filter(venda__in=vendas_do_periodo(periodo))
        .values("forma__nome", "forma__tipo")
        .annotate(
            entregue=Sum("valor"),
            troco=Sum("troco"),
            taxas=Sum("taxa_valor"),
            liquido=Sum("valor_liquido"),
            n=Count("venda", distinct=True),
        )
    )
    formas = [
        LinhaForma(
            nome=linha["forma__nome"],
            tipo=linha["forma__tipo"],
            valor=centavos(linha["entregue"] - linha["troco"]),
            taxas=centavos(linha["taxas"]),
            liquido=centavos(linha["liquido"]),
            n_vendas=linha["n"],
        )
        for linha in linhas
    ]
    total = sum((forma.valor for forma in formas), ZERO)
    for forma in formas:
        forma.participacao = percentual(forma.valor, total)
    return sorted(formas, key=lambda forma: forma.valor, reverse=True)


@dataclass
class MapaCalor:
    horas: list[int]
    # Uma linha por dia da semana (seg a dom): número de vendas em cada hora.
    linhas: list[tuple[str, list[int]]]
    maximo: int = 0
    pico: tuple[str, int] | None = None  # (dia, hora) com mais vendas


def mapa_de_calor(periodo: Periodo) -> MapaCalor:
    contagem = (
        vendas_do_periodo(periodo)
        .annotate(dia=ExtractIsoWeekDay("finalizada_em"), hora=ExtractHour("finalizada_em"))
        .values("dia", "hora")
        .annotate(n=Count("pk"))
    )
    por_celula = {(linha["dia"], linha["hora"]): linha["n"] for linha in contagem}
    horas_com_venda = [hora for _dia, hora in por_celula]
    inicio = min([HORA_INICIO, *horas_com_venda])
    fim = max([HORA_FIM, *horas_com_venda])
    horas = list(range(inicio, fim + 1))
    linhas = [
        (DIAS_SEMANA[dia - 1], [por_celula.get((dia, hora), 0) for hora in horas])
        for dia in range(1, 8)
    ]
    mapa = MapaCalor(horas=horas, linhas=linhas)
    if por_celula:
        (dia, hora), mapa.maximo = max(por_celula.items(), key=lambda item: item[1])
        mapa.pico = (DIAS_SEMANA[dia - 1], hora)
    return mapa


@dataclass
class LinhaOperador:
    nome: str
    n_vendas: int
    bruto: Decimal
    descontos: Decimal
    n_canceladas: int = 0

    @property
    def ticket_medio(self) -> Decimal:
        return centavos(self.bruto / self.n_vendas) if self.n_vendas else ZERO


def vendas_por_operador(periodo: Periodo) -> list[LinhaOperador]:
    inicio, fim = periodo.intervalo()
    linhas = (
        Venda.objects.filter(finalizada_em__gte=inicio, finalizada_em__lt=fim)
        .values("operador__first_name", "operador__username")
        .annotate(
            n=Count("pk", filter=Q(status=Venda.Status.FINALIZADA)),
            bruto=Sum("total", filter=Q(status=Venda.Status.FINALIZADA)),
            descontos=Sum("desconto", filter=Q(status=Venda.Status.FINALIZADA)),
            canceladas=Count("pk", filter=Q(status=Venda.Status.CANCELADA)),
        )
        .order_by("-bruto")
    )
    return [
        LinhaOperador(
            nome=linha["operador__first_name"] or linha["operador__username"],
            n_vendas=linha["n"],
            bruto=centavos(linha["bruto"]),
            descontos=centavos(linha["descontos"]),
            n_canceladas=linha["canceladas"],
        )
        for linha in linhas
    ]


@dataclass
class RelatorioVendas:
    periodo: Periodo
    resumo: ResumoVendas
    anterior: ResumoVendas
    serie: list[PontoSerie]
    formas: list[LinhaForma]
    calor: MapaCalor
    operadores: list[LinhaOperador]
    canceladas: list = field(default_factory=list)
    com_desconto: list = field(default_factory=list)

    @property
    def variacoes(self) -> dict[str, Decimal | None]:
        atual, antes = self.resumo, self.anterior
        return {
            "bruto": variacao(atual.bruto, antes.bruto),
            "liquido": variacao(atual.liquido, antes.liquido),
            "n_vendas": variacao(atual.n_vendas, antes.n_vendas),
            "ticket_medio": variacao(atual.ticket_medio, antes.ticket_medio),
            "itens_por_venda": variacao(atual.itens_por_venda, antes.itens_por_venda),
            "taxas": variacao(atual.taxas, antes.taxas),
        }


def relatorio_vendas(periodo: Periodo) -> RelatorioVendas:
    inicio, fim = periodo.intervalo()
    do_periodo = Venda.objects.filter(finalizada_em__gte=inicio, finalizada_em__lt=fim)

    return RelatorioVendas(
        periodo=periodo,
        resumo=resumo_vendas(periodo),
        anterior=resumo_vendas(periodo.anterior()),
        serie=serie_de_vendas(periodo),
        formas=vendas_por_forma(periodo),
        calor=mapa_de_calor(periodo),
        operadores=vendas_por_operador(periodo),
        canceladas=list(
            do_periodo.filter(status=Venda.Status.CANCELADA)
            .select_related("operador", "cancelada_por")
            .order_by("-finalizada_em")[:LIMITE_LISTAS]
        ),
        com_desconto=list(
            do_periodo.filter(status=Venda.Status.FINALIZADA, desconto__gt=0)
            .select_related("operador", "desconto_autorizado_por")
            .order_by("-desconto")[:LIMITE_LISTAS]
        ),
    )
