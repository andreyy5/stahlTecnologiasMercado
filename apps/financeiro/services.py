"""Regras do financeiro base: taxa de cartão, simulador e sessão de caixa.

Esperado em dinheiro (CLAUDE.md §5) = abertura + vendas em dinheiro - troco + suprimentos
- sangrias - despesas pela gaveta + recebimentos de fiado em dinheiro.
"""

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db import IntegrityError, transaction
from django.db.models import Q, Sum
from django.utils import timezone

from apps.core.models import Configuracao

from .models import (
    SAIDAS_CAIXA,
    CaixaSessao,
    ConferenciaForma,
    FormaPagamento,
    MovimentoCaixa,
    TaxaCartao,
)

ZERO = Decimal("0")
CENTAVO = Decimal("0.01")
Tipo = MovimentoCaixa.Tipo


class ErroCaixa(Exception):
    """Erro de regra do financeiro; a mensagem vai direto para a tela."""


def _centavos(valor) -> Decimal:
    return Decimal(valor).quantize(CENTAVO, ROUND_HALF_UP)


# --------------------------------------------------------------------------------------
# Taxas de cartão
# --------------------------------------------------------------------------------------


def taxa_vigente(
    forma: FormaPagamento,
    *,
    parcelas: int = 1,
    bandeira: str = "",
    maquininha: str = "",
    data: date | None = None,
) -> TaxaCartao | None:
    """A taxa que vale para a venda. Bandeira/maquininha específicas ganham de "Todas";
    entre empatadas, a vigência mais recente."""
    data = data or timezone.localdate()
    candidatas = (
        TaxaCartao.objects.filter(
            forma=forma,
            parcelas_de__lte=parcelas,
            parcelas_ate__gte=parcelas,
            vigencia_inicio__lte=data,
        )
        .filter(Q(vigencia_fim__isnull=True) | Q(vigencia_fim__gte=data))
        .filter(bandeira__in={bandeira or "", ""})
        .filter(maquininha__in={maquininha or "", ""})
    )

    def prioridade(taxa):
        return (taxa.bandeira != "", taxa.maquininha != "", taxa.vigencia_inicio, taxa.pk)

    return max(candidatas, key=prioridade, default=None)


def encerrar_taxa(taxa: TaxaCartao) -> TaxaCartao:
    """Tira a taxa de uso a partir de hoje (o histórico fica)."""
    ontem = timezone.localdate() - timedelta(days=1)
    if taxa.vigencia_fim is None or taxa.vigencia_fim > ontem:
        taxa.vigencia_fim = ontem
        taxa.save(update_fields=["vigencia_fim", "atualizado_em"])
    return taxa


@dataclass
class Simulacao:
    valor: Decimal
    taxa: TaxaCartao | None
    taxa_valor: Decimal
    liquido: Decimal
    recebimento: date

    @property
    def taxa_percentual_efetiva(self) -> Decimal:
        if not self.valor:
            return ZERO
        return (self.taxa_valor / self.valor * 100).quantize(CENTAVO)


def simular(
    valor,
    forma: FormaPagamento,
    *,
    parcelas: int = 1,
    bandeira: str = "",
    maquininha: str = "",
    data: date | None = None,
) -> Simulacao:
    """Quanto entra e quando: "venda de R$ 100 no crédito 3x → você recebe R$ X em DD/MM"."""
    data = data or timezone.localdate()
    valor = _centavos(valor)
    taxa = taxa_vigente(
        forma, parcelas=parcelas, bandeira=bandeira, maquininha=maquininha, data=data
    )
    if taxa is None:
        return Simulacao(valor, None, ZERO, valor, data)
    taxa_valor = _centavos(valor * taxa.percentual / 100 + taxa.tarifa_fixa)
    taxa_valor = min(taxa_valor, valor)
    recebimento = data + timedelta(days=taxa.prazo_recebimento_dias)
    return Simulacao(valor, taxa, taxa_valor, valor - taxa_valor, recebimento)


# --------------------------------------------------------------------------------------
# Sessão de caixa
# --------------------------------------------------------------------------------------


def caixa_aberto_de(usuario) -> CaixaSessao | None:
    """Usado pelo CaixaAbertoRequiredMixin (settings.STAHL_CAIXA_ABERTO) e pelo topo."""
    if not getattr(usuario, "is_authenticated", False):
        return None
    return (
        CaixaSessao.objects.filter(operador=usuario, status=CaixaSessao.Status.ABERTO)
        .select_related("operador")
        .first()
    )


