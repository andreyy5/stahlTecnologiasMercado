"""Entrada de mercadorias: rascunho com o fluxo "bipa e digita", confirmação e cancelamento."""

import json
from decimal import ROUND_HALF_UP, Decimal

from django.contrib import messages
from django.contrib.messages.views import SuccessMessageMixin
from django.db import transaction
from django.db.models import Count
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.template.loader import render_to_string
from django.urls import reverse
from django.views.generic import CreateView, DetailView, FormView, ListView, UpdateView, View

from apps.catalogo.forms import ProdutoRapidoForm
from apps.catalogo.services import interpretar_leitura
from apps.core.mixins import AdminRequiredMixin, AuditoriaMixin, PageTitleMixin
from apps.financeiro.forms import ContaEntradaForm
from apps.financeiro.services import (
    ErroCaixa,
    cancelar_contas_da_entrada,
    lancar_conta_da_entrada,
)

from ..forms import BiparForm, CancelarForm, EntradaForm, ItemEntradaForm
from ..models import Entrada, ItemEntrada
from ..services import (
    ErroEstoque,
    adicionar_item,
    atualizar_item,
    cancelar_entrada,
    confirmar_entrada,
    remover_item,
)

TEMPLATE_DETALHE = "estoque/entrada_detalhe.html"


def _gatilhos(resposta, **eventos):
    resposta["HX-Trigger-After-Settle"] = json.dumps(eventos)
    return resposta


class EntradaListView(AdminRequiredMixin, PageTitleMixin, ListView):
    template_name = "estoque/entrada_lista.html"
    context_object_name = "entradas"
    paginate_by = 25
    page_title = "Entradas de mercadorias"
    breadcrumbs = [("Estoque", "estoque:inicio"), ("Entradas", None)]

    def get_queryset(self):
        entradas = (
            Entrada.objects.select_related("fornecedor")
            .annotate(n_itens=Count("itens"))
            .order_by("-data", "-pk")
        )
        status = self.request.GET.get("status", "")
        if status in Entrada.Status.values:
            entradas = entradas.filter(status=status)
        return entradas

    def get_context_data(self, **kwargs):
        kwargs["status_atual"] = self.request.GET.get("status", "")
        kwargs["status_opcoes"] = Entrada.Status.choices
        return super().get_context_data(**kwargs)


class EntradaCreateView(AdminRequiredMixin, PageTitleMixin, AuditoriaMixin, CreateView):
    form_class = EntradaForm
    template_name = "estoque/entrada_form.html"
    page_title = "Nova entrada"
    breadcrumbs = [
        ("Estoque", "estoque:inicio"),
        ("Entradas", "estoque:entrada_lista"),
        ("Nova", None),
    ]

    def get_success_url(self):
        return reverse("estoque:entrada_detalhe", args=[self.object.pk])


class EntradaUpdateView(AdminRequiredMixin, PageTitleMixin, SuccessMessageMixin, UpdateView):
    form_class = EntradaForm
    template_name = "estoque/entrada_form.html"
    success_message = "Dados da entrada salvos."
    queryset = Entrada.objects.filter(status=Entrada.Status.RASCUNHO)

    def get_page_title(self):
        return f"Editar entrada nº {self.object.pk}"

    def get_breadcrumbs(self):
        return [
            {"rotulo": "Entradas", "url": reverse("estoque:entrada_lista")},
            {"rotulo": f"Nº {self.object.pk}", "url": self.get_success_url()},
            {"rotulo": "Editar", "url": None},
        ]

    def get_success_url(self):
        return reverse("estoque:entrada_detalhe", args=[self.object.pk])


class EntradaDetailView(AdminRequiredMixin, PageTitleMixin, DetailView):
    template_name = TEMPLATE_DETALHE
    context_object_name = "entrada"
    queryset = Entrada.objects.select_related(
        "fornecedor", "criado_por", "confirmada_por", "cancelada_por"
    )

    def get_page_title(self):
        return f"Entrada nº {self.object.pk}"

    def get_breadcrumbs(self):
        return [
            {"rotulo": "Entradas", "url": reverse("estoque:entrada_lista")},
            {"rotulo": f"Nº {self.object.pk}", "url": None},
        ]

    def get_context_data(self, **kwargs):
        kwargs.update(contexto_painel(self.object))
        kwargs["bipar"] = BiparForm()
        kwargs["cancelar"] = CancelarForm()
        kwargs["form_conta"] = ContaEntradaForm(auto_id="conta_%s")
        kwargs["contas"] = self.object.despesas.order_by("pk")
        return super().get_context_data(**kwargs)


