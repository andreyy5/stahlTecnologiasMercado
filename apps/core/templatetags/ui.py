"""Tags e filtros de interface. Carregados como builtins (não precisa de {% load %}).

- {% icon "nome" classe="size-5" %}           ícone Lucide inline (static/vendor/lucide)
- {{ valor|moeda }} / numero / quantidade / percentual   formatação pt-BR
- {% sparkline serie %}                        mini gráfico de linha em SVG
- {% componente "card" titulo="..." %}...{% endcomponente %}   componente com conteúdo
- {% slot "acoes" %}...{% endslot %}           conteúdo nomeado dentro de um componente
- {% url_com_params page=2 %}                  query string atual com parâmetros trocados
- {% mensagens_iniciais %}                     mensagens do Django como JSON para os toasts
"""

import logging
import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path

from django import template
from django.conf import settings
from django.contrib.messages import get_messages
from django.contrib.staticfiles import finders
from django.template.base import token_kwargs
from django.utils.html import format_html, json_script
from django.utils.safestring import mark_safe

register = template.Library()
logger = logging.getLogger(__name__)

NBSP = "\N{NO-BREAK SPACE}"
TRACO = "—"

# ---------------------------------------------------------------- ícones

_NOME_ICONE = re.compile(r"^[a-z0-9-]+$")
_ATRIBUTOS_REMOVIDOS = re.compile(r'\s(?:class|width|height)="[^"]*"')


@lru_cache(maxsize=512)
def _svg_do_icone(nome: str) -> str | None:
    if not _NOME_ICONE.match(nome):
        return None
    caminho = finders.find(f"vendor/lucide/{nome}.svg")
    if not caminho:
        return None
    svg = Path(caminho).read_text(encoding="utf-8")
    svg = re.sub(r"<!--.*?-->", "", svg, flags=re.S)
    svg = re.sub(r"\s+", " ", svg).strip()
    svg = svg.replace(" >", ">").replace(" />", "/>")
    # Só a tag <svg> raiz perde class/width/height (os <rect> internos precisam deles).
    fim_raiz = svg.index(">") + 1
    return _ATRIBUTOS_REMOVIDOS.sub("", svg[:fim_raiz]) + svg[fim_raiz:]


@register.simple_tag
def icon(nome: str, classe: str = "size-5", **atributos) -> str:
    """Ícone Lucide inline. Decorativo por padrão (aria-hidden); passe rotulo="..." para
    um ícone que comunica algo sozinho."""
    svg = _svg_do_icone(nome)
    if svg is None:
        mensagem = f"Ícone Lucide não encontrado: {nome!r}"
        if settings.DEBUG:
            raise template.TemplateSyntaxError(mensagem)
        logger.warning(mensagem)
        return ""
    rotulo = atributos.pop("rotulo", "")
    extras = format_html(' class="{}"', classe)
    if rotulo:
        extras += format_html(' role="img" aria-label="{}"', rotulo)
    else:
        extras += mark_safe(' aria-hidden="true" focusable="false"')
    for chave, valor in atributos.items():
        extras += format_html(' {}="{}"', chave.replace("_", "-"), valor)
    return mark_safe(svg.replace("<svg", f"<svg{extras}", 1))


# ---------------------------------------------------------------- números


def _decimal(valor) -> Decimal | None:
    if valor is None or valor == "":
        return None
    if isinstance(valor, Decimal):
        return valor
    try:
        return Decimal(str(valor))
    except (InvalidOperation, ValueError):
        return None


def _agrupar(inteiro: str) -> str:
    """'1234567' -> '1.234.567'"""
    grupos = []
    while len(inteiro) > 3:
        grupos.insert(0, inteiro[-3:])
        inteiro = inteiro[:-3]
    grupos.insert(0, inteiro)
    return ".".join(grupos)


