from django.conf import settings
from django.utils.functional import SimpleLazyObject
from django.utils.module_loading import import_string

from .menu import montar_menu
from .models import Configuracao
from .pwa import pwa_ativo


def _caixa_aberto(usuario):
    caminho = getattr(settings, "STAHL_CAIXA_ABERTO", "")
    if not caminho or not usuario.is_authenticated:
        return None
    return import_string(caminho)(usuario)


def stahl(request):
    usuario = getattr(request, "user", None)
    logado = bool(usuario and usuario.is_authenticated)
    return {
        # Preguiçosos: só consultam o banco se o template usar.
        "configuracao": SimpleLazyObject(Configuracao.carregar),
        "menu": SimpleLazyObject(lambda: montar_menu(request)),
        # Sessão de caixa aberta do usuário (ou um objeto falso, se não houver).
        "caixa_aberto": SimpleLazyObject(lambda: _caixa_aberto(usuario)) if logado else None,
        "tema_usuario": usuario.tema_preferido if logado else "",
        "modo_debug": settings.DEBUG,
        "pwa_ativo": pwa_ativo(),
    }