def contexto_painel(entrada, **extra):
    itens = entrada.itens.select_related("produto").order_by("-ordem", "-pk")
    return {"entrada": entrada, "itens": itens, **extra}


def render_painel(request, entrada, **extra):
    html = render_to_string(
        f"{TEMPLATE_DETALHE}#painel", contexto_painel(entrada, **extra), request=request
    )
    return HttpResponse(html)


class _EntradaRascunhoMixin:
    def dispatch(self, request, *args, **kwargs):
        self.entrada = get_object_or_404(Entrada, pk=kwargs["pk"], status=Entrada.Status.RASCUNHO)
        return super().dispatch(request, *args, **kwargs)


class EntradaBiparView(AdminRequiredMixin, _EntradaRascunhoMixin, View):
    """Bipou (ou digitou) na entrada: soma ou cria a linha e manda o foco para a quantidade."""

    def post(self, request, *args, **kwargs):
        leitura = interpretar_leitura(
            request.POST.get("codigo", ""), produto_pk=request.POST.get("produto")
        )
        if leitura.produto is not None:
            try:
                item = adicionar_item(self.entrada, leitura.produto, leitura.quantidade)
            except ErroEstoque as erro:
                return render_painel(request, self.entrada, aviso_erro=str(erro))
            resposta = render_painel(request, self.entrada, leitura=leitura, item_lido=item)
            return _gatilhos(resposta, focar=f"q-{item.pk}")

        if leitura.codigo_novo:
            # Produto novo: abre o cadastro rápido sem sair da entrada.
            form = ProdutoRapidoForm(initial={"codigo_barras": leitura.codigo_novo})
            html = render_to_string(
                "estoque/parciais/produto_rapido.html",
                {"form": form, "entrada": self.entrada, "quantidade": leitura.quantidade},
                request=request,
            )
            resposta = HttpResponse(html)
            resposta["HX-Retarget"] = "#modal-produto-corpo"
            resposta["HX-Reswap"] = "innerHTML"
            resposta["HX-Trigger"] = json.dumps({"abrir-dialogo": "modal-produto"})
            return resposta

        return render_painel(request, self.entrada, leitura=leitura)


class EntradaProdutoRapidoView(AdminRequiredMixin, _EntradaRascunhoMixin, CreateView):
    """Cadastro rápido em modal: cria o produto e já põe na entrada."""

    form_class = ProdutoRapidoForm
    template_name = "estoque/parciais/produto_rapido.html"

    def get_context_data(self, **kwargs):
        kwargs["entrada"] = self.entrada
        kwargs["quantidade"] = self._quantidade()
        return super().get_context_data(**kwargs)

    def _quantidade(self) -> Decimal:
        try:
            valor = Decimal(self.request.POST.get("quantidade") or "1")
        except ArithmeticError:
            return Decimal("1")
        return valor if valor > 0 else Decimal("1")

    def form_valid(self, form):
        form.instance.criado_por = self.request.user
        produto = form.save()
        item = adicionar_item(self.entrada, produto, self._quantidade())
        messages.success(self.request, f"Produto “{produto.nome}” cadastrado.")
        resposta = render_painel(self.request, self.entrada, item_lido=item)
        resposta["HX-Retarget"] = "#painel-entrada"
        resposta["HX-Reswap"] = "outerHTML"
        resposta["HX-Trigger"] = json.dumps({"fechar-dialogo": "modal-produto"})
        return _gatilhos(resposta, focar=f"q-{item.pk}")


