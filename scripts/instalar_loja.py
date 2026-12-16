"""Prepara o computador da loja para ser o servidor (Windows). Passo a passo: docs/servidor_loja.md.

Uso (num terminal aberto como administrador, dentro da pasta do projeto):
    .venv\\Scripts\\python.exe scripts\\instalar_loja.py            instala ou atualiza
    .venv\\Scripts\\python.exe scripts\\instalar_loja.py --remover  tira o início automático

O que faz:
  1. cria o .env da loja (chave secreta nova, settings `loja`), se ainda não existir;
  2. baixa o Tailwind (para gerar o CSS);
  3. aplica as migrações e avisa se ainda não há um usuário admin;
  4. libera a porta no Firewall do Windows (só redes privadas, como o Wi-Fi da loja);
  5. registra o servidor no Agendador de Tarefas: abre sozinho ao entrar no Windows,
     sem janela, e volta sozinho se cair;
  6. se o Tailscale estiver instalado e conectado: publica o sistema por https
     (`tailscale serve`) e grava o endereço no .env.
"""

import argparse
import ctypes
import json
import os
import secrets
import shutil
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
ENV = RAIZ / ".env"
TAREFA = "Stahl - servidor da loja"
REGRA_FIREWALL = "Stahl - servidor da loja (porta {porta})"
PORTA = int(os.environ.get("STAHL_PORTA", "8000"))


def passo(texto: str) -> None:
    print(f"\n==> {texto}")


def powershell(comando: str, *, verificar: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["powershell.exe", "-NoLogo", "-NoProfile", "-Command", comando],
        capture_output=True,
        text=True,
        check=verificar,
    )


def e_administrador() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except AttributeError:
        return False


def ler_env() -> dict[str, str]:
    valores = {}
    if ENV.exists():
        for linha in ENV.read_text(encoding="utf-8").splitlines():
            chave, sep, valor = linha.strip().partition("=")
            if sep and not chave.startswith("#"):
                valores[chave.strip()] = valor.strip()
    return valores


def gravar_no_env(chave: str, valor: str) -> None:
    linhas = ENV.read_text(encoding="utf-8").splitlines() if ENV.exists() else []
    for i, linha in enumerate(linhas):
        if linha.strip().partition("=")[0].strip() == chave:
            linhas[i] = f"{chave}={valor}"
            break
    else:
        linhas.append(f"{chave}={valor}")
    ENV.write_text("\n".join(linhas) + "\n", encoding="utf-8")


def criar_env() -> None:
    passo("Arquivo .env")
    atual = ler_env()
    if atual.get("DJANGO_SETTINGS_MODULE") == "config.settings.loja":
        print("Já está configurado para a loja.")
        return
    if ENV.exists():
        copia = ENV.with_name(".env.antes-da-loja")
        shutil.copy(ENV, copia)
        print(f"O .env de antes foi guardado em {copia.name}.")
    chave = secrets.token_urlsafe(50)
    ENV.write_text(
        "# Servidor da loja (gerado por scripts/instalar_loja.py). Nunca vai para o git.\n"
        "DJANGO_SETTINGS_MODULE=config.settings.loja\n"
        f"DJANGO_SECRET_KEY={chave}\n"
        "DJANGO_DEBUG=False\n"
        "DB_ENGINE=sqlite\n"
        "# Endereço do Tailscale (preenchido sozinho), ex.: mercado.tail1234.ts.net\n"
        "STAHL_TAILSCALE_HOST=\n"
        "# Pasta das cópias de segurança. Use uma pasta do Google Drive/OneDrive para ir à nuvem.\n"
        "STAHL_PASTA_BACKUP=\n"
        "STAHL_BACKUP_MANTER_DIAS=30\n",
        encoding="utf-8",
    )
    print("Criado com uma chave secreta nova.")


def preparar_django() -> None:
    passo("Tailwind, banco e usuário")
    if not (RAIZ / "bin").exists():
        subprocess.run([sys.executable, "scripts/instalar_tailwind.py"], cwd=RAIZ, check=True)
    subprocess.run([sys.executable, "manage.py", "migrate", "--no-input"], cwd=RAIZ, check=True)
    tem_admin = (
        subprocess.run(
            [
                sys.executable,
                "manage.py",
                "shell",
                "-c",
                "from apps.core.models import Usuario; "
                "print(Usuario.objects.filter(is_active=True, is_superuser=True).exists())",
            ],
            cwd=RAIZ,
            capture_output=True,
            text=True,
            check=True,
        )
        .stdout.strip()
        .endswith("True")
    )
    if not tem_admin:
        print("Ainda não há administrador. Depois da instalação, rode:")
        print("    .venv\\Scripts\\python.exe manage.py createsuperuser")


def liberar_firewall() -> None:
    passo(f"Firewall (porta {PORTA}, redes privadas)")
    nome = REGRA_FIREWALL.format(porta=PORTA)
    powershell(
        f"Remove-NetFirewallRule -DisplayName '{nome}' -ErrorAction SilentlyContinue",
        verificar=False,
    )
    powershell(
        f"New-NetFirewallRule -DisplayName '{nome}' -Direction Inbound -Protocol TCP "
        f"-LocalPort {PORTA} -Action Allow -Profile Private | Out-Null"
    )
    print("Liberada. A rede Wi-Fi da loja precisa estar como 'Rede privada' no Windows.")


