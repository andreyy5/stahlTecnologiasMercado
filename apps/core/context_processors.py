from django.conf import settings
from django.utils.functional import SimpleLazyObject

from .menu import montar_menu
from .models import Configuracao


def stahl(request):
    usuario = getattr(request, "user", None)
    logado = bool(usuario and usuario.is_authenticated)
    return {
        # Preguiçosos: só consultam o banco se o template usar.
        "configuracao": SimpleLazyObject(Configuracao.carregar),
        "menu": SimpleLazyObject(lambda: montar_menu(request)),
        "tema_usuario": usuario.tema_preferido if logado else "",
        "modo_debug": settings.DEBUG,
    }
