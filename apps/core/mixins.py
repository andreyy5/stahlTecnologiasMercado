"""Mixins de Class-Based Views do projeto (ver CLAUDE.md §3.1).

Ordem de herança: permissão primeiro, depois os demais mixins e, por último, a view genérica.
    class ProdutoUpdateView(AdminRequiredMixin, PageTitleMixin, HtmxTemplateMixin,
                            SuccessMessageMixin, UpdateView): ...

Mensagens de sucesso: use o SuccessMessageMixin do próprio Django. As mensagens viram toast
tanto em páginas inteiras (base.html) quanto em respostas HTMX (HtmxMensagensMiddleware).
"""

from django.conf import settings
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.contrib.auth.views import redirect_to_login
from django.shortcuts import redirect, resolve_url
from django.urls import NoReverseMatch, reverse
from django.utils.module_loading import import_string
from django_htmx.http import HttpResponseClientRedirect

from .periodo import OPCOES_PERIODO, periodo_da_query

# ---------------------------------------------------------------- permissão


class PapelRequiredMixin(LoginRequiredMixin, UserPassesTestMixin):
    """Base dos mixins de papel: exige login e um teste de papel (test_func).

    Anônimo vai para o login (em HTMX, com HX-Redirect para trocar a página inteira);
    logado sem permissão recebe 403.
    """

    def handle_no_permission(self):
        request = self.request
        if not request.user.is_authenticated and getattr(request, "htmx", False):
            proxima = request.htmx.current_url_abs_path or request.get_full_path()
            login = redirect_to_login(proxima, resolve_url(self.get_login_url()))
            return HttpResponseClientRedirect(login.url)
        return super().handle_no_permission()


class AdminRequiredMixin(PapelRequiredMixin):
    """Somente Dono/Admin."""

    def test_func(self):
        return self.request.user.is_admin


class OperadorRequiredMixin(PapelRequiredMixin):
    """Qualquer usuário ativo com papel de operador ou admin."""

    def test_func(self):
        usuario = self.request.user
        return usuario.is_active and (usuario.is_admin or usuario.papel == usuario.Papel.OPERADOR)


class CaixaAbertoRequiredMixin:
    """Exige caixa aberto pelo usuário logado; senão, manda para "Abrir caixa".

    A sessão encontrada fica em `self.caixa_sessao`. A busca é feita pela função indicada
    em settings.STAHL_CAIXA_ABERTO (recebe o usuário, devolve a sessão ou None), que a
    Fase 3 liga ao app financeiro. Use depois de um mixin de permissão.
    """

    url_abrir_caixa: str | None = None

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            self.caixa_sessao = self.obter_caixa_aberto()
            if self.caixa_sessao is None:
                destino = resolve_url(self.url_abrir_caixa or settings.STAHL_URL_ABRIR_CAIXA)
                if getattr(request, "htmx", False):
                    return HttpResponseClientRedirect(destino)
                return redirect(destino)
        return super().dispatch(request, *args, **kwargs)

    def obter_caixa_aberto(self):
        caminho = getattr(settings, "STAHL_CAIXA_ABERTO", "")
        if not caminho:
            return None
        return import_string(caminho)(self.request.user)


# ---------------------------------------------------------------- apresentação


class HtmxTemplateMixin:
    """Mesma CBV para a página inteira e para o fragmento HTMX.

    Em requisições HTMX (que não sejam hx-boost) renderiza `partial_template_name`.
    Com os template partials do Django 6, o parcial pode ser um trecho da própria página:
        template_name = "catalogo/produto_lista.html"
        partial_template_name = "catalogo/produto_lista.html#tabela"
    """

    partial_template_name: str | None = None

    def get_template_names(self):
        htmx = getattr(self.request, "htmx", None)
        if htmx and not htmx.boosted and self.partial_template_name:
            return [self.partial_template_name]
        return super().get_template_names()


class HtmxRedirectMixin:
    """Em requisições HTMX, o redirect de sucesso vira HX-Redirect: a página inteira navega,
    em vez de o fragmento (ex.: o corpo de um modal) receber a página de destino.

    As mensagens do Django ficam para a próxima página (o middleware não as consome).
    """

    def dispatch(self, request, *args, **kwargs):
        resposta = super().dispatch(request, *args, **kwargs)
        htmx = getattr(request, "htmx", None)
        if htmx and not htmx.boosted and resposta.status_code in (301, 302, 303, 307, 308):
            return HttpResponseClientRedirect(resposta["Location"])
        return resposta


class PageTitleMixin:
    """Injeta `page_title` e `breadcrumbs` no contexto.

    breadcrumbs = [("Produtos", "catalogo:produto_lista"), ("Novo produto", None)]
    O segundo item de cada par é o nome de uma URL, uma URL pronta ou None (item atual).
    """

    page_title: str = ""
    breadcrumbs: list[tuple[str, str | None]] = []

    def get_page_title(self) -> str:
        return self.page_title

    def get_breadcrumbs(self) -> list[dict]:
        return [{"rotulo": rotulo, "url": _resolver_url(url)} for rotulo, url in self.breadcrumbs]

    def get_context_data(self, **kwargs):
        kwargs.setdefault("page_title", self.get_page_title())
        kwargs.setdefault("breadcrumbs", self.get_breadcrumbs())
        return super().get_context_data(**kwargs)


def _resolver_url(url: str | None) -> str | None:
    if not url or "/" in url:
        return url
    try:
        return reverse(url)
    except NoReverseMatch:
        return None


class FiltroPeriodoMixin:
    """Lê ?periodo= (hoje, ontem, 7d, 30d, mes, mes_passado) ou ?inicio=&fim= e expõe
    `self.periodo` (apps.core.periodo.Periodo). Inválido cai no `periodo_padrao`."""

    periodo_padrao = "30d"

    def setup(self, request, *args, **kwargs):
        super().setup(request, *args, **kwargs)
        self.periodo = periodo_da_query(request.GET, padrao=self.periodo_padrao)

    def get_context_data(self, **kwargs):
        kwargs.setdefault("periodo", self.periodo)
        kwargs.setdefault("periodo_opcoes", OPCOES_PERIODO)
        return super().get_context_data(**kwargs)


class AuditoriaMixin:
    """Preenche `criado_por` com o usuário logado ao criar um registro (CreateView)."""

    def form_valid(self, form):
        instancia = form.instance
        if (
            instancia._state.adding
            and hasattr(instancia, "criado_por_id")
            and instancia.criado_por_id is None
        ):
            instancia.criado_por = self.request.user
        return super().form_valid(form)
