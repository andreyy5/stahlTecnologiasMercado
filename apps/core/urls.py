from django.urls import path

from . import pwa, views

app_name = "core"

urlpatterns = [
    path("entrar/", views.EntrarView.as_view(), name="login"),
    path("sair/", views.SairView.as_view(), name="logout"),
    path("conta/tema/", views.TemaView.as_view(), name="tema"),
    path("conta/pin/", views.MeuPinView.as_view(), name="meu_pin"),
    path("conta/senha/", views.MinhaSenhaView.as_view(), name="minha_senha"),
    path("configuracoes/", views.ConfiguracaoView.as_view(), name="configuracoes"),
    path("configuracoes/usuarios/", views.UsuarioListView.as_view(), name="usuario_lista"),
    path("configuracoes/usuarios/novo/", views.UsuarioCreateView.as_view(), name="usuario_novo"),
    path(
        "configuracoes/usuarios/<int:pk>/", views.UsuarioUpdateView.as_view(), name="usuario_editar"
    ),
    path(
        "configuracoes/usuarios/<int:pk>/senha/",
        views.UsuarioSenhaView.as_view(),
        name="usuario_senha",
    ),
    path("ui/", views.StyleguideView.as_view(), name="styleguide"),
    # PWA (públicos: o navegador busca sem a sessão)
    path("manifest.webmanifest", pwa.ManifestoView.as_view(), name="manifesto"),
    path("sw.js", pwa.ServiceWorkerView.as_view(), name="service_worker"),
    path("offline/", pwa.OfflineView.as_view(), name="offline"),
]
