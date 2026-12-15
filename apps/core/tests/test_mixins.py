from datetime import date
from types import SimpleNamespace

import pytest
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.shortcuts import redirect
from django.views import View
from django.views.generic import TemplateView
from django_htmx.middleware import HtmxDetails

from apps.core.mixins import (
    AdminRequiredMixin,
    AuditoriaMixin,
    CaixaAbertoRequiredMixin,
    FiltroPeriodoMixin,
    HtmxRedirectMixin,
    HtmxTemplateMixin,
    OperadorRequiredMixin,
    PageTitleMixin,
)

from .factories import OperadorFactory

pytestmark = pytest.mark.django_db


def preparar(request, usuario=None, htmx=False, boosted=False):
    if htmx:
        request.META["HTTP_HX_REQUEST"] = "true"
        request.META["HTTP_HX_CURRENT_URL"] = "http://testserver/produtos/?q=agua"
    if boosted:
        request.META["HTTP_HX_BOOSTED"] = "true"
    request.htmx = HtmxDetails(request)
    request.user = usuario or AnonymousUser()
    return request


class ViewAdmin(AdminRequiredMixin, View):
    def get(self, request):
        return HttpResponse("ok")


class ViewOperador(OperadorRequiredMixin, View):
    def get(self, request):
        return HttpResponse("ok")


class ViewQueRedireciona(HtmxRedirectMixin, View):
    def post(self, request):
        return redirect("/destino/")

    def get(self, request):
        return HttpResponse("página")


class TestHtmxRedirect:
    def test_redirect_vira_hx_redirect_no_htmx(self, rf):
        resposta = ViewQueRedireciona.as_view()(preparar(rf.post("/x/"), htmx=True))
        assert resposta.status_code == 200
        assert resposta["HX-Redirect"] == "/destino/"

    def test_sem_htmx_continua_redirect(self, rf):
        resposta = ViewQueRedireciona.as_view()(preparar(rf.post("/x/")))
        assert resposta.status_code == 302

    def test_boosted_continua_redirect(self, rf):
        resposta = ViewQueRedireciona.as_view()(preparar(rf.post("/x/"), htmx=True, boosted=True))
        assert resposta.status_code == 302

    def test_resposta_comum_nao_muda(self, rf):
        resposta = ViewQueRedireciona.as_view()(preparar(rf.get("/x/"), htmx=True))
        assert resposta.content == b"p\xc3\xa1gina"


# ---------------------------------------------------------------- permissão


class TestAdminRequired:
    def test_anonimo_vai_para_o_login(self, rf):
        resposta = ViewAdmin.as_view()(preparar(rf.get("/x/")))
        assert resposta.status_code == 302
        assert resposta["Location"] == "/entrar/?next=/x/"

    def test_anonimo_em_htmx_recebe_hx_redirect(self, rf):
        resposta = ViewAdmin.as_view()(preparar(rf.get("/parcial/"), htmx=True))
        assert resposta["HX-Redirect"] == "/entrar/?next=/produtos/%3Fq%3Dagua"

    def test_operador_recebe_403(self, rf, operador):
        with pytest.raises(PermissionDenied):
            ViewAdmin.as_view()(preparar(rf.get("/x/"), operador))

    def test_admin_passa(self, rf, admin):
        assert ViewAdmin.as_view()(preparar(rf.get("/x/"), admin)).status_code == 200


class TestOperadorRequired:
    def test_operador_e_admin_passam(self, rf, operador, admin):
        for usuario in (operador, admin):
            assert ViewOperador.as_view()(preparar(rf.get("/x/"), usuario)).status_code == 200

    def test_usuario_inativo_nao_passa(self, rf):
        inativo = OperadorFactory(is_active=False)
        with pytest.raises(PermissionDenied):
            ViewOperador.as_view()(preparar(rf.get("/x/"), inativo))


# ---------------------------------------------------------------- caixa aberto

SESSAO_FAKE = object()


def caixa_fake(usuario):
    return SESSAO_FAKE if usuario.username == "com_caixa" else None


class ViewPdv(OperadorRequiredMixin, CaixaAbertoRequiredMixin, View):
    def get(self, request):
        return HttpResponse("pdv" if self.caixa_sessao is SESSAO_FAKE else "?")


