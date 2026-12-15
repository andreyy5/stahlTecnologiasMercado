"""Alertas (início do estoque), saídas/ajustes e movimentações (kardex)."""

from django.contrib import messages
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.views.generic import FormView, ListView, TemplateView

from apps.catalogo.models import Produto
from apps.catalogo.services import interpretar_leitura
from apps.core.mixins import AdminRequiredMixin, FiltroPeriodoMixin, PageTitleMixin

from ..forms import AjusteForm
from ..models import MovimentoEstoque
from ..services import TIPOS_MANUAIS, ErroEstoque, alertas, formatar_qtd, registrar_ajuste


class AlertasView(AdminRequiredMixin, PageTitleMixin, TemplateView):
    template_name = "estoque/alertas.html"
    page_title = "Estoque"

    def get_context_data(self, **kwargs):
        kwargs["alertas"] = alertas()
        return super().get_context_data(**kwargs)


class AjusteCreateView(AdminRequiredMixin, PageTitleMixin, FormView):
    """Formulário único para perda, avaria, vencimento, consumo, devolução e ajuste."""

    form_class = AjusteForm
    template_name = "estoque/ajuste_form.html"
    page_title = "Saídas e ajustes"
    breadcrumbs = [("Estoque", "estoque:inicio"), ("Saídas e ajustes", None)]

    def setup(self, request, *args, **kwargs):
        super().setup(request, *args, **kwargs)
        pk = request.GET.get("produto", "")
        self.produto_inicial = Produto.objects.filter(pk=pk).first() if pk.isdigit() else None

    def get_initial(self):
        inicial = super().get_initial()
        if self.produto_inicial:
            p = self.produto_inicial
            inicial["codigo"] = p.codigo_barras or str(p.codigo_interno)
        if tipo := self.request.GET.get("tipo"):
            inicial["tipo"] = tipo
        return inicial

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        if self.produto_inicial:
            form.fields["quantidade"].widget.attrs["autofocus"] = True
        else:
            form.fields["codigo"].widget.attrs["autofocus"] = True
        return form

    def get_context_data(self, **kwargs):
        kwargs.setdefault("produto_inicial", self.produto_inicial)
        kwargs["recentes"] = MovimentoEstoque.objects.filter(tipo__in=TIPOS_MANUAIS).select_related(
            "produto", "criado_por"
        )[:8]
        return super().get_context_data(**kwargs)

    def form_valid(self, form):
        dados = form.cleaned_data
        leitura = interpretar_leitura(dados["codigo"])
        if leitura.produto is None:
            if leitura.opcoes:
                nomes = ", ".join(p.nome for p in leitura.opcoes[:5])
                form.add_error(
                    "codigo",
                    f"Mais de um produto com esse nome ({nomes}). "
                    "Escolha na lista que aparece ao digitar.",
                )
            else:
                form.add_error("codigo", "Produto não encontrado.")
            return self.form_invalid(form)
        produto = leitura.produto
        try:
            registrar_ajuste(
                produto,
                dados["tipo"],
                dados["quantidade"] * leitura.quantidade,
                usuario=self.request.user,
                motivo=dados["motivo"],
                validade=dados["validade"],
            )
        except ErroEstoque as erro:
            form.add_error(None, str(erro))
            return self.form_invalid(form)
        saldo = formatar_qtd(produto.estoque_atual)
        texto = f"{produto.nome}: estoque agora é {saldo} {produto.unidade}."
        messages.success(self.request, texto)
        return super().form_valid(form)

    def get_success_url(self):
        return reverse("estoque:ajuste_novo")


class MovimentoListView(AdminRequiredMixin, PageTitleMixin, FiltroPeriodoMixin, ListView):
    """Movimentações de todos os produtos ou, com `pk`, o kardex de um produto."""

    template_name = "estoque/movimento_lista.html"
    context_object_name = "movimentos"
    paginate_by = 50

    def setup(self, request, *args, **kwargs):
        super().setup(request, *args, **kwargs)
        self.produto = None
        if "pk" in kwargs:
            self.produto = get_object_or_404(
                Produto.objects.select_related("categoria"), pk=kwargs["pk"]
            )

    def get_page_title(self):
        return f"Movimentações: {self.produto.nome}" if self.produto else "Movimentações"

    def get_breadcrumbs(self):
        if self.produto:
            return [
                {"rotulo": "Produtos", "url": reverse("catalogo:produto_lista")},
                {
                    "rotulo": self.produto.nome,
                    "url": reverse("catalogo:produto_detalhe", args=[self.produto.pk]),
                },
                {"rotulo": "Movimentações", "url": None},
            ]
        return [
            {"rotulo": "Estoque", "url": reverse("estoque:inicio")},
            {"rotulo": "Movimentações", "url": None},
        ]

    def get_queryset(self):
        movimentos = MovimentoEstoque.objects.select_related(
            "produto", "criado_por", "entrada", "inventario"
        )
        if self.produto:
            movimentos = movimentos.filter(produto=self.produto)
        tipo = self.request.GET.get("tipo", "")
        if tipo in MovimentoEstoque.Tipo.values:
            movimentos = movimentos.filter(tipo=tipo)
        inicio, fim = self.periodo.intervalo()
        return movimentos.filter(criado_em__gte=inicio, criado_em__lt=fim)

    def get_context_data(self, **kwargs):
        kwargs["produto"] = self.produto
        kwargs["tipos"] = MovimentoEstoque.Tipo.choices
        kwargs["tipo_atual"] = self.request.GET.get("tipo", "")
        return super().get_context_data(**kwargs)
