"""Formas de pagamento iniciais. Taxas de cartão ficam para o cadastro (sem seed)."""

from django.db import migrations

FORMAS = [
    # nome, tipo, ordem, atalho, ativa, parcelas_max
    ("Dinheiro", "dinheiro", 1, "1", True, 1),
    ("Pix", "pix", 2, "2", True, 1),
    ("Débito", "debito", 3, "3", True, 1),
    ("Crédito", "credito", 4, "4", True, 12),
    ("Fiado", "fiado", 5, "5", False, 1),
]


def criar(apps, schema_editor):
    FormaPagamento = apps.get_model("financeiro", "FormaPagamento")
    for nome, tipo, ordem, atalho, ativa, parcelas in FORMAS:
        if FormaPagamento.objects.filter(tipo=tipo).exists():
            continue
        dinheiro = tipo == "dinheiro"
        FormaPagamento.objects.create(
            nome=nome,
            tipo=tipo,
            ordem=ordem,
            atalho=atalho,
            ativa=ativa,
            parcelas_max=parcelas,
            gera_troco=dinheiro,
            entra_no_caixa_fisico=dinheiro,
        )


class Migration(migrations.Migration):
    dependencies = [("financeiro", "0001_initial")]

    operations = [migrations.RunPython(criar, migrations.RunPython.noop)]
