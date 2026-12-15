from django.core.management.base import BaseCommand, CommandError

from apps.estoque.services import formatar_qtd, verificar_estoque


class Command(BaseCommand):
    help = "Confere se o estoque_atual de cada produto bate com a soma dos movimentos."

    def handle(self, *args, **options):
        divergencias = verificar_estoque()
        if not divergencias:
            self.stdout.write(self.style.SUCCESS("Estoque confere: nenhuma divergência."))
            return
        for d in divergencias:
            self.stdout.write(
                f"{d.produto.nome} (#{d.produto.codigo_interno}): "
                f"estoque_atual {formatar_qtd(d.estoque_atual)} x "
                f"movimentos {formatar_qtd(d.soma_movimentos)}"
            )
        raise CommandError(f"{len(divergencias)} produto(s) com divergência.")
