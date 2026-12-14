import json

from django.contrib.messages import get_messages


class HtmxMensagensMiddleware:
    """Em respostas HTMX parciais, envia as mensagens do Django no cabeçalho HX-Trigger.

    O front escuta o evento `mensagens` e mostra cada uma como toast. Páginas inteiras
    (incluindo hx-boost) e redirecionamentos deixam as mensagens para o base.html.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        htmx = getattr(request, "htmx", None)
        if (
            not htmx
            or htmx.boosted
            or 300 <= response.status_code < 400
            or "HX-Redirect" in response
            or "HX-Refresh" in response
        ):
            return response

        itens = [{"tipo": m.tags or "info", "texto": str(m)} for m in get_messages(request)]
        if not itens:
            return response

        gatilhos = {}
        if "HX-Trigger" in response:
            try:
                gatilhos = json.loads(response["HX-Trigger"])
            except ValueError:
                gatilhos = {nome.strip(): None for nome in response["HX-Trigger"].split(",")}
        gatilhos["mensagens"] = {"itens": itens}
        # ensure_ascii (padrão) mantém o cabeçalho em ASCII, mesmo com acentos.
        response["HX-Trigger"] = json.dumps(gatilhos)
        return response
