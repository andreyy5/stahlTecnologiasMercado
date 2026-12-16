"""Frente de caixa. A tela monta o carrinho; o servidor recalcula tudo ao finalizar."""

import json
from decimal import Decimal, InvalidOperation

from django.http import Http404, HttpResponseBadRequest, JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.views import View
from django.views.generic import TemplateView

from apps.catalogo.models import Categoria, Produto
from apps.catalogo.services import buscar_produtos, interpretar_leitura, separar_multiplicador
from apps.core.mixins import CaixaAbertoRequiredMixin, OperadorRequiredMixin
from apps.core.models import Configuracao
from apps.financeiro.forms import MovimentoCaixaForm
from apps.financeiro.models import FormaPagamento, TaxaCartao
from apps.financeiro.pix import payload_pix, qr_svg
from apps.financeiro.services import caixa_aberto_de

from ..services import ErroVenda, ItemPedido, PagamentoPedido, finalizar_venda

LIMITE_FAVORITOS = 60


def produto_pdv(produto: Produto) -> dict:
    """O que o PDV precisa de um produto (nunca o custo)."""
    return {
        "id": produto.pk,
        "nome": produto.nome,
        "preco": str(produto.preco_venda),
        "unidade": produto.unidade,
        "estoque": str(produto.estoque_atual),
        "codigo": produto.codigo_barras or str(produto.codigo_interno),
        "categoria": produto.categoria_id,
        "cor": produto.categoria.cor if produto.categoria else "cinza",
        "categoriaNome": produto.categoria.nome if produto.categoria else "",
        "imagem": produto.imagem.url if produto.imagem else None,
    }


class PdvView(OperadorRequiredMixin, CaixaAbertoRequiredMixin, TemplateView):
    template_name = "vendas/pdv.html"

    def get_context_data(self, **kwargs):
        usuario = self.request.user
        formas = FormaPagamento.objects.filter(ativa=True)
        favoritos = list(
            Produto.objects.ativos()
            .filter(favorito_pdv=True)
            .select_related("categoria")
            .order_by("categoria__ordem", "nome")[:LIMITE_FAVORITOS]
        )
        ids_categoria = {p.categoria_id for p in favoritos if p.categoria_id}
        kwargs["sessao"] = self.caixa_sessao
        kwargs["form_caixa"] = MovimentoCaixaForm(auto_id="caixa_%s")
        configuracao = Configuracao.carregar()
        kwargs["dados_pdv"] = {
            "usuario": usuario.pk,
            "pix": configuracao.pix_pronto,
            "admin": usuario.is_admin,
            "descontoMax": str(configuracao.desconto_max_operador_pct),
            "formas": [
                {
                    "id": f.pk,
                    "nome": f.nome,
                    "tipo": f.tipo,
                    "atalho": f.atalho,
                    "troco": f.gera_troco,
                    "parcelasMax": f.parcelas_max,
                    "cartao": f.e_cartao,
                }
                for f in formas
            ],
            "bandeiras": [list(b) for b in TaxaCartao.Bandeira.choices],
            "favoritos": [produto_pdv(p) for p in favoritos],
            "categorias": [
                {"id": c.pk, "nome": c.nome, "cor": c.cor}
                for c in Categoria.objects.filter(pk__in=ids_categoria).order_by("ordem", "nome")
            ],
            "urls": {
                "buscar": reverse("vendas:pdv_buscar"),
                "finalizar": reverse("vendas:pdv_finalizar"),
                "cupom": reverse("vendas:venda_cupom", args=[0]),
                "produtoNovo": reverse("catalogo:produto_novo") if usuario.is_admin else "",
                "buscarCliente": reverse("clientes:cliente_buscar"),
                "clienteRapido": reverse("clientes:cliente_rapido"),
                "pix": reverse("vendas:pdv_pix"),
            },
        }
        return super().get_context_data(**kwargs)


