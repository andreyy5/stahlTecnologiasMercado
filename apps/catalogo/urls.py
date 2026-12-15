from django.urls import path

from . import views

app_name = "catalogo"

urlpatterns = [
    path("", views.ProdutoListView.as_view(), name="produto_lista"),
    path("novo/", views.ProdutoCreateView.as_view(), name="produto_novo"),
    path("<int:pk>/", views.ProdutoDetailView.as_view(), name="produto_detalhe"),
    path("<int:pk>/editar/", views.ProdutoUpdateView.as_view(), name="produto_editar"),
    path("<int:pk>/ativo/", views.ProdutoAtivoView.as_view(), name="produto_ativo"),
    path("<int:pk>/favorito/", views.ProdutoFavoritoView.as_view(), name="produto_favorito"),
    path("<int:pk>/embalagens/", views.EmbalagemCreateView.as_view(), name="embalagem_nova"),
    path(
        "<int:pk>/embalagens/<int:embalagem_pk>/remover/",
        views.EmbalagemDesativarView.as_view(),
        name="embalagem_remover",
    ),
    path("buscar/", views.ProdutoBuscarView.as_view(), name="produto_buscar"),
    path(
        "verificar-codigo/",
        views.ProdutoVerificarCodigoView.as_view(),
        name="produto_verificar_codigo",
    ),
    path("importar/", views.ProdutoImportarView.as_view(), name="produto_importar"),
    path(
        "importar/conferir/",
        views.ProdutoImportarPreviaView.as_view(),
        name="produto_importar_previa",
    ),
    path(
        "importar/confirmar/",
        views.ProdutoImportarConfirmarView.as_view(),
        name="produto_importar_confirmar",
    ),
    path(
        "importar/modelo.csv",
        views.ProdutoImportarModeloView.as_view(),
        name="produto_importar_modelo",
    ),
    path("categorias/", views.CategoriaListView.as_view(), name="categoria_lista"),
    path("categorias/nova/", views.CategoriaCreateView.as_view(), name="categoria_nova"),
    path(
        "categorias/<int:pk>/editar/",
        views.CategoriaUpdateView.as_view(),
        name="categoria_editar",
    ),
    path(
        "categorias/<int:pk>/mover/",
        views.CategoriaMoverView.as_view(),
        name="categoria_mover",
    ),
]
