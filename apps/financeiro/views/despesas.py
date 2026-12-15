"""Despesas (contas a pagar), categorias de despesa e fluxo de caixa. Só admin."""

import calendar
from datetime import date

from django.contrib import messages
from django.contrib.messages.views import SuccessMessageMixin
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View
from django.views.generic import (
    CreateView,
    DetailView,
    FormView,
    ListView,
    TemplateView,
    UpdateView,
)

from apps.core.mixins import AdminRequiredMixin, AuditoriaMixin, PageTitleMixin
from apps.core.periodo import somar_meses
from apps.core.templatetags.ui import moeda

from ..forms import CancelarDespesaForm, CategoriaDespesaForm, DespesaForm, PagarDespesaForm
from ..models import CategoriaDespesa, Despesa
from ..services import (
    ErroCaixa,
    Situacao,
    caixa_aberto_de,
    cancelar_despesa,
    despesas_abertas,
    filtrar_situacao,
    fluxo_de_caixa,
    gerar_recorrentes,
    pagar_despesa,
    parar_recorrencia,
)

TRILHA = ("Financeiro", "financeiro:inicio")
MESES = [
    "janeiro",
    "fevereiro",
    "março",
    "abril",
    "maio",
    "junho",
    "julho",
    "agosto",
    "setembro",
    "outubro",
    "novembro",
    "dezembro",
]


def mes_da_query(texto: str | None) -> date:
    """ "2026-12" → 01/12/2026. Inválido ou vazio: o mês atual."""
    try:
        ano, mes = (int(parte) for parte in (texto or "").split("-"))
        return date(ano, mes, 1)
    except ValueError:
        return timezone.localdate().replace(day=1)


def ultimo_dia(mes: date) -> date:
    return mes.replace(day=calendar.monthrange(mes.year, mes.month)[1])


def rotulo_mes(mes: date) -> str:
    return f"{MESES[mes.month - 1].capitalize()} de {mes.year}"


def contexto_mes(mes: date) -> dict:
    return {
        "mes": mes,
        "mes_rotulo": rotulo_mes(mes),
        "mes_param": f"{mes:%Y-%m}",
        "mes_anterior": f"{somar_meses(mes, -1):%Y-%m}",
        "mes_seguinte": f"{somar_meses(mes, 1):%Y-%m}",
        "mes_atual": mes == timezone.localdate().replace(day=1),
    }


def _proxima_url(request, padrao: str) -> str:
    """Volta para a página de onde veio o formulário (lista com filtros ou detalhe)."""
    proxima = request.POST.get("proxima", "")
    if proxima and url_has_allowed_host_and_scheme(proxima, {request.get_host()}):
        return proxima
    return padrao


SITUACOES = [
    ("", "Todas"),
    (Situacao.A_VENCER, "A vencer"),
    (Situacao.VENCIDA, "Vencidas"),
    (Situacao.PAGA, "Pagas"),
    (Situacao.CANCELADA, "Canceladas"),
]


