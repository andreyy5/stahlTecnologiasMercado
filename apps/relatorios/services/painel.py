"""Painel inicial: o "bom dia, como está o negócio".

Reaproveita os cálculos dos relatórios. Duas versões:
- admin: tudo (lucro, margem, previsão, formas de pagamento, contas a pagar);
- operador: o que ajuda no balcão, sem custo, margem, lucro nem dinheiro da loja.

"Hoje" e o status do caixa são sempre ao vivo; o resto fica em cache por alguns minutos
(painel(...) é aberto muitas vezes por dia e esses números mudam devagar).
"""

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.core.cache import cache
from django.db.models import Count, F, Min, Q, Sum
from django.db.models.functions import ExtractIsoWeekDay, TruncDate
from django.urls import reverse
from django.utils import timezone

from apps.catalogo.models import Produto
from apps.core.models import Configuracao
from apps.core.periodo import Periodo
from apps.core.templatetags.ui import moeda
from apps.estoque.models import LoteValidade
from apps.financeiro.models import CaixaSessao, Despesa
from apps.financeiro.services import caixa_aberto_de, despesas_abertas, resumo_caixa
from apps.vendas.models import ItemVenda, Venda

from .clientes import LinhaCliente, _clientes_do_periodo, segmentar
from .comum import DIAS_SEMANA, ZERO, centavos, percentual, variacao, vendas_do_periodo
from .estoque import cobertura
from .financeiro import dre
from .produtos import produtos_parados
from .projecoes import SEMANAS_HISTORICO, PrevisaoMes, previsao_do_mes
from .vendas import LinhaForma, MapaCalor, mapa_de_calor, resumo_vendas, vendas_por_forma

DIAS_MAIS_VENDIDO = 30
DIAS_CLIENTES = 30
SEMANAS_CALOR = 4
DIAS_CONTAS = 7
TOP_PRODUTOS = 5
TOP_CLIENTES = 5
LIMITE_CONTAS = 6
CACHE_SEGUNDOS = 600
# Dica "vende X% mais às sextas": só a partir desta diferença e deste volume.
ALTA_MINIMA_PCT = Decimal("30")
VENDAS_MINIMAS_DIA = Decimal("3")
DIAS_RUPTURA = Decimal("3")
DIAS_SEMANA_EXTENSO = [
    "segunda",
    "terça",
    "quarta",
    "quinta",
    "sexta",
    "sábado",
    "domingo",
]
PLURAL_DIA = ["às segundas", "às terças", "às quartas", "às quintas", "às sextas"]
PLURAL_DIA += ["aos sábados", "aos domingos"]


def _chave_cache(bloco: str, hoje: date, admin: bool) -> str:
    return f"painel:{bloco}:{hoje:%Y%m%d}:{'admin' if admin else 'operador'}"


def _em_cache(bloco: str, hoje: date, admin: bool, calcular):
    return cache.get_or_set(_chave_cache(bloco, hoje, admin), calcular, CACHE_SEGUNDOS)


# ----------------------------------------------------------------------------- hoje


@dataclass
class Hoje:
    faturamento: Decimal
    n_vendas: int
    ticket_medio: Decimal
    meta: Decimal  # meta diária da loja (0 = sem meta)
    # Média do mesmo dia da semana nas últimas semanas: até este horário e o dia inteiro.
    media_ate_agora: Decimal | None = None
    media_dia_inteiro: Decimal | None = None
    semanas_base: int = 0
    dia_semana: str = ""  # "às segundas", "aos sábados"

    @property
    def variacao(self) -> Decimal | None:
        return variacao(self.faturamento, self.media_ate_agora)

    @property
    def meta_pct(self) -> Decimal | None:
        return percentual(self.faturamento, self.meta) if self.meta else None

    @property
    def meta_barra(self) -> int:
        """Largura da barra de progresso (0 a 100)."""
        return min(int(self.meta_pct or 0), 100)

    @property
    def falta_meta(self) -> Decimal:
        return max(self.meta - self.faturamento, ZERO)


