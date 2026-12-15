from django.http import JsonResponse
from django.shortcuts import render
from django.views import View

from apps.clientes.services import buscar_clientes
from apps.core.mixins import OperadorRequiredMixin

from ..services import buscar_produtos


class ProdutoBuscarView(OperadorRequiredMixin, View):
    """Busca rápida por nome ou código.

    HTML (parcial) para a busca global e os campos com HTMX; JSON para o PDV
    (cabeçalho Accept: application/json ou ?formato=json). Nunca expõe custo.
    """

    def get(self, request, *args, **kwargs):
        termo = request.GET.get("q", "").strip()
        produtos = buscar_produtos(termo)
        if self._quer_json(request):
            return JsonResponse({"termo": termo, "produtos": [_produto_json(p) for p in produtos]})
        # A busca global (Ctrl+K) também mostra clientes.
        return render(
            request,
            "catalogo/parciais/busca_resultados.html",
            {"termo": termo, "produtos": produtos, "clientes": buscar_clientes(termo, limite=5)},
        )

    @staticmethod
    def _quer_json(request) -> bool:
        return request.GET.get("formato") == "json" or "application/json" in request.headers.get(
            "Accept", ""
        )


def _produto_json(produto) -> dict:
    return {
        "id": produto.pk,
        "nome": produto.nome,
        "codigo_barras": produto.codigo_barras,
        "codigo_interno": produto.codigo_interno,
        # Código que o campo de produto põe no lugar do nome: sempre acha só este produto.
        "codigo": produto.codigo_barras or str(produto.codigo_interno),
        "codigo_exibicao": produto.codigo_exibicao,
        "unidade": produto.unidade,
        "preco_venda": str(produto.preco_venda),
        "estoque_atual": str(produto.estoque_atual),
        "categoria": produto.categoria.nome if produto.categoria else None,
        "cor": produto.categoria.cor if produto.categoria else None,
        "favorito_pdv": produto.favorito_pdv,
        "imagem": produto.imagem.url if produto.imagem else None,
    }
