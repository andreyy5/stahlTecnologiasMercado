"""Formas de pagamento e taxas de cartão (com simulador)."""

from django.contrib import messages
from django.contrib.messages.views import SuccessMessageMixin
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse_lazy
from django.views import View
from django.views.generic import CreateView, ListView, TemplateView, UpdateView

from apps.core.mixins import AdminRequiredMixin, AuditoriaMixin, PageTitleMixin

from ..forms import FormaPagamentoForm, SimuladorForm, TaxaCartaoForm
from ..models import FormaPagamento, TaxaCartao
from ..services import encerrar_taxa, simular

TRILHA = ("Financeiro", "financeiro:inicio")
TRILHA_FORMAS = ("Formas de pagamento", "financeiro:forma_lista")
TRILHA_TAXAS = ("Taxas de cartão", "financeiro:taxa_lista")


class FormaPagamentoListView(AdminRequiredMixin, PageTitleMixin, ListView):
    template_name = "financeiro/forma_lista.html"
    context_object_name = "formas"
    page_title = "Formas de pagamento"
    breadcrumbs = [TRILHA, ("Formas de pagamento", None)]

    def get_queryset(self):
        return FormaPagamento.objects.order_by("-ativa", "ordem", "nome")


class FormaPagamentoCreateView(
    AdminRequiredMixin, PageTitleMixin, AuditoriaMixin, SuccessMessageMixin, CreateView
):
    form_class = FormaPagamentoForm
    template_name = "financeiro/form_simples.html"
    page_title = "Nova forma de pagamento"
    breadcrumbs = [TRILHA, TRILHA_FORMAS, ("Nova", None)]
    success_message = "Forma “%(nome)s” cadastrada."
    success_url = reverse_lazy("financeiro:forma_lista")
    extra_context = {"voltar": reverse_lazy("financeiro:forma_lista")}


class FormaPagamentoUpdateView(AdminRequiredMixin, PageTitleMixin, SuccessMessageMixin, UpdateView):
    model = FormaPagamento
    form_class = FormaPagamentoForm
    template_name = "financeiro/form_simples.html"
    breadcrumbs = [TRILHA, TRILHA_FORMAS, ("Editar", None)]
    success_message = "Alterações salvas."
    success_url = reverse_lazy("financeiro:forma_lista")
    extra_context = {"voltar": reverse_lazy("financeiro:forma_lista")}

    def get_page_title(self):
        return self.object.nome


class TaxaCartaoListView(AdminRequiredMixin, PageTitleMixin, ListView):
    template_name = "financeiro/taxa_lista.html"
    context_object_name = "taxas"
    page_title = "Taxas de cartão"
    breadcrumbs = [TRILHA, ("Taxas de cartão", None)]

    def get_queryset(self):
        return TaxaCartao.objects.select_related("forma")

    def get_context_data(self, **kwargs):
        kwargs["simulador"] = SimuladorForm()
        return super().get_context_data(**kwargs)


class TaxaSimularView(AdminRequiredMixin, TemplateView):
    """Parcial HTMX: "venda de R$ 100,00 no crédito 3x → você recebe R$ X em DD/MM"."""

    template_name = "financeiro/taxa_lista.html#resultado"

    def get_context_data(self, **kwargs):
        form = SimuladorForm(self.request.GET)
        if form.is_valid():
            dados = form.cleaned_data
            parcelas = min(dados["parcelas"], dados["forma"].parcelas_max)
            kwargs["simulacao"] = simular(
                dados["valor"], dados["forma"], parcelas=parcelas, bandeira=dados["bandeira"]
            )
            kwargs["forma"] = dados["forma"]
            kwargs["parcelas"] = parcelas
        kwargs["simulador"] = form
        return super().get_context_data(**kwargs)


class TaxaCartaoCreateView(
    AdminRequiredMixin, PageTitleMixin, AuditoriaMixin, SuccessMessageMixin, CreateView
):
    form_class = TaxaCartaoForm
    template_name = "financeiro/form_simples.html"
    page_title = "Nova taxa de cartão"
    breadcrumbs = [TRILHA, TRILHA_TAXAS, ("Nova", None)]
    success_message = "Taxa cadastrada."
    success_url = reverse_lazy("financeiro:taxa_lista")
    extra_context = {
        "voltar": reverse_lazy("financeiro:taxa_lista"),
        "intro": "Copie da maquininha ou do app do banco. Faixas de parcelas (ex.: 2x a 6x) "
        "valem para todas as parcelas do intervalo.",
    }


class TaxaCartaoUpdateView(AdminRequiredMixin, PageTitleMixin, SuccessMessageMixin, UpdateView):
    model = TaxaCartao
    form_class = TaxaCartaoForm
    template_name = "financeiro/form_simples.html"
    page_title = "Editar taxa"
    breadcrumbs = [TRILHA, TRILHA_TAXAS, ("Editar", None)]
    success_message = "Alterações salvas."
    success_url = reverse_lazy("financeiro:taxa_lista")
    extra_context = {
        "voltar": reverse_lazy("financeiro:taxa_lista"),
        "intro": "Se a maquininha mudou a taxa, prefira encerrar esta e cadastrar uma nova: "
        "o histórico das vendas antigas continua certo.",
    }


class TaxaCartaoEncerrarView(AdminRequiredMixin, View):
    """Tira a taxa de uso (em vez de apagar)."""

    def post(self, request, pk):
        encerrar_taxa(get_object_or_404(TaxaCartao, pk=pk))
        messages.success(request, "Taxa encerrada. Ela não vale mais para vendas novas.")
        return redirect("financeiro:taxa_lista")
