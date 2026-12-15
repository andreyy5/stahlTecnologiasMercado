from django.urls import path

from . import views

app_name = "financeiro"

urlpatterns = [
    path("", views.CaixaListView.as_view(), name="inicio"),
    # Caixa
    path("caixa/", views.MeuCaixaView.as_view(), name="caixa"),
    path("caixa/abrir/", views.CaixaAbrirView.as_view(), name="caixa_abrir"),
    path("caixa/<int:pk>/", views.CaixaDetailView.as_view(), name="caixa_detalhe"),
    path("caixa/<int:pk>/movimento/", views.CaixaMovimentoView.as_view(), name="caixa_movimento"),
    path("caixa/<int:pk>/fechar/", views.CaixaFecharView.as_view(), name="caixa_fechar"),
    path("caixa/<int:pk>/imprimir/", views.CaixaImprimirView.as_view(), name="caixa_imprimir"),
    # Formas de pagamento
    path("formas/", views.FormaPagamentoListView.as_view(), name="forma_lista"),
    path("formas/nova/", views.FormaPagamentoCreateView.as_view(), name="forma_nova"),
    path("formas/<int:pk>/", views.FormaPagamentoUpdateView.as_view(), name="forma_editar"),
    # Taxas de cartão
    path("taxas/", views.TaxaCartaoListView.as_view(), name="taxa_lista"),
    path("taxas/nova/", views.TaxaCartaoCreateView.as_view(), name="taxa_nova"),
    path("taxas/simular/", views.TaxaSimularView.as_view(), name="taxa_simular"),
    path("taxas/<int:pk>/", views.TaxaCartaoUpdateView.as_view(), name="taxa_editar"),
    path("taxas/<int:pk>/encerrar/", views.TaxaCartaoEncerrarView.as_view(), name="taxa_encerrar"),
    # Despesas
    path("despesas/", views.DespesaListView.as_view(), name="despesa_lista"),
    path("despesas/nova/", views.DespesaCreateView.as_view(), name="despesa_nova"),
    path("despesas/<int:pk>/", views.DespesaDetailView.as_view(), name="despesa_detalhe"),
    path("despesas/<int:pk>/editar/", views.DespesaUpdateView.as_view(), name="despesa_editar"),
    path("despesas/<int:pk>/pagar/", views.DespesaPagarView.as_view(), name="despesa_pagar"),
    path(
        "despesas/<int:pk>/cancelar/", views.DespesaCancelarView.as_view(), name="despesa_cancelar"
    ),
    path(
        "despesas/<int:pk>/parar-recorrencia/",
        views.DespesaPararRecorrenciaView.as_view(),
        name="despesa_parar_recorrencia",
    ),
    path(
        "despesas/categorias/",
        views.CategoriaDespesaListView.as_view(),
        name="categoria_despesa_lista",
    ),
    path(
        "despesas/categorias/nova/",
        views.CategoriaDespesaCreateView.as_view(),
        name="categoria_despesa_nova",
    ),
    path(
        "despesas/categorias/<int:pk>/",
        views.CategoriaDespesaUpdateView.as_view(),
        name="categoria_despesa_editar",
    ),
    # Fluxo de caixa
    path("fluxo/", views.FluxoCaixaView.as_view(), name="fluxo"),
]
