from django.utils import timezone
from django.views.generic import TemplateView

from apps.core.mixins import OperadorRequiredMixin, PageTitleMixin
from apps.relatorios.services.painel import painel


def saudacao(hora: int) -> str:
    if 5 <= hora < 12:
        return "Bom dia"
    if 12 <= hora < 18:
        return "Boa tarde"
    return "Boa noite"


class PainelView(OperadorRequiredMixin, PageTitleMixin, TemplateView):
    """Tela inicial. A versão do operador não leva custo, margem, lucro nem contas."""

    template_name = "painel/inicio.html"
    page_title = "Painel"

    def get_context_data(self, **kwargs):
        agora = timezone.localtime()
        p = painel(self.request.user, agora=agora)
        graficos = {}
        if p.formas:
            graficos["formas"] = {
                "rotulos": [forma.nome for forma in p.formas],
                "valores": [str(forma.valor) for forma in p.formas],
            }
        if p.calor and p.calor.pico:
            graficos["calor"] = {
                "altura": 240,
                "horas": [f"{hora}h" for hora in p.calor.horas],
                "series": [
                    {"name": dia, "data": valores} for dia, valores in reversed(p.calor.linhas)
                ],
            }
        return super().get_context_data(
            p=p,
            graficos=graficos,
            saudacao=saudacao(agora.hour),
            hoje=agora.date(),
            hora=f"{agora:%H:%M}",
            **kwargs,
        )
