"""Regras de venda do PDV: finalizar (atômico) e cancelar (com estorno).

O PDV no navegador só monta o carrinho. Aqui tudo é recalculado: preço vem do cadastro,
total, troco e taxa do cartão vêm do servidor. Do navegador só se aceita produto,
quantidade, desconto, formas e valores entregues (e o preço do item avulso).
"""

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.catalogo.models import Produto
from apps.clientes.models import Cliente
from apps.core.models import Configuracao
from apps.estoque.models import MovimentoEstoque
from apps.estoque.services import ErroEstoque, formatar_qtd, registrar_movimento
from apps.financeiro.models import CaixaSessao, FormaPagamento, MovimentoCaixa
from apps.financeiro.services import (
    ErroCaixa,
    caixa_aberto_de,
    registrar_movimento_caixa,
    simular,
)

from .models import ItemVenda, Pagamento, Venda

ZERO = Decimal("0")
CENTAVO = Decimal("0.01")
QTD = Decimal("0.001")
TENTATIVAS_PIN = 5
JANELA_PIN_SEGUNDOS = 300


class ErroVenda(Exception):
    """Erro de regra da venda; a mensagem vai direto para a tela."""

    def __init__(self, mensagem: str, *, precisa_pin: bool = False):
        super().__init__(mensagem)
        self.precisa_pin = precisa_pin


def _centavos(valor) -> Decimal:
    return Decimal(valor).quantize(CENTAVO, ROUND_HALF_UP)


def _moeda(valor) -> str:
    from apps.core.templatetags.ui import moeda

    return moeda(valor)


# --------------------------------------------------------------------------------------
# PIN do admin
# --------------------------------------------------------------------------------------


def admin_pelo_pin(pin: str, *, usuario):
    """O admin dono do PIN, ou None. Muitos erros seguidos bloqueiam por 5 minutos."""
    chave = f"pdv:pin_erros:{usuario.pk}"
    if cache.get(chave, 0) >= TENTATIVAS_PIN:
        raise ErroVenda("Muitas tentativas de PIN. Espere alguns minutos.", precisa_pin=True)
    pin = str(pin or "").strip()
    if pin:
        admins = get_user_model().objects.filter(is_active=True).exclude(pin_autorizacao="")
        for admin in admins:
            if admin.is_admin and admin.verificar_pin(pin):
                cache.delete(chave)
                return admin
        cache.set(chave, cache.get(chave, 0) + 1, JANELA_PIN_SEGUNDOS)
    return None


def _autorizador(usuario, pin: str, motivo: str):
    """Quem autoriza uma ação sensível: o próprio usuário, se admin, ou o dono do PIN."""
    if usuario.is_admin:
        return usuario
    admin = admin_pelo_pin(pin, usuario=usuario)
    if admin is None:
        texto = "PIN incorreto." if pin else f"{motivo} precisa do PIN de um administrador."
        raise ErroVenda(texto, precisa_pin=True)
    return admin


# --------------------------------------------------------------------------------------
# Finalizar
# --------------------------------------------------------------------------------------


@dataclass
class ItemPedido:
    """Item como chega do PDV. produto_id None = avulso (descrição e preço obrigatórios)."""

    produto_id: int | None
    quantidade: Decimal
    desconto: Decimal = ZERO
    descricao: str = ""
    preco: Decimal | None = None


@dataclass
class PagamentoPedido:
    forma_id: int
    valor: Decimal
    parcelas: int = 1
    bandeira: str = ""


@dataclass
class Resultado:
    venda: Venda
    avisos: list[str] = field(default_factory=list)
    repetida: bool = False


def _montar_itens(pedidos: list[ItemPedido]) -> list[dict]:
    if not pedidos:
        raise ErroVenda("O carrinho está vazio.")
    ids = {p.produto_id for p in pedidos if p.produto_id}
    produtos = Produto.objects.ativos().in_bulk(ids)
    itens = []
    for pedido in pedidos:
        quantidade = Decimal(pedido.quantidade).quantize(QTD)
        if quantidade <= 0:
            raise ErroVenda("Toda quantidade precisa ser maior que zero.")
        if pedido.produto_id:
            produto = produtos.get(pedido.produto_id)
            if produto is None:
                raise ErroVenda("Um dos produtos não existe mais ou foi desativado.")
            preco, descricao, unidade = produto.preco_venda, produto.nome, produto.unidade
        else:
            produto = None
            descricao = " ".join(str(pedido.descricao or "").split())[:120]
            preco = _centavos(pedido.preco or 0)
            if not descricao or preco <= 0:
                raise ErroVenda("Item avulso precisa de descrição e preço.")
            unidade = "UN"
        bruto = _centavos(preco * quantidade)
        desconto = _centavos(pedido.desconto or 0)
        if desconto < 0 or desconto > bruto:
            raise ErroVenda(f"O desconto de {descricao} é maior que o valor do item.")
        itens.append(
            {
                "produto": produto,
                "descricao": descricao,
                "unidade": unidade,
                "quantidade": quantidade,
                "preco_unitario": preco,
                "bruto": bruto,
                "desconto": desconto,
                "total": bruto - desconto,
            }
        )
    return itens


