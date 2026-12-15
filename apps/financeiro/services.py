"""Regras do financeiro: taxa de cartão, simulador, sessão de caixa, despesas e fluxo.

Esperado em dinheiro (CLAUDE.md §5) = abertura + vendas em dinheiro - troco + suprimentos
- sangrias - despesas pela gaveta - devoluções de vendas canceladas + estornos de despesas
canceladas.
"""

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db import IntegrityError, transaction
from django.db.models import Count, Q, Sum, TextChoices
from django.utils import timezone

from apps.core.models import Configuracao
from apps.core.periodo import somar_meses

from .models import (
    SAIDAS_CAIXA,
    CaixaSessao,
    CategoriaDespesa,
    ConferenciaForma,
    Despesa,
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
    sessao: CaixaSessao, tipo: str, valor, *, usuario, descricao: str = ""
) -> MovimentoCaixa:
    """Suprimento, sangria, despesa pela gaveta ou devolução. Sempre em dinheiro."""
    valor = _centavos(valor or 0)
    if valor <= 0:
        raise ErroCaixa("Informe um valor maior que zero.")
    descricao = (descricao or "").strip()
    if tipo == Tipo.DESPESA and not descricao:
        raise ErroCaixa("Diga com o que foi a despesa.")
    if tipo not in Tipo.values:
        raise ErroCaixa("Tipo de movimento inválido.")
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
    esperado: Decimal = ZERO


@dataclass
class ResumoCaixa:
    sessao: CaixaSessao
    abertura: Decimal
    suprimentos: Decimal
    sangrias: Decimal
    despesas: Decimal
    devolucoes: Decimal = ZERO
    estornos: Decimal = ZERO  # despesas canceladas cujo dinheiro voltou para a gaveta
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
    """Formas que entram na conferência do fechamento."""
    return FormaPagamento.objects.filter(ativa=True)


