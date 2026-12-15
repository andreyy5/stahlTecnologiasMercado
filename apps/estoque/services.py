"""Regras de estoque.

`registrar_movimento()` é o ÚNICO código que altera `Produto.estoque_atual` e
`Produto.custo_medio`. Todo o resto (entrada, ajuste, inventário e, na Fase 4, a venda)
passa por ele.
"""

from dataclasses import dataclass
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.core.cache import cache
from django.db import transaction
from django.db.models import F, Max, OuterRef, Q, Subquery, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.catalogo.models import Produto
from apps.core.models import Configuracao

from .models import (
    Entrada,
    Inventario,
    ItemEntrada,
    ItemInventario,
    LoteValidade,
    MovimentoEstoque,
)

Tipo = MovimentoEstoque.Tipo
ZERO = Decimal("0")
QTD = Decimal("0.001")
CUSTO = Decimal("0.0001")
CENTAVO = Decimal("0.01")
CHAVE_CACHE_ALERTAS = "estoque:total_alertas"

ENTRAM = {Tipo.ENTRADA_COMPRA, Tipo.ESTORNO_VENDA, Tipo.AJUSTE_POSITIVO}
SAEM = {
    Tipo.ESTORNO_ENTRADA,
    Tipo.SAIDA_VENDA,
    Tipo.AJUSTE_NEGATIVO,
    Tipo.PERDA_AVARIA,
    Tipo.PERDA_VENCIMENTO,
    Tipo.CONSUMO_INTERNO,
    Tipo.DEVOLUCAO_FORNECEDOR,
}
# Tipos que a tela "Saídas e ajustes" oferece (todos exigem motivo).
TIPOS_MANUAIS = [
    Tipo.AJUSTE_POSITIVO,
    Tipo.AJUSTE_NEGATIVO,
    Tipo.PERDA_AVARIA,
    Tipo.PERDA_VENCIMENTO,
    Tipo.CONSUMO_INTERNO,
    Tipo.DEVOLUCAO_FORNECEDOR,
]


class ErroEstoque(Exception):
    """Erro de regra de negócio do estoque; a mensagem vai direto para a tela."""


def formatar_qtd(valor: Decimal) -> str:
    texto = format(Decimal(valor).normalize(), "f")
    return texto.replace(".", ",")


# --------------------------------------------------------------------------------------
# Movimento (fonte da verdade)
# --------------------------------------------------------------------------------------


def registrar_movimento(
    produto: Produto,
    tipo: str,
    quantidade,
    *,
    usuario,
    custo_unitario=None,
    motivo: str = "",
    entrada: Entrada | None = None,
    item_entrada: ItemEntrada | None = None,
    inventario: Inventario | None = None,
    venda=None,
    validade=None,
    lote: str = "",
    permitir_negativo: bool | None = None,
) -> MovimentoEstoque:
    """Grava um movimento e atualiza o saldo e o custo médio do produto.

    `quantidade` tem sinal: + entra, - sai (o sinal precisa combinar com o tipo).
    `permitir_negativo=None` segue a configuração da loja.
    """
    quantidade = Decimal(quantidade).quantize(QTD)
    if quantidade == 0:
        raise ErroEstoque("A quantidade não pode ser zero.")
    if (tipo in ENTRAM and quantidade < 0) or (tipo in SAEM and quantidade > 0):
        raise ErroEstoque("A quantidade não combina com o tipo de movimento.")

    with transaction.atomic():
        atual = Produto.objects.select_for_update().get(pk=produto.pk)
        saldo = atual.estoque_atual + quantidade

        if quantidade < 0 and saldo < 0:
            if permitir_negativo is None:
                permitir_negativo = Configuracao.carregar().permitir_estoque_negativo
            if not permitir_negativo:
                raise ErroEstoque(
                    f"Estoque insuficiente de {atual.nome}: há {formatar_qtd(atual.estoque_atual)} "
                    f"{atual.unidade} e a saída é de {formatar_qtd(-quantidade)}."
                )

        custo_mov, custo_medio = _custos(atual, tipo, quantidade, saldo, custo_unitario)

        Produto.objects.filter(pk=atual.pk).update(
            estoque_atual=saldo, custo_medio=custo_medio, atualizado_em=timezone.now()
        )
        produto.estoque_atual = saldo
        produto.custo_medio = custo_medio

        movimento = MovimentoEstoque.objects.create(
            produto=atual,
            tipo=tipo,
            quantidade=quantidade,
            custo_unitario=custo_mov,
            saldo_apos=saldo,
            custo_medio_apos=custo_medio,
            motivo=(motivo or "").strip()[:200],
            entrada=entrada,
            item_entrada=item_entrada,
            inventario=inventario,
            venda=venda,
            criado_por=usuario,
        )

        if atual.controla_validade:
            if quantidade > 0 and validade:
                LoteValidade.objects.create(
                    produto=atual,
                    validade=validade,
                    lote=lote or "",
                    quantidade_inicial=quantidade,
                    quantidade_restante=quantidade,
                    item_entrada=item_entrada,
                )
            elif quantidade < 0:
                _baixar_lotes(atual, -quantidade, preferir=item_entrada)

    cache.delete(CHAVE_CACHE_ALERTAS)
    return movimento


