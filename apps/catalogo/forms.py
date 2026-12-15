from django import forms
from django.urls import reverse
from PIL import UnidentifiedImageError

from apps.core.forms import InputCodigoBarras, InputImagem, InputMoeda, InputQuantidade

from .codigos import normalizar_codigo
from .imagens import preparar_imagem
from .importacao import TAMANHO_MAXIMO_ARQUIVO
from .models import Categoria, Produto, ProdutoEmbalagem
from .services import codigo_em_uso

INTERRUPTOR = {"role": "switch"}


class SeletorCor(forms.RadioSelect):
    """Bolinhas de cor (Categoria.Cor), cada uma com o nome para leitores de tela."""

    template_name = "components/form/widgets/seletor_cor.html"


class ProdutoForm(forms.ModelForm):
    class Meta:
        model = Produto
        fields = [
            "codigo_barras",
            "nome",
            "categoria",
            "unidade",
            "preco_venda",
            "estoque_minimo",
            "controla_validade",
            "favorito_pdv",
            "imagem",
            "ativo",
        ]
        localized_fields = ["estoque_minimo"]
        widgets = {
            "codigo_barras": InputCodigoBarras(),
            "preco_venda": InputMoeda(),
            "estoque_minimo": InputQuantidade(),
            "imagem": InputImagem(),
            "controla_validade": forms.CheckboxInput(attrs=INTERRUPTOR),
            "favorito_pdv": forms.CheckboxInput(attrs=INTERRUPTOR),
            "ativo": forms.CheckboxInput(attrs=INTERRUPTOR),
        }
        help_texts = {
            "codigo_barras": "Bipe o produto ou toque na câmera. Sem código? Deixe em branco: "
            "o sistema gera um código interno curto.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        categorias = Categoria.objects.filter(ativa=True)
        if self.instance.categoria_id:
            categorias = Categoria.objects.filter(ativa=True) | Categoria.objects.filter(
                pk=self.instance.categoria_id
            )
        self.fields["categoria"].queryset = categorias.order_by("ordem", "nome")
        self.fields["categoria"].empty_label = "Sem categoria"

        codigo = self.fields["codigo_barras"].widget
        codigo.attrs.update(
            {
                "hx-get": reverse("catalogo:produto_verificar_codigo"),
                "hx-trigger": "codigo-lido",
                "hx-target": "#aviso-codigo",
                "hx-vals": f'{{"produto": "{self.instance.pk or ""}"}}',
                "placeholder": "Bipe ou digite o código",
            }
        )
        if self.instance.pk:
            del self.fields["codigo_barras"].widget.attrs["placeholder"]
        elif self.initial.get("codigo_barras"):
            self.fields["nome"].widget.attrs["autofocus"] = True
        else:
            codigo.attrs["autofocus"] = True
        if not self.instance.pk:
            # Produto novo nasce ativo; o interruptor só aparece na edição.
            self.fields.pop("ativo", None)

    def clean_codigo_barras(self):
        codigo = normalizar_codigo(self.cleaned_data.get("codigo_barras")) or None
        if codigo and ProdutoEmbalagem.objects.filter(codigo_barras=codigo).exists():
            raise forms.ValidationError(f"Esse código já é usado por {codigo_em_uso(codigo)}.")
        return codigo

    def clean_imagem(self):
        imagem = self.cleaned_data.get("imagem")
        if imagem and "imagem" in self.files:
            try:
                return preparar_imagem(imagem)
            except (UnidentifiedImageError, OSError) as erro:
                raise forms.ValidationError(
                    "Não foi possível ler essa imagem. Use uma foto em JPG, PNG ou WebP."
                ) from erro
        return imagem


class ProdutoRapidoForm(ProdutoForm):
    """Cadastro rápido (modal da entrada de mercadorias): só o essencial."""

    class Meta(ProdutoForm.Meta):
        fields = [
            "codigo_barras",
            "nome",
            "categoria",
            "unidade",
            "preco_venda",
            "controla_validade",
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        codigo = self.fields["codigo_barras"].widget
        for atributo in ("hx-get", "hx-trigger", "hx-target", "hx-vals", "autofocus"):
            codigo.attrs.pop(atributo, None)
        self.fields["nome"].widget.attrs["autofocus"] = True


class EmbalagemForm(forms.ModelForm):
    class Meta:
        model = ProdutoEmbalagem
        fields = ["codigo_barras", "descricao", "quantidade"]
        localized_fields = ["quantidade"]
        widgets = {"codigo_barras": InputCodigoBarras(), "quantidade": InputQuantidade()}
        labels = {"quantidade": "Unidades"}

    def __init__(self, *args, produto=None, **kwargs):
        super().__init__(*args, **kwargs)
        if produto is not None:
            self.instance.produto = produto
        self.fields["descricao"].widget.attrs["placeholder"] = "Fardo, caixa..."

    def clean_codigo_barras(self):
        codigo = normalizar_codigo(self.cleaned_data.get("codigo_barras"))
        dono = codigo_em_uso(codigo, embalagem=self.instance)
        if dono:
            raise forms.ValidationError(f"Esse código já é usado por {dono}.")
        return codigo


class CategoriaForm(forms.ModelForm):
    class Meta:
        model = Categoria
        fields = ["nome", "cor", "ativa"]
        widgets = {
            "cor": SeletorCor(),
            "ativa": forms.CheckboxInput(attrs=INTERRUPTOR),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["nome"].widget.attrs.update({"autofocus": True, "placeholder": "Ex.: Bebidas"})
        if not self.instance.pk:
            del self.fields["ativa"]


class BuscaProdutoForm(forms.Form):
    """Campo de busca da lista: nome ou código, com leitor e câmera."""

    q = forms.CharField(
        label="Buscar",
        required=False,
        widget=InputCodigoBarras(
            attrs={
                "type": "search",
                "inputmode": "search",
                "placeholder": "Nome ou código (bipe para abrir o produto)",
                "aria-label": "Buscar produto por nome ou código",
            }
        ),
    )


class ImportarProdutosForm(forms.Form):
    arquivo = forms.FileField(
        label="Planilha (CSV)",
        widget=forms.ClearableFileInput(attrs={"accept": ".csv,text/csv"}),
        help_text="No Excel: Arquivo → Salvar como → CSV (separado por ponto e vírgula).",
    )
    atualizar_existentes = forms.BooleanField(
        label="Atualizar produtos que já existem",
        required=False,
        initial=True,
        help_text="Se desligado, produtos já cadastrados são ignorados.",
        widget=forms.CheckboxInput(attrs=INTERRUPTOR),
    )

    def clean_arquivo(self):
        arquivo = self.cleaned_data["arquivo"]
        nome = arquivo.name.lower()
        if not nome.endswith((".csv", ".txt")):
            raise forms.ValidationError("Envie um arquivo .csv (no Excel: Salvar como → CSV).")
        if arquivo.size > TAMANHO_MAXIMO_ARQUIVO:
            raise forms.ValidationError("O arquivo passa de 2 MB. Divida a planilha em partes.")
        return arquivo
