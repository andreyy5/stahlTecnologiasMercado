"""Projeções: previsão do mês, ruptura de estoque, sugestão de compra e ponto de equilíbrio.

Tudo por regra simples e explicável (médias do histórico), sem "caixa-preta".
"""

import math
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_CEILING, Decimal

from django.db.models import Min, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone

from apps.core.models import Configuracao
from apps.core.periodo import Periodo
from apps.financeiro.models import CategoriaDespesa
from apps.vendas.models import Venda

from .comum import DIAS_SEMANA, ZERO, centavos, percentual, soma, vendas_do_periodo
from .estoque import Cobertura, cobertura
from .financeiro import despesas_do_periodo, dre, periodo_do_mes

SEMANAS_HISTORICO = 8
SEMANAS_MINIMAS = 2  # menos que isso de histórico: não dá para prever com honestidade
COBERTURA_ALVO = 15  # sugestão de compra: estoque para tantos dias
DIAS_MARGEM = 90  # margem média para o ponto de equilíbrio


def _percentil(valores: list[Decimal], p: float) -> Decimal:
    """Percentil com interpolação linear (p entre 0 e 1)."""
    ordenados = sorted(valores)
    if not ordenados:
        return ZERO
    posicao = (len(ordenados) - 1) * p
    baixo, alto = math.floor(posicao), math.ceil(posicao)
    fracao = Decimal(str(posicao - baixo))
    return ordenados[baixo] + (ordenados[alto] - ordenados[baixo]) * fracao


@dataclass
class DiaPrevisao:
    data: date
    realizado: Decimal | None = None  # só até hoje
    esperado: Decimal = ZERO


@dataclass
class PrevisaoMes:
    mes: Periodo
    hoje: date
    realizado: Decimal
    restante_esperado: Decimal = ZERO
    restante_pessimista: Decimal = ZERO
    restante_otimista: Decimal = ZERO
    semanas_base: int = 0
    meta_diaria: Decimal = ZERO
    dias: list[DiaPrevisao] = field(default_factory=list)
    media_por_dia_semana: list[tuple[str, Decimal]] = field(default_factory=list)

    @property
    def disponivel(self) -> bool:
        return self.semanas_base >= SEMANAS_MINIMAS

    @property
    def esperado(self) -> Decimal:
        return centavos(self.realizado + self.restante_esperado)

    @property
    def pessimista(self) -> Decimal:
        return centavos(self.realizado + self.restante_pessimista)

    @property
    def otimista(self) -> Decimal:
        return centavos(self.realizado + self.restante_otimista)

    @property
    def meta(self) -> Decimal:
        return self.meta_diaria * self.mes.dias

    @property
    def meta_pct(self) -> Decimal | None:
        return percentual(self.esperado, self.meta) if self.meta else None


def previsao_do_mes(*, hoje: date | None = None) -> PrevisaoMes:
    """Realizado até hoje + média dos mesmos dias da semana (últimas 8 semanas) para os
    dias que faltam. Faixa: dias fracos (25%) e fortes (75%) desse mesmo histórico."""
    hoje = hoje or timezone.localdate()
    mes = periodo_do_mes(hoje)
    realizado = soma(vendas_do_periodo(Periodo(mes.inicio, hoje)), "total")
    previsao = PrevisaoMes(mes=mes, hoje=hoje, realizado=realizado)
    previsao.meta_diaria = Configuracao.carregar().meta_diaria_vendas

    primeira = Venda.objects.filter(status=Venda.Status.FINALIZADA).aggregate(
        p=Min("finalizada_em")
    )["p"]
    # Dias antes da primeira venda no sistema não contam como "dia sem venda".
    inicio_hist = max(
        hoje - timedelta(days=7 * SEMANAS_HISTORICO),
        timezone.localtime(primeira).date() if primeira else hoje,
    )
    fim_hist = hoje - timedelta(days=1)
    por_dia = {}
    if inicio_hist <= fim_hist:
        linhas = (
            vendas_do_periodo(Periodo(inicio_hist, fim_hist))
            .annotate(dia=TruncDate("finalizada_em"))
            .values("dia")
            .annotate(total=Sum("total"))
        )
        por_dia = {linha["dia"]: linha["total"] for linha in linhas}
    historico: dict[int, list[Decimal]] = {dia: [] for dia in range(7)}
    data = inicio_hist
    while data <= fim_hist:
        historico[data.weekday()].append(Decimal(por_dia.get(data) or 0))
        data += timedelta(days=1)
    previsao.semanas_base = min(len(valores) for valores in historico.values())
    medias = {
        dia: (sum(valores, ZERO) / len(valores) if valores else ZERO)
        for dia, valores in historico.items()
    }
    previsao.media_por_dia_semana = [(DIAS_SEMANA[dia], centavos(medias[dia])) for dia in range(7)]

    realizado_por_dia = {}
    if mes.inicio <= hoje:
        linhas = (
            vendas_do_periodo(Periodo(mes.inicio, hoje))
            .annotate(dia=TruncDate("finalizada_em"))
            .values("dia")
            .annotate(total=Sum("total"))
        )
        realizado_por_dia = {linha["dia"]: centavos(linha["total"]) for linha in linhas}
    data = mes.inicio
    while data <= mes.fim:
        dia = DiaPrevisao(data)
        if data <= hoje:
            dia.realizado = realizado_por_dia.get(data, ZERO)
        else:
            valores = historico[data.weekday()]
            dia.esperado = centavos(medias[data.weekday()])
            previsao.restante_esperado += dia.esperado
            previsao.restante_pessimista += _percentil(valores, 0.25)
            previsao.restante_otimista += _percentil(valores, 0.75)
        previsao.dias.append(dia)
        data += timedelta(days=1)
    return previsao


