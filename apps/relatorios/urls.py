from django.urls import path

from . import views

app_name = "relatorios"

urlpatterns = [
    path("", views.RelatoriosInicioView.as_view(), name="inicio"),
    path("vendas/", views.RelatorioVendasView.as_view(), name="vendas"),
    path("produtos/", views.RelatorioProdutosView.as_view(), name="produtos"),
    path("financeiro/", views.RelatorioFinanceiroView.as_view(), name="financeiro"),
    path("estoque/", views.RelatorioEstoqueView.as_view(), name="estoque"),
    path("clientes/", views.RelatorioClientesView.as_view(), name="clientes"),
    path("projecoes/", views.RelatorioProjecoesView.as_view(), name="projecoes"),
]