class TestCaixaAbertoRequired:
    @pytest.fixture(autouse=True)
    def resolver(self, settings):
        settings.STAHL_CAIXA_ABERTO = "apps.core.tests.test_mixins.caixa_fake"
        settings.STAHL_URL_ABRIR_CAIXA = "/abrir-caixa/"

    def test_sem_caixa_redireciona_para_abrir(self, rf):
        resposta = ViewPdv.as_view()(preparar(rf.get("/pdv/"), OperadorFactory()))
        assert resposta.status_code == 302
        assert resposta["Location"] == "/abrir-caixa/"

    def test_sem_caixa_em_htmx(self, rf):
        resposta = ViewPdv.as_view()(preparar(rf.get("/pdv/"), OperadorFactory(), htmx=True))
        assert resposta["HX-Redirect"] == "/abrir-caixa/"

    def test_com_caixa_expoe_a_sessao(self, rf):
        usuario = OperadorFactory(username="com_caixa")
        resposta = ViewPdv.as_view()(preparar(rf.get("/pdv/"), usuario))
        assert resposta.content == b"pdv"

    def test_sem_resolver_configurado_considera_fechado(self, rf, settings):
        settings.STAHL_CAIXA_ABERTO = ""
        usuario = OperadorFactory(username="com_caixa")
        assert ViewPdv.as_view()(preparar(rf.get("/pdv/"), usuario)).status_code == 302

    def test_anonimo_vai_para_o_login_antes(self, rf):
        resposta = ViewPdv.as_view()(preparar(rf.get("/pdv/")))
        assert resposta["Location"].startswith("/entrar/")


# ---------------------------------------------------------------- apresentação


class ViewParcial(HtmxTemplateMixin, TemplateView):
    template_name = "pagina.html"
    partial_template_name = "pagina.html#tabela"


class TestHtmxTemplate:
    def nomes(self, request):
        view = ViewParcial()
        view.setup(request)
        return view.get_template_names()

    def test_pagina_inteira(self, rf):
        assert self.nomes(preparar(rf.get("/"))) == ["pagina.html"]

    def test_requisicao_htmx_usa_o_parcial(self, rf):
        assert self.nomes(preparar(rf.get("/"), htmx=True)) == ["pagina.html#tabela"]

    def test_hx_boost_usa_a_pagina_inteira(self, rf):
        assert self.nomes(preparar(rf.get("/"), htmx=True, boosted=True)) == ["pagina.html"]


class ViewTitulo(PageTitleMixin, TemplateView):
    page_title = "Editar produto"
    breadcrumbs = [
        ("Configurações", "core:configuracoes"),
        ("Externo", "/externo/"),
        ("Inexistente", "app:nao_existe"),
        ("Editar produto", None),
    ]


def test_page_title_e_breadcrumbs(rf):
    view = ViewTitulo()
    view.setup(preparar(rf.get("/")))
    contexto = view.get_context_data()
    assert contexto["page_title"] == "Editar produto"
    assert contexto["breadcrumbs"] == [
        {"rotulo": "Configurações", "url": "/configuracoes/"},
        {"rotulo": "Externo", "url": "/externo/"},
        {"rotulo": "Inexistente", "url": None},
        {"rotulo": "Editar produto", "url": None},
    ]


class ViewPeriodo(FiltroPeriodoMixin, TemplateView):
    periodo_padrao = "7d"


class TestFiltroPeriodo:
    def periodo(self, rf, query=""):
        view = ViewPeriodo()
        view.setup(preparar(rf.get(f"/?{query}")))
        return view, view.periodo

    def test_padrao_da_view(self, rf):
        _, periodo = self.periodo(rf)
        assert periodo.chave == "7d"

    def test_le_o_periodo_da_url(self, rf):
        _, periodo = self.periodo(rf, "periodo=mes")
        assert periodo.chave == "mes"

    def test_le_datas_personalizadas(self, rf):
        _, periodo = self.periodo(rf, "inicio=2026-12-01&fim=2026-12-05")
        assert (periodo.inicio, periodo.fim) == (date(2026, 12, 1), date(2026, 12, 5))

    def test_expoe_no_contexto(self, rf):
        view, periodo = self.periodo(rf, "periodo=hoje")
        contexto = view.get_context_data()
        assert contexto["periodo"] == periodo
        assert ("hoje", "Hoje") in contexto["periodo_opcoes"]


class _BaseFormValid:
    def form_valid(self, form):
        return "salvo"


class ViewAuditoria(AuditoriaMixin, _BaseFormValid):
    pass


class TestAuditoria:
    def instancia(self, adding=True, criado_por_id=None):
        return SimpleNamespace(
            _state=SimpleNamespace(adding=adding), criado_por_id=criado_por_id, criado_por=None
        )

    def test_preenche_criado_por_ao_criar(self, rf, admin):
        view = ViewAuditoria()
        view.request = preparar(rf.post("/"), admin)
        form = SimpleNamespace(instance=self.instancia())
        assert view.form_valid(form) == "salvo"
        assert form.instance.criado_por == admin

    def test_nao_mexe_ao_editar(self, rf, admin):
        view = ViewAuditoria()
        view.request = preparar(rf.post("/"), admin)
        form = SimpleNamespace(instance=self.instancia(adding=False))
        view.form_valid(form)
        assert form.instance.criado_por is None

    def test_respeita_criado_por_ja_definido(self, rf, admin):
        view = ViewAuditoria()
        view.request = preparar(rf.post("/"), admin)
        form = SimpleNamespace(instance=self.instancia(criado_por_id=999))
        view.form_valid(form)
        assert form.instance.criado_por is None
