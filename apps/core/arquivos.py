"""Arquivos entregues pelo próprio Django no servidor da loja (sem nginx).

Só entram nas URLs com `STAHL_SERVIR_ARQUIVOS` (settings `loja`). Em desenvolvimento quem
serve é o runserver.
"""

from django.conf import settings
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.views import View
from django.views.static import serve


class ArquivoEstaticoView(View):
    """CSS, JS, fontes e ícones. Públicos: a tela de login precisa deles."""

    def get(self, request, caminho):
        resposta = serve(request, caminho, document_root=settings.STATIC_ROOT)
        # Sem nome com hash: o navegador confere (304) e pega a versão nova depois de atualizar.
        resposta["Cache-Control"] = "no-cache"
        return resposta


class ArquivoMidiaView(LoginRequiredMixin, View):
    """Fotos de produto, logo e anexos. Só com login; anexos de despesa só para o admin."""

    PASTAS_SO_ADMIN = ("despesas/",)

    def get(self, request, caminho):
        if caminho.startswith(self.PASTAS_SO_ADMIN) and not request.user.is_admin:
            raise PermissionDenied
        resposta = serve(request, caminho, document_root=settings.MEDIA_ROOT)
        resposta["Cache-Control"] = "private, no-cache"
        return resposta