class PdvBuscarProdutoView(OperadorRequiredMixin, View):
    """GET ?q= (aceita "3*código").

    modo=lista: só as opções pelo nome, para a lista enquanto digita.
    Sem modo (Enter/leitor): produto certo + quantidade, ou opções, ou código novo.
    """

    def get(self, request, *args, **kwargs):
        termo = request.GET.get("q", "").strip()
        if request.GET.get("modo") == "lista":
            _, busca = separar_multiplicador(termo)
            produtos = buscar_produtos(busca, limite=8) if busca else []
            return JsonResponse({"opcoes": [produto_pdv(p) for p in produtos]})
        leitura = interpretar_leitura(termo, produto_pk=request.GET.get("produto") or None)
        return JsonResponse(
            {
                "produto": produto_pdv(leitura.produto) if leitura.produto else None,
                "quantidade": str(leitura.quantidade),
                "opcoes": [produto_pdv(p) for p in leitura.opcoes or []],
                "codigoNovo": leitura.codigo_novo,
                "termo": leitura.termo,
            }
        )


class PdvPixQrView(OperadorRequiredMixin, View):
    """GET ?centavos=1234: QR Code e "copia e cola" do Pix com esse valor (partial do modal).

    Só mostra o QR: a venda continua sendo recalculada e registrada pelo servidor ao finalizar.
    """

    def get(self, request, *args, **kwargs):
        configuracao = Configuracao.carregar()
        if not configuracao.pix_pronto:
            raise Http404
        try:
            centavos = int(request.GET.get("centavos", ""))
        except ValueError:
            return HttpResponseBadRequest("Valor inválido.")
        if not 0 < centavos <= 100_000_000:
            return HttpResponseBadRequest("Valor inválido.")
        valor = Decimal(centavos) / 100
        payload = payload_pix(
            configuracao.pix_chave,
            configuracao.pix_nome_recebedor,
            configuracao.pix_cidade,
            valor,
        )
        contexto = {
            "valor": valor,
            "payload": payload,
            "svg": qr_svg(payload),
            "recebedor": configuracao.pix_nome_recebedor,
        }
        return render(request, "vendas/parciais/pix_qr.html", contexto)


def _decimal(valor, padrao="0") -> Decimal:
    try:
        numero = Decimal(str(valor if valor not in (None, "") else padrao).replace(",", "."))
    except InvalidOperation as erro:
        raise ErroVenda("Valor inválido na venda.") from erro
    if not numero.is_finite():
        raise ErroVenda("Valor inválido na venda.")
    return numero


def _pedido(dados: dict) -> dict:
    try:
        itens = [
            ItemPedido(
                produto_id=int(i["produto_id"]) if i.get("produto_id") else None,
                quantidade=_decimal(i.get("quantidade"), "1"),
                desconto=_decimal(i.get("desconto")),
                descricao=str(i.get("descricao") or ""),
                preco=_decimal(i.get("preco")) if not i.get("produto_id") else None,
            )
            for i in dados.get("itens") or []
        ]
        pagamentos = [
            PagamentoPedido(
                forma_id=int(p["forma_id"]),
                valor=_decimal(p.get("valor")),
                parcelas=int(p.get("parcelas") or 1),
                bandeira=str(p.get("bandeira") or ""),
            )
            for p in dados.get("pagamentos") or []
        ]
    except (KeyError, TypeError, ValueError) as erro:
        raise ErroVenda("Dados da venda incompletos.") from erro
    return {
        "itens": itens,
        "pagamentos": pagamentos,
        "desconto": _decimal(dados.get("desconto")),
        "pin": str(dados.get("pin") or ""),
        "chave": dados.get("chave"),
        "cliente_id": dados.get("cliente_id"),
    }


class PdvFinalizarVendaView(OperadorRequiredMixin, View):
    """POST JSON → venda finalizada (ou erro com a mensagem para a tela)."""

    def post(self, request, *args, **kwargs):
        sessao = caixa_aberto_de(request.user)
        try:
            if sessao is None:
                raise ErroVenda("Seu caixa não está aberto. Abra o caixa para vender.")
            try:
                dados = json.loads(request.body or b"{}")
            except ValueError as erro:
                raise ErroVenda("Dados da venda inválidos.") from erro
            resultado = finalizar_venda(sessao=sessao, usuario=request.user, **_pedido(dados))
        except ErroVenda as erro:
            return JsonResponse(
                {"ok": False, "erro": str(erro), "precisaPin": erro.precisa_pin}, status=422
            )
        venda = resultado.venda
        return JsonResponse(
            {
                "ok": True,
                "venda": {
                    "id": venda.pk,
                    "numero": venda.numero,
                    "total": str(venda.total),
                    "troco": str(venda.troco),
                },
                "avisos": resultado.avisos,
                "repetida": resultado.repetida,
                "urlCupom": reverse("vendas:venda_cupom", args=[venda.pk]),
            }
        )
