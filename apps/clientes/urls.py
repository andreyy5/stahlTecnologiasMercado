from django.urls import path

from . import views

app_name = "clientes"

urlpatterns = [
    path("", views.ClienteListView.as_view(), name="cliente_lista"),
    path("novo/", views.ClienteCreateView.as_view(), name="cliente_novo"),
    path("buscar/", views.ClienteBuscarView.as_view(), name="cliente_buscar"),
    path("rapido/", views.ClienteRapidoView.as_view(), name="cliente_rapido"),
    path("<int:pk>/", views.ClienteDetailView.as_view(), name="cliente_detalhe"),
    path("<int:pk>/editar/", views.ClienteUpdateView.as_view(), name="cliente_editar"),
    path("<int:pk>/ativo/", views.ClienteAtivoView.as_view(), name="cliente_ativo"),
]
