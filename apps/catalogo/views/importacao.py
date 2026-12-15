from django.contrib import messages
from django.http import HttpResponse
from django.shortcuts import redirect
from django.urls import reverse_lazy
from django.views import View
from django.views.generic import FormView, TemplateView

from apps.core.mixins import AdminRequiredMixin, PageTitleMixin

from ..forms import ImportarProdutosForm
from ..importacao import (
    BOM,
    Acao,
    ErroArquivo,
    analisar,
    decodificar,
    gerar_modelo_csv,
    importar,
    ler_planilha,
)

# O texto do CSV fica na sessão entre a prévia e a confirmação. Na confirmação a planilha
# é validada de novo, então vale o estado do banco naquele momento.
CHAVE_SESSAO = "catalogo:importacao"
LINHAS_NA_PREVIA = 300


class ProdutoImportarView(AdminRequiredMixin, PageTitleMixin, FormView):
    form_class = ImportarProdutosForm
    template_name = "catalogo/importar.html"
    page_title = "Importar produtos"
    breadcrumbs = [("Produtos", "catalogo:produto_lista"), ("Importar", None)]
    success_url = reverse_lazy("catalogo:produto_importar_previa")

    def form_valid(self, form):
        try:
            texto = decodificar(form.cleaned_data["arquivo"].read())
            ler_planilha(texto)
        except ErroArquivo as erro:
            form.add_error("arquivo", str(erro))
            return self.form_invalid(form)
        self.request.session[CHAVE_SESSAO] = {
            "texto": texto,
            "atualizar": form.cleaned_data["atualizar_existentes"],
            "arquivo": form.cleaned_data["arquivo"].name,
        }
        return super().form_valid(form)


class _ImportacaoNaSessaoMixin:
    def dispatch(self, request, *args, **kwargs):
        self.dados = request.session.get(CHAVE_SESSAO)
        if not self.dados:
            messages.info(request, "Envie a planilha para ver a prévia.")
            return redirect("catalogo:produto_importar")
        return super().dispatch(request, *args, **kwargs)

    def analisar(self):
        return analisar(self.dados["texto"], atualizar_existentes=self.dados["atualizar"])


class ProdutoImportarPreviaView(
    AdminRequiredMixin, _ImportacaoNaSessaoMixin, PageTitleMixin, TemplateView
):
    template_name = "catalogo/importar_previa.html"
    page_title = "Conferir importação"
    breadcrumbs = [
        ("Produtos", "catalogo:produto_lista"),
        ("Importar", "catalogo:produto_importar"),
        ("Conferir", None),
    ]

    def get(self, request, *args, **kwargs):
        try:
            self.previa = self.analisar()
        except ErroArquivo as erro:  # o arquivo já foi lido no envio; só por garantia
            del request.session[CHAVE_SESSAO]
            messages.error(request, str(erro))
            return redirect("catalogo:produto_importar")
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        # Erros primeiro; a tabela mostra no máximo LINHAS_NA_PREVIA (as contagens são do total).
        ordenadas = sorted(self.previa.linhas, key=lambda linha: linha.acao != Acao.ERRO)
        return super().get_context_data(
            previa=self.previa,
            linhas=ordenadas[:LINHAS_NA_PREVIA],
            linhas_ocultas=max(len(ordenadas) - LINHAS_NA_PREVIA, 0),
            arquivo=self.dados["arquivo"],
            **kwargs,
        )


class ProdutoImportarConfirmarView(AdminRequiredMixin, _ImportacaoNaSessaoMixin, View):
    def post(self, request, *args, **kwargs):
        try:
            previa = self.analisar()
        except ErroArquivo as erro:
            del request.session[CHAVE_SESSAO]
            messages.error(request, str(erro))
            return redirect("catalogo:produto_importar")
        resultado = importar(previa, request.user)
        del request.session[CHAVE_SESSAO]
        partes = []
        if resultado.criados:
            partes.append(f"{resultado.criados} cadastrado(s)")
        if resultado.atualizados:
            partes.append(f"{resultado.atualizados} atualizado(s)")
        resumo = " e ".join(partes) or "nenhum produto alterado"
        messages.success(request, f"Importação concluída: {resumo}.")
        return redirect("catalogo:produto_lista")


class ProdutoImportarModeloView(AdminRequiredMixin, View):
    """Planilha modelo. Com BOM, para o Excel abrir os acentos certos."""

    def get(self, request, *args, **kwargs):
        resposta = HttpResponse(BOM + gerar_modelo_csv(), content_type="text/csv; charset=utf-8")
        resposta["Content-Disposition"] = 'attachment; filename="modelo-produtos.csv"'
        return resposta