def resumo_caixa(sessao: CaixaSessao) -> ResumoCaixa:
    movimentos = sessao.movimentos.values("tipo").annotate(total=Sum("valor"))
    por_tipo = {linha["tipo"]: linha["total"] for linha in movimentos}

    resumo = ResumoCaixa(
        sessao=sessao,
        abertura=sessao.valor_abertura,
        suprimentos=por_tipo.get(Tipo.SUPRIMENTO, ZERO),
        sangrias=por_tipo.get(Tipo.SANGRIA, ZERO),
        despesas=por_tipo.get(Tipo.DESPESA, ZERO),
        devolucoes=por_tipo.get(Tipo.DEVOLUCAO, ZERO),
        estornos=por_tipo.get(Tipo.ESTORNO_DESPESA, ZERO),
    )
    vendas = vendas_por_forma(sessao)
    formas = list(formas_conferidas())
    dinheiro = forma_dinheiro()
    if dinheiro not in formas:
        formas.insert(0, dinheiro)
    # Forma desativada depois de usada na sessão continua na conferência.
    formas += list(FormaPagamento.objects.filter(pk__in=set(vendas) - {f.pk for f in formas}))
    for forma in formas:
        recebido, troco = vendas.get(forma.pk, (ZERO, ZERO))
        linha = LinhaForma(forma, recebido, troco)
        linha.esperado = recebido - troco
        if forma.entra_no_caixa_fisico:
            linha.esperado += (
                resumo.abertura
                + resumo.suprimentos
                - resumo.sangrias
                - resumo.despesas
                - resumo.devolucoes
                + resumo.estornos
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


# --------------------------------------------------------------------------------------
# Despesas
# --------------------------------------------------------------------------------------

CATEGORIA_OUTROS = "Outros"
CATEGORIA_FORNECEDORES = "Fornecedores"
Situacao = Despesa.Situacao


def categoria_por_nome(nome: str) -> CategoriaDespesa:
    """Categoria-padrão ("Outros", "Fornecedores"). Recria se alguém a tiver renomeado."""
    categoria, _ = CategoriaDespesa.objects.get_or_create(nome=nome)
    return categoria


def despesas_abertas():
    return Despesa.objects.filter(pago_em__isnull=True, cancelada_em__isnull=True)


def filtrar_situacao(despesas, situacao: str, *, hoje: date | None = None):
    """Filtro de banco equivalente a Despesa.situacao."""
    hoje = hoje or timezone.localdate()
    abertas = Q(pago_em__isnull=True, cancelada_em__isnull=True)
    match situacao:
        case Situacao.A_VENCER:
            return despesas.filter(abertas, vencimento__gte=hoje)
        case Situacao.VENCIDA:
            return despesas.filter(abertas, vencimento__lt=hoje)
        case Situacao.PAGA:
            return despesas.filter(pago_em__isnull=False, cancelada_em__isnull=True)
        case Situacao.CANCELADA:
            return despesas.filter(cancelada_em__isnull=False)
    return despesas


def contas_para_hoje() -> int:
    """Badge do menu Financeiro: contas vencidas ou que vencem hoje."""
    return despesas_abertas().filter(vencimento__lte=timezone.localdate()).count()


def _travar_despesa(despesa: Despesa) -> Despesa:
    despesa = Despesa.objects.select_for_update().get(pk=despesa.pk)
    if despesa.cancelada:
        raise ErroCaixa("Esta despesa foi cancelada.")
    return despesa


def pagar_despesa(
    despesa: Despesa,
    *,
    usuario,
    origem: str,
    pago_em: date | None = None,
    forma: FormaPagamento | None = None,
) -> Despesa:
    """Pela gaveta: sai do caixa aberto de quem paga (movimento DESPESA), com a data de hoje.
    Por fora (conta, Pix do celular...): só registra a data e, se quiser, a forma."""
    hoje = timezone.localdate()
    with transaction.atomic():
        despesa = _travar_despesa(despesa)
        if despesa.paga:
            raise ErroCaixa("Esta despesa já está paga.")
        if origem == Despesa.Origem.CAIXA:
            sessao = caixa_aberto_de(usuario)
            if sessao is None:
                raise ErroCaixa("Para pagar com dinheiro da gaveta, abra o seu caixa primeiro.")
            despesa.movimento_caixa = registrar_movimento_caixa(
                sessao, Tipo.DESPESA, despesa.valor, usuario=usuario, descricao=despesa.descricao
            )
            despesa.pago_em = hoje
            despesa.forma = forma_dinheiro()
        elif origem == Despesa.Origem.CONTA:
            pago_em = pago_em or hoje
            if pago_em > hoje:
                raise ErroCaixa("A data do pagamento não pode ser no futuro.")
            despesa.pago_em = pago_em
            despesa.forma = forma
        else:
            raise ErroCaixa("Diga de onde saiu o dinheiro.")
        despesa.origem = origem
        despesa.pago_por = usuario
        despesa.save()
    return despesa


def despesa_pela_gaveta(
    sessao: CaixaSessao,
    valor,
    *,
    usuario,
    descricao: str,
    categoria: CategoriaDespesa | None = None,
) -> Despesa:
    """Botão "Despesa" do caixa e do PDV (F6): a conta já nasce paga pela gaveta."""
    hoje = timezone.localdate()
    with transaction.atomic():
        movimento = registrar_movimento_caixa(
            sessao, Tipo.DESPESA, valor, usuario=usuario, descricao=descricao
        )
        return Despesa.objects.create(
            descricao=movimento.descricao[:120],
            categoria=categoria or categoria_por_nome(CATEGORIA_OUTROS),
            valor=movimento.valor,
            vencimento=hoje,
            pago_em=hoje,
            pago_por=usuario,
            origem=Despesa.Origem.CAIXA,
            forma=movimento.forma,
            movimento_caixa=movimento,
            criado_por=usuario,
        )


def cancelar_despesa(despesa: Despesa, *, usuario, motivo: str) -> Despesa:
    """Nada se apaga. Se o dinheiro saiu da gaveta, ele volta (ESTORNO_DESPESA): para o
    mesmo caixa, se ainda estiver aberto, ou para o caixa aberto de quem cancela."""
    motivo = (motivo or "").strip()
    if not motivo:
        raise ErroCaixa("Diga o motivo do cancelamento.")
    with transaction.atomic():
        despesa = _travar_despesa(despesa)
        if despesa.paga and despesa.origem == Despesa.Origem.CAIXA:
            sessao = despesa.movimento_caixa.sessao
            if not sessao.aberto:
                sessao = caixa_aberto_de(usuario)
                if sessao is None:
                    raise ErroCaixa(
                        "O dinheiro desta despesa saiu de um caixa já fechado. Abra o seu "
                        "caixa para devolvê-lo à gaveta e cancele de novo."
                    )
            despesa.estorno_caixa = registrar_movimento_caixa(
                sessao,
                Tipo.ESTORNO_DESPESA,
                despesa.valor,
                usuario=usuario,
                descricao=f"Estorno: {despesa.descricao}"[:200],
            )
        despesa.cancelada_em = timezone.now()
        despesa.cancelada_por = usuario
        despesa.motivo_cancelamento = motivo[:200]
        despesa.recorrencia = Despesa.Recorrencia.NENHUMA  # modelo cancelado para de repetir
        despesa.save()
    return despesa


def parar_recorrencia(despesa: Despesa) -> Despesa:
    """As contas já geradas ficam; os próximos meses não são mais criados."""
    modelo = despesa.recorrencia_origem or despesa
    modelo.recorrencia = Despesa.Recorrencia.NENHUMA
    modelo.save(update_fields=["recorrencia", "atualizado_em"])
    return modelo


def gerar_recorrentes(*, ate: date | None = None) -> int:
    """Cria as contas mensais das despesas recorrentes até o mês de `ate` (padrão: daqui a
    31 dias, para as contas do mês seguinte já aparecerem). Não duplica: um mês que já tem
    a conta (mesmo cancelada ou com o vencimento mudado) fica como está."""
    ate = ate or timezone.localdate() + timedelta(days=31)
    limite = (ate.year, ate.month)
    criadas = 0
    modelos = Despesa.objects.filter(
        recorrencia=Despesa.Recorrencia.MENSAL,
        recorrencia_origem__isnull=True,
        cancelada_em__isnull=True,
    )
    for modelo in modelos:
        meses = {(v.year, v.month) for v in modelo.repeticoes.values_list("vencimento", flat=True)}
        n = 0
        while True:
            n += 1
            vencimento = somar_meses(modelo.vencimento, n)
            mes = (vencimento.year, vencimento.month)
            if mes > limite:
                break
            if mes in meses:
                continue
            try:
                with transaction.atomic():
                    Despesa.objects.create(
                        descricao=modelo.descricao,
                        categoria=modelo.categoria,
                        valor=modelo.valor,
                        vencimento=vencimento,
                        fornecedor=modelo.fornecedor,
                        observacao=modelo.observacao,
                        recorrencia_origem=modelo,
                        criado_por=modelo.criado_por,
                    )
            except IntegrityError:  # outra requisição criou ao mesmo tempo
                continue
            criadas += 1
    return criadas


class ModoContaEntrada(TextChoices):
    PAGA = "paga", "Já paga"
    A_PAGAR = "a_pagar", "A pagar"
    NAO = "nao", "Não lançar"


def lancar_conta_da_entrada(
    entrada, *, usuario, modo: str, vencimento: date | None = None
) -> Despesa | None:
    """Ao confirmar a entrada de mercadoria: a compra vira despesa (categoria Fornecedores).
    "Já paga" usa a data da entrada e conta como paga por fora do caixa."""
    if modo == ModoContaEntrada.NAO or entrada.valor_total <= 0:
        return None
    if modo not in (ModoContaEntrada.PAGA, ModoContaEntrada.A_PAGAR):
        raise ErroCaixa("Escolha como lançar a conta do fornecedor.")
    descricao = "Compra de mercadoria"
    if entrada.fornecedor_id:
        descricao += f" · {entrada.fornecedor.nome}"
    if entrada.numero_nota:
        descricao += f" · nota {entrada.numero_nota}"
    despesa = Despesa(
        descricao=descricao[:120],
        categoria=categoria_por_nome(CATEGORIA_FORNECEDORES),
        valor=entrada.valor_total,
        fornecedor=entrada.fornecedor,
        entrada=entrada,
        criado_por=usuario,
    )
    if modo == ModoContaEntrada.PAGA:
        despesa.vencimento = despesa.pago_em = entrada.data
        despesa.origem = Despesa.Origem.CONTA
        despesa.pago_por = usuario
    else:
        if vencimento is None:
            raise ErroCaixa("Informe o vencimento da conta do fornecedor.")
        despesa.vencimento = vencimento
    despesa.save()
    return despesa


def cancelar_contas_da_entrada(entrada, *, usuario) -> int:
    """Entrada cancelada: a conta ainda não paga é cancelada junto. Devolve quantas contas
    já pagas continuam lançadas (o dinheiro pode ter voltado ou não: decide o admin)."""
    for despesa in despesas_abertas().filter(entrada=entrada):
        cancelar_despesa(despesa, usuario=usuario, motivo="Entrada de mercadoria cancelada")
    return Despesa.objects.filter(entrada=entrada, pago_em__isnull=False, cancelada_em=None).count()


# --------------------------------------------------------------------------------------
# Fluxo de caixa
# --------------------------------------------------------------------------------------

MESES_CURTOS = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]
AGRUPAMENTOS = ("dia", "semana", "mes")