class DespesaListView(AdminRequiredMixin, PageTitleMixin, ListView):
    template_name = "financeiro/despesa_lista.html"
    context_object_name = "despesas"
    paginate_by = 50
    page_title = "Despesas"
    breadcrumbs = [TRILHA, ("Despesas", None)]

    def get(self, request, *args, **kwargs):
        gerar_recorrentes()  # sem agendador: as contas do mês aparecem ao abrir a lista
        self.mes = mes_da_query(request.GET.get("mes"))
        self.situacao = request.GET.get("situacao", "")
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        despesas = Despesa.objects.select_related("categoria", "fornecedor")
        if self.situacao == Situacao.VENCIDA:
            # Vencidas: de qualquer mês, que é o que precisa ser resolvido.
            despesas = filtrar_situacao(despesas, Situacao.VENCIDA)
        else:
            despesas = despesas.filter(vencimento__range=(self.mes, ultimo_dia(self.mes)))
            if self.situacao:
                despesas = filtrar_situacao(despesas, self.situacao)
            else:
                despesas = despesas.filter(cancelada_em__isnull=True)
        if (categoria := self.request.GET.get("categoria", "")).isdigit():
            despesas = despesas.filter(categoria_id=int(categoria))
        return despesas.order_by("vencimento", "pk")

    def get_context_data(self, **kwargs):
        do_mes = Despesa.objects.filter(
            cancelada_em__isnull=True, vencimento__range=(self.mes, ultimo_dia(self.mes))
        )
        resumo = do_mes.aggregate(
            total=Sum("valor"),
            pago=Sum("valor", filter=Q(pago_em__isnull=False)),
            aberto=Sum("valor", filter=Q(pago_em__isnull=True)),
        )
        vencidas = filtrar_situacao(Despesa.objects.all(), Situacao.VENCIDA).aggregate(
            total=Sum("valor"), n=Count("pk")
        )
        kwargs.update(contexto_mes(self.mes))
        kwargs.update(
            resumo=resumo,
            vencidas=vencidas,
            situacoes=SITUACOES,
            situacao=self.situacao,
            categorias=CategoriaDespesa.objects.filter(ativa=True),
            categoria_atual=self.request.GET.get("categoria", ""),
            form_pagar=PagarDespesaForm(initial={"pago_em": timezone.localdate()}),
            caixa_aberto_admin=caixa_aberto_de(self.request.user),
            hoje=timezone.localdate(),
        )
        return super().get_context_data(**kwargs)


class DespesaCreateView(
    AdminRequiredMixin, PageTitleMixin, AuditoriaMixin, SuccessMessageMixin, CreateView
):
    model = Despesa
    form_class = DespesaForm
    template_name = "financeiro/despesa_form.html"
    page_title = "Nova despesa"
    breadcrumbs = [TRILHA, ("Despesas", "financeiro:despesa_lista"), ("Nova", None)]
    success_message = "Despesa “%(descricao)s” lançada."

    def get_initial(self):
        inicial = super().get_initial()
        if self.request.GET.get("mes"):
            mes = mes_da_query(self.request.GET["mes"])
            hoje = timezone.localdate()
            inicial["vencimento"] = hoje if mes == hoje.replace(day=1) else mes
        return inicial

    def form_valid(self, form):
        with transaction.atomic():
            resposta = super().form_valid(form)
            if form.cleaned_data.get("ja_paga"):
                hoje = timezone.localdate()
                pagar_despesa(
                    self.object,
                    usuario=self.request.user,
                    origem=Despesa.Origem.CONTA,
                    pago_em=min(self.object.vencimento, hoje),
                )
        return resposta

    def get_success_url(self):
        if "salvar_e_nova" in self.request.POST:
            return reverse("financeiro:despesa_nova")
        return reverse("financeiro:despesa_lista") + f"?mes={self.object.vencimento:%Y-%m}"


class DespesaUpdateView(AdminRequiredMixin, PageTitleMixin, SuccessMessageMixin, UpdateView):
    model = Despesa
    form_class = DespesaForm
    template_name = "financeiro/despesa_form.html"
    success_message = "Alterações salvas."

    def get_queryset(self):
        return Despesa.objects.filter(cancelada_em__isnull=True)

    def get_page_title(self):
        return f"Editar {self.object.descricao}"

    def get_breadcrumbs(self):
        return [
            {"rotulo": "Financeiro", "url": reverse("financeiro:inicio")},
            {"rotulo": "Despesas", "url": reverse("financeiro:despesa_lista")},
            {"rotulo": "Editar", "url": None},
        ]

    def get_success_url(self):
        return reverse("financeiro:despesa_detalhe", args=[self.object.pk])