def hoje_vs_media(*, agora: datetime | None = None) -> Hoje:
    """Faturamento de hoje x média do mesmo dia da semana (últimas 8 semanas), comparando
    até o mesmo horário: às 10h, compara com o que costuma ter entrado até as 10h."""
    agora = timezone.localtime(agora or timezone.now())
    hoje = agora.date()
    resumo = resumo_vendas(Periodo(hoje, hoje))
    resultado = Hoje(
        faturamento=resumo.bruto,
        n_vendas=resumo.n_vendas,
        ticket_medio=resumo.ticket_medio,
        meta=Configuracao.carregar().meta_diaria_vendas,
        dia_semana=PLURAL_DIA[hoje.weekday()],
    )

    primeira = Venda.objects.filter(status=Venda.Status.FINALIZADA).aggregate(
        p=Min("finalizada_em")
    )["p"]
    if primeira is None:
        return resultado
    primeiro_dia = timezone.localtime(primeira).date()
    datas = [hoje - timedelta(weeks=n) for n in range(1, SEMANAS_HISTORICO + 1)]
    datas = [data for data in datas if data >= primeiro_dia]
    if not datas:
        return resultado

    vendas = Venda.objects.filter(status=Venda.Status.FINALIZADA)
    filtro = Q()
    for data in datas:
        inicio, fim = Periodo(data, data).intervalo()
        filtro |= Q(finalizada_em__gte=inicio, finalizada_em__lt=fim)
    ate_agora = dia_inteiro = ZERO
    hora = agora.time()
    for quando, total in vendas.filter(filtro).values_list("finalizada_em", "total"):
        dia_inteiro += total
        if timezone.localtime(quando).time() <= hora:
            ate_agora += total
    resultado.semanas_base = len(datas)
    resultado.media_ate_agora = centavos(ate_agora / len(datas))
    resultado.media_dia_inteiro = centavos(dia_inteiro / len(datas))
    return resultado


# ---------------------------------------------------------------------------- caixa


@dataclass
class CaixaPainel:
    sessao: CaixaSessao
    n_vendas: int
    dinheiro_esperado: Decimal | None = None  # só para o admin (fechamento às cegas)


def caixas_abertos(usuario) -> list[CaixaPainel]:
    """Admin: todos os caixas abertos. Operador: só o próprio, sem o valor esperado."""
    if usuario.is_admin:
        sessoes = list(
            CaixaSessao.objects.filter(status=CaixaSessao.Status.ABERTO)
            .select_related("operador")
            .order_by("aberto_em")
        )
    else:
        sessao = caixa_aberto_de(usuario)
        sessoes = [sessao] if sessao else []
    contagem = dict(
        Venda.objects.filter(caixa_sessao__in=sessoes, status=Venda.Status.FINALIZADA)
        .values("caixa_sessao")
        .annotate(n=Count("pk"))
        .values_list("caixa_sessao", "n")
    )
    caixas = []
    for sessao in sessoes:
        caixa = CaixaPainel(sessao, contagem.get(sessao.pk, 0))
        if usuario.is_admin:
            caixa.dinheiro_esperado = resumo_caixa(sessao).dinheiro_esperado
        caixas.append(caixa)
    return caixas


# -------------------------------------------------------------------- mais vendidos


@dataclass
class ItemMaisVendido:
    produto_id: int
    nome: str
    unidade: str
    quantidade: Decimal
    faturamento: Decimal | None = None  # None na versão do operador


@dataclass
class MaisVendidos:
    periodo: Periodo
    itens: list[ItemMaisVendido]
    serie: list[Decimal] = field(default_factory=list)  # quantidade/dia do 1º colocado
    variacao: Decimal | None = None  # quantidade do 1º colocado x 30 dias anteriores

    @property
    def destaque(self) -> ItemMaisVendido | None:
        return self.itens[0] if self.itens else None

    @property
    def demais(self) -> list[ItemMaisVendido]:
        return self.itens[1:]


