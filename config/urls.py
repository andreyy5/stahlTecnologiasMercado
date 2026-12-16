from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path, re_path

admin.site.site_header = "Stahl Tecnologias"
admin.site.site_title = "Stahl"
admin.site.index_title = "Administração técnica"

urlpatterns = [
    path("", include("apps.painel.urls")),
    path("", include("apps.core.urls")),
    path("produtos/", include("apps.catalogo.urls")),
    path("estoque/", include("apps.estoque.urls")),
    path("financeiro/", include("apps.financeiro.urls")),
    path("clientes/", include("apps.clientes.urls")),
    path("relatorios/", include("apps.relatorios.urls")),
    path("", include("apps.vendas.urls")),
    path("admin/", admin.site.urls),
]

if settings.STAHL_SERVIR_ARQUIVOS:
    from apps.core.arquivos import ArquivoEstaticoView, ArquivoMidiaView

    urlpatterns += [
        re_path(r"^static/(?P<caminho>.+)$", ArquivoEstaticoView.as_view()),
        re_path(r"^media/(?P<caminho>.+)$", ArquivoMidiaView.as_view()),
    ]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
    if "django_browser_reload" in settings.INSTALLED_APPS:
        urlpatterns.append(path("__reload__/", include("django_browser_reload.urls")))
    if "debug_toolbar" in settings.INSTALLED_APPS:
        from debug_toolbar.toolbar import debug_toolbar_urls

        urlpatterns += debug_toolbar_urls()
