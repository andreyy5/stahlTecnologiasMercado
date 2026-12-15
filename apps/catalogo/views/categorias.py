from django.contrib.messages.views import SuccessMessageMixin
from django.db.models import Count, Q
from django.http import HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse_lazy
from django.views import View
from django.views.generic import CreateView, ListView, UpdateView

from apps.core.mixins import (
    AdminRequiredMixin,
    AuditoriaMixin,
    HtmxRedirectMixin,
    HtmxTemplateMixin,
    PageTitleMixin,
)

from ..forms import CategoriaForm
from ..models import Categoria
from ..services import mover_categoria


class CategoriaListView(AdminRequiredMixin, PageTitleMixin, ListView):
    model = Categoria
    template_name = "catalogo/categoria_lista.html"
    context_object_name = "categorias"
    page_title = "Categorias"
    breadcrumbs = [("Produtos", "catalogo:produto_lista"), ("Categorias", None)]

    def get_queryset(self):
        return Categoria.objects.annotate(
            total_produtos=Count("produtos", filter=Q(produtos__ativo=True))
        ).order_by("ordem", "nome")


class _CategoriaFormMixin(
    AdminRequiredMixin, PageTitleMixin, HtmxRedirectMixin, HtmxTemplateMixin, SuccessMessageMixin
):
    """Formulário em modal (HTMX) ou em página própria (sem JavaScript)."""

    model = Categoria
    form_class = CategoriaForm
    template_name = "catalogo/categoria_form.html"
    partial_template_name = "catalogo/categoria_form.html#formulario"
    success_url = reverse_lazy("catalogo:categoria_lista")


class CategoriaCreateView(_CategoriaFormMixin, AuditoriaMixin, CreateView):
    page_title = "Nova categoria"
    breadcrumbs = [("Categorias", "catalogo:categoria_lista"), ("Nova", None)]
    success_message = "Categoria “%(nome)s” criada."


class CategoriaUpdateView(_CategoriaFormMixin, UpdateView):
    page_title = "Editar categoria"
    breadcrumbs = [("Categorias", "catalogo:categoria_lista"), ("Editar", None)]
    success_message = "Categoria “%(nome)s” salva."


class CategoriaMoverView(AdminRequiredMixin, View):
    """Sobe/desce a categoria. Responde com a lista (o HTMX troca só a tabela)."""

    def post(self, request, pk):
        categoria = get_object_or_404(Categoria, pk=pk)
        direcao = request.POST.get("direcao")
        if direcao not in ("cima", "baixo"):
            return HttpResponseBadRequest("Informe direcao=cima ou direcao=baixo.")
        mover_categoria(categoria, direcao)
        return redirect("catalogo:categoria_lista")