def _montar_pagamentos(pedidos: list[PagamentoPedido], total: Decimal) -> tuple[list, Decimal]:
    if not pedidos:
        raise ErroVenda("Escolha a forma de pagamento.")
    formas = FormaPagamento.objects.filter(ativa=True).in_bulk({p.forma_id for p in pedidos})
    pagamentos = []
    for pedido in pedidos:
        forma = formas.get(pedido.forma_id)
        if forma is None:
            raise ErroVenda("Forma de pagamento indisponível.")
        valor = _centavos(pedido.valor or 0)
        if valor <= 0:
            raise ErroVenda(f"Informe o valor pago em {forma.nome}.")
        parcelas = int(pedido.parcelas or 1)
        if forma.tipo != FormaPagamento.Tipo.CREDITO:
            parcelas = 1
        elif not 1 <= parcelas <= forma.parcelas_max:
            raise ErroVenda(f"{forma.nome} aceita de 1 a {forma.parcelas_max} parcelas.")
        bandeira = (pedido.bandeira or "")[:10] if forma.e_cartao else ""
        pagamentos.append(
            {"forma": forma, "valor": valor, "parcelas": parcelas, "bandeira": bandeira}
        )

    pago = sum((p["valor"] for p in pagamentos), ZERO)
    if pago < total:
        raise ErroVenda(f"Faltam {_moeda(total - pago)} para fechar a venda.")
    troco = pago - total
    em_dinheiro = sum((p["valor"] for p in pagamentos if p["forma"].gera_troco), ZERO)
    if troco > em_dinheiro:
        raise ErroVenda("O pagamento passou do total. Troco só sai do dinheiro.")

    restante = troco
    for pagamento in reversed(pagamentos):  # o troco sai do último dinheiro lançado
        parte = min(restante, pagamento["valor"]) if pagamento["forma"].gera_troco else ZERO
        pagamento["troco"] = parte
        restante -= parte
    return pagamentos, troco


def _cliente(cliente_id) -> Cliente | None:
    """Cliente é opcional. Se vier, precisa existir e estar ativo."""
    if cliente_id in (None, ""):
        return None
    try:
        return Cliente.objects.get(pk=int(cliente_id), ativo=True)
    except (Cliente.DoesNotExist, TypeError, ValueError):
        raise ErroVenda("Cliente não encontrado. Escolha o cliente de novo (F3).") from None


def finalizar_venda(
    *,
    sessao: CaixaSessao,
    usuario,
    itens: list[ItemPedido],
    pagamentos: list[PagamentoPedido],
    desconto=ZERO,
    pin: str = "",
    chave: str | None = None,
    cliente_id=None,
) -> Resultado:
    chave = (str(chave).strip()[:40] or None) if chave else None
    if chave and (existente := Venda.objects.filter(chave=chave).first()):
        return Resultado(existente, repetida=True)
    if not sessao.aberto or sessao.operador_id != usuario.pk:
        raise ErroVenda("Seu caixa não está aberto. Abra o caixa para vender.")
    cliente = _cliente(cliente_id)

    linhas = _montar_itens(itens)
    subtotal = sum((li["bruto"] for li in linhas), ZERO)
    desconto_itens = sum((li["desconto"] for li in linhas), ZERO)
    desconto_geral = _centavos(desconto or 0)
    if desconto_geral < 0 or desconto_geral > subtotal - desconto_itens:
        raise ErroVenda("O desconto é maior que o valor da venda.")
    desconto_total = desconto_itens + desconto_geral
    total = subtotal - desconto_total
    if total <= 0:
        raise ErroVenda("O total da venda precisa ser maior que zero.")

    autorizou = None
    limite = Configuracao.carregar().desconto_max_operador_pct
    if desconto_total and desconto_total * 100 / subtotal > limite:
        texto_limite = format(limite.normalize(), "f").replace(".", ",")
        autorizou = _autorizador(usuario, pin, f"Desconto acima de {texto_limite}%")

    lista_pagamentos, troco = _montar_pagamentos(pagamentos, total)
    hoje = timezone.localdate()
    avisos: list[str] = []

    try:
        with transaction.atomic():
            sessao = CaixaSessao.objects.select_for_update().get(pk=sessao.pk)
            if not sessao.aberto:
                raise ErroVenda("Seu caixa foi fechado. Abra o caixa para vender.")
            venda = Venda.objects.create(
                chave=chave,
                caixa_sessao=sessao,
                operador=usuario,
                cliente=cliente,
                subtotal=subtotal,
                desconto=desconto_total,
                total=total,
                troco=troco,
                desconto_autorizado_por=autorizou,
                finalizada_em=timezone.now(),
                criado_por=usuario,
            )
            for linha in linhas:
                produto = linha["produto"]
                custo = ZERO
                if produto is not None:
                    movimento = registrar_movimento(
                        produto,
                        MovimentoEstoque.Tipo.SAIDA_VENDA,
                        -linha["quantidade"],
                        usuario=usuario,
                        motivo=f"Venda nº {venda.pk}",
                        venda=venda,
                    )
                    custo = movimento.custo_unitario
                    if movimento.saldo_apos < 0:
                        avisos.append(
                            f"Estoque de {produto.nome} ficou negativo "
                            f"({formatar_qtd(movimento.saldo_apos)} {produto.unidade})."
                        )
                ItemVenda.objects.create(
                    venda=venda,
                    produto=produto,
                    descricao=linha["descricao"],
                    unidade=linha["unidade"],
                    quantidade=linha["quantidade"],
                    preco_unitario=linha["preco_unitario"],
                    custo_unitario=custo,
                    desconto=linha["desconto"],
                    total=linha["total"],
                )
            for pag in lista_pagamentos:
                forma = pag["forma"]
                aplicado = pag["valor"] - pag["troco"]
                taxa_pct, taxa_valor, previsao = ZERO, ZERO, hoje
                if forma.e_cartao:
                    sim = simular(
                        aplicado, forma, parcelas=pag["parcelas"], bandeira=pag["bandeira"]
                    )
                    taxa_pct = sim.taxa.percentual if sim.taxa else ZERO
                    taxa_valor, previsao = sim.taxa_valor, sim.recebimento
                Pagamento.objects.create(
                    venda=venda,
                    forma=forma,
                    valor=pag["valor"],
                    troco=pag["troco"],
                    parcelas=pag["parcelas"],
                    bandeira=pag["bandeira"],
                    taxa_percentual=taxa_pct,
                    taxa_valor=taxa_valor,
                    valor_liquido=aplicado - taxa_valor,
                    previsao_recebimento=previsao,
                )
    except ErroEstoque as erro:
        raise ErroVenda(str(erro)) from erro
    except IntegrityError:
        if chave and (existente := Venda.objects.filter(chave=chave).first()):
            return Resultado(existente, repetida=True)
        raise
    return Resultado(venda, avisos)


