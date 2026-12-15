"""Histórico de vendas, detalhe, cancelamento e cupom."""

from django import forms
from django.contrib import messages
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404, redirect
from django.views.generic import DetailView, FormView, ListView

from apps.core.mixins import FiltroPeriodoMixin, OperadorRequiredMixin, PageTitleMixin
from apps.core.texto import normalizar_busca

from ..models import Venda
from ..services import ErroVenda, cancelar_venda


def vendas_visiveis(usuario):
    """Admin vê todas; o operador, só as próprias."""
    vendas = Venda.objects.select_related("operador", "caixa_sessao", "cliente")
    return vendas if usuario.is_admin else vendas.filter(operador=usuario)


class VendaListView(OperadorRequiredMixin, PageTitleMixin, FiltroPeriodoMixin, ListView):
    template_name = "vendas/venda_lista.html"
    context_object_name = "vendas"
    paginate_by = 50
    page_title = "Vendas"
    breadcrumbs = [("Vendas", None)]
    periodo_padrao = "hoje"

    def get_queryset(self):
        inicio, fim = self.periodo.intervalo()
        vendas = vendas_visiveis(self.request.user).filter(
            finalizada_em__gte=inicio, finalizada_em__lt=fim
        )
        if self.request.GET.get("situacao") in Venda.Status.values:
            vendas = vendas.filter(status=self.request.GET["situacao"])
        if termo := self.request.GET.get("q", "").strip():
            filtro = Q(itens__descricao__icontains=termo)
            if palavras := normalizar_busca(termo).split():
                por_cliente = Q()
                for palavra in palavras:
                    por_cliente &= Q(cliente__nome_busca__contains=palavra)
                filtro |= por_cliente
            if termo.isdigit():
                filtro |= Q(pk=int(termo))
            vendas = vendas.filter(filtro).distinct()
        return vendas.annotate(n_itens=Count("itens")).order_by("-finalizada_em", "-pk")

    def get_context_data(self, **kwargs):
        inicio, fim = self.periodo.intervalo()
        finalizadas = vendas_visiveis(self.request.user).filter(
            finalizada_em__gte=inicio, finalizada_em__lt=fim, status=Venda.Status.FINALIZADA
        )
        resumo = finalizadas.aggregate(total=Sum("total"), quantidade=Count("pk"))
        if resumo["quantidade"]:
            resumo["ticket"] = resumo["total"] / resumo["quantidade"]
        kwargs["resumo"] = resumo
        kwargs["situacao"] = self.request.GET.get("situacao", "")
        kwargs["termo"] = self.request.GET.get("q", "").strip()
        return super().get_context_data(**kwargs)


class VendaAcessoMixin:
    def get_queryset(self):
        return vendas_visiveis(self.request.user).select_related(
            "cancelada_por", "desconto_autorizado_por"
        )


class VendaDetailView(OperadorRequiredMixin, VendaAcessoMixin, PageTitleMixin, DetailView):
    template_name = "vendas/venda_detalhe.html"
    context_object_name = "venda"
    breadcrumbs = [("Vendas", "vendas:venda_lista"), ("Detalhe", None)]

    def get_page_title(self):
        return str(self.object)

    def get_context_data(self, **kwargs):
        venda = self.object
        itens = list(venda.itens.select_related("produto"))
        pagamentos = list(venda.pagamentos.select_related("forma"))
        kwargs["itens"] = itens
        kwargs["pagamentos"] = pagamentos
        kwargs["form_cancelar"] = CancelarVendaForm()
        if self.request.user.is_admin:
            custo = sum((i.custo_total for i in itens), 0)
            taxas = sum((p.taxa_valor for p in pagamentos), 0)
            kwargs["custo"] = custo
            kwargs["taxas"] = taxas
            kwargs["lucro"] = venda.total - taxas - custo
        return super().get_context_data(**kwargs)


class VendaCupomView(OperadorRequiredMixin, VendaAcessoMixin, DetailView):
    """Cupom não fiscal (largura da bobina da configuração)."""

    template_name = "vendas/cupom.html"
    context_object_name = "venda"

    def get_context_data(self, **kwargs):
        kwargs["itens"] = self.object.itens.all()
        kwargs["pagamentos"] = self.object.pagamentos.select_related("forma")
        kwargs["imprimir"] = self.request.GET.get("imprimir") == "1"
        return super().get_context_data(**kwargs)


class CancelarVendaForm(forms.Form):
    motivo = forms.CharField(
        label="Motivo",
        max_length=150,
        widget=forms.TextInput(attrs={"placeholder": "Ex.: cliente desistiu, cobrado em dobro"}),
    )
    pin = forms.CharField(
        label="PIN do administrador",
        required=False,
        max_length=8,
        widget=forms.PasswordInput(attrs={"inputmode": "numeric", "autocomplete": "off"}),
    )


class VendaCancelarView(OperadorRequiredMixin, FormView):
    form_class = CancelarVendaForm
    http_method_names = ["post"]

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            self.venda = get_object_or_404(vendas_visiveis(request.user), pk=kwargs["pk"])
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        try:
            cancelar_venda(
                self.venda,
                usuario=self.request.user,
                motivo=form.cleaned_data["motivo"],
                pin=form.cleaned_data["pin"],
            )
        except ErroVenda as erro:
            messages.error(self.request, str(erro))
        else:
            messages.success(self.request, f"Venda nº {self.venda.numero} cancelada.")
        return redirect("vendas:venda_detalhe", self.venda.pk)

    def form_invalid(self, form):
        messages.error(self.request, "Diga o motivo do cancelamento.")
        return redirect("vendas:venda_detalhe", self.venda.pk)
