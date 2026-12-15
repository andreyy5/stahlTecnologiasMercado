"""Peças comuns dos relatórios: arredondamento, variação, conjunto de vendas e séries."""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db.models import Count, DecimalField, ExpressionWrapper, F, Sum
from django.db.models.functions import TruncDate, TruncMonth
from django.utils import timezone

from apps.core.periodo import Periodo, somar_meses
from apps.vendas.models import Venda

ZERO = Decimal("0")
CENTAVO = Decimal("0.01")
DECIMO = Decimal("0.1")
MESES_CURTOS = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]
DIAS_SEMANA = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"]
# Acima disso a série passa de diária para mensal (um gráfico com 300 barras não se lê).
DIAS_MAX_SERIE_DIARIA = 62


def centavos(valor) -> Decimal:
    return Decimal(valor or 0).quantize(CENTAVO, rounding=ROUND_HALF_UP)


def percentual(parte, todo) -> Decimal | None:
    """parte / todo em %, com uma casa. None quando não há base (todo zero)."""
    if not todo:
        return None
    return (Decimal(parte or 0) * 100 / Decimal(todo)).quantize(DECIMO, rounding=ROUND_HALF_UP)


def variacao(atual, anterior) -> Decimal | None:
    """Variação % do período anterior para o atual. None sem base de comparação."""
    if not anterior:
        return None
    return ((Decimal(atual or 0) - Decimal(anterior)) * 100 / abs(Decimal(anterior))).quantize(
        DECIMO, rounding=ROUND_HALF_UP
    )


def custo_dos_itens():
    """Expressão custo unitário x quantidade (ItemVenda e MovimentoEstoque)."""
    return ExpressionWrapper(
        F("custo_unitario") * F("quantidade"),
        output_field=DecimalField(max_digits=24, decimal_places=7),
    )


def vendas_do_periodo(periodo: Periodo):
    """Vendas finalizadas no período. Venda cancelada fica de fora de todos os números."""
    inicio, fim = periodo.intervalo()
    return Venda.objects.filter(
        status=Venda.Status.FINALIZADA, finalizada_em__gte=inicio, finalizada_em__lt=fim
    )


def soma(queryset, expressao) -> Decimal:
    return centavos(queryset.aggregate(total=Sum(expressao))["total"])


def como_data(valor) -> date:
    """TruncMonth devolve datetime (no fuso local); TruncDate, date."""
    if isinstance(valor, datetime):
        return timezone.localtime(valor).date() if timezone.is_aware(valor) else valor.date()
    return valor


@dataclass
class PontoSerie:
    inicio: date
    rotulo: str
    valor: Decimal = ZERO
    quantidade: int = 0


def serie_de_vendas(periodo: Periodo) -> list[PontoSerie]:
    """Faturamento e número de vendas por dia (ou por mês, em períodos longos)."""
    mensal = periodo.dias > DIAS_MAX_SERIE_DIARIA
    trunc = TruncMonth if mensal else TruncDate
    linhas = (
        vendas_do_periodo(periodo)
        .annotate(faixa=trunc("finalizada_em"))
        .values("faixa")
        .annotate(valor=Sum("total"), n=Count("pk"))
    )
    por_faixa = {como_data(linha["faixa"]): linha for linha in linhas}

    pontos = []
    if mensal:
        atual = periodo.inicio.replace(day=1)
        while atual <= periodo.fim:
            rotulo = f"{MESES_CURTOS[atual.month - 1]}/{atual:%y}"
            pontos.append(PontoSerie(atual, rotulo))
            atual = somar_meses(atual, 1)
    else:
        atual = periodo.inicio
        while atual <= periodo.fim:
            pontos.append(PontoSerie(atual, f"{atual:%d/%m}"))
            atual += timedelta(days=1)
    for ponto in pontos:
        if linha := por_faixa.get(ponto.inicio):
            ponto.valor = centavos(linha["valor"])
            ponto.quantidade = linha["n"]
    return pontos
