from django.urls import path

from . import views

app_name = "vendas"

urlpatterns = [
    path("pdv/", views.PdvView.as_view(), name="pdv"),
    path("pdv/buscar/", views.PdvBuscarProdutoView.as_view(), name="pdv_buscar"),
    path("pdv/pix/", views.PdvPixQrView.as_view(), name="pdv_pix"),
    path("pdv/finalizar/", views.PdvFinalizarVendaView.as_view(), name="pdv_finalizar"),
    path("vendas/", views.VendaListView.as_view(), name="venda_lista"),
    path("vendas/<int:pk>/", views.VendaDetailView.as_view(), name="venda_detalhe"),
    path("vendas/<int:pk>/cupom/", views.VendaCupomView.as_view(), name="venda_cupom"),
    path("vendas/<int:pk>/cancelar/", views.VendaCancelarView.as_view(), name="venda_cancelar"),
]