@dataclass
class LinhaFluxo:
    inicio: date
    fim: date
    rotulo: str
    entradas: Decimal = ZERO  # líquido das vendas (já sem a taxa do cartão)
    taxas: Decimal = ZERO
    saidas: Decimal = ZERO  # despesas pagas
    entradas_previstas: Decimal = ZERO  # cartão com prazo (hoje o cartão cai na hora)
    saidas_previstas: Decimal = ZERO  # contas a pagar que ainda não venceram
    acumulado: Decimal = ZERO

    @property
    def saldo(self) -> Decimal:
        return self.entradas - self.saidas

    @property
    def futuro(self) -> bool:
        return self.inicio > timezone.localdate()


@dataclass
class Fluxo:
    inicio: date
    fim: date
    agrupamento: str
    linhas: list[LinhaFluxo]
    vencidas_em_aberto: Decimal = ZERO
    n_vencidas: int = 0

    def _soma(self, campo) -> Decimal:
        return sum((getattr(linha, campo) for linha in self.linhas), ZERO)

    @property
    def entradas(self) -> Decimal:
        return self._soma("entradas")

    @property
    def taxas(self) -> Decimal:
        return self._soma("taxas")

    @property
    def bruto(self) -> Decimal:
        return self.entradas + self.taxas

    @property
    def saidas(self) -> Decimal:
        return self._soma("saidas")

    @property
    def saldo(self) -> Decimal:
        return self.entradas - self.saidas

    @property
    def saidas_previstas(self) -> Decimal:
        return self._soma("saidas_previstas")

    @property
    def entradas_previstas(self) -> Decimal:
        return self._soma("entradas_previstas")

    @property
    def saldo_previsto(self) -> Decimal:
        """Saldo do período se as contas que faltam forem pagas (e o previsto entrar)."""
        return self.saldo + self.entradas_previstas - self.saidas_previstas


