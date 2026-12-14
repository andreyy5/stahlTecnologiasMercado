from django.utils import timezone
from django.views.generic import TemplateView

from apps.core.mixins import OperadorRequiredMixin, PageTitleMixin


class PainelView(OperadorRequiredMixin, PageTitleMixin, TemplateView):
    """Tela inicial. Provisória até a Fase 8, quando ganha os cards do painel."""

    template_name = "painel/inicio.html"
    page_title = "Painel"

    def get_context_data(self, **kwargs):
        hora = timezone.localtime().hour
        if 5 <= hora < 12:
            saudacao = "Bom dia"
        elif 12 <= hora < 18:
            saudacao = "Boa tarde"
        else:
            saudacao = "Boa noite"
        return super().get_context_data(saudacao=saudacao, hoje=timezone.localdate(), **kwargs)