def registrar_tarefa() -> None:
    passo("Início automático (Agendador de Tarefas)")
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    executavel = pythonw if pythonw.exists() else Path(sys.executable)
    script = RAIZ / "scripts" / "servidor.py"
    comandos = [
        f"$acao = New-ScheduledTaskAction -Execute '{executavel}' -Argument '\"{script}\"' "
        f"-WorkingDirectory '{RAIZ}'",
        "$gatilho = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME",
        "$config = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries "
        "-DontStopIfGoingOnBatteries -StartWhenAvailable -RestartCount 999 "
        "-RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero) "
        "-MultipleInstances IgnoreNew",
        f"Register-ScheduledTask -TaskName '{TAREFA}' -Action $acao -Trigger $gatilho "
        "-Settings $config -Description 'Sistema Stahl: servidor da loja' -Force | Out-Null",
        f"Stop-ScheduledTask -TaskName '{TAREFA}' -ErrorAction SilentlyContinue",
        f"Start-ScheduledTask -TaskName '{TAREFA}'",
    ]
    powershell("; ".join(comandos))
    print("Registrado e iniciado. Abre sozinho sempre que este usuário entrar no Windows.")


def configurar_tailscale() -> None:
    passo("Tailscale (https para a câmera e acesso de fora)")
    tailscale = shutil.which("tailscale") or r"C:\Program Files\Tailscale\tailscale.exe"
    if not Path(tailscale).exists():
        print("Tailscale não instalado. Instale (tailscale.com/download), entre com a conta")
        print("e rode este instalador de novo. O sistema já funciona pelo Wi-Fi sem ele.")
        return
    status = subprocess.run([tailscale, "status", "--json"], capture_output=True, text=True)
    try:
        dados = json.loads(status.stdout)
    except json.JSONDecodeError:
        dados = {}
    host = (dados.get("Self") or {}).get("DNSName", "").rstrip(".").lower()
    if dados.get("BackendState") != "Running" or not host:
        print("O Tailscale está instalado, mas não conectado. Entre com a conta e rode de novo.")
        return
    servir = subprocess.run(
        [tailscale, "serve", "--bg", str(PORTA)], capture_output=True, text=True, timeout=60
    )
    if servir.returncode != 0:
        print("O `tailscale serve` não funcionou. Mensagem do Tailscale:")
        print((servir.stdout + servir.stderr).strip())
        print("Normalmente falta ligar 'HTTPS Certificates' e 'MagicDNS' no painel do Tailscale")
        print("(login.tailscale.com > DNS). Depois rode este instalador de novo.")
        return
    gravar_no_env("STAHL_TAILSCALE_HOST", host)
    powershell(
        f"Stop-ScheduledTask -TaskName '{TAREFA}'; Start-ScheduledTask -TaskName '{TAREFA}'",
        verificar=False,
    )
    print(f"Publicado em https://{host} (só para aparelhos da sua conta do Tailscale).")


def remover() -> None:
    passo("Removendo o início automático e a regra do firewall")
    powershell(
        f"Stop-ScheduledTask -TaskName '{TAREFA}' -ErrorAction SilentlyContinue", verificar=False
    )
    powershell(
        f"Unregister-ScheduledTask -TaskName '{TAREFA}' -Confirm:$false "
        "-ErrorAction SilentlyContinue",
        verificar=False,
    )
    nome = REGRA_FIREWALL.format(porta=PORTA)
    powershell(
        f"Remove-NetFirewallRule -DisplayName '{nome}' -ErrorAction SilentlyContinue",
        verificar=False,
    )
    print("Pronto. O banco, os backups e o .env continuam onde estão.")


def usar_python_do_projeto() -> None:
    """Chamado com o Python do Windows: roda de novo com o do .venv (onde está o Django)."""
    venv = RAIZ / ".venv" / "Scripts" / "python.exe"
    if Path(sys.prefix).resolve() == (RAIZ / ".venv").resolve():
        return
    if not venv.exists():
        sys.exit(
            "Não achei o ambiente do projeto (.venv). Crie antes, na pasta do projeto:\n"
            "    py -3.13 -m venv .venv\n"
            "    .venv\\Scripts\\python.exe -m pip install -e ."
        )
    print(f"Usando o Python do projeto: {venv}")
    sys.exit(subprocess.run([str(venv), __file__, *sys.argv[1:]], cwd=RAIZ).returncode)


def main() -> None:
    usar_python_do_projeto()
    parser = argparse.ArgumentParser(description="Instala o servidor no computador da loja.")
    parser.add_argument("--remover", action="store_true", help="tira o início automático")
    args = parser.parse_args()
    if sys.platform != "win32":
        sys.exit("Este instalador é para Windows.")
    if not e_administrador():
        sys.exit("Abra o terminal como administrador (o firewall exige) e rode de novo.")
    if args.remover:
        remover()
        return
    criar_env()
    preparar_django()
    liberar_firewall()
    registrar_tarefa()
    configurar_tailscale()
    passo("Pronto")
    print(f"Neste computador: http://localhost:{PORTA}")
    print("Nos celulares (mesmo Wi-Fi): o endereço aparece em logs\\servidor.log")


if __name__ == "__main__":
    main()