def _faixas(inicio: date, fim: date, agrupamento: str) -> list[tuple[date, date, str]]:
    faixas = []
    atual = inicio
    while atual <= fim:
        if agrupamento == "mes":
            proximo = somar_meses(atual.replace(day=1), 1)
            rotulo = f"{MESES_CURTOS[atual.month - 1]}/{atual:%y}"
        elif agrupamento == "semana":
            proximo = atual + timedelta(days=7 - atual.weekday())
            rotulo = f"{atual:%d/%m} a {min(proximo - timedelta(days=1), fim):%d/%m}"
        else:
            proximo = atual + timedelta(days=1)
            rotulo = f"{atual:%d/%m}"
        faixas.append((atual, min(proximo - timedelta(days=1), fim), rotulo))
        atual = proximo
    return faixas


def fluxo_de_caixa(
    inicio: date, fim: date, *, agrupamento: str = "dia", hoje: date | None = None
) -> Fluxo:
    """Entradas x saídas do período, realizado + previsto.

    Entradas: o líquido das vendas finalizadas (valor - troco - taxa) no dia em que o
    dinheiro cai (previsão do pagamento; hoje o cartão cai na hora). Saídas: despesas pagas,
    no dia do pagamento. Previsto: contas a pagar que vencem de hoje em diante. Suprimento
    e sangria não entram: são dinheiro mudando de lugar, não entrando ou saindo da loja.
    """
    from apps.vendas.models import Pagamento, Venda  # vendas depende do financeiro

    hoje = hoje or timezone.localdate()
    if agrupamento not in AGRUPAMENTOS:
        agrupamento = "dia"
    linhas = [LinhaFluxo(a, b, r) for a, b, r in _faixas(inicio, fim, agrupamento)]

    def linha_de(dia: date) -> LinhaFluxo | None:
        for linha in linhas:
            if linha.inicio <= dia <= linha.fim:
                return linha
        return None

    recebimentos = (
        Pagamento.objects.filter(
            venda__status=Venda.Status.FINALIZADA,
            previsao_recebimento__gte=inicio,
            previsao_recebimento__lte=fim,
        )
        .values("previsao_recebimento")
        .annotate(liquido=Sum("valor_liquido"), taxa=Sum("taxa_valor"))
    )
    for item in recebimentos:
        linha = linha_de(item["previsao_recebimento"])
        if item["previsao_recebimento"] > hoje:
            linha.entradas_previstas += item["liquido"]
        else:
            linha.entradas += item["liquido"]
            linha.taxas += item["taxa"]

    pagas = (
        Despesa.objects.filter(cancelada_em__isnull=True, pago_em__gte=inicio, pago_em__lte=fim)
        .values("pago_em")
        .annotate(total=Sum("valor"))
    )
    for item in pagas:
        linha_de(item["pago_em"]).saidas += item["total"]

    a_pagar = (
        despesas_abertas()
        .filter(vencimento__gte=max(inicio, hoje), vencimento__lte=fim)
        .values("vencimento")
        .annotate(total=Sum("valor"))
    )
    for item in a_pagar:
        linha_de(item["vencimento"]).saidas_previstas += item["total"]

    acumulado = ZERO
    for linha in linhas:
        acumulado += linha.saldo
        linha.acumulado = acumulado

    vencidas = (
        despesas_abertas().filter(vencimento__lt=hoje).aggregate(total=Sum("valor"), n=Count("pk"))
    )
    return Fluxo(
        inicio,
        fim,
        agrupamento,
        linhas,
        vencidas_em_aberto=vencidas["total"] or ZERO,
        n_vencidas=vencidas["n"],
    )