class DespesaDetailView(AdminRequiredMixin, PageTitleMixin, DetailView):
    model = Despesa
    template_name = "financeiro/despesa_detalhe.html"
    context_object_name = "despesa"

    def get_queryset(self):
        return Despesa.objects.select_related(
            "categoria",
            "fornecedor",
            "entrada",
            "forma",
            "pago_por",
            "cancelada_por",
            "criado_por",
            "movimento_caixa__sessao",
            "estorno_caixa__sessao",
            "recorrencia_origem",
        )

    def get_page_title(self):
        return self.object.descricao

    def get_breadcrumbs(self):
        return [
            {"rotulo": "Financeiro", "url": reverse("financeiro:inicio")},
            {
                "rotulo": "Despesas",
                "url": reverse("financeiro:despesa_lista") + f"?mes={self.object.vencimento:%Y-%m}",
            },
            {"rotulo": self.object.descricao, "url": None},
        ]

    def get_context_data(self, **kwargs):
        despesa = self.object
        modelo = despesa.recorrencia_origem or despesa
        kwargs["modelo"] = modelo
        kwargs["repeticoes"] = modelo.repeticoes.order_by("-vencimento")[:12]
        kwargs["form_pagar"] = PagarDespesaForm(initial={"pago_em": timezone.localdate()})
        kwargs["form_cancelar"] = CancelarDespesaForm()
        kwargs["caixa_aberto_admin"] = caixa_aberto_de(self.request.user)
        kwargs["hoje"] = timezone.localdate()
        return super().get_context_data(**kwargs)


class DespesaPagarView(AdminRequiredMixin, FormView):
    form_class = PagarDespesaForm
    http_method_names = ["post"]

    def dispatch(self, request, *args, **kwargs):
        self.despesa = get_object_or_404(Despesa, pk=kwargs["pk"])
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        dados = form.cleaned_data
        try:
            pagar_despesa(
                self.despesa,
                usuario=self.request.user,
                origem=dados["origem"],
                pago_em=dados["pago_em"],
                forma=dados["forma"],
            )
        except ErroCaixa as erro:
            messages.error(self.request, str(erro))
        else:
            messages.success(
                self.request, f"“{self.despesa.descricao}” paga ({moeda(self.despesa.valor)})."
            )
        return redirect(self._voltar())

    def form_invalid(self, form):
        messages.error(self.request, "Confira os dados do pagamento.")
        return redirect(self._voltar())

    def _voltar(self):
        padrao = reverse("financeiro:despesa_detalhe", args=[self.despesa.pk])
        return _proxima_url(self.request, padrao)


class DespesaCancelarView(AdminRequiredMixin, FormView):
    form_class = CancelarDespesaForm
    http_method_names = ["post"]

    def dispatch(self, request, *args, **kwargs):
        self.despesa = get_object_or_404(Despesa, pk=kwargs["pk"])
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        try:
            despesa = cancelar_despesa(
                self.despesa, usuario=self.request.user, motivo=form.cleaned_data["motivo"]
            )
        except ErroCaixa as erro:
            messages.error(self.request, str(erro))
        else:
            texto = "Despesa cancelada."
            if despesa.estorno_caixa_id:
                texto += f" {moeda(despesa.valor)} voltaram para a gaveta."
            messages.success(self.request, texto)
        return redirect("financeiro:despesa_detalhe", self.despesa.pk)

    def form_invalid(self, form):
        messages.error(self.request, "Diga o motivo do cancelamento.")
        return redirect("financeiro:despesa_detalhe", self.despesa.pk)


class DespesaPararRecorrenciaView(AdminRequiredMixin, View):
    def post(self, request, pk):
        despesa = get_object_or_404(Despesa, pk=pk)
        parar_recorrencia(despesa)
        messages.success(request, "Pronto: os próximos meses não serão mais lançados.")
        return redirect("financeiro:despesa_detalhe", pk)


# --------------------------------------------------------------------------------------
# Categorias de despesa
# --------------------------------------------------------------------------------------