def _custos(produto, tipo, quantidade, saldo, custo_unitario) -> tuple[Decimal, Decimal]:
    """(custo do movimento, novo custo médio)."""
    custo_medio = produto.custo_medio
    if tipo == Tipo.ENTRADA_COMPRA:
        custo = Decimal(custo_unitario or 0)
        if produto.estoque_atual <= 0:
            custo_medio = custo
        else:
            total = produto.estoque_atual * produto.custo_medio + quantidade * custo
            custo_medio = total / saldo
        return custo.quantize(CUSTO), Decimal(custo_medio).quantize(CUSTO, ROUND_HALF_UP)

    if tipo == Tipo.ESTORNO_ENTRADA:
        # Desfaz a média da compra quando ainda dá para desfazer (sobrou estoque).
        custo = Decimal(custo_unitario or 0)
        if saldo > 0:
            restante = produto.estoque_atual * produto.custo_medio + quantidade * custo
            if restante > 0:
                custo_medio = (restante / saldo).quantize(CUSTO, ROUND_HALF_UP)
        return custo.quantize(CUSTO), custo_medio

    # Demais movimentos saem (ou voltam) pelo custo médio e não mudam a média.
    custo = produto.custo_medio if custo_unitario is None else Decimal(custo_unitario)
    return custo.quantize(CUSTO), custo_medio


def _baixar_lotes(produto, quantidade: Decimal, *, preferir=None) -> None:
    """Baixa dos lotes com validade: primeiro o lote indicado, depois o que vence antes."""
    lotes = LoteValidade.objects.select_for_update().filter(
        produto=produto, quantidade_restante__gt=0
    )
    ordem = list(lotes.filter(item_entrada=preferir)) if preferir is not None else []
    ordem += [lote for lote in lotes.order_by("validade", "pk") if lote not in ordem]
    for lote in ordem:
        if quantidade <= 0:
            break
        baixa = min(lote.quantidade_restante, quantidade)
        lote.quantidade_restante -= baixa
        lote.save(update_fields=["quantidade_restante"])
        quantidade -= baixa


# --------------------------------------------------------------------------------------
# Entrada de mercadorias
# --------------------------------------------------------------------------------------


def _exigir_rascunho(entrada: Entrada) -> None:
    if not entrada.editavel:
        raise ErroEstoque("Esta entrada já foi confirmada ou cancelada e não pode mudar.")


def ultimo_custo(produto: Produto) -> Decimal:
    """Custo da última compra confirmada; se nunca houve, o custo médio."""
    item = (
        ItemEntrada.objects.filter(produto=produto, entrada__status=Entrada.Status.CONFIRMADA)
        .order_by("-entrada__confirmada_em", "-pk")
        .first()
    )
    return item.custo_unitario if item else produto.custo_medio


def adicionar_item(entrada: Entrada, produto: Produto, quantidade=1) -> ItemEntrada:
    """Bipou: soma na linha do produto (se já existir) ou cria uma nova no topo."""
    _exigir_rascunho(entrada)
    quantidade = Decimal(quantidade)
    if quantidade <= 0:
        raise ErroEstoque("A quantidade precisa ser maior que zero.")
    proxima = (entrada.itens.aggregate(m=Max("ordem"))["m"] or 0) + 1
    item = entrada.itens.filter(produto=produto).order_by("-ordem").first()
    if item:
        item.quantidade += quantidade
        item.ordem = proxima
        item.save(update_fields=["quantidade", "ordem"])
    else:
        item = ItemEntrada.objects.create(
            entrada=entrada,
            produto=produto,
            quantidade=quantidade,
            custo_unitario=ultimo_custo(produto),
            ordem=proxima,
        )
    atualizar_total(entrada)
    return item


