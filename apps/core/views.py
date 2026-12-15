from decimal import Decimal

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.views import LoginView, LogoutView
from django.contrib.messages.views import SuccessMessageMixin
from django.core.paginator import Paginator
from django.http import Http404, HttpResponse, HttpResponseBadRequest
from django.shortcuts import redirect
from django.urls import reverse
from django.views import View
from django.views.generic import FormView, TemplateView, UpdateView

from .forms import (
    ConfiguracaoForm,
    InputArquivo,
    InputCodigoBarras,
    InputMoeda,
    InputProduto,
    LoginForm,
    PinForm,
)
from .mixins import AdminRequiredMixin, FiltroPeriodoMixin, PageTitleMixin
from .models import Configuracao, Usuario


class EntrarView(LoginView):
    template_name = "core/login.html"
    form_class = LoginForm
    redirect_authenticated_user = True


class SairView(LogoutView):
    pass


class TemaView(LoginRequiredMixin, View):
    """Salva o tema escolhido no usuário (o front já aplicou e guardou no localStorage)."""

    http_method_names = ["post"]

    def post(self, request, *args, **kwargs):
        tema = request.POST.get("tema", "")
        if tema not in Usuario.Tema.values:
            return HttpResponseBadRequest("Tema inválido.")
        request.user.tema_preferido = tema
        request.user.save(update_fields=["tema_preferido"])
        return HttpResponse(status=204)


class ConfiguracaoView(AdminRequiredMixin, PageTitleMixin, SuccessMessageMixin, UpdateView):
    model = Configuracao
    form_class = ConfiguracaoForm
    template_name = "core/configuracoes.html"
    page_title = "Configurações"
    breadcrumbs = [("Configurações", None)]
    success_message = "Configurações salvas."

    def get_object(self, queryset=None):
        return Configuracao.carregar()

    def get_success_url(self):
        return reverse("core:configuracoes")


# ---------------------------------------------------------------- styleguide (/ui/)

_ICONES_EXEMPLO = [
    "scan-barcode", "package", "warehouse", "users", "wallet", "chart-column",
    "receipt-text", "settings", "store", "banknote", "qr-code", "credit-card",
    "camera", "trash-2", "pencil", "plus", "minus", "search",
    "bell", "lock", "lock-open", "printer", "truck", "calendar",
]  # fmt: skip


class MeuPinView(AdminRequiredMixin, PageTitleMixin, FormView):
    """PIN de autorização do admin (desconto acima do limite, cancelamento no PDV)."""

    form_class = PinForm
    template_name = "core/meu_pin.html"
    page_title = "Meu PIN"
    breadcrumbs = [("Meu PIN", None)]

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "usuario": self.request.user}

    def form_valid(self, form):
        usuario = self.request.user
        usuario.definir_pin(form.cleaned_data["pin"])
        usuario.save(update_fields=["pin_autorizacao"])
        messages.success(self.request, "PIN salvo.")
        return redirect("core:meu_pin")


class _FormDemonstracao(forms.Form):
    nome = forms.CharField(label="Nome do produto", help_text="Como aparece no cupom.")
    preco = forms.DecimalField(label="Preço de venda", widget=InputMoeda())
    categoria = forms.ChoiceField(
        label="Categoria",
        choices=[("", "Selecione..."), ("agua", "Água"), ("bomboniere", "Bomboniere")],
    )
    observacao = forms.CharField(
        label="Observação", required=False, widget=forms.Textarea(attrs={"rows": 3})
    )
    ativo = forms.BooleanField(
        label="Produto ativo",
        required=False,
        initial=True,
        help_text="Produtos inativos não aparecem no PDV.",
        widget=forms.CheckboxInput(attrs={"role": "switch"}),
    )


class StyleguideView(AdminRequiredMixin, PageTitleMixin, FiltroPeriodoMixin, TemplateView):
    """Vitrine dos componentes nos dois temas. Só existe em desenvolvimento (DEBUG)."""

    template_name = "core/styleguide.html"
    page_title = "Componentes"
    breadcrumbs = [("Configurações", "core:configuracoes"), ("Componentes", None)]

    def dispatch(self, request, *args, **kwargs):
        if not settings.DEBUG:
            raise Http404
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        # Página só de desenvolvimento: importa do catálogo aqui para o core não depender dele.
        from apps.catalogo.forms import SeletorCor
        from apps.catalogo.models import Categoria

        cores = Categoria.Cor.choices
        produtos = [
            ("Água mineral 500 ml", "7891234567895", 48, Decimal("2.50"), "ok"),
            ("Refrigerante cola 2 L", "7894900011517", 6, Decimal("9.99"), "baixo"),
            ("Bombom avulso", None, 120, Decimal("1.00"), "ok"),
            ("Pão francês (un.)", None, 0, Decimal("0.80"), "zerado"),
            ("Chocolate ao leite 90 g", "7622300991234", 14, Decimal("6.49"), "ok"),
        ]
        paginador = Paginator(list(range(1, 241)), 20)
        return super().get_context_data(
            form_valido=_FormDemonstracao(initial={"preco": Decimal("1234.56")}),
            form_erro=_FormDemonstracao(data={"nome": "", "preco": "", "categoria": ""}),
            produtos=produtos,
            page_obj=paginador.get_page(self.request.GET.get("page", 3)),
            serie=[12, 15, 11, 18, 22, 19, 25, 24, 28, 26, 31, 35],
            serie_queda=[30, 28, 29, 25, 24, 22, 23, 19, 18, 17],
            abas=[("resumo", "Resumo"), ("itens", "Itens"), ("pagamentos", "Pagamentos")],
            variantes=["primario", "secundario", "fantasma", "perigo"],
            tamanhos=["sm", "md", "lg", "xl"],
            secoes=[
                ("cores", "Cores"),
                ("tipografia", "Tipografia"),
                ("botoes", "Botões"),
                ("campos", "Campos"),
                ("badges", "Badges e alertas"),
                ("kpis", "KPIs e cards"),
                ("tabela", "Tabela"),
                ("abas", "Abas"),
                ("dialogos", "Modal e toasts"),
                ("estados", "Vazio e carregando"),
                ("periodo", "Período"),
                ("icones", "Ícones"),
            ],
            icones_exemplo=_ICONES_EXEMPLO,
            cores_categoria=cores,
            campo_codigo=InputCodigoBarras(
                attrs={"id": "ex-codigo", "placeholder": "Bipe ou digite e aperte Enter"}
            ).render("codigo", ""),
            campo_produto=InputProduto(attrs={"id": "ex-produto"}).render("produto", ""),
            campo_arquivo=InputArquivo(attrs={"id": "ex-arquivo"}).render("anexo", None),
            seletor_cor=SeletorCor(choices=cores).render("cor", "verde", attrs={"id": "ex-cor"}),
            **kwargs,
        )
