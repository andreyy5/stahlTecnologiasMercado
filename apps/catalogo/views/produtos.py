from django.contrib import messages
from django.contrib.messages.views import SuccessMessageMixin
from django.core.exceptions import ValidationError
from django.http import HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View
from django.views.generic import CreateView, DetailView, ListView, UpdateView
from django_htmx.http import HttpResponseClientRedirect

from apps.core.mixins import (
    AdminRequiredMixin,
    AuditoriaMixin,
    HtmxRedirectMixin,
    HtmxTemplateMixin,
    OperadorRequiredMixin,
    PageTitleMixin,
)

from ..codigos import normalizar_codigo, parece_codigo_de_barras, validar_codigo_barras
from ..forms import BuscaProdutoForm, EmbalagemForm, ProdutoForm
from ..models import Categoria, Produto
from ..services import definir_ativo, definir_favorito, filtro_por_termo, produto_por_codigo

FILTROS = [
    ("", "Ativos"),
    ("abaixo_minimo", "Abaixo do mínimo"),
    ("sem_codigo", "Sem código"),
    ("favoritos", "Favoritos do PDV"),
    ("inativos", "Inativos"),
]


class ProdutoListView(OperadorRequiredMixin, PageTitleMixin, HtmxTemplateMixin, ListView):
    model = Produto
    template_name = "catalogo/produto_lista.html"
    partial_template_name = "catalogo/produto_lista.html#resultados"
    context_object_name = "produtos"
    paginate_by = 25
    page_title = "Produtos"
    breadcrumbs = [("Produtos", None)]

    def get(self, request, *args, **kwargs):
        # Código bipado (Enter no campo ou câmera) de um produto cadastrado abre o produto.
        termo = request.GET.get("q", "").strip()
        if request.GET.get("leitura") and termo:
            produto = produto_por_codigo(termo, incluir_inativos=True)
            if produto is not None:
                url = reverse("catalogo:produto_detalhe", args=[produto.pk])
                return HttpResponseClientRedirect(url) if request.htmx else redirect(url)
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        parametros = self.request.GET
        produtos = Produto.objects.select_related("categoria")
        filtro = parametros.get("filtro", "")
        produtos = produtos.filter(ativo=False) if filtro == "inativos" else produtos.ativos()
        if filtro == "abaixo_minimo":
            produtos = produtos.abaixo_do_minimo()
        elif filtro == "sem_codigo":
            produtos = produtos.sem_codigo()
        elif filtro == "favoritos":
            produtos = produtos.favoritos()

        categoria = parametros.get("categoria", "")
        if categoria == "sem":
            produtos = produtos.filter(categoria__isnull=True)
        elif categoria.isdigit():
            produtos = produtos.filter(categoria_id=int(categoria))

        if termo := parametros.get("q", "").strip():
            produtos = produtos.filter(filtro_por_termo(termo))
        return produtos.order_by("nome")

    def get_context_data(self, **kwargs):
        parametros = self.request.GET
        termo = parametros.get("q", "").strip()
        codigo_novo = ""
        if termo and parece_codigo_de_barras(termo) and self.request.user.is_admin:
            codigo_novo = normalizar_codigo(termo)
        return super().get_context_data(
            busca=BuscaProdutoForm(initial={"q": termo}),
            termo=termo,
            filtros=FILTROS,
            filtro=parametros.get("filtro", ""),
            categorias=Categoria.objects.filter(ativa=True),
            categoria_atual=parametros.get("categoria", ""),
            codigo_novo=codigo_novo,
            filtrando=bool(termo or parametros.get("filtro") or parametros.get("categoria")),
            **kwargs,
        )


class ProdutoDetailView(OperadorRequiredMixin, PageTitleMixin, DetailView):
    model = Produto
    template_name = "catalogo/produto_detalhe.html"
    context_object_name = "produto"

    def get_queryset(self):
        return Produto.objects.select_related("categoria", "criado_por")

    def get_page_title(self):
        return self.object.nome

    def get_breadcrumbs(self):
        return [
            {"rotulo": "Produtos", "url": reverse("catalogo:produto_lista")},
            {"rotulo": self.object.nome, "url": None},
        ]

    def get_context_data(self, **kwargs):
        produto = self.object
        kwargs["embalagens"] = produto.embalagens.filter(ativa=True)
        if produto.controla_validade:
            kwargs["lotes"] = produto.lotes.filter(quantidade_restante__gt=0)
        if self.request.user.is_admin:
            kwargs["embalagem_form"] = EmbalagemForm(produto=produto)
            kwargs["movimentos"] = produto.movimentos.select_related("criado_por")[:5]
        return super().get_context_data(**kwargs)


class EmbalagemCreateView(AdminRequiredMixin, View):
    """Cadastra o código de um fardo/caixa (card "Embalagens" da ficha do produto)."""

    def post(self, request, pk):
        produto = get_object_or_404(Produto, pk=pk)
        form = EmbalagemForm(request.POST, produto=produto)
        if form.is_valid():
            form.instance.criado_por = request.user
            form.save()
            messages.success(request, "Embalagem cadastrada.")
            form = EmbalagemForm(produto=produto)
        return _render_embalagens(request, produto, form)


