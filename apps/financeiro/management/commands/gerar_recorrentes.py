from django.core.management.base import BaseCommand

from apps.financeiro.services import gerar_recorrentes


class Command(BaseCommand):
    help = (
        "Gera as despesas mensais recorrentes até o fim do mês que vem "
        "(a lista de despesas e o fluxo de caixa já fazem isso ao abrir)."
    )

    def handle(self, *args, **options):
        criadas = gerar_recorrentes()
        self.stdout.write(self.style.SUCCESS(f"{criadas} despesa(s) recorrente(s) gerada(s)."))
