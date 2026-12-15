"""Relatório de clientes: quem mais compra, quem sumiu e segmentação simples (RFM).

Segmentos (olhando os últimos 180 dias, a partir de hoje):
- Novos: primeira compra há 30 dias ou menos.
- Fiéis: compraram nos últimos 30 dias e têm 4 compras ou mais na janela.
- Em risco: têm 4 compras ou mais na janela, mas não aparecem há mais de 30 dias (os "sumidos").
- Ocasionais: o resto.
"""

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Count, Max, Min, Q, Sum
from django.utils import timezone

from apps.clientes.models import Cliente
from apps.core.periodo import Periodo
from apps.vendas.models import Venda

from .comum import ZERO, centavos, percentual, vendas_do_periodo

JANELA_DIAS = 180
RECENTE_DIAS = 30
COMPRAS_FREQUENTE = 4
TOP = 10


@dataclass
class LinhaCliente:
    cliente_id: int
    nome: str
    apelido: str
    telefone: str
    n_compras: int
    total: Decimal
    ultima: date | None = None
    whatsapp: str = ""

    @property
    def ticket_medio(self) -> Decimal:
        return centavos(self.total / self.n_compras) if self.n_compras else ZERO


SEGMENTOS = [
    ("fieis", "Fiéis", "Compram sempre e voltaram nos últimos 30 dias."),
    ("em_risco", "Em risco", "Compravam com frequência e não aparecem há mais de 30 dias."),
    ("novos", "Novos", "Primeira compra nos últimos 30 dias."),
    ("ocasionais", "Ocasionais", "Compram de vez em quando."),
]


@dataclass
class Segmento:
    chave: str
    nome: str
    descricao: str
    n_clientes: int = 0
    total: Decimal = ZERO
    participacao: Decimal | None = None


@dataclass
class Sumido(LinhaCliente):
    dias_sem_comprar: int = 0


@dataclass
class RelatorioClientes:
    periodo: Periodo
    por_frequencia: list[LinhaCliente]
    por_valor: list[LinhaCliente]
    n_vendas: int
    n_identificadas: int
    valor_identificado: Decimal
    n_clientes_periodo: int
    segmentos: list[Segmento] = field(default_factory=list)
    sumidos: list[Sumido] = field(default_factory=list)

    @property
    def pct_identificadas(self) -> Decimal | None:
        return percentual(self.n_identificadas, self.n_vendas)

    @property
    def tem_segmentos(self) -> bool:
        return any(segmento.n_clientes for segmento in self.segmentos)


def _clientes_do_periodo(periodo: Periodo) -> list[LinhaCliente]:
    linhas = (
        vendas_do_periodo(periodo)
        .filter(cliente__isnull=False)
        .values("cliente_id", "cliente__nome", "cliente__apelido", "cliente__telefone")
        .annotate(n=Count("pk"), total=Sum("total"), ultima=Max("finalizada_em"))
    )
    return [
        LinhaCliente(
            cliente_id=linha["cliente_id"],
            nome=linha["cliente__nome"],
            apelido=linha["cliente__apelido"],
            telefone=linha["cliente__telefone"],
            n_compras=linha["n"],
            total=centavos(linha["total"]),
            ultima=timezone.localtime(linha["ultima"]).date(),
        )
        for linha in linhas
    ]


def segmentar(*, hoje: date | None = None) -> tuple[list[Segmento], list[Sumido]]:
    hoje = hoje or timezone.localdate()
    janela, _ = Periodo(hoje - timedelta(days=JANELA_DIAS - 1), hoje).intervalo()
    recente = hoje - timedelta(days=RECENTE_DIAS)
    finalizadas = Q(vendas__status=Venda.Status.FINALIZADA)
    na_janela = finalizadas & Q(vendas__finalizada_em__gte=janela)
    clientes = (
        Cliente.objects.filter(ativo=True)
        .annotate(
            primeira=Min("vendas__finalizada_em", filter=finalizadas),
            ultima=Max("vendas__finalizada_em", filter=finalizadas),
            n=Count("vendas", filter=na_janela),
            total=Sum("vendas__total", filter=na_janela),
        )
        .filter(n__gt=0)
    )
    segmentos = {chave: Segmento(chave, nome, desc) for chave, nome, desc in SEGMENTOS}
    sumidos = []
    for cliente in clientes:
        primeira = timezone.localtime(cliente.primeira).date()
        ultima = timezone.localtime(cliente.ultima).date()
        if primeira > recente:
            chave = "novos"
        elif cliente.n >= COMPRAS_FREQUENTE:
            chave = "fieis" if ultima > recente else "em_risco"
        else:
            chave = "ocasionais"
        segmento = segmentos[chave]
        segmento.n_clientes += 1
        segmento.total += centavos(cliente.total)
        if chave == "em_risco":
            sumidos.append(
                Sumido(
                    cliente_id=cliente.pk,
                    nome=cliente.nome,
                    apelido=cliente.apelido,
                    telefone=cliente.telefone,
                    n_compras=cliente.n,
                    total=centavos(cliente.total),
                    ultima=ultima,
                    whatsapp=cliente.link_whatsapp,
                    dias_sem_comprar=(hoje - ultima).days,
                )
            )
    total = sum((seg.total for seg in segmentos.values()), ZERO)
    for segmento in segmentos.values():
        segmento.participacao = percentual(segmento.total, total)
    sumidos.sort(key=lambda item: item.total, reverse=True)
    return list(segmentos.values()), sumidos


def relatorio_clientes(periodo: Periodo) -> RelatorioClientes:
    linhas = _clientes_do_periodo(periodo)
    vendas = vendas_do_periodo(periodo).aggregate(
        n=Count("pk"),
        n_cliente=Count("pk", filter=Q(cliente__isnull=False)),
        valor_cliente=Sum("total", filter=Q(cliente__isnull=False)),
    )
    segmentos, sumidos = segmentar()
    return RelatorioClientes(
        periodo=periodo,
        por_frequencia=sorted(linhas, key=lambda li: (-li.n_compras, -li.total))[:TOP],
        por_valor=sorted(linhas, key=lambda li: (-li.total, -li.n_compras))[:TOP],
        n_vendas=vendas["n"],
        n_identificadas=vendas["n_cliente"],
        valor_identificado=centavos(vendas["valor_cliente"]),
        n_clientes_periodo=len(linhas),
        segmentos=segmentos,
        sumidos=sumidos,
    )
