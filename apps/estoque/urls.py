from django.urls import path

from . import views

app_name = "estoque"

urlpatterns = [
    path("", views.AlertasView.as_view(), name="inicio"),
    # Entradas
    path("entradas/", views.EntradaListView.as_view(), name="entrada_lista"),
    path("entradas/nova/", views.EntradaCreateView.as_view(), name="entrada_nova"),
    path("entradas/<int:pk>/", views.EntradaDetailView.as_view(), name="entrada_detalhe"),
    path("entradas/<int:pk>/editar/", views.EntradaUpdateView.as_view(), name="entrada_editar"),
    path("entradas/<int:pk>/bipar/", views.EntradaBiparView.as_view(), name="entrada_bipar"),
    path(
        "entradas/<int:pk>/produto-rapido/",
        views.EntradaProdutoRapidoView.as_view(),
        name="entrada_produto_rapido",
    ),
    path(
        "entradas/<int:pk>/itens/<int:item_pk>/",
        views.EntradaItemView.as_view(),
        name="entrada_item",
    ),
    path(
        "entradas/<int:pk>/itens/<int:item_pk>/remover/",
        views.EntradaItemRemoverView.as_view(),
        name="entrada_item_remover",
    ),
    path(
        "entradas/<int:pk>/confirmar/",
        views.EntradaConfirmarView.as_view(),
        name="entrada_confirmar",
    ),
    path(
        "entradas/<int:pk>/cancelar/", views.EntradaCancelarView.as_view(), name="entrada_cancelar"
    ),
    # Saídas, ajustes e movimentações
    path("ajustes/novo/", views.AjusteCreateView.as_view(), name="ajuste_novo"),
    path("movimentacoes/", views.MovimentoListView.as_view(), name="movimento_lista"),
    path("produtos/<int:pk>/movimentacoes/", views.MovimentoListView.as_view(), name="kardex"),
    # Inventário
    path("inventarios/", views.InventarioListView.as_view(), name="inventario_lista"),
    path("inventarios/novo/", views.InventarioCreateView.as_view(), name="inventario_novo"),
    path("inventarios/<int:pk>/", views.InventarioDetailView.as_view(), name="inventario_detalhe"),
    path(
        "inventarios/<int:pk>/contar/",
        views.InventarioContarView.as_view(),
        name="inventario_contar",
    ),
    path(
        "inventarios/<int:pk>/itens/<int:item_pk>/",
        views.InventarioItemView.as_view(),
        name="inventario_item",
    ),
    path(
        "inventarios/<int:pk>/revisar/",
        views.InventarioRevisarView.as_view(),
        name="inventario_revisar",
    ),
    path(
        "inventarios/<int:pk>/cancelar/",
        views.InventarioCancelarView.as_view(),
        name="inventario_cancelar",
    ),
    # Fornecedores
    path("fornecedores/", views.FornecedorListView.as_view(), name="fornecedor_lista"),
    path("fornecedores/novo/", views.FornecedorCreateView.as_view(), name="fornecedor_novo"),
    path(
        "fornecedores/<int:pk>/editar/",
        views.FornecedorUpdateView.as_view(),
        name="fornecedor_editar",
    ),
]