def mais_vendidos(*, hoje: date, admin: bool, n: int = TOP_PRODUTOS) -> MaisVendidos:
    """Produtos mais vendidos (em quantidade) nos últimos 30 dias."""
    periodo = Periodo(hoje - timedelta(days=DIAS_MAIS_VENDIDO - 1), hoje)
    linhas = (
        ItemVenda.objects.filter(venda__in=vendas_do_periodo(periodo), produto__isnull=False)
        .values("produto_id", "produto__nome", "produto__unidade")
        .annotate(qtd=Sum("quantidade"), fat=Sum("total"))
        .order_by("-qtd", "-fat", "produto__nome")[:n]
    )
    itens = [
        ItemMaisVendido(
            produto_id=linha["produto_id"],
            nome=linha["produto__nome"],
            unidade=linha["produto__unidade"],
            quantidade=linha["qtd"],
            faturamento=centavos(linha["fat"]) if admin else None,
        )
        for linha in linhas
    ]
    resultado = MaisVendidos(periodo, itens)
    if not itens:
        return resultado

    destaque = itens[0].produto_id
    por_dia = dict(
        ItemVenda.objects.filter(venda__in=vendas_do_periodo(periodo), produto_id=destaque)
        .annotate(dia=TruncDate("venda__finalizada_em"))
        .values("dia")
        .annotate(qtd=Sum("quantidade"))
        .values_list("dia", "qtd")
    )
    resultado.serie = [
        por_dia.get(periodo.inicio + timedelta(days=i), ZERO) for i in range(periodo.dias)
    ]
    anterior = ItemVenda.objects.filter(
        venda__in=vendas_do_periodo(periodo.anterior()), produto_id=destaque
    ).aggregate(qtd=Sum("quantidade"))["qtd"]
    resultado.variacao = variacao(itens[0].quantidade, anterior)
    return resultado


# ------------------------------------------------------------------------- clientes


def top_clientes(
    *, hoje: date, por: str = "frequencia", n: int = TOP_CLIENTES
) -> list[LinhaCliente]:
    """Clientes dos últimos 30 dias, por número de compras ("frequencia") ou valor."""
    linhas = _clientes_do_periodo(Periodo(hoje - timedelta(days=DIAS_CLIENTES - 1), hoje))
    if por == "valor":
        chave = lambda li: (-li.total, -li.n_compras, li.nome)  # noqa: E731
    else:
        chave = lambda li: (-li.n_compras, -li.total, li.nome)  # noqa: E731
    return sorted(linhas, key=chave)[:n]


# ---------------------------------------------------------------------- lucro do mês


@dataclass
class LucroMes:
    mes: Periodo
    lucro_bruto: Decimal
    margem: Decimal | None
    receita_bruta: Decimal
    variacao: Decimal | None = None  # x os mesmos dias do mês anterior


def lucro_do_mes(*, hoje: date) -> LucroMes:
    periodo = Periodo(hoje.replace(day=1), hoje, "mes")
    atual, anterior = dre(periodo), dre(periodo.anterior())
    return LucroMes(
        mes=periodo,
        lucro_bruto=atual.lucro_bruto,
        margem=atual.margem_bruta,
        receita_bruta=atual.receita_bruta,
        variacao=variacao(atual.lucro_bruto, anterior.lucro_bruto),
    )


# -------------------------------------------------------------------------- alertas


@dataclass
class AlertaPainel:
    chave: str
    texto: str
    url: str
    icone: str
    tom: str  # perigo | aviso


def _plural(n: int, singular: str, plural: str) -> str:
    return f"{n} {singular if n == 1 else plural}"