@dataclass
class Sugestao:
    cobertura: Cobertura
    quantidade: Decimal

    @property
    def produto(self):
        return self.cobertura.produto


def sugestao_de_compra(
    linhas: list[Cobertura] | None = None, *, dias_alvo: int = COBERTURA_ALVO
) -> list[Sugestao]:
    """Quanto comprar para ter estoque para `dias_alvo` dias (nunca menos que o mínimo).
    Quantidade arredondada para cima, em unidades inteiras."""
    linhas = cobertura() if linhas is None else linhas
    sugestoes = []
    for linha in linhas:
        produto = linha.produto
        alvo = max(linha.media_diaria * dias_alvo, produto.estoque_minimo)
        falta = alvo - produto.estoque_atual
        if linha.dias is not None and linha.dias >= dias_alvo and falta <= 0:
            continue
        quantidade = falta.quantize(Decimal("1"), rounding=ROUND_CEILING)
        if quantidade > 0:
            sugestoes.append(Sugestao(linha, quantidade))
    return sugestoes


def texto_whatsapp(sugestoes: list[Sugestao], *, hoje: date | None = None) -> str:
    hoje = hoje or timezone.localdate()
    linhas = [f"*Lista de compras · {hoje:%d/%m/%Y}*", ""]
    for item in sugestoes:
        quantidade = format(item.quantidade.normalize(), "f")
        linhas.append(f"• {item.produto.nome}: {quantidade} {item.produto.unidade}")
    return "\n".join(linhas)


@dataclass
class PontoEquilibrio:
    mes: Periodo
    despesas_fixas: Decimal
    margem: Decimal | None  # margem de contribuição média (% da receita bruta)
    vendido: Decimal

    @property
    def valor(self) -> Decimal | None:
        """Quanto vender no mês para pagar as despesas fixas."""
        if not self.margem or self.margem <= 0:
            return None
        return centavos(self.despesas_fixas * 100 / self.margem)

    @property
    def falta(self) -> Decimal | None:
        return None if self.valor is None else max(self.valor - self.vendido, ZERO)

    @property
    def atingido_pct(self) -> Decimal | None:
        return percentual(self.vendido, self.valor) if self.valor else None


def ponto_de_equilibrio(*, hoje: date | None = None) -> PontoEquilibrio:
    """Despesas fixas do mês ÷ margem de contribuição média dos últimos 90 dias (receita
    líquida - CMV, sobre a receita bruta)."""
    hoje = hoje or timezone.localdate()
    mes = periodo_do_mes(hoje)
    base = dre(Periodo(hoje - timedelta(days=DIAS_MARGEM - 1), hoje))
    fixas = soma(
        despesas_do_periodo(mes).filter(categoria__tipo=CategoriaDespesa.Tipo.FIXA), "valor"
    )
    return PontoEquilibrio(
        mes=mes,
        despesas_fixas=fixas,
        margem=base.margem_bruta,
        vendido=soma(vendas_do_periodo(Periodo(mes.inicio, hoje)), "total"),
    )


@dataclass
class RelatorioProjecoes:
    previsao: PrevisaoMes
    ruptura: list[Cobertura]
    sugestoes: list[Sugestao]
    equilibrio: PontoEquilibrio
    texto_compra: str
    dias_alvo: int


def relatorio_projecoes(
    *, hoje: date | None = None, dias_alvo: int = COBERTURA_ALVO
) -> RelatorioProjecoes:
    hoje = hoje or timezone.localdate()
    linhas = cobertura(hoje=hoje)
    sugestoes = sugestao_de_compra(linhas, dias_alvo=dias_alvo)
    return RelatorioProjecoes(
        previsao=previsao_do_mes(hoje=hoje),
        ruptura=linhas,
        sugestoes=sugestoes,
        equilibrio=ponto_de_equilibrio(hoje=hoje),
        texto_compra=texto_whatsapp(sugestoes, hoje=hoje),
        dias_alvo=dias_alvo,
    )