def formatar_numero(valor, casas: int = 2) -> str:
    """Formata no padrão brasileiro: 1234.5 -> '1.234,50' (casas=2)."""
    numero = _decimal(valor)
    if numero is None:
        return TRACO
    quantum = Decimal(1).scaleb(-casas)
    numero = numero.quantize(quantum, rounding=ROUND_HALF_UP)
    negativo = numero < 0
    texto = f"{abs(numero):.{casas}f}"
    inteiro, _, fracao = texto.partition(".")
    resultado = _agrupar(inteiro) + (f",{fracao}" if casas > 0 else "")
    return f"-{resultado}" if negativo and numero != 0 else resultado


@register.filter
def moeda(valor) -> str:
    """Decimal('1234.5') -> 'R$ 1.234,50' (espaço não separável). None -> '—'."""
    numero = _decimal(valor)
    if numero is None:
        return TRACO
    texto = formatar_numero(abs(numero), 2)
    sinal = "-" if numero.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) < 0 else ""
    return f"{sinal}R${NBSP}{texto}"


@register.filter
def absoluto(valor):
    """Valor sem sinal (para "Falta R$ 3,00" em vez de "-R$ 3,00")."""
    numero_ = _decimal(valor)
    return None if numero_ is None else abs(numero_)


@register.filter
def numero(valor, casas=0) -> str:
    return formatar_numero(valor, int(casas))


@register.filter
def quantidade(valor) -> str:
    """Quantidade sem zeros sobrando: 12.000 -> '12'; 1.500 -> '1,5'; 1234 -> '1.234'."""
    numero_ = _decimal(valor)
    if numero_ is None:
        return TRACO
    normalizado = numero_.normalize()
    casas = max(0, -normalizado.as_tuple().exponent)
    return formatar_numero(numero_, min(casas, 3))


@register.filter
def valor_campo(valor, casas_min=0) -> str:
    """Valor para dentro de um <input>: vírgula decimal e sem milhar ("0,8333", "12", "5,00")."""
    numero_ = _decimal(valor)
    if numero_ is None:
        return ""
    normalizado = numero_.normalize()
    casas = max(int(casas_min), -normalizado.as_tuple().exponent, 0)
    return format(numero_.quantize(Decimal(1).scaleb(-casas)), "f").replace(".", ",")


@register.filter
def percentual(valor, casas=1) -> str:
    """12.345 -> '12,3%'."""
    numero_ = _decimal(valor)
    if numero_ is None:
        return TRACO
    return f"{formatar_numero(numero_, int(casas))}%"


# ---------------------------------------------------------------- sparkline


@register.simple_tag
def sparkline(serie, largura: int = 120, altura: int = 36, classe: str = "text-primary") -> str:
    """Mini gráfico de linha (SVG) para cards de KPI. `serie` é uma lista de números."""
    valores = [float(v) for v in (serie or []) if v is not None]
    if len(valores) < 2:
        return ""
    minimo, maximo = min(valores), max(valores)
    amplitude = (maximo - minimo) or 1
    margem = 3
    passo = (largura - 2 * margem) / (len(valores) - 1)
    pontos = [
        (margem + i * passo, altura - margem - (v - minimo) / amplitude * (altura - 2 * margem))
        for i, v in enumerate(valores)
    ]
    linha = " ".join(f"{x:.1f},{y:.1f}" for x, y in pontos)
    area = f"M{pontos[0][0]:.1f},{altura} L" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pontos)
    area += f" L{pontos[-1][0]:.1f},{altura} Z"
    return format_html(
        '<svg viewBox="0 0 {l} {a}" class="{c}" preserveAspectRatio="none" aria-hidden="true" '
        'focusable="false"><path d="{area}" fill="currentColor" opacity="0.08"/>'
        '<polyline points="{linha}" fill="none" stroke="currentColor" stroke-width="1.75" '
        'stroke-linecap="round" stroke-linejoin="round" vector-effect="non-scaling-stroke"/>'
        "</svg>",
        l=largura,
        a=altura,
        c=classe,
        area=area,
        linha=linha,
    )


# ---------------------------------------------------------------- componentes com conteúdo


class SlotNode(template.Node):
    def __init__(self, nome, nodelist):
        self.nome = nome
        self.nodelist = nodelist

    def render(self, context):
        # Renderizado pelo ComponenteNode; no fluxo normal não gera nada.
        return ""