def forma_dinheiro() -> FormaPagamento:
    forma = (
        FormaPagamento.objects.filter(tipo=FormaPagamento.Tipo.DINHEIRO)
        .order_by("-ativa", "ordem", "pk")
        .first()
    )
    if forma is None:
        forma = FormaPagamento.objects.create(
            nome="Dinheiro",
            tipo=FormaPagamento.Tipo.DINHEIRO,
            gera_troco=True,
            entra_no_caixa_fisico=True,
        )
    return forma


def abrir_caixa(usuario, *, valor_abertura) -> CaixaSessao:
    valor = _centavos(valor_abertura or 0)
    if valor < 0:
        raise ErroCaixa("O fundo de troco não pode ser negativo.")
    if caixa_aberto_de(usuario):
        raise ErroCaixa("Você já tem um caixa aberto.")
    try:
        with transaction.atomic():
            return CaixaSessao.objects.create(
                operador=usuario, valor_abertura=valor, criado_por=usuario
            )
    except IntegrityError as erro:  # dois cliques ao mesmo tempo
        raise ErroCaixa("Você já tem um caixa aberto.") from erro


def _travar_aberta(sessao: CaixaSessao) -> CaixaSessao:
    sessao = CaixaSessao.objects.select_for_update().get(pk=sessao.pk)
    if not sessao.aberto:
        raise ErroCaixa("Este caixa já foi fechado.")
    return sessao


def registrar_movimento_caixa(
    sessao: CaixaSessao, tipo: str, valor, *, usuario, descricao: str = "", forma=None
) -> MovimentoCaixa:
    """Suprimento, sangria, despesa pela gaveta ou recebimento de fiado (Fase 5)."""
    valor = _centavos(valor or 0)
    if valor <= 0:
        raise ErroCaixa("Informe um valor maior que zero.")
    descricao = (descricao or "").strip()
    if tipo == Tipo.DESPESA and not descricao:
        raise ErroCaixa("Diga com o que foi a despesa.")
    if tipo not in Tipo.values:
        raise ErroCaixa("Tipo de movimento inválido.")
    if tipo != Tipo.RECEBIMENTO_FIADO or forma is None:
        forma = forma_dinheiro()
    with transaction.atomic():
        sessao = _travar_aberta(sessao)
        if tipo in SAIDAS_CAIXA:
            disponivel = resumo_caixa(sessao).dinheiro_esperado
            if valor > disponivel:
                raise ErroCaixa(
                    "Não há tanto dinheiro na gaveta: confira o valor (ou registre um "
                    "suprimento antes)."
                )
        return MovimentoCaixa.objects.create(
            sessao=sessao,
            tipo=tipo,
            valor=valor,
            descricao=descricao[:200],
            forma=forma,
            criado_por=usuario,
        )


@dataclass
class LinhaForma:
    forma: FormaPagamento
    vendas: Decimal = ZERO
    troco: Decimal = ZERO
    recebimentos: Decimal = ZERO
    esperado: Decimal = ZERO


@dataclass
class ResumoCaixa:
    sessao: CaixaSessao
    abertura: Decimal
    suprimentos: Decimal
    sangrias: Decimal
    despesas: Decimal
    devolucoes: Decimal = ZERO
    linhas: list[LinhaForma] = field(default_factory=list)

    @property
    def dinheiro_esperado(self) -> Decimal:
        return next(
            (linha.esperado for linha in self.linhas if linha.forma.entra_no_caixa_fisico),
            ZERO,
        )

    @property
    def total_esperado(self) -> Decimal:
        return sum((linha.esperado for linha in self.linhas), ZERO)


def vendas_por_forma(sessao: CaixaSessao) -> dict[int, tuple[Decimal, Decimal]]:
    """{forma_id: (valor recebido, troco)} das vendas finalizadas da sessão.

    Venda cancelada sai da conta: enquanto o caixa está aberto, o esperado simplesmente
    diminui (a devolução de caixa já fechado vira um movimento DEVOLUCAO).
    """
    from apps.vendas.models import Pagamento, Venda  # vendas depende do financeiro

    linhas = (
        Pagamento.objects.filter(venda__caixa_sessao=sessao, venda__status=Venda.Status.FINALIZADA)
        .values("forma_id")
        .annotate(valor=Sum("valor"), troco=Sum("troco"))
    )
    return {linha["forma_id"]: (linha["valor"], linha["troco"]) for linha in linhas}


