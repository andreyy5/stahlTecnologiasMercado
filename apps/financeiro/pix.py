"""Pix "copia e cola" e QR Code (BR Code estático do Banco Central), sem integração com banco.

O QR leva a chave, o recebedor, a cidade e o valor da venda: o cliente escaneia e o valor já
vem preenchido. A confirmação continua sendo conferir o Pix no celular da loja.
Especificação: Manual de Padrões para Iniciação do Pix (BCB), formato EMV-QRCPS.
"""

import re
import unicodedata
from decimal import Decimal

import segno

GUI_PIX = "br.gov.bcb.pix"
TAMANHO_NOME = 25
TAMANHO_CIDADE = 15
RE_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
RE_ALEATORIA = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


class ChavePixInvalida(ValueError):
    pass


def sem_acentos(texto: str) -> str:
    """O BR Code só aceita ASCII: "São Luís" vira "Sao Luis"."""
    normal = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in normal if ord(c) < 128 and not unicodedata.combining(c)).strip()


def cpf_valido(digitos: str) -> bool:
    if len(digitos) != 11 or len(set(digitos)) == 1:
        return False
    for posicao in (9, 10):
        soma = sum(int(digitos[i]) * (posicao + 1 - i) for i in range(posicao))
        if (soma * 10 % 11) % 10 != int(digitos[posicao]):
            return False
    return True


def normalizar_chave(chave: str) -> str:
    """Deixa a chave no formato que o Pix espera (CPF/CNPJ só números, celular com +55)."""
    chave = (chave or "").strip()
    if not chave:
        raise ChavePixInvalida("Informe a chave Pix.")
    if "@" in chave:
        if not RE_EMAIL.match(chave) or len(chave) > 77:
            raise ChavePixInvalida("E-mail inválido para chave Pix.")
        return chave.lower()
    if RE_ALEATORIA.match(chave.lower()):
        return chave.lower()
    digitos = re.sub(r"\D", "", chave)
    parece_celular = chave.startswith("+") or "(" in chave or len(digitos) in (12, 13)
    if len(digitos) == 11 and not parece_celular:
        if cpf_valido(digitos):
            return digitos
        parece_celular = digitos[2] == "9"
    if parece_celular:
        if digitos.startswith("55") and len(digitos) in (12, 13):
            digitos = digitos[2:]
        if len(digitos) != 11 or digitos[2] != "9":
            raise ChavePixInvalida("Celular inválido: use DDD + número, ex.: (99) 98888-7777.")
        return f"+55{digitos}"
    if len(digitos) == 14:
        return digitos  # CNPJ
    raise ChavePixInvalida(
        "Chave Pix não reconhecida. Use CPF, CNPJ, celular, e-mail ou a chave aleatória."
    )


def _campo(identificador: str, valor: str) -> str:
    return f"{identificador}{len(valor):02d}{valor}"


def crc16(dados: str) -> str:
    """CRC-16/CCITT-FALSE (polinômio 0x1021, início 0xFFFF), como pede o BR Code."""
    crc = 0xFFFF
    for byte in dados.encode("utf-8"):
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if crc & 0x8000 else crc << 1
            crc &= 0xFFFF
    return f"{crc:04X}"


def payload_pix(
    chave: str, nome: str, cidade: str, valor: Decimal | None = None, txid: str = "***"
) -> str:
    """Texto do Pix copia e cola. `valor` em reais; None deixa o cliente digitar."""
    conta = _campo("00", GUI_PIX) + _campo("01", normalizar_chave(chave))
    partes = [
        _campo("00", "01"),
        _campo("26", conta),
        _campo("52", "0000"),
        _campo("53", "986"),
    ]
    if valor is not None:
        if valor <= 0:
            raise ValueError("O valor do Pix precisa ser maior que zero.")
        partes.append(_campo("54", f"{valor.quantize(Decimal('0.01'))}"))
    partes += [
        _campo("58", "BR"),
        _campo("59", sem_acentos(nome)[:TAMANHO_NOME] or "LOJA"),
        _campo("60", sem_acentos(cidade)[:TAMANHO_CIDADE] or "BRASIL"),
        _campo("62", _campo("05", txid)),
    ]
    sem_crc = "".join(partes) + "6304"
    return sem_crc + crc16(sem_crc)


def qr_svg(payload: str) -> str:
    """SVG do QR. Sempre preto no branco: leitores de celular erram com QR invertido."""
    return segno.make(payload, error="m").svg_inline(
        scale=6, border=2, dark="#000000", light="#ffffff", omitsize=True
    )