def alertas_acionaveis(*, hoje: date, admin: bool) -> list[AlertaPainel]:
    """Cada alerta leva à tela que resolve. O operador vê só os de estoque e cai na lista
    de produtos (a tela de alertas do estoque é do admin)."""
    produtos = Produto.objects.ativos()
    negativos = produtos.filter(estoque_atual__lt=0).count()
    abaixo = (
        produtos.filter(estoque_minimo__gt=0, estoque_atual__gte=0)
        .filter(estoque_atual__lte=F("estoque_minimo"))
        .count()
    )
    lista_baixos = reverse("catalogo:produto_lista") + "?filtro=abaixo_minimo"
    estoque = reverse("estoque:inicio")
    alertas = []
    if negativos:
        alertas.append(
            AlertaPainel(
                "negativos",
                _plural(negativos, "produto com estoque negativo", "produtos com estoque negativo"),
                f"{estoque}#negativos" if admin else lista_baixos,
                "circle-alert",
                "perigo",
            )
        )
    if abaixo:
        alertas.append(
            AlertaPainel(
                "abaixo",
                _plural(abaixo, "produto abaixo do mínimo", "produtos abaixo do mínimo"),
                f"{estoque}#abaixo" if admin else lista_baixos,
                "package-minus",
                "aviso",
            )
        )
    if not admin:
        return alertas

    dias_validade = Configuracao.carregar().dias_alerta_validade
    vencendo = (
        LoteValidade.objects.filter(
            produto__ativo=True,
            quantidade_restante__gt=0,
            validade__lte=hoje + timedelta(days=dias_validade),
        )
        .values("produto")
        .distinct()
        .count()
    )
    if vencendo:
        alertas.append(
            AlertaPainel(
                "vencendo",
                _plural(vencendo, "produto vence", "produtos vencem")
                + f" em até {dias_validade} dias",
                f"{estoque}#vencendo",
                "calendar-clock",
                "aviso",
            )
        )
    despesas = reverse("financeiro:despesa_lista")
    abertas = despesas_abertas()
    vencidas = abertas.filter(vencimento__lt=hoje).count()
    if vencidas:
        alertas.append(
            AlertaPainel(
                "contas_vencidas",
                _plural(vencidas, "conta vencida", "contas vencidas"),
                f"{despesas}?situacao=vencida",
                "receipt",
                "perigo",
            )
        )
    proximas = abertas.filter(vencimento__gte=hoje, vencimento__lte=hoje + timedelta(days=1))
    if n := proximas.count():
        alertas.append(
            AlertaPainel(
                "contas_proximas",
                _plural(n, "conta vence", "contas vencem") + " hoje ou amanhã",
                f"{despesas}?situacao=a_vencer&mes={hoje:%Y-%m}",
                "calendar-days",
                "aviso",
            )
        )
    return alertas


# --------------------------------------------------------------------------- contas


@dataclass
class ContasProximas:
    contas: list[Despesa]
    total: Decimal
    n: int
    vencidas: int


def contas_proximos_dias(*, hoje: date, dias: int = DIAS_CONTAS) -> ContasProximas:
    """Contas em aberto que vencem até daqui a `dias` dias (as vencidas entram primeiro)."""
    contas = despesas_abertas().filter(vencimento__lte=hoje + timedelta(days=dias))
    totais = contas.aggregate(total=Sum("valor"), n=Count("pk"))
    return ContasProximas(
        contas=list(
            contas.select_related("categoria").order_by("vencimento", "pk")[:LIMITE_CONTAS]
        ),
        total=centavos(totais["total"]),
        n=totais["n"],
        vencidas=contas.filter(vencimento__lt=hoje).count(),
    )


# ------------------------------------------------------------------------ dica do dia


@dataclass
class Dica:
    chave: str
    texto: str
    url: str = ""
    rotulo_url: str = ""