def atualizar_item(
    item: ItemEntrada, *, quantidade, custo_unitario, validade=None, lote=""
) -> None:
    _exigir_rascunho(item.entrada)
    if quantidade is None or quantidade <= 0:
        raise ErroEstoque("A quantidade precisa ser maior que zero.")
    if custo_unitario is None or custo_unitario < 0:
        raise ErroEstoque("O custo não pode ser negativo.")
    item.quantidade = quantidade
    item.custo_unitario = Decimal(custo_unitario).quantize(CUSTO, ROUND_HALF_UP)
    item.validade = validade
    item.lote = (lote or "").strip()
    item.save()
    atualizar_total(item.entrada)


def remover_item(item: ItemEntrada) -> None:
    """Linha de rascunho pode sair: rascunho ainda não é um registro de estoque."""
    entrada = item.entrada
    _exigir_rascunho(entrada)
    item.delete()
    atualizar_total(entrada)


def atualizar_total(entrada: Entrada) -> None:
    total = sum((item.total for item in entrada.itens.all()), ZERO)
    entrada.valor_total = total.quantize(CENTAVO)
    entrada.save(update_fields=["valor_total", "atualizado_em"])


def confirmar_entrada(entrada: Entrada, *, usuario) -> Entrada:
    with transaction.atomic():
        entrada = Entrada.objects.select_for_update().get(pk=entrada.pk)
        _exigir_rascunho(entrada)
        itens = list(entrada.itens.select_related("produto").order_by("pk"))
        if not itens:
            raise ErroEstoque("A entrada está vazia: bipe ou busque pelo menos um produto.")
        sem_validade = [
            i.produto.nome for i in itens if i.produto.controla_validade and not i.validade
        ]
        if sem_validade:
            raise ErroEstoque("Informe a validade de: " + ", ".join(sem_validade) + ".")
        for item in itens:
            registrar_movimento(
                item.produto,
                Tipo.ENTRADA_COMPRA,
                item.quantidade,
                usuario=usuario,
                custo_unitario=item.custo_unitario,
                entrada=entrada,
                item_entrada=item,
                validade=item.validade,
                lote=item.lote,
            )
        entrada.status = Entrada.Status.CONFIRMADA
        entrada.confirmada_em = timezone.now()
        entrada.confirmada_por = usuario
        entrada.valor_total = sum((i.total for i in itens), ZERO).quantize(CENTAVO)
        entrada.save()
    return entrada


def cancelar_entrada(entrada: Entrada, *, usuario, motivo: str) -> Entrada:
    """Rascunho: só muda a situação. Confirmada: estorna cada item no estoque."""
    motivo = (motivo or "").strip()
    if not motivo:
        raise ErroEstoque("Informe o motivo do cancelamento.")
    with transaction.atomic():
        entrada = Entrada.objects.select_for_update().get(pk=entrada.pk)
        if entrada.status == Entrada.Status.CANCELADA:
            raise ErroEstoque("Esta entrada já está cancelada.")
        if entrada.status == Entrada.Status.CONFIRMADA:
            for item in entrada.itens.select_related("produto").order_by("pk"):
                registrar_movimento(
                    item.produto,
                    Tipo.ESTORNO_ENTRADA,
                    -item.quantidade,
                    usuario=usuario,
                    custo_unitario=item.custo_unitario,
                    motivo=motivo,
                    entrada=entrada,
                    item_entrada=item,
                    permitir_negativo=True,
                )
        entrada.status = Entrada.Status.CANCELADA
        entrada.cancelada_em = timezone.now()
        entrada.cancelada_por = usuario
        entrada.motivo_cancelamento = motivo
        entrada.save()
    return entrada


# --------------------------------------------------------------------------------------
# Saídas e ajustes manuais
# --------------------------------------------------------------------------------------


def registrar_ajuste(
    produto: Produto, tipo: str, quantidade, *, usuario, motivo: str, validade=None
) -> MovimentoEstoque:
    """Ajuste, perda, consumo ou devolução. `quantidade` é sempre positiva."""
    if tipo not in TIPOS_MANUAIS:
        raise ErroEstoque("Tipo de movimento inválido.")
    if not (motivo or "").strip():
        raise ErroEstoque("Informe o motivo.")
    quantidade = Decimal(quantidade)
    if quantidade <= 0:
        raise ErroEstoque("A quantidade precisa ser maior que zero.")
    sinal = 1 if tipo in ENTRAM else -1
    return registrar_movimento(
        produto, tipo, sinal * quantidade, usuario=usuario, motivo=motivo, validade=validade
    )


