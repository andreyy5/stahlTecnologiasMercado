from django.contrib.messages.views import SuccessMessageMixin
from django.db.models import Count, Q
from django.urls import reverse_lazy
from django.views.generic import CreateView, ListView, UpdateView

from apps.core.mixins import AdminRequiredMixin, AuditoriaMixin, PageTitleMixin

from ..forms import FornecedorForm
from ..models import Entrada, Fornecedor

TRILHA = ("Fornecedores", "estoque:fornecedor_lista")


class FornecedorListView(AdminRequiredMixin, PageTitleMixin, ListView):
    template_name = "estoque/fornecedor_lista.html"
    context_object_name = "fornecedores"
    paginate_by = 50
    page_title = "Fornecedores"
    breadcrumbs = [("Estoque", "estoque:inicio"), ("Fornecedores", None)]

    def get_queryset(self):
        fornecedores = Fornecedor.objects.annotate(
            n_entradas=Count("entradas", filter=Q(entradas__status=Entrada.Status.CONFIRMADA))
        ).order_by("-ativo", "nome")
        if termo := self.request.GET.get("q", "").strip():
            fornecedores = fornecedores.filter(
                Q(nome__icontains=termo) | Q(documento__icontains=termo)
            )
        return fornecedores

    def get_context_data(self, **kwargs):
        kwargs["termo"] = self.request.GET.get("q", "").strip()
        return super().get_context_data(**kwargs)


class FornecedorCreateView(
    AdminRequiredMixin, PageTitleMixin, AuditoriaMixin, SuccessMessageMixin, CreateView
):
    form_class = FornecedorForm
    template_name = "estoque/fornecedor_form.html"
    page_title = "Novo fornecedor"
    breadcrumbs = [TRILHA, ("Novo", None)]
    success_message = "Fornecedor “%(nome)s” cadastrado."
    success_url = reverse_lazy("estoque:fornecedor_lista")


class FornecedorUpdateView(AdminRequiredMixin, PageTitleMixin, SuccessMessageMixin, UpdateView):
    model = Fornecedor
    form_class = FornecedorForm
    template_name = "estoque/fornecedor_form.html"
    breadcrumbs = [TRILHA, ("Editar", None)]
    success_message = "Alterações salvas."
    success_url = reverse_lazy("estoque:fornecedor_lista")

    def get_page_title(self):
        return self.object.nome
