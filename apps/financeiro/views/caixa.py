"""Sessões de caixa: abrir, movimentar, fechar às cegas e relatório de fechamento."""

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.views.generic import DetailView, FormView, ListView, TemplateView

from apps.core.mixins import AdminRequiredMixin, OperadorRequiredMixin, PageTitleMixin
from apps.core.templatetags.ui import moeda

from ..forms import AbrirCaixaForm, FecharCaixaForm, MovimentoCaixaForm
from ..models import CaixaSessao, MovimentoCaixa
from ..services import (
    ErroCaixa,
    abrir_caixa,
    caixa_aberto_de,
    despesa_pela_gaveta,
    fechar_caixa,
    formas_conferidas,
    registrar_movimento_caixa,
    resumo_caixa,
)

TRILHA = ("Financeiro", "financeiro:inicio")


def _trilha(usuario, *itens):
    return [TRILHA, *itens] if usuario.is_admin else list(itens)


class SessaoDoUsuarioMixin:
    """Carrega a sessão da URL: o operador só mexe na própria; o admin, em qualquer uma."""

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            self.sessao = get_object_or_404(
                CaixaSessao.objects.select_related("operador", "fechado_por"), pk=kwargs["pk"]
            )
            if not (request.user.is_admin or self.sessao.operador_id == request.user.pk):
                raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)


class CaixaListView(AdminRequiredMixin, PageTitleMixin, ListView):
    """Histórico das sessões, com as diferenças em destaque."""

    template_name = "financeiro/caixa_lista.html"
    context_object_name = "sessoes"
    paginate_by = 30
    page_title = "Caixas"
    breadcrumbs = [("Financeiro", None)]

    def get_queryset(self):
        sessoes = CaixaSessao.objects.select_related("operador").annotate(
            n_movimentos=Count("movimentos")
        )
        if self.request.GET.get("situacao") in CaixaSessao.Status.values:
            sessoes = sessoes.filter(status=self.request.GET["situacao"])
        return sessoes.order_by("-aberto_em", "-pk")

    def get_context_data(self, **kwargs):
        kwargs["situacao"] = self.request.GET.get("situacao", "")
        kwargs["meu_caixa"] = caixa_aberto_de(self.request.user)
        return super().get_context_data(**kwargs)


ACOES = {
    MovimentoCaixa.Tipo.SUPRIMENTO: (
        "arrow-down-to-line",
        "Colocar dinheiro na gaveta",
        "Ex.: troco trazido do banco",
    ),
    MovimentoCaixa.Tipo.SANGRIA: (
        "arrow-up-from-line",
        "Tirar dinheiro da gaveta",
        "Ex.: levado para o cofre",
    ),
    MovimentoCaixa.Tipo.DESPESA: (
        "receipt",
        "Pagar uma conta com dinheiro da gaveta",
        "Ex.: gás, frete, conserto (obrigatório)",
    ),
}


def acoes_movimento() -> list[dict]:
    """Um modal por tipo de movimento, cada um com o próprio formulário (ids únicos)."""
    acoes = []
    for tipo, (icone, titulo, exemplo) in ACOES.items():
        form = MovimentoCaixaForm(initial={"tipo": tipo}, auto_id=f"{tipo}_%s")
        form.fields["descricao"].widget.attrs["placeholder"] = exemplo
        rotulo = "Despesa" if tipo == MovimentoCaixa.Tipo.DESPESA else tipo.label
        acoes.append(
            {"tipo": tipo, "rotulo": rotulo, "icone": icone, "titulo": titulo, "form": form}
        )
    return acoes


class MeuCaixaView(OperadorRequiredMixin, PageTitleMixin, TemplateView):
    """Caixa do usuário logado: abrir, ou movimentar e fechar o que está aberto."""

    template_name = "financeiro/caixa.html"
    page_title = "Meu caixa"

    def get_breadcrumbs(self):
        self.breadcrumbs = _trilha(self.request.user, ("Meu caixa", None))
        return super().get_breadcrumbs()

    def get_context_data(self, **kwargs):
        sessao = caixa_aberto_de(self.request.user)
        kwargs["sessao"] = sessao
        if sessao is None:
            kwargs["form_abrir"] = AbrirCaixaForm()
        else:
            kwargs["movimentos"] = sessao.movimentos.select_related("criado_por")
            kwargs["acoes"] = acoes_movimento()
            if self.request.user.is_admin:
                kwargs["resumo"] = resumo_caixa(sessao)
        return super().get_context_data(**kwargs)


class CaixaAbrirView(OperadorRequiredMixin, FormView):
    form_class = AbrirCaixaForm
    http_method_names = ["post"]

    def form_valid(self, form):
        try:
            abrir_caixa(self.request.user, valor_abertura=form.cleaned_data["valor_abertura"])
        except ErroCaixa as erro:
            messages.error(self.request, str(erro))
        else:
            messages.success(self.request, "Caixa aberto. Boas vendas!")
        return redirect("financeiro:caixa")

    def form_invalid(self, form):
        messages.error(self.request, "Informe o fundo de troco (pode ser zero).")
        return redirect("financeiro:caixa")