class EntradaItemView(AdminRequiredMixin, View):
    """Mudou quantidade, custo, total ou validade de uma linha (salva a cada campo)."""

    def post(self, request, pk, item_pk):
        item = get_object_or_404(
            ItemEntrada.objects.select_related("produto", "entrada"),
            pk=item_pk,
            entrada_id=pk,
            entrada__status=Entrada.Status.RASCUNHO,
        )
        campo = request.POST.get("campo", "")
        form = ItemEntradaForm(request.POST)
        erro = ""
        if form.is_valid():
            dados = form.cleaned_data
            custo = dados["custo_unitario"]
            if campo == "total" and dados["total"] is not None and dados["quantidade"]:
                custo = (dados["total"] / dados["quantidade"]).quantize(
                    Decimal("0.0001"), ROUND_HALF_UP
                )
            try:
                atualizar_item(
                    item,
                    quantidade=dados["quantidade"],
                    custo_unitario=custo if custo is not None else item.custo_unitario,
                    validade=dados["validade"],
                    lote=dados["lote"],
                )
            except ErroEstoque as e:
                erro = str(e)
        else:
            erro = "Confira os números desta linha."
        item.refresh_from_db()
        html = render_to_string(
            "estoque/parciais/item_entrada_oob.html",
            {"item": item, "entrada": item.entrada, "campo": campo, "erro": erro},
            request=request,
        )
        return HttpResponse(html)


class EntradaItemRemoverView(AdminRequiredMixin, View):
    def post(self, request, pk, item_pk):
        item = get_object_or_404(
            ItemEntrada, pk=item_pk, entrada_id=pk, entrada__status=Entrada.Status.RASCUNHO
        )
        entrada = item.entrada
        remover_item(item)
        entrada.refresh_from_db()
        return render_painel(request, entrada)


class EntradaConfirmarView(AdminRequiredMixin, _EntradaRascunhoMixin, FormView):
    """Confirma a entrada e, na mesma transação, lança a conta do fornecedor (Despesa)."""

    form_class = ContaEntradaForm
    http_method_names = ["post"]

    def form_valid(self, form):
        dados = form.cleaned_data
        try:
            with transaction.atomic():
                entrada = confirmar_entrada(self.entrada, usuario=self.request.user)
                conta = lancar_conta_da_entrada(
                    entrada,
                    usuario=self.request.user,
                    modo=dados["conta"],
                    vencimento=dados["vencimento"],
                )
        except (ErroEstoque, ErroCaixa) as erro:
            messages.error(self.request, str(erro))
        else:
            texto = "Entrada confirmada e estoque atualizado."
            if conta is not None:
                situacao = "paga" if conta.paga else f"a pagar em {conta.vencimento:%d/%m/%Y}"
                texto += f" Conta do fornecedor lançada nas Despesas ({situacao})."
            messages.success(self.request, texto)
        return redirect("estoque:entrada_detalhe", self.entrada.pk)

    def form_invalid(self, form):
        erros = [e for lista in form.errors.values() for e in lista]
        messages.error(self.request, erros[0] if erros else "Confira a conta do fornecedor.")
        return redirect("estoque:entrada_detalhe", self.entrada.pk)


class EntradaCancelarView(AdminRequiredMixin, FormView):
    form_class = CancelarForm
    http_method_names = ["post"]

    def dispatch(self, request, *args, **kwargs):
        self.entrada = get_object_or_404(
            Entrada,
            pk=kwargs["pk"],
            status__in=[Entrada.Status.RASCUNHO, Entrada.Status.CONFIRMADA],
        )
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        try:
            with transaction.atomic():
                cancelar_entrada(
                    self.entrada, usuario=self.request.user, motivo=form.cleaned_data["motivo"]
                )
                pagas = cancelar_contas_da_entrada(self.entrada, usuario=self.request.user)
        except (ErroEstoque, ErroCaixa) as erro:
            messages.error(self.request, str(erro))
        else:
            texto = "Entrada cancelada."
            if pagas:
                texto += (
                    " A conta já paga ao fornecedor continua nas Despesas: cancele-a lá se o "
                    "dinheiro voltou."
                )
            messages.success(self.request, texto)
        return redirect("estoque:entrada_detalhe", self.entrada.pk)

    def form_invalid(self, form):
        messages.error(self.request, "Informe o motivo do cancelamento.")
        return redirect("estoque:entrada_detalhe", self.entrada.pk)
