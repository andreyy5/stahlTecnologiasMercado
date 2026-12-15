from django.contrib import messages
from django.contrib.messages.views import SuccessMessageMixin
from django.core.paginator import Paginator
from django.db.models import Count, F, Max, Q, Sum
from django.http import HttpResponseBadRequest, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View
from django.views.generic import CreateView, DetailView, ListView, UpdateView

from apps.core.mixins import (
    AdminRequiredMixin,
    AuditoriaMixin,
    HtmxRedirectMixin,
    HtmxTemplateMixin,
    OperadorRequiredMixin,
    PageTitleMixin,
)

from .forms import ClienteForm, ClienteRapidoForm
from .models import Cliente
from .services import buscar_clientes, definir_ativo, estatisticas_cliente, filtro_por_termo

FILTROS = [("", "Ativos"), ("inativos", "Inativos")]
ORDENS = [
    ("nome", "Nome", ["nome"]),
    ("recentes", "Comprou por último", [F("ultima_compra").desc(nulls_last=True), "nome"]),
    ("frequencia", "Mais compras", ["-n_compras", "nome"]),
    ("valor", "Maior valor", [F("total_gasto").desc(nulls_last=True), "nome"]),
]
FINALIZADA = Q(vendas__status="finalizada")


class ClienteListView(OperadorRequiredMixin, PageTitleMixin, HtmxTemplateMixin, ListView):
    template_name = "clientes/cliente_lista.html"
    partial_template_name = "clientes/cliente_lista.html#resultados"
    context_object_name = "clientes"
    paginate_by = 30
    page_title = "Clientes"
    breadcrumbs = [("Clientes", None)]

    def get_queryset(self):
        parametros = self.request.GET
        inativos = parametros.get("filtro") == "inativos"
        clientes = Cliente.objects.filter(ativo=not inativos).annotate(
            n_compras=Count("vendas", filter=FINALIZADA),
            total_gasto=Sum("vendas__total", filter=FINALIZADA),
            ultima_compra=Max("vendas__finalizada_em", filter=FINALIZADA),
        )
        if termo := parametros.get("q", "").strip():
            clientes = clientes.filter(filtro_por_termo(termo))
        ordem = next((o for o in ORDENS if o[0] == parametros.get("ordem")), ORDENS[0])
        return clientes.order_by(*ordem[2])

    def get_context_data(self, **kwargs):
        parametros = self.request.GET
        termo = parametros.get("q", "").strip()
        return super().get_context_data(
            termo=termo,
            filtros=FILTROS,
            filtro=parametros.get("filtro", ""),
            ordens=[(chave, rotulo) for chave, rotulo, _ in ORDENS],
            ordem=parametros.get("ordem", "nome"),
            filtrando=bool(termo or parametros.get("filtro")),
            **kwargs,
        )


class ClienteDetailView(OperadorRequiredMixin, PageTitleMixin, DetailView):
    model = Cliente
    template_name = "clientes/cliente_detalhe.html"
    context_object_name = "cliente"

    def get_page_title(self):
        return self.object.nome

    def get_breadcrumbs(self):
        return [
            {"rotulo": "Clientes", "url": reverse("clientes:cliente_lista")},
            {"rotulo": self.object.nome, "url": None},
        ]

    def get_context_data(self, **kwargs):
        cliente = self.object
        vendas = cliente.vendas.select_related("operador").annotate(n_itens=Count("itens"))
        pagina = Paginator(vendas.order_by("-finalizada_em", "-pk"), 20).get_page(
            self.request.GET.get("page")
        )
        kwargs["estatisticas"] = estatisticas_cliente(cliente)
        kwargs["page_obj"] = pagina
        kwargs["vendas"] = pagina.object_list
        return super().get_context_data(**kwargs)


class ClienteFormMixin:
    model = Cliente
    form_class = ClienteForm
    template_name = "clientes/cliente_form.html"

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["usuario"] = self.request.user
        return kwargs

    def get_success_url(self):
        return reverse("clientes:cliente_detalhe", args=[self.object.pk])


class ClienteCreateView(
    OperadorRequiredMixin,
    PageTitleMixin,
    AuditoriaMixin,
    SuccessMessageMixin,
    ClienteFormMixin,
    CreateView,
):
    page_title = "Novo cliente"
    breadcrumbs = [("Clientes", "clientes:cliente_lista"), ("Novo cliente", None)]
    success_message = "Cliente “%(nome)s” cadastrado."

    def get_initial(self):
        inicial = super().get_initial()
        if nome := self.request.GET.get("nome", "").strip():
            inicial["nome"] = nome[:120]
        return inicial


class ClienteUpdateView(
    OperadorRequiredMixin, PageTitleMixin, SuccessMessageMixin, ClienteFormMixin, UpdateView
):
    success_message = "Alterações salvas."

    def get_page_title(self):
        return f"Editar {self.object.nome}"

    def get_breadcrumbs(self):
        return [
            {"rotulo": "Clientes", "url": reverse("clientes:cliente_lista")},
            {
                "rotulo": self.object.nome,
                "url": reverse("clientes:cliente_detalhe", args=[self.object.pk]),
            },
            {"rotulo": "Editar", "url": None},
        ]


class ClienteAtivoView(AdminRequiredMixin, HtmxRedirectMixin, View):
    """Inativa ou reativa (cliente nunca é apagado)."""

    def post(self, request, pk):
        cliente = get_object_or_404(Cliente, pk=pk)
        valor = request.POST.get("ativo")
        if valor not in ("0", "1"):
            return HttpResponseBadRequest("Informe ativo=0 ou ativo=1.")
        definir_ativo(cliente, valor == "1")
        if cliente.ativo:
            messages.success(request, "Cliente reativado: volta a aparecer na busca do PDV.")
        else:
            messages.success(request, "Cliente inativado: sai da busca do PDV.")
        return redirect("clientes:cliente_detalhe", pk=cliente.pk)


def cliente_json(cliente: Cliente) -> dict:
    return {
        "id": cliente.pk,
        "nome": cliente.nome,
        "apelido": cliente.apelido,
        "telefone": cliente.telefone,
    }


class ClienteBuscarView(OperadorRequiredMixin, View):
    """Busca rápida: JSON para o PDV (F3) e parcial HTML para a busca global (Ctrl+K)."""

    def get(self, request, *args, **kwargs):
        termo = request.GET.get("q", "").strip()
        clientes = buscar_clientes(termo)
        if request.GET.get("formato") == "json":
            return JsonResponse({"termo": termo, "clientes": [cliente_json(c) for c in clientes]})
        return render(
            request,
            "clientes/parciais/busca_resultados.html",
            {"termo": termo, "clientes": clientes},
        )


class ClienteRapidoView(OperadorRequiredMixin, View):
    """Cadastro rápido do PDV (nome + telefone). Responde JSON."""

    def post(self, request, *args, **kwargs):
        form = ClienteRapidoForm(request.POST)
        if not form.is_valid():
            erros = [e for lista in form.errors.values() for e in lista]
            existente = getattr(form, "existente", None)
            return JsonResponse(
                {
                    "ok": False,
                    "erro": erros[0] if erros else "Confira os dados.",
                    "existente": cliente_json(existente) if existente else None,
                },
                status=422,
            )
        cliente = Cliente.objects.create(
            nome=form.cleaned_data["nome"],
            telefone=form.cleaned_data["telefone"],
            criado_por=request.user,
        )
        return JsonResponse({"ok": True, "cliente": cliente_json(cliente)})
