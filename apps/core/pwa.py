"""PWA: manifesto, service worker e a página "sem conexão".

O service worker guarda no celular só o visual (CSS, JS, fontes, ícones) e a página offline.
As telas e os dados sempre vêm do servidor: nada de venda ou cliente fica no aparelho.
Públicos: o navegador busca esses arquivos sem a sessão do usuário.
"""

import hashlib
import json
import os

from django.conf import settings
from django.contrib.staticfiles import finders
from django.templatetags.static import static
from django.urls import reverse
from django.views.generic import TemplateView

from .models import Configuracao

# Guardados na instalação: o suficiente para a página offline e as telas abrirem rápido.
PRECACHE = [
    "css/output.css",
    "vendor/inter/inter-latin-wght-normal.woff2",
    "vendor/htmx/htmx.min.js",
    "vendor/alpine/alpine.min.js",
    "js/theme.js",
    "js/app.js",
    "js/scanner.js",
    "js/campo_produto.js",
    "js/pdv.js",
    "img/marca/favicon.svg",
    "img/marca/icone-192.png",
]


def versao_dos_arquivos() -> str:
    """Muda quando um arquivo guardado muda: o celular troca o cache na próxima visita."""
    resumo = hashlib.sha256()
    for caminho in PRECACHE:
        encontrado = finders.find(caminho)
        if encontrado:
            info = os.stat(encontrado)
            resumo.update(f"{caminho}:{info.st_mtime_ns}:{info.st_size}".encode())
    return resumo.hexdigest()[:12]


def pwa_ativo() -> bool:
    """Em desenvolvimento o service worker atrapalharia (CSS e JS mudando a toda hora)."""
    return getattr(settings, "STAHL_PWA", not settings.DEBUG)


class ManifestoView(TemplateView):
    template_name = "pwa/manifest.webmanifest"
    content_type = "application/manifest+json"

    def get_context_data(self, **kwargs):
        return super().get_context_data(configuracao=Configuracao.carregar(), **kwargs)


class ServiceWorkerView(TemplateView):
    template_name = "pwa/sw.js"
    content_type = "application/javascript"

    def get_context_data(self, **kwargs):
        arquivos = [static(caminho) for caminho in PRECACHE]
        return super().get_context_data(
            versao=versao_dos_arquivos(),
            offline=reverse("core:offline"),
            precache_json=json.dumps([reverse("core:offline"), *arquivos]),
            prefixo_static=settings.STATIC_URL
            if settings.STATIC_URL.startswith("/")
            else f"/{settings.STATIC_URL}",
            **kwargs,
        )

    def render_to_response(self, context, **kwargs):
        resposta = super().render_to_response(context, **kwargs)
        resposta["Cache-Control"] = "no-cache"  # o navegador sempre confere se há versão nova
        resposta["Service-Worker-Allowed"] = "/"
        return resposta


class OfflineView(TemplateView):
    template_name = "pwa/offline.html"