def formas_conferidas():
    """Formas que entram na conferência do fechamento (fiado não é dinheiro em mãos)."""
    return FormaPagamento.objects.filter(ativa=True).exclude(tipo=FormaPagamento.Tipo.FIADO)


def resumo_caixa(sessao: CaixaSessao) -> ResumoCaixa:
    movimentos = sessao.movimentos.values("tipo", "forma_id").annotate(total=Sum("valor"))
    por_tipo: dict[str, Decimal] = {}
    recebimentos: dict[int, Decimal] = {}
    for linha in movimentos:
        por_tipo[linha["tipo"]] = por_tipo.get(linha["tipo"], ZERO) + linha["total"]
        if linha["tipo"] == Tipo.RECEBIMENTO_FIADO:
            recebimentos[linha["forma_id"]] = linha["total"]

    resumo = ResumoCaixa(
        sessao=sessao,
        abertura=sessao.valor_abertura,
        suprimentos=por_tipo.get(Tipo.SUPRIMENTO, ZERO),
        sangrias=por_tipo.get(Tipo.SANGRIA, ZERO),
        despesas=por_tipo.get(Tipo.DESPESA, ZERO),
        devolucoes=por_tipo.get(Tipo.DEVOLUCAO, ZERO),
    )
    vendas = vendas_por_forma(sessao)
    formas = list(formas_conferidas())
    dinheiro = forma_dinheiro()
    if dinheiro not in formas:
        formas.insert(0, dinheiro)
    # Forma desativada depois de usada na sessão continua na conferência.
    usadas = set(vendas) | set(recebimentos)
    formas += list(
        FormaPagamento.objects.filter(pk__in=usadas - {f.pk for f in formas}).exclude(
            tipo=FormaPagamento.Tipo.FIADO
        )
    )
    for forma in formas:
        recebido, troco = vendas.get(forma.pk, (ZERO, ZERO))
        linha = LinhaForma(forma, recebido, troco, recebimentos.get(forma.pk, ZERO))
        linha.esperado = recebido - troco + linha.recebimentos
        if forma.entra_no_caixa_fisico:
            linha.esperado += (
                resumo.abertura
                + resumo.suprimentos
                - resumo.sangrias
                - resumo.despesas
                - resumo.devolucoes
            )
        resumo.linhas.append(linha)
    return resumo


def fechar_caixa(
    sessao: CaixaSessao, *, usuario, informados: dict[int, Decimal], observacao: str = ""
) -> CaixaSessao:
    """Fechamento às cegas: quem fecha informa o que contou, forma por forma.

    Diferença total acima da tolerância da loja exige observação.
    """
    observacao = (observacao or "").strip()
    with transaction.atomic():
        sessao = _travar_aberta(sessao)
        if not (usuario.is_admin or sessao.operador_id == usuario.pk):
            raise ErroCaixa("Só quem abriu o caixa (ou um administrador) pode fechá-lo.")
        resumo = resumo_caixa(sessao)
        linhas = []
        for linha in resumo.linhas:
            informado = _centavos(informados.get(linha.forma.pk) or 0)
            if informado < 0:
                raise ErroCaixa(f"O valor de {linha.forma.nome} não pode ser negativo.")
            linhas.append((linha, informado, informado - linha.esperado))
        diferenca = sum((d for _, _, d in linhas), ZERO)
        tolerancia = Configuracao.carregar().tolerancia_diferenca_caixa
        if abs(diferenca) > tolerancia and not observacao:
            limite = f"{tolerancia:.2f}".replace(".", ",")
            raise ErroCaixa(
                f"A contagem não bateu (diferença acima de R$ {limite}). "
                "Confira de novo ou explique na observação."
            )
        for linha, informado, dif in linhas:
            ConferenciaForma.objects.create(
                sessao=sessao,
                forma=linha.forma,
                esperado=linha.esperado,
                informado=informado,
                diferenca=dif,
            )
        sessao.status = CaixaSessao.Status.FECHADO
        sessao.fechado_em = timezone.now()
        sessao.fechado_por = usuario
        sessao.total_esperado = resumo.total_esperado
        sessao.total_informado = sum((i for _, i, _ in linhas), ZERO)
        sessao.diferenca = diferenca
        sessao.observacao = observacao
        sessao.save()
    return sessao