class CategoriaDespesaListView(AdminRequiredMixin, PageTitleMixin, ListView):
    template_name = "financeiro/categoria_despesa_lista.html"
    context_object_name = "categorias"
    page_title = "Categorias de despesa"
    breadcrumbs = [TRILHA, ("Despesas", "financeiro:despesa_lista"), ("Categorias", None)]

    def get_queryset(self):
        return CategoriaDespesa.objects.annotate(
            n_despesas=Count("despesas", filter=Q(despesas__cancelada_em__isnull=True))
        ).order_by("-ativa", "ordem", "nome")


class CategoriaDespesaCreateView(
    AdminRequiredMixin, PageTitleMixin, AuditoriaMixin, SuccessMessageMixin, CreateView
):
    model = CategoriaDespesa
    form_class = CategoriaDespesaForm
    template_name = "financeiro/form_simples.html"
    page_title = "Nova categoria de despesa"
    breadcrumbs = [TRILHA, ("Categorias", "financeiro:categoria_despesa_lista"), ("Nova", None)]
    success_message = "Categoria “%(nome)s” criada."
    success_url = reverse_lazy("financeiro:categoria_despesa_lista")
    extra_context = {"voltar": reverse_lazy("financeiro:categoria_despesa_lista")}


class CategoriaDespesaUpdateView(
    AdminRequiredMixin, PageTitleMixin, SuccessMessageMixin, UpdateView
):
    model = CategoriaDespesa
    form_class = CategoriaDespesaForm
    template_name = "financeiro/form_simples.html"
    breadcrumbs = [TRILHA, ("Categorias", "financeiro:categoria_despesa_lista"), ("Editar", None)]
    success_message = "Alterações salvas."
    success_url = reverse_lazy("financeiro:categoria_despesa_lista")
    extra_context = {"voltar": reverse_lazy("financeiro:categoria_despesa_lista")}

    def get_page_title(self):
        return self.object.nome


# --------------------------------------------------------------------------------------
# Fluxo de caixa
# --------------------------------------------------------------------------------------


class FluxoCaixaView(AdminRequiredMixin, PageTitleMixin, TemplateView):
    """Mês (por dia ou por semana) ou ano (por mês): realizado + previsto."""

    template_name = "financeiro/fluxo.html"
    page_title = "Fluxo de caixa"
    breadcrumbs = [TRILHA, ("Fluxo de caixa", None)]

    def get_context_data(self, **kwargs):
        gerar_recorrentes()
        parametros = self.request.GET
        hoje = timezone.localdate()
        visao = "ano" if parametros.get("visao") == "ano" else "mes"
        if visao == "ano":
            try:
                ano = int(parametros.get("ano", ""))
            except ValueError:
                ano = hoje.year
            inicio, fim, agrupamento = date(ano, 1, 1), date(ano, 12, 31), "mes"
            kwargs.update(
                ano=ano, ano_anterior=ano - 1, ano_seguinte=ano + 1, titulo_periodo=str(ano)
            )
        else:
            mes = mes_da_query(parametros.get("mes"))
            inicio, fim = mes, ultimo_dia(mes)
            agrupamento = "semana" if parametros.get("agrupar") == "semana" else "dia"
            kwargs.update(contexto_mes(mes), titulo_periodo=rotulo_mes(mes))
        fluxo = fluxo_de_caixa(inicio, fim, agrupamento=agrupamento, hoje=hoje)
        grafico = {
            "rotulos": [linha.rotulo for linha in fluxo.linhas],
            "entradas": [str(linha.entradas) for linha in fluxo.linhas],
            "saidas": [str(linha.saidas) for linha in fluxo.linhas],
            "saidas_previstas": [str(linha.saidas_previstas) for linha in fluxo.linhas],
            "acumulado": [None if linha.futuro else str(linha.acumulado) for linha in fluxo.linhas],
        }
        kwargs.update(
            visao=visao,
            agrupamento=agrupamento,
            fluxo=fluxo,
            dados_grafico=grafico,
            proximas=despesas_abertas()
            .filter(vencimento__gte=hoje)
            .select_related("categoria")
            .order_by("vencimento")[:6],
        )
        return super().get_context_data(**kwargs)
