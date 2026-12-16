# Servidor no computador da loja

O sistema roda no computador do mercado, sem domínio e sem VPS:

- **No caixa e nos celulares da loja:** pelo Wi-Fi, em `http://IP-DO-COMPUTADOR:8000`. Funciona mesmo sem internet.
- **Com https e de fora da loja:** pelo **Tailscale**, em `https://NOME.SUA-REDE.ts.net`. Só aparelhos logados na sua conta do Tailscale entram. É esse endereço que libera a câmera do celular, que exige https.
- **Cópias de segurança:** automáticas, ao ligar e a cada 6 horas, guardadas por 30 dias.

## 1. Preparar o computador (uma vez)

1. Instale o **Python 3.13** (python.org). Na instalação, marque "Add python.exe to PATH".
2. Instale o **Git** (git-scm.com) e baixe o projeto:
   ```
   git clone https://github.com/andreyy5/stahlTecnologiasMercado.git C:\Stahl
   cd C:\Stahl
   ```
3. Crie o ambiente e instale as dependências:
   ```
   py -3.13 -m venv .venv
   .venv\Scripts\python.exe -m pip install -e .
   ```
4. No roteador, **reserve o IP** do computador (DHCP estático/reserva de endereço). Assim o endereço que os celulares usam não muda.
5. Em Configurações do Windows → Rede, deixe o Wi-Fi da loja como **Rede privada**.
6. Configure o Windows para **entrar sozinho** no usuário da loja quando ligar. O servidor abre quando esse usuário entra.

## 2. Tailscale (uma vez)

1. Crie uma conta grátis em tailscale.com e instale o Tailscale **no computador da loja**. Entre com a conta.
2. No painel (login.tailscale.com → **DNS**), ligue **MagicDNS** e **HTTPS Certificates**.
3. Instale o app do Tailscale **em cada celular** que vai usar o sistema e entre com a mesma conta.

## 3. Instalar o servidor

Abra o **PowerShell como administrador**, entre na pasta do projeto e rode:

```
cd C:\Stahl
.venv\Scripts\python.exe scripts\instalar_loja.py
```

O instalador:
- cria o `.env` da loja com uma chave secreta nova;
- baixa o Tailwind e prepara o banco;
- libera a porta 8000 no firewall, só para redes privadas;
- registra o início automático: abre sem janela e volta sozinho se cair;
- publica o sistema no Tailscale.

Ele pode ser rodado de novo sem problema, por exemplo depois de configurar o Tailscale.

Se ele avisar que não há administrador, crie o seu usuário:

```
.venv\Scripts\python.exe manage.py createsuperuser
```

## 4. Endereços

- **Neste computador:** http://localhost:8000
- **Nos celulares, pelo Wi-Fi:** o endereço aparece no começo de `logs\servidor.log`, algo como `http://192.168.0.10:8000`. Se aparecer mais de um, use o que começa como o IP do roteador (geralmente `192.168.0.` ou `192.168.1.`).
- **Pelo Tailscale (https):** aparece no fim da instalação e no `.env` (`STAHL_TAILSCALE_HOST`).

## 5. Backup na nuvem

No `.env`, aponte `STAHL_PASTA_BACKUP` para uma pasta sincronizada do **Google Drive** ou do **OneDrive**, por exemplo:

```
STAHL_PASTA_BACKUP=C:\Users\Loja\Google Drive\Backups Stahl
```

Depois reinicie o servidor: Agendador de Tarefas → "Stahl - servidor da loja" → Finalizar → Executar.

- Sem essa configuração, as cópias ficam em `C:\Stahl\backups`.
- Para fazer uma cópia na hora: `.venv\Scripts\python.exe manage.py backup`.
- Para restaurar: pare o servidor (Agendador → "Stahl - servidor da loja" → Finalizar) e rode
  ```
  .venv\Scripts\python.exe manage.py restaurar_backup "C:\caminho\stahl-backup-AAAA-MM-DD_HHMMSS.zip"
  ```
  O comando confere o arquivo, faz antes uma cópia do estado atual (para dar para voltar atrás), troca o banco e as fotos/anexos e pede para digitar `restaurar` para confirmar. Depois ligue o servidor de novo (ele aplica as migrações sozinho).

## 5.1 Celular como aplicativo

Pelo endereço do Tailscale (https), o Chrome do celular oferece **"Instalar app"** (ou menu ⋮ → "Adicionar à tela inicial"). O ícone abre o sistema em tela cheia. Sem conexão com o computador da loja, aparece a página "Sem conexão com o servidor"; nada de venda fica guardado no celular.

## 5.2 Usuários e Pix

- **Usuários:** menu do usuário → "Usuários" (só o admin). Cria, muda o papel, desativa (ninguém é apagado) e define a senha. Cada um troca a própria senha em "Trocar minha senha".
- **QR Code do Pix:** Configurações → "Pix no caixa". Ligado, o PDV mostra um QR com o valor da venda ao escolher Pix. O sistema não fala com o banco: confira no celular da loja se o Pix caiu antes de finalizar.

## 6. Atualizar o sistema

```
cd C:\Stahl
git pull
.venv\Scripts\python.exe -m pip install -e .
```

Depois reinicie a tarefa no Agendador. Ao ligar, o servidor aplica as migrações e gera o CSS sozinho.

## 7. Problemas comuns

- **O celular não abre o endereço:** confira se está no mesmo Wi-Fi, se a rede está como "Rede privada" e se o IP não mudou (veja o `logs\servidor.log`).
- **A câmera não liga:** abra pelo endereço `https://...ts.net`, com o app do Tailscale ligado no celular.
- **Erros:** ficam em `logs\servidor.log`.
- **Desinstalar o início automático:** `.venv\Scripts\python.exe scripts\instalar_loja.py --remover`. O banco e os backups ficam.
- **Nobreak:** se possível, use um, para uma queda de energia não pegar o banco no meio de uma gravação.
