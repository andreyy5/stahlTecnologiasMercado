"""Períodos de consulta (Hoje, 7 dias, Este mês...) usados em filtros e relatórios.

Funções puras: recebem a data de "hoje" como parâmetro para serem fáceis de testar.
"""

import calendar
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from django.utils import timezone

OPCOES_PERIODO = [
    ("hoje", "Hoje"),
    ("ontem", "Ontem"),
    ("7d", "7 dias"),
    ("30d", "30 dias"),
    ("mes", "Este mês"),
    ("mes_passado", "Mês passado"),
    ("personalizado", "Personalizado"),
]
_ROTULOS = dict(OPCOES_PERIODO)


def _somar_meses(data: date, meses: int) -> date:
    """Soma (ou subtrai) meses, ajustando o dia ao último dia do mês quando preciso."""
    total = data.year * 12 + (data.month - 1) + meses
    ano, mes = divmod(total, 12)
    mes += 1
    dia = min(data.day, calendar.monthrange(ano, mes)[1])
    return date(ano, mes, dia)


@dataclass(frozen=True)
class Periodo:
    inicio: date
    fim: date
    chave: str = "personalizado"

    @property
    def dias(self) -> int:
        return (self.fim - self.inicio).days + 1

    @property
    def rotulo(self) -> str:
        if self.chave != "personalizado":
            return _ROTULOS[self.chave]
        if self.inicio == self.fim:
            return self.inicio.strftime("%d/%m/%Y")
        return f"{self.inicio:%d/%m/%Y} a {self.fim:%d/%m/%Y}"

    def anterior(self) -> "Periodo":
        """Período de comparação, imediatamente anterior e com a mesma duração.

        Para "Este mês" e "Mês passado", compara com os mesmos dias do mês anterior
        (ex.: 1 a 14/12 x 1 a 14/11), que é a comparação que faz sentido no mercado.
        """
        if self.chave in {"mes", "mes_passado"}:
            inicio = _somar_meses(self.inicio, -1)
            fim = _somar_meses(self.fim, -1)
            if self.chave == "mes_passado":
                ultimo_dia = calendar.monthrange(inicio.year, inicio.month)[1]
                fim = inicio.replace(day=ultimo_dia)
            return Periodo(inicio, fim)
        fim = self.inicio - timedelta(days=1)
        return Periodo(fim - timedelta(days=self.dias - 1), fim)

    def intervalo(self) -> tuple[datetime, datetime]:
        """(início, fim exclusivo) com timezone, para filtrar campos DateTime com __gte/__lt."""
        tz = timezone.get_current_timezone()
        inicio = datetime.combine(self.inicio, time.min, tzinfo=tz)
        fim = datetime.combine(self.fim + timedelta(days=1), time.min, tzinfo=tz)
        return inicio, fim


def resolver_periodo(
    chave: str | None,
    inicio: date | None = None,
    fim: date | None = None,
    *,
    hoje: date | None = None,
    padrao: str = "30d",
) -> Periodo:
    hoje = hoje or timezone.localdate()
    if chave == "personalizado" or (chave in (None, "") and (inicio or fim)):
        inicio = inicio or fim
        fim = fim or inicio
        if inicio and fim:
            if inicio > fim:
                inicio, fim = fim, inicio
            return Periodo(inicio, fim, "personalizado")
        chave = padrao
    if chave not in _ROTULOS or chave == "personalizado":
        chave = padrao

    match chave:
        case "hoje":
            return Periodo(hoje, hoje, chave)
        case "ontem":
            ontem = hoje - timedelta(days=1)
            return Periodo(ontem, ontem, chave)
        case "7d":
            return Periodo(hoje - timedelta(days=6), hoje, chave)
        case "30d":
            return Periodo(hoje - timedelta(days=29), hoje, chave)
        case "mes":
            return Periodo(hoje.replace(day=1), hoje, chave)
        case "mes_passado":
            fim_passado = hoje.replace(day=1) - timedelta(days=1)
            return Periodo(fim_passado.replace(day=1), fim_passado, chave)
    raise ValueError(f"Período desconhecido: {chave}")  # pragma: no cover


def _data_ou_none(texto: str | None) -> date | None:
    if not texto:
        return None
    try:
        return date.fromisoformat(texto)
    except ValueError:
        return None


def periodo_da_query(query, *, padrao: str = "30d", hoje: date | None = None) -> Periodo:
    """Lê ?periodo= / ?inicio=&fim= (datas ISO, como vêm do <input type="date">)."""
    return resolver_periodo(
        query.get("periodo"),
        _data_ou_none(query.get("inicio")),
        _data_ou_none(query.get("fim")),
        hoje=hoje,
        padrao=padrao,
    )
