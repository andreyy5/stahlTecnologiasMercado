from datetime import date, datetime, time

import pytest
from django.http import QueryDict
from django.utils import timezone

from apps.core.periodo import Periodo, periodo_da_query, resolver_periodo

HOJE = date(2026, 12, 14)  # segunda-feira


@pytest.mark.parametrize(
    ("chave", "inicio", "fim"),
    [
        ("hoje", date(2026, 12, 14), date(2026, 12, 14)),
        ("ontem", date(2026, 12, 13), date(2026, 12, 13)),
        ("7d", date(2026, 12, 8), date(2026, 12, 14)),
        ("30d", date(2026, 11, 15), date(2026, 12, 14)),
        ("mes", date(2026, 12, 1), date(2026, 12, 14)),
        ("mes_passado", date(2026, 11, 1), date(2026, 11, 30)),
    ],
)
def test_atalhos(chave, inicio, fim):
    periodo = resolver_periodo(chave, hoje=HOJE)
    assert (periodo.inicio, periodo.fim, periodo.chave) == (inicio, fim, chave)


def test_mes_passado_em_janeiro_volta_para_dezembro():
    periodo = resolver_periodo("mes_passado", hoje=date(2027, 1, 10))
    assert (periodo.inicio, periodo.fim) == (date(2026, 12, 1), date(2026, 12, 31))


def test_chave_invalida_usa_o_padrao():
    assert resolver_periodo("xpto", hoje=HOJE, padrao="7d").chave == "7d"
    assert resolver_periodo(None, hoje=HOJE).chave == "30d"


def test_personalizado_com_datas():
    periodo = resolver_periodo("personalizado", date(2026, 12, 1), date(2026, 12, 10), hoje=HOJE)
    assert (periodo.inicio, periodo.fim, periodo.chave) == (
        date(2026, 12, 1),
        date(2026, 12, 10),
        "personalizado",
    )
    assert periodo.dias == 10
    assert periodo.rotulo == "01/12/2026 a 10/12/2026"


def test_personalizado_inverte_datas_trocadas():
    periodo = resolver_periodo("personalizado", date(2026, 12, 10), date(2026, 12, 1), hoje=HOJE)
    assert (periodo.inicio, periodo.fim) == (date(2026, 12, 1), date(2026, 12, 10))


def test_personalizado_com_uma_data_so_vira_um_dia():
    periodo = resolver_periodo(None, date(2026, 12, 5), None, hoje=HOJE)
    assert periodo.inicio == periodo.fim == date(2026, 12, 5)
    assert periodo.rotulo == "05/12/2026"


def test_personalizado_sem_datas_usa_o_padrao():
    assert resolver_periodo("personalizado", hoje=HOJE).chave == "30d"


def test_anterior_tem_a_mesma_duracao():
    anterior = resolver_periodo("7d", hoje=HOJE).anterior()
    assert (anterior.inicio, anterior.fim) == (date(2026, 12, 1), date(2026, 12, 7))
    assert resolver_periodo("hoje", hoje=HOJE).anterior().inicio == date(2026, 12, 13)


def test_anterior_de_este_mes_compara_os_mesmos_dias():
    anterior = resolver_periodo("mes", hoje=HOJE).anterior()
    assert (anterior.inicio, anterior.fim) == (date(2026, 11, 1), date(2026, 11, 14))


def test_anterior_de_mes_passado_e_o_mes_inteiro_antes():
    anterior = resolver_periodo("mes_passado", hoje=date(2026, 3, 31)).anterior()
    assert (anterior.inicio, anterior.fim) == (date(2026, 1, 1), date(2026, 1, 31))


def test_anterior_ajusta_fim_de_mes():
    anterior = Periodo(date(2026, 3, 1), date(2026, 3, 31), "mes").anterior()
    assert anterior.fim == date(2026, 2, 28)


def test_intervalo_com_timezone_e_fim_exclusivo():
    inicio, fim = Periodo(date(2026, 12, 1), date(2026, 12, 2)).intervalo()
    tz = timezone.get_current_timezone()
    assert inicio == datetime.combine(date(2026, 12, 1), time.min, tzinfo=tz)
    assert fim == datetime.combine(date(2026, 12, 3), time.min, tzinfo=tz)


def test_periodo_da_query():
    query = QueryDict("inicio=2026-12-01&fim=2026-12-03")
    periodo = periodo_da_query(query, hoje=HOJE)
    assert (periodo.inicio, periodo.fim, periodo.chave) == (
        date(2026, 12, 1),
        date(2026, 12, 3),
        "personalizado",
    )


def test_periodo_da_query_ignora_data_invalida():
    periodo = periodo_da_query(QueryDict("inicio=31-12-2026"), hoje=HOJE, padrao="7d")
    assert periodo.chave == "7d"
