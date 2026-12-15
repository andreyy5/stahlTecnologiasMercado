from django.urls import path

from . import views

app_name = "core"

urlpatterns = [
    path("entrar/", views.EntrarView.as_view(), name="login"),
    path("sair/", views.SairView.as_view(), name="logout"),
    path("conta/tema/", views.TemaView.as_view(), name="tema"),
    path("conta/pin/", views.MeuPinView.as_view(), name="meu_pin"),
    path("configuracoes/", views.ConfiguracaoView.as_view(), name="configuracoes"),
    path("ui/", views.StyleguideView.as_view(), name="styleguide"),
]