@register.tag("slot")
def slot_tag(parser, token):
    bits = token.split_contents()
    if len(bits) != 2:
        raise template.TemplateSyntaxError('Uso: {% slot "nome" %}...{% endslot %}')
    nodelist = parser.parse(("endslot",))
    parser.delete_first_token()
    return SlotNode(bits[1].strip("\"'"), nodelist)


class ComponenteNode(template.Node):
    def __init__(self, nome, kwargs, nodelist):
        self.nome = nome
        self.kwargs = kwargs
        self.nodelist = nodelist

    def render(self, context):
        nome = self.nome.resolve(context)
        valores = {chave: valor.resolve(context) for chave, valor in self.kwargs.items()}
        slots = {
            no.nome: no.nodelist.render(context) for no in self.nodelist if isinstance(no, SlotNode)
        }
        conteudo = self.nodelist.render(context)
        modelo = context.template.engine.get_template(f"components/{nome}.html")
        with context.push(**valores, conteudo=conteudo, slots=slots):
            return modelo.render(context)


@register.tag("componente")
def componente_tag(parser, token):
    """{% componente "card" titulo="Vendas" %} conteúdo {% endcomponente %}

    Renderiza templates/components/<nome>.html com os parâmetros, `conteudo` (o miolo) e
    `slots` (os blocos {% slot "nome" %} do miolo).
    """
    bits = token.split_contents()
    if len(bits) < 2:
        raise template.TemplateSyntaxError('Uso: {% componente "nome" chave=valor %}')
    nome = parser.compile_filter(bits[1])
    restantes = bits[2:]
    kwargs = token_kwargs(restantes, parser)
    if restantes:
        raise template.TemplateSyntaxError(
            f"Parâmetros inválidos em componente: {' '.join(restantes)} (use chave=valor)"
        )
    nodelist = parser.parse(("endcomponente",))
    parser.delete_first_token()
    return ComponenteNode(nome, kwargs, nodelist)


# ---------------------------------------------------------------- utilidades


@register.simple_tag(takes_context=True)
def url_com_params(context, **params) -> str:
    """Query string atual com parâmetros trocados: {% url_com_params page=3 %} -> '?q=a&page=3'.
    Passe valor vazio para remover o parâmetro."""
    query = context["request"].GET.copy()
    for chave, valor in params.items():
        if valor in (None, ""):
            query.pop(chave, None)
        else:
            query[chave] = valor
    codificada = query.urlencode()
    return f"?{codificada}" if codificada else "?"


@register.simple_tag(takes_context=True)
def campos_ocultos_query(context, excluir: str = "") -> str:
    """<input type="hidden"> para cada parâmetro da URL atual, exceto os de `excluir`
    (separados por vírgula). Usado em formulários GET que precisam manter os outros filtros."""
    ignorar = {nome.strip() for nome in excluir.split(",") if nome.strip()}
    campos = [
        format_html('<input type="hidden" name="{}" value="{}">', chave, valor)
        for chave, valores in context["request"].GET.lists()
        if chave not in ignorar
        for valor in valores
    ]
    return mark_safe("".join(campos))


@register.simple_tag
def faixa_paginas(page_obj, nos_lados: int = 1, nas_pontas: int = 1) -> list:
    """Números de página com reticências: [1, '…', 4, 5, 6, '…', 12]."""
    return list(
        page_obj.paginator.get_elided_page_range(
            page_obj.number, on_each_side=nos_lados, on_ends=nas_pontas
        )
    )


@register.simple_tag(takes_context=True)
def mensagens_iniciais(context) -> str:
    request = context.get("request")
    if request is None:
        return ""
    itens = [{"tipo": m.tags or "info", "texto": str(m)} for m in get_messages(request)]
    if not itens:
        return ""
    return json_script(itens, "mensagens-iniciais")


@register.filter
def iniciais(texto) -> str:
    """'Andrey Stahl' -> 'AS'; 'andrey' -> 'AN'."""
    partes = str(texto or "").split()
    if not partes:
        return "?"
    if len(partes) == 1:
        return partes[0][:2].upper()
    return (partes[0][0] + partes[-1][0]).upper()
