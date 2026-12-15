"""Itens do menu lateral. Itens cuja URL ainda não existe aparecem como "Em breve"."""

from dataclasses import dataclass

from django.urls import NoReverseMatch, reverse
from django.utils.module_loading import import_string


@dataclass(frozen=True)
class ItemMenu:
    rotulo: str
    icone: str
    url_name: str
    namespaces: tuple[str, ...] = ()
    somente_admin: bool = False
    nova_aba: bool = False
    badge: str | None = None  # caminho de uma função sem argumentos que devolve o contador


@dataclass
class ItemMenuRenderizado:
    rotulo: str
    icone: str
    url: str | None
    ativo: bool
    nova_aba: bool = False
    badge: int | None = None  # contador de alertas (Estoque/Financeiro, fases 2 e 6)

    @property
    def em_breve(self) -> bool:
        return self.url is None


MENU = [
    ItemMenu("Painel", "layout-dashboard", "painel:inicio", ("painel",)),
    ItemMenu("PDV", "scan-barcode", "vendas:pdv"),
    ItemMenu("Vendas", "receipt-text", "vendas:venda_lista", ("vendas",)),
    ItemMenu("Produtos", "package", "catalogo:produto_lista", ("catalogo",)),
    ItemMenu(
        "Estoque",
        "warehouse",
        "estoque:inicio",
        ("estoque",),
        somente_admin=True,
        badge="apps.estoque.services.total_alertas",
    ),
    ItemMenu("Clientes", "users", "clientes:cliente_lista", ("clientes",)),
    ItemMenu(
        "Financeiro",
        "wallet",
        "financeiro:inicio",
        ("financeiro",),
        somente_admin=True,
        badge="apps.financeiro.services.contas_para_hoje",
    ),
    ItemMenu(
        "Relatórios", "chart-column", "relatorios:inicio", ("relatorios",), somente_admin=True
    ),
    ItemMenu("Configurações", "settings", "core:configuracoes", somente_admin=True),
]


def montar_menu(request) -> list[ItemMenuRenderizado]:
    usuario = request.user
    if not usuario.is_authenticated:
        return []
    match = getattr(request, "resolver_match", None)
    namespace = match.namespace if match else ""
    view_name = match.view_name if match else ""

    itens = []
    for item in MENU:
        if item.somente_admin and not usuario.is_admin:
            continue
        try:
            url = reverse(item.url_name)
        except NoReverseMatch:
            url = None
        ativo = url is not None and (
            view_name == item.url_name or (namespace and namespace in item.namespaces)
        )
        badge = import_string(item.badge)() if item.badge and url else None
        itens.append(
            ItemMenuRenderizado(
                item.rotulo, item.icone, url, bool(ativo), item.nova_aba, badge or None
            )
        )
    return itens