def _dica_dia_forte(hoje: date) -> Dica | None:
    """Produto que vende bem mais num dia da semana: lembrar de conferir o estoque na
    véspera. Compara a média daquele dia com a média dos outros (últimas 8 semanas)."""
    fim = hoje - timedelta(days=1)
    periodo = Periodo(fim - timedelta(days=7 * SEMANAS_HISTORICO - 1), fim)
    primeira = Venda.objects.filter(status=Venda.Status.FINALIZADA).aggregate(
        p=Min("finalizada_em")
    )["p"]
    if primeira is None:
        return None
    inicio = max(periodo.inicio, timezone.localtime(primeira).date())
    if (fim - inicio).days < 13:  # menos de duas semanas: ainda não dá para dizer
        return None
    ocorrencias = [0] * 7
    data = inicio
    while data <= fim:
        ocorrencias[data.weekday()] += 1
        data += timedelta(days=1)

    linhas = (
        ItemVenda.objects.filter(
            venda__in=vendas_do_periodo(Periodo(inicio, fim)), produto__isnull=False
        )
        .annotate(dia=ExtractIsoWeekDay("venda__finalizada_em"))
        .values("produto_id", "produto__nome", "dia")
        .annotate(qtd=Sum("quantidade"))
    )
    por_produto: dict[int, dict] = {}
    for linha in linhas:
        item = por_produto.setdefault(
            linha["produto_id"], {"nome": linha["produto__nome"], "dias": [ZERO] * 7}
        )
        item["dias"][linha["dia"] - 1] += linha["qtd"]

    melhor = None
    for item in por_produto.values():
        medias = [item["dias"][d] / ocorrencias[d] if ocorrencias[d] else ZERO for d in range(7)]
        dia = max(range(7), key=lambda d: medias[d])
        outros = [medias[d] for d in range(7) if d != dia and ocorrencias[d]]
        if not outros or medias[dia] < VENDAS_MINIMAS_DIA:
            continue
        base = sum(outros, ZERO) / len(outros)
        if not base:
            continue
        alta = (medias[dia] - base) * 100 / base
        if alta >= ALTA_MINIMA_PCT and (melhor is None or alta > melhor[0]):
            melhor = (alta, item["nome"], dia)
    if melhor is None:
        return None
    alta, nome, dia = melhor
    alta = alta.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    indice_vespera = (dia - 1) % 7
    vespera = ("no " if indice_vespera >= 5 else "na ") + DIAS_SEMANA_EXTENSO[indice_vespera]
    return Dica(
        "dia_forte",
        f"{nome} vende {alta}% mais {PLURAL_DIA[dia]}; confira o estoque {vespera}.",
    )


def _dica_ruptura(hoje: date, admin: bool) -> Dica | None:
    curtas = [
        linha
        for linha in cobertura(hoje=hoje)
        if linha.dias is not None and linha.dias <= DIAS_RUPTURA and linha.media_diaria >= 1
    ]
    if not curtas:
        return None
    linha = curtas[0]
    if linha.esgotado:
        texto = f"{linha.produto.nome} acabou e vende cerca de {linha.media_diaria:.0f} por dia."
    else:
        dias = max(int(linha.dias), 1)
        texto = (
            f"{linha.produto.nome} acaba em cerca de {dias} dia{'s' if dias > 1 else ''} "
            "no ritmo atual."
        )
    if admin:
        return Dica(
            "ruptura",
            texto + " Vale incluir na próxima compra.",
            reverse("relatorios:projecoes"),
            "Ver sugestão de compra",
        )
    return Dica("ruptura", texto + " Avise quem faz as compras.")


def _dica_pico(hoje: date) -> Dica | None:
    calor = mapa_de_calor(Periodo(hoje - timedelta(weeks=SEMANAS_CALOR), hoje - timedelta(days=1)))
    if not calor.pico or calor.maximo < 3:
        return None
    dia, hora = calor.pico
    indice = DIAS_SEMANA.index(dia)
    return Dica(
        "pico",
        f"O maior movimento das últimas semanas foi {PLURAL_DIA[indice]}, por volta das {hora}h. "
        "Bom horário para ter mais gente no caixa e as prateleiras cheias.",
    )


def _dica_parados(hoje: date) -> Dica | None:
    parados = produtos_parados(hoje=hoje)
    valor = sum((item.valor_parado for item in parados), ZERO)
    if not parados or valor < 50:
        return None
    return Dica(
        "parados",
        f"Há {moeda(valor)} parados em "
        f"{_plural(len(parados), 'produto', 'produtos')} sem venda há "
        f"{Configuracao.carregar().dias_produto_parado} dias. Uma promoção pode girar esse "
        "estoque.",
        reverse("relatorios:produtos"),
        "Ver produtos parados",
    )