class EmbalagemDesativarView(AdminRequiredMixin, View):
    def post(self, request, pk, embalagem_pk):
        produto = get_object_or_404(Produto, pk=pk)
        embalagem = get_object_or_404(produto.embalagens, pk=embalagem_pk)
        embalagem.ativa = False
        embalagem.save(update_fields=["ativa", "atualizado_em"])
        messages.success(request, "Embalagem removida.")
        return _render_embalagens(request, produto, EmbalagemForm(produto=produto))


def _render_embalagens(request, produto, form):
    contexto = {
        "produto": produto,
        "embalagens": produto.embalagens.filter(ativa=True),
        "embalagem_form": form,
    }
    return render(request, "catalogo/parciais/embalagens.html", contexto)


class ProdutoCreateView(
    AdminRequiredMixin, PageTitleMixin, AuditoriaMixin, SuccessMessageMixin, CreateView
):
    model = Produto
    form_class = ProdutoForm
    template_name = "catalogo/produto_form.html"
    page_title = "Novo produto"
    breadcrumbs = [("Produtos", "catalogo:produto_lista"), ("Novo produto", None)]
    success_message = "Produto “%(nome)s” cadastrado."

    def get_initial(self):
        inicial = super().get_initial()
        if codigo := normalizar_codigo(self.request.GET.get("codigo", "")):
            inicial["codigo_barras"] = codigo
        if (categoria := self.request.GET.get("categoria", "")).isdigit():
            inicial["categoria"] = int(categoria)
        return inicial

    def get_success_url(self):
        if "salvar_e_novo" in self.request.POST:
            url = reverse("catalogo:produto_novo")
            # Mantém a categoria: o cadastro em série costuma ser de uma prateleira só.
            if self.object.categoria_id:
                url += f"?categoria={self.object.categoria_id}"
            return url
        return reverse("catalogo:produto_detalhe", args=[self.object.pk])


class ProdutoUpdateView(AdminRequiredMixin, PageTitleMixin, SuccessMessageMixin, UpdateView):
    model = Produto
    form_class = ProdutoForm
    template_name = "catalogo/produto_form.html"
    success_message = "Alterações salvas."

    def get_queryset(self):
        return Produto.objects.select_related("categoria")

    def get_page_title(self):
        return f"Editar {self.object.nome}"

    def get_breadcrumbs(self):
        return [
            {"rotulo": "Produtos", "url": reverse("catalogo:produto_lista")},
            {
                "rotulo": self.object.nome,
                "url": reverse("catalogo:produto_detalhe", args=[self.object.pk]),
            },
            {"rotulo": "Editar", "url": None},
        ]

    def get_success_url(self):
        return reverse("catalogo:produto_detalhe", args=[self.object.pk])


class ProdutoVerificarCodigoView(AdminRequiredMixin, View):
    """Chamado ao bipar no cadastro: o código já existe? Se for um produto novo, abre o
    produto existente; na edição de outro produto, avisa sem sair da tela."""

    def get(self, request, *args, **kwargs):
        texto = request.GET.get("codigo_barras", "").strip()
        atual = request.GET.get("produto", "")
        if not texto:
            return render(request, "catalogo/parciais/aviso_codigo.html", {})
        try:
            validar_codigo_barras(texto)
        except ValidationError as erro:
            contexto = {"erro": erro.messages[0]}
            return render(request, "catalogo/parciais/aviso_codigo.html", contexto)

        codigo = normalizar_codigo(texto)
        existente = Produto.objects.filter(codigo_barras=codigo).first()
        if existente is None or str(existente.pk) == atual:
            resposta = render(request, "catalogo/parciais/aviso_codigo.html", {})
            resposta["HX-Trigger"] = "codigo-livre"
            return resposta
        if not atual:
            messages.info(request, f"Esse código já estava cadastrado: “{existente.nome}”.")
            return HttpResponseClientRedirect(
                reverse("catalogo:produto_editar", args=[existente.pk])
            )
        return render(request, "catalogo/parciais/aviso_codigo.html", {"existente": existente})


class ProdutoAtivoView(AdminRequiredMixin, HtmxRedirectMixin, View):
    """Inativa ou reativa o produto (produto nunca é apagado)."""

    def post(self, request, pk):
        produto = get_object_or_404(Produto, pk=pk)
        valor = request.POST.get("ativo")
        if valor not in ("0", "1"):
            return HttpResponseBadRequest("Informe ativo=0 ou ativo=1.")
        definir_ativo(produto, valor == "1")
        if produto.ativo:
            messages.success(request, "Produto reativado: ele volta para o PDV e a busca.")
        else:
            messages.success(request, "Produto inativado: ele sai do PDV e da busca.")
        return redirect("catalogo:produto_detalhe", pk=produto.pk)


class ProdutoFavoritoView(AdminRequiredMixin, View):
    """Marca ou desmarca o produto como botão rápido do PDV (estrela na lista)."""

    def post(self, request, pk):
        produto = get_object_or_404(Produto, pk=pk)
        valor = request.POST.get("favorito")
        if valor not in ("0", "1"):
            return HttpResponseBadRequest("Informe favorito=0 ou favorito=1.")
        definir_favorito(produto, valor == "1")
        if request.htmx:
            return render(request, "catalogo/parciais/botao_favorito.html", {"produto": produto})
        return redirect("catalogo:produto_lista")
