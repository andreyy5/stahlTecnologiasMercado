from decimal import Decimal

from django import forms

from apps.core.forms import InputMoeda, InputPercentual

from .models import FormaPagamento, MovimentoCaixa, TaxaCartao

INTERRUPTOR = {"role": "switch"}
DATA = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
CARTOES = [FormaPagamento.Tipo.DEBITO, FormaPagamento.Tipo.CREDITO]


def campo_moeda(label, **kwargs):
    return forms.DecimalField(
        label=label, max_digits=12, decimal_places=2, widget=InputMoeda(), **kwargs
    )


class FormaPagamentoForm(forms.ModelForm):
    class Meta:
        model = FormaPagamento
        fields = ["nome", "tipo", "ordem", "atalho", "parcelas_max", "ativa"]
        widgets = {"ativa": forms.CheckboxInput(attrs=INTERRUPTOR)}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk:
            self.fields.pop("ativa")  # nasce ativa


class TaxaCartaoForm(forms.ModelForm):
    class Meta:
        model = TaxaCartao
        fields = [
            "forma",
            "bandeira",
            "maquininha",
            "parcelas_de",
            "parcelas_ate",
            "percentual",
            "tarifa_fixa",
            "prazo_recebimento_dias",
            "vigencia_inicio",
            "vigencia_fim",
        ]
        widgets = {
            "percentual": InputPercentual(),
            "tarifa_fixa": InputMoeda(),
            "vigencia_inicio": DATA,
            "vigencia_fim": DATA,
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["forma"].queryset = FormaPagamento.objects.filter(tipo__in=CARTOES)
        self.fields["forma"].empty_label = None

    def clean(self):
        dados = super().clean()
        de, ate = dados.get("parcelas_de"), dados.get("parcelas_ate")
        if de and ate and de > ate:
            self.add_error("parcelas_ate", "Tem que ser maior ou igual a “parcelas de”.")
        forma = dados.get("forma")
        if forma and ate and ate > forma.parcelas_max:
            self.add_error("parcelas_ate", f"{forma.nome} aceita no máximo {forma.parcelas_max}x.")
        inicio, fim = dados.get("vigencia_inicio"), dados.get("vigencia_fim")
        if inicio and fim and fim < inicio:
            self.add_error("vigencia_fim", "A data final vem antes do início.")
        return dados


class SimuladorForm(forms.Form):
    valor = campo_moeda("Valor da venda", initial=Decimal("100"), min_value=Decimal("0.01"))
    forma = forms.ModelChoiceField(
        label="Forma",
        queryset=FormaPagamento.objects.filter(tipo__in=CARTOES, ativa=True),
        empty_label=None,
    )
    parcelas = forms.IntegerField(label="Parcelas", min_value=1, max_value=24, initial=1)
    bandeira = forms.ChoiceField(
        label="Bandeira", choices=TaxaCartao.Bandeira.choices, required=False
    )


class AbrirCaixaForm(forms.Form):
    valor_abertura = campo_moeda(
        "Fundo de troco",
        min_value=Decimal("0"),
        initial=Decimal("0"),
        help_text="Dinheiro que já está na gaveta para dar troco.",
    )


class MovimentoCaixaForm(forms.Form):
    TIPOS = [
        MovimentoCaixa.Tipo.SUPRIMENTO,
        MovimentoCaixa.Tipo.SANGRIA,
        MovimentoCaixa.Tipo.DESPESA,
    ]

    tipo = forms.ChoiceField(choices=[(t.value, t.label) for t in TIPOS], widget=forms.HiddenInput)
    valor = campo_moeda("Valor", min_value=Decimal("0.01"))
    descricao = forms.CharField(label="Descrição", max_length=200, required=False)


class FecharCaixaForm(forms.Form):
    """Um campo por forma conferida (às cegas: o operador não vê o esperado)."""

    observacao = forms.CharField(
        label="Observação",
        required=False,
        widget=forms.Textarea(attrs={"rows": 2}),
        help_text="Obrigatória se a contagem não bater.",
    )

    def __init__(self, *args, formas, **kwargs):
        super().__init__(*args, **kwargs)
        self.formas = list(formas)
        campos = {}
        for forma in self.formas:
            ajuda = (
                "Conte as notas e moedas da gaveta."
                if forma.entra_no_caixa_fisico
                else ("Some os comprovantes ou o extrato da maquininha/app.")
            )
            campos[f"forma_{forma.pk}"] = campo_moeda(
                forma.nome, min_value=Decimal("0"), initial=Decimal("0"), help_text=ajuda
            )
        self.fields = {**campos, "observacao": self.fields["observacao"]}

    def informados(self) -> dict[int, Decimal]:
        return {f.pk: self.cleaned_data.get(f"forma_{f.pk}") or Decimal("0") for f in self.formas}