# --------------------------------------------------------------------------------------
# Inventário
# --------------------------------------------------------------------------------------


def _exigir_aberto(inventario: Inventario) -> None:
    if not inventario.aberto:
        raise ErroEstoque("Este inventário já foi encerrado.")


def contar(inventario: Inventario, produto: Produto, quantidade, *, somar: bool = True):
    """Registra a contagem: bipar soma; digitar a quantidade substitui."""
    _exigir_aberto(inventario)
    if inventario.categoria_id and produto.categoria_id != inventario.categoria_id:
        raise ErroEstoque(f"{produto.nome} não é da categoria {inventario.categoria.nome}.")
    quantidade = Decimal(quantidade)
    if quantidade < 0:
        raise ErroEstoque("A quantidade não pode ser negativa.")
    item, criado = ItemInventario.objects.get_or_create(
        inventario=inventario, produto=produto, defaults={"quantidade_contada": quantidade}
    )
    if not criado:
        item.quantidade_contada = item.quantidade_contada + quantidade if somar else quantidade
        item.save(update_fields=["quantidade_contada", "contado_em"])
    return item


def remover_contagem(item: ItemInventario) -> None:
    _exigir_aberto(item.inventario)
    item.delete()


@dataclass
class LinhaRevisao:
    produto: Produto
    sistema: Decimal
    contado: Decimal | None  # None = não contado

    @property
    def diferenca(self) -> Decimal:
        return (self.contado if self.contado is not None else self.sistema) - self.sistema

    @property
    def impacto(self) -> Decimal:
        return (self.diferenca * self.produto.custo_medio).quantize(CENTAVO)


@dataclass
class RevisaoInventario:
    linhas: list[LinhaRevisao]  # contados
    nao_contados: list[LinhaRevisao]

    def _total(self, linhas) -> Decimal:
        return sum((linha.impacto for linha in linhas), ZERO)

    @property
    def com_diferenca(self) -> list[LinhaRevisao]:
        return [linha for linha in self.linhas if linha.diferenca != 0]

    @property
    def impacto_contados(self) -> Decimal:
        return self._total(self.linhas)

    @property
    def impacto_zerar(self) -> Decimal:
        """Impacto se os não contados com saldo forem zerados."""
        return (
            sum(
                (-(linha.sistema * linha.produto.custo_medio)).quantize(CENTAVO)
                for linha in self.nao_contados_com_saldo
            )
            or ZERO
        )

    @property
    def nao_contados_com_saldo(self) -> list[LinhaRevisao]:
        return [linha for linha in self.nao_contados if linha.sistema != 0]


def revisar_inventario(inventario: Inventario) -> RevisaoInventario:
    """Sistema x contado x diferença x impacto em R$, com o saldo de agora."""
    itens = inventario.itens.select_related("produto").order_by("produto__nome")
    linhas = [LinhaRevisao(i.produto, i.produto.estoque_atual, i.quantidade_contada) for i in itens]
    contados = [i.produto_id for i in itens]
    nao_contados = [
        LinhaRevisao(p, p.estoque_atual, None)
        for p in inventario.produtos_do_escopo().exclude(pk__in=contados).order_by("nome")
    ]
    return RevisaoInventario(linhas, nao_contados)


def confirmar_inventario(
    inventario: Inventario, *, usuario, zerar_nao_contados: bool = False
) -> Inventario:
    with transaction.atomic():
        inventario = Inventario.objects.select_for_update().get(pk=inventario.pk)
        _exigir_aberto(inventario)
        if zerar_nao_contados:
            contados = inventario.itens.values("produto_id")
            for produto in inventario.produtos_do_escopo().exclude(pk__in=contados):
                if produto.estoque_atual != 0:
                    ItemInventario.objects.create(
                        inventario=inventario, produto=produto, quantidade_contada=ZERO
                    )
        itens = list(inventario.itens.select_related("produto"))
        if not itens:
            raise ErroEstoque("Nenhum produto foi contado ainda.")
        # Trava os produtos antes de ler o saldo: a diferença usa o saldo deste instante.
        travados = {
            p.pk: p
            for p in Produto.objects.select_for_update().filter(
                pk__in=[i.produto_id for i in itens]
            )
        }
        for item in itens:
            produto = travados[item.produto_id]
            item.quantidade_sistema = produto.estoque_atual
            item.diferenca = item.quantidade_contada - produto.estoque_atual
            item.save(update_fields=["quantidade_sistema", "diferenca"])
            if item.diferenca != 0:
                registrar_movimento(
                    produto,
                    Tipo.INVENTARIO,
                    item.diferenca,
                    usuario=usuario,
                    motivo=f"Inventário: {inventario}",
                    inventario=inventario,
                    permitir_negativo=True,
                )
        inventario.status = Inventario.Status.CONFIRMADO
        inventario.zerar_nao_contados = zerar_nao_contados
        inventario.confirmado_em = timezone.now()
        inventario.confirmado_por = usuario
        inventario.save()
    return inventario