# --------------------------------------------------------------------------------------
# Cancelar
# --------------------------------------------------------------------------------------


def cancelar_venda(venda: Venda, *, usuario, motivo: str, pin: str = "") -> Venda:
    """Cancela com estorno do estoque. Venda de caixa já fechado devolve o dinheiro pela
    gaveta aberta de quem cancela (movimento DEVOLUCAO)."""
    motivo = " ".join(str(motivo or "").split())
    if not motivo:
        raise ErroVenda("Diga o motivo do cancelamento.")
    autorizou = _autorizador(usuario, pin, "Cancelar uma venda")

    with transaction.atomic():
        venda = Venda.objects.select_for_update().select_related("caixa_sessao").get(pk=venda.pk)
        if venda.cancelada:
            raise ErroVenda("Esta venda já foi cancelada.")
        for item in venda.itens.select_related("produto").filter(produto__isnull=False):
            registrar_movimento(
                item.produto,
                MovimentoEstoque.Tipo.ESTORNO_VENDA,
                item.quantidade,
                usuario=usuario,
                custo_unitario=item.custo_unitario,
                motivo=f"Cancelamento da venda nº {venda.pk}",
                venda=venda,
            )
        if not venda.caixa_sessao.aberto:
            _devolver_dinheiro(venda, usuario)
        texto = motivo if autorizou == usuario else f"{motivo} (autorizado por {autorizou})"
        venda.status = Venda.Status.CANCELADA
        venda.cancelada_em = timezone.now()
        venda.cancelada_por = usuario
        venda.motivo_cancelamento = texto[:200]
        venda.save(
            update_fields=[
                "status",
                "cancelada_em",
                "cancelada_por",
                "motivo_cancelamento",
                "atualizado_em",
            ]
        )
    return venda


def _devolver_dinheiro(venda: Venda, usuario) -> None:
    dinheiro = sum(
        (
            p.valor_aplicado
            for p in venda.pagamentos.select_related("forma")
            if p.forma.entra_no_caixa_fisico
        ),
        ZERO,
    )
    if dinheiro <= 0:
        return
    caixa = caixa_aberto_de(usuario)
    if caixa is None:
        raise ErroVenda(
            f"O caixa desta venda já foi fechado: abra o seu caixa para devolver "
            f"{_moeda(dinheiro)} em dinheiro ao cliente."
        )
    try:
        registrar_movimento_caixa(
            caixa,
            MovimentoCaixa.Tipo.DEVOLUCAO,
            dinheiro,
            usuario=usuario,
            descricao=f"Venda nº {venda.pk}",
        )
    except ErroCaixa as erro:
        raise ErroVenda(str(erro)) from erro