class CaixaMovimentoView(OperadorRequiredMixin, SessaoDoUsuarioMixin, FormView):
    """Suprimento, sangria ou despesa paga pela gaveta."""

    form_class = MovimentoCaixaForm
    http_method_names = ["post"]

    def form_valid(self, form):
        dados = form.cleaned_data
        try:
            if dados["tipo"] == MovimentoCaixa.Tipo.DESPESA:
                # Despesa pela gaveta também entra nas Despesas (já paga).
                movimento = despesa_pela_gaveta(
                    self.sessao,
                    dados["valor"],
                    usuario=self.request.user,
                    descricao=dados["descricao"],
                    categoria=dados["categoria"],
                ).movimento_caixa
            else:
                movimento = registrar_movimento_caixa(
                    self.sessao,
                    dados["tipo"],
                    dados["valor"],
                    usuario=self.request.user,
                    descricao=dados["descricao"],
                )
        except ErroCaixa as erro:
            messages.error(self.request, str(erro))
        else:
            rotulo = MovimentoCaixa.Tipo(movimento.tipo).label
            messages.success(self.request, f"{rotulo} de {moeda(movimento.valor)} registrado.")
        return redirect(self.get_success_url())

    def form_invalid(self, form):
        messages.error(self.request, "Informe um valor maior que zero.")
        return redirect(self.get_success_url())

    def get_success_url(self):
        if self.request.POST.get("voltar_para") == "pdv":
            return reverse("vendas:pdv")
        if self.sessao.operador_id == self.request.user.pk:
            return reverse("financeiro:caixa")
        return reverse("financeiro:caixa_detalhe", args=[self.sessao.pk])


class CaixaFecharView(OperadorRequiredMixin, SessaoDoUsuarioMixin, PageTitleMixin, FormView):
    """Fechamento às cegas: o operador informa o que contou sem ver o esperado."""

    form_class = FecharCaixaForm
    template_name = "financeiro/caixa_fechar.html"
    page_title = "Fechar caixa"

    def get(self, request, *args, **kwargs):
        if not self.sessao.aberto:
            return redirect("financeiro:caixa_detalhe", self.sessao.pk)
        return super().get(request, *args, **kwargs)

    def get_breadcrumbs(self):
        self.breadcrumbs = _trilha(
            self.request.user, ("Meu caixa", "financeiro:caixa"), ("Fechar", None)
        )
        return super().get_breadcrumbs()

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "formas": formas_conferidas()}

    def get_context_data(self, **kwargs):
        kwargs["sessao"] = self.sessao
        if self.request.user.is_admin:
            kwargs["resumo"] = resumo_caixa(self.sessao)
        return super().get_context_data(**kwargs)

    def form_valid(self, form):
        try:
            fechar_caixa(
                self.sessao,
                usuario=self.request.user,
                informados=form.informados(),
                observacao=form.cleaned_data["observacao"],
            )
        except ErroCaixa as erro:
            form.add_error(None, str(erro))
            return self.form_invalid(form)
        messages.success(self.request, "Caixa fechado.")
        return redirect("financeiro:caixa_detalhe", self.sessao.pk)


class CaixaDetailView(OperadorRequiredMixin, SessaoDoUsuarioMixin, PageTitleMixin, DetailView):
    """Relatório da sessão. O operador vê o que informou; o esperado e a diferença, só o
    admin (fechamento às cegas)."""

    template_name = "financeiro/caixa_detalhe.html"
    context_object_name = "sessao"

    def get_object(self, queryset=None):
        return self.sessao

    def get_page_title(self):
        return f"Caixa nº {self.sessao.pk}"

    def get_breadcrumbs(self):
        self.breadcrumbs = _trilha(self.request.user, (self.get_page_title(), None))
        return super().get_breadcrumbs()

    def get_context_data(self, **kwargs):
        kwargs.update(_contexto_relatorio(self.sessao, self.request.user))
        return super().get_context_data(**kwargs)


class CaixaImprimirView(OperadorRequiredMixin, SessaoDoUsuarioMixin, TemplateView):
    """Relatório de fechamento para imprimir: cupom (largura da configuração) ou A4/PDF."""

    template_name = "financeiro/caixa_imprimir.html"

    def get_context_data(self, **kwargs):
        kwargs["formato"] = "cupom" if self.request.GET.get("formato") == "cupom" else "a4"
        kwargs.update(_contexto_relatorio(self.sessao, self.request.user))
        return super().get_context_data(**kwargs)


def _contexto_relatorio(sessao, usuario) -> dict:
    ver_esperado = usuario.is_admin
    contexto = {
        "sessao": sessao,
        "ver_esperado": ver_esperado,
        "movimentos": sessao.movimentos.select_related("criado_por", "forma"),
        "conferencias": sessao.conferencias.select_related("forma"),
    }
    if sessao.aberto and ver_esperado:
        contexto["resumo"] = resumo_caixa(sessao)
    return contexto