def cancelar_inventario(inventario: Inventario) -> None:
    _exigir_aberto(inventario)
    inventario.status = Inventario.Status.CANCELADO
    inventario.save(update_fields=["status", "atualizado_em"])


# --------------------------------------------------------------------------------------
# Alertas e conferência
# --------------------------------------------------------------------------------------


@dataclass
class Alertas:
    abaixo_minimo: list
    negativos: list
    vencendo: list  # LoteValidade
    parados: list
    dias_validade: int
    dias_parado: int

    @property
    def total(self) -> int:
        return len(self.abaixo_minimo) + len(self.negativos) + len(self.vencendo)


def _consultas_alertas(hoje=None):
    config = Configuracao.carregar()
    hoje = hoje or timezone.localdate()
    produtos = Produto.objects.ativos().select_related("categoria")
    negativos = produtos.filter(estoque_atual__lt=0)
    abaixo = produtos.filter(estoque_minimo__gt=0, estoque_atual__gte=0).filter(
        estoque_atual__lte=F("estoque_minimo")
    )
    vencendo = LoteValidade.objects.select_related("produto").filter(
        produto__ativo=True,
        quantidade_restante__gt=0,
        validade__lte=hoje + timedelta(days=config.dias_alerta_validade),
    )
    return config, hoje, produtos, negativos, abaixo, vencendo


def alertas(hoje=None) -> Alertas:
    config, hoje, produtos, negativos, abaixo, vencendo = _consultas_alertas(hoje)
    limite = timezone.now() - timedelta(days=config.dias_produto_parado)
    ultima_venda = (
        MovimentoEstoque.objects.filter(produto=OuterRef("pk"), tipo=Tipo.SAIDA_VENDA)
        .order_by("-criado_em")
        .values("criado_em")[:1]
    )
    ultima_entrada = (
        MovimentoEstoque.objects.filter(produto=OuterRef("pk"), quantidade__gt=0)
        .order_by("-criado_em")
        .values("criado_em")[:1]
    )
    parados = (
        produtos.filter(estoque_atual__gt=0)
        .annotate(
            ultimo_giro=Coalesce(Subquery(ultima_venda), Subquery(ultima_entrada), F("criado_em"))
        )
        .filter(ultimo_giro__lt=limite)
        .order_by("ultimo_giro")
    )
    return Alertas(
        abaixo_minimo=list(abaixo.order_by("nome")),
        negativos=list(negativos.order_by("estoque_atual")),
        vencendo=list(vencendo.order_by("validade")),
        parados=list(parados[:100]),
        dias_validade=config.dias_alerta_validade,
        dias_parado=config.dias_produto_parado,
    )


def total_alertas() -> int:
    """Número do badge do menu (abaixo do mínimo + negativos + lotes vencendo), em cache."""

    def contar():
        _config, _hoje, _p, negativos, abaixo, vencendo = _consultas_alertas()
        return negativos.count() + abaixo.count() + vencendo.count()

    return cache.get_or_set(CHAVE_CACHE_ALERTAS, contar, 300)


@dataclass
class Divergencia:
    produto: Produto
    estoque_atual: Decimal
    soma_movimentos: Decimal


def verificar_estoque() -> list[Divergencia]:
    """Produtos cujo `estoque_atual` não bate com a soma dos movimentos."""
    produtos = Produto.objects.annotate(soma=Coalesce(Sum("movimentos__quantidade"), ZERO)).filter(
        ~Q(estoque_atual=F("soma"))
    )
    return [Divergencia(p, p.estoque_atual, p.soma) for p in produtos.order_by("nome")]
