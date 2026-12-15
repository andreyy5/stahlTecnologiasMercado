"""Categorias de despesa iniciais (CLAUDE.md §4). Dá para editar e criar outras pela tela."""

from django.db import migrations

CATEGORIAS = [
    # nome, tipo, cor
    ("Aluguel", "fixa", "roxo"),
    ("Energia", "fixa", "ambar"),
    ("Água", "fixa", "ciano"),
    ("Internet", "fixa", "azul"),
    ("Fornecedores", "variavel", "verde"),
    ("Salários/Pró-labore", "fixa", "laranja"),
    ("Impostos", "fixa", "rosa"),
    ("Manutenção", "variavel", "azul"),
    ("Embalagens", "variavel", "ciano"),
    ("Outros", "variavel", "cinza"),
]


def criar(apps, schema_editor):
    CategoriaDespesa = apps.get_model("financeiro", "CategoriaDespesa")
    for ordem, (nome, tipo, cor) in enumerate(CATEGORIAS, start=1):
        CategoriaDespesa.objects.get_or_create(
            nome=nome, defaults={"tipo": tipo, "cor": cor, "ordem": ordem}
        )


class Migration(migrations.Migration):
    dependencies = [
        ("financeiro", "0005_despesas"),
    ]

    operations = [
        migrations.RunPython(criar, migrations.RunPython.noop),
    ]