def _dica_clientes(hoje: date) -> Dica | None:
    _segmentos, sumidos = segmentar(hoje=hoje)
    if not sumidos:
        return None
    quem = _plural(
        len(sumidos),
        "cliente que comprava sempre não aparece",
        "clientes que compravam sempre não aparecem",
    )
    return Dica(
        "clientes",
        f"{quem} há mais de 30 dias. Que tal um recado pelo WhatsApp?",
        reverse("relatorios:clientes"),
        "Ver quem sumiu",
    )


def dica_do_dia(*, hoje: date, admin: bool) -> Dica | None:
    """Uma dica por dia, por regra (sem IA). Entre as que se aplicam hoje, a escolha gira
    com a data: a mesma o dia inteiro, outra amanhã."""
    regras = [
        lambda: _dica_dia_forte(hoje),
        lambda: _dica_ruptura(hoje, admin),
        lambda: _dica_pico(hoje),
    ]
    if admin:
        regras += [lambda: _dica_parados(hoje), lambda: _dica_clientes(hoje)]
    dicas = [dica for regra in regras if (dica := regra())]
    if not dicas:
        return None
    return dicas[hoje.toordinal() % len(dicas)]


# --------------------------------------------------------------------------- painel


@dataclass
class Painel:
    hoje: date
    admin: bool
    tem_vendas: bool
    dia: Hoje
    caixas: list[CaixaPainel]
    alertas: list[AlertaPainel]
    mais_vendidos: MaisVendidos | None = None
    top_frequencia: list[LinhaCliente] = field(default_factory=list)
    top_valor: list[LinhaCliente] = field(default_factory=list)
    calor: MapaCalor | None = None
    dica: Dica | None = None
    # Só admin:
    previsao: PrevisaoMes | None = None
    lucro: LucroMes | None = None
    formas: list[LinhaForma] = field(default_factory=list)
    contas: ContasProximas | None = None


def painel(usuario, *, agora: datetime | None = None) -> Painel:
    agora = timezone.localtime(agora or timezone.now())
    hoje = agora.date()
    admin = usuario.is_admin
    tem_vendas = Venda.objects.filter(status=Venda.Status.FINALIZADA).exists()
    resultado = Painel(
        hoje=hoje,
        admin=admin,
        tem_vendas=tem_vendas,
        dia=hoje_vs_media(agora=agora),
        caixas=caixas_abertos(usuario),
        alertas=alertas_acionaveis(hoje=hoje, admin=admin),
    )
    if not tem_vendas:
        return resultado

    def cacheado(bloco, calcular):
        return _em_cache(bloco, hoje, admin, calcular)

    resultado.mais_vendidos = cacheado(
        "mais_vendidos", lambda: mais_vendidos(hoje=hoje, admin=admin)
    )
    resultado.top_frequencia = cacheado(
        "top_frequencia", lambda: top_clientes(hoje=hoje, por="frequencia")
    )
    resultado.calor = cacheado(
        "calor",
        lambda: mapa_de_calor(Periodo(hoje - timedelta(weeks=SEMANAS_CALOR) + timedelta(1), hoje)),
    )
    resultado.dica = cacheado("dica", lambda: dica_do_dia(hoje=hoje, admin=admin))
    if admin:
        mes = Periodo(hoje.replace(day=1), hoje)
        resultado.top_valor = cacheado("top_valor", lambda: top_clientes(hoje=hoje, por="valor"))
        resultado.previsao = cacheado("previsao", lambda: previsao_do_mes(hoje=hoje))
        resultado.lucro = cacheado("lucro", lambda: lucro_do_mes(hoje=hoje))
        resultado.formas = cacheado("formas", lambda: vendas_por_forma(mes))
        resultado.contas = contas_proximos_dias(hoje=hoje)
    return resultado
