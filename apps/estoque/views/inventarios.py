"""Inventário: iniciar, bipar e contar (celular), revisar diferenças e confirmar."""

from django.contrib import messages
from django.db.models import Count
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.template.loader import render_to_string
from django.urls import reverse
from django.views.generic import CreateView, DetailView, FormView, ListView, View

from apps.catalogo.services import interpretar_leitura
from apps.core.mixins import (
    AdminRequiredMixin,
    AuditoriaMixin,
    HtmxRedirectMixin,
    PageTitleMixin,
)

from ..forms import BiparForm, ConfirmarInventarioForm, InventarioForm
from ..models import Inventario, ItemInventario
from ..services import (
    ErroEstoque,
    cancelar_inventario,
    confirmar_inventario,
    contar,
    remover_contagem,
    revisar_inventario,
)

TEMPLATE_DETALHE = "estoque/inventario_detalhe.html"


def _breadcrumbs(inventario, *extra):
    trilha = [
        {"rotulo": "Inventários", "url": reverse("estoque:inventario_lista")},
        {
            "rotulo": str(inventario),
            "url": reverse("estoque:inventario_detalhe", args=[inventario.pk]),
        },
    ]
    return trilha + [{"rotulo": rotulo, "url": None} for rotulo in extra]


class InventarioListView(AdminRequiredMixin, PageTitleMixin, ListView):
    template_name = "estoque/inventario_lista.html"
    context_object_name = "inventarios"
    paginate_by = 25
    page_title = "Inventários"
    breadcrumbs = [("Estoque", "estoque:inicio"), ("Inventários", None)]

    def get_queryset(self):
        return (
            Inventario.objects.select_related("categoria", "criado_por")
            .annotate(n_itens=Count("itens"))
            .order_by("-criado_em")
        )


class InventarioCreateView(AdminRequiredMixin, PageTitleMixin, AuditoriaMixin, CreateView):
    form_class = InventarioForm
    template_name = "estoque/inventario_form.html"
    page_title = "Nova contagem"
    breadcrumbs = [
        ("Estoque", "estoque:inicio"),
        ("Inventários", "estoque:inventario_lista"),
        ("Nova", None),
    ]

    def get_success_url(self):
        return reverse("estoque:inventario_detalhe", args=[self.object.pk])


class InventarioDetailView(AdminRequiredMixin, PageTitleMixin, DetailView):
    template_name = TEMPLATE_DETALHE
    context_object_name = "inventario"
    queryset = Inventario.objects.select_related("categoria", "criado_por", "confirmado_por")

    def get_page_title(self):
        return str(self.object)

    def get_breadcrumbs(self):
        return [*_breadcrumbs(self.object)[:1], {"rotulo": str(self.object), "url": None}]

    def get_context_data(self, **kwargs):
        kwargs.update(contexto_contagem(self.object))
        kwargs["bipar"] = BiparForm()
        return super().get_context_data(**kwargs)


def contexto_contagem(inventario, **extra):
    itens = inventario.itens.select_related("produto").order_by("-contado_em", "-pk")
    return {"inventario": inventario, "itens": itens, **extra}


def render_contagem(request, inventario, **extra):
    html = render_to_string(
        f"{TEMPLATE_DETALHE}#contagem", contexto_contagem(inventario, **extra), request=request
    )
    return HttpResponse(html)


class _InventarioAbertoMixin:
    def dispatch(self, request, *args, **kwargs):
        self.inventario = get_object_or_404(
            Inventario.objects.select_related("categoria"),
            pk=kwargs["pk"],
            status=Inventario.Status.ABERTO,
        )
        return super().dispatch(request, *args, **kwargs)


class InventarioContarView(AdminRequiredMixin, _InventarioAbertoMixin, View):
    """Bipou: soma 1 (ou o fardo, ou "3*código") na contagem do produto."""

    def post(self, request, *args, **kwargs):
        leitura = interpretar_leitura(
            request.POST.get("codigo", ""), produto_pk=request.POST.get("produto")
        )
        if leitura.produto is None:
            return render_contagem(request, self.inventario, leitura=leitura)
        try:
            item = contar(self.inventario, leitura.produto, leitura.quantidade)
        except ErroEstoque as erro:
            return render_contagem(request, self.inventario, aviso_erro=str(erro))
        return render_contagem(request, self.inventario, leitura=leitura, item_lido=item)


class InventarioItemView(AdminRequiredMixin, _InventarioAbertoMixin, View):
    """Digitou a quantidade contada (substitui) ou removeu a linha."""

    def post(self, request, pk, item_pk):
        item = get_object_or_404(
            ItemInventario.objects.select_related("produto"), pk=item_pk, inventario=self.inventario
        )
        if request.POST.get("remover"):
            remover_contagem(item)
            return render_contagem(request, self.inventario)
        texto = (request.POST.get("quantidade") or "").strip()
        if "," in texto:  # 1.234,5 (formato brasileiro)
            texto = texto.replace(".", "").replace(",", ".")
        try:
            contar(self.inventario, item.produto, texto or "0", somar=False)
        except (ErroEstoque, ArithmeticError):
            return render_contagem(request, self.inventario, aviso_erro="Quantidade inválida.")
        resposta = render_contagem(request, self.inventario)
        resposta["HX-Reswap"] = "none"  # só salva: a linha já mostra o que foi digitado
        return resposta


class InventarioRevisarView(AdminRequiredMixin, PageTitleMixin, _InventarioAbertoMixin, FormView):
    form_class = ConfirmarInventarioForm
    template_name = "estoque/inventario_revisar.html"

    def get_page_title(self):
        return f"Revisar: {self.inventario}"

    def get_breadcrumbs(self):
        return _breadcrumbs(self.inventario, "Revisar")

    def get_context_data(self, **kwargs):
        kwargs["inventario"] = self.inventario
        kwargs["revisao"] = revisar_inventario(self.inventario)
        return super().get_context_data(**kwargs)

    def form_valid(self, form):
        try:
            confirmar_inventario(
                self.inventario,
                usuario=self.request.user,
                zerar_nao_contados=form.cleaned_data["zerar_nao_contados"],
            )
        except ErroEstoque as erro:
            form.add_error(None, str(erro))
            return self.form_invalid(form)
        messages.success(self.request, "Inventário confirmado e estoque ajustado.")
        return redirect("estoque:inventario_detalhe", self.inventario.pk)


class InventarioCancelarView(AdminRequiredMixin, HtmxRedirectMixin, _InventarioAbertoMixin, View):
    def post(self, request, *args, **kwargs):
        cancelar_inventario(self.inventario)
        messages.success(request, "Contagem cancelada. Nada mudou no estoque.")
        return redirect("estoque:inventario_lista")
