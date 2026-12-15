/*
 * Leitura de código de barras: leitor USB (modo teclado) e câmera do celular.
 *
 *   Stahl.lerCodigo()  abre a câmera e devolve (Promise) o código lido, ou null se cancelar.
 *   x-data="campoCodigo" (components/form/widgets/codigo_barras.html): Enter ou leitura pela
 *   câmera disparam o evento `codigo-lido` no campo (use hx-trigger="codigo-lido").
 *
 * Câmera: BarcodeDetector nativo quando existe (Chrome no Android); senão carrega o ZXing
 * vendorizado só nessa hora (iPhone, Chrome/Edge no Windows). O navegador só libera a câmera
 * em conexão segura (HTTPS ou localhost).
 */
(function () {
  "use strict";

  const FORMATOS_NATIVOS = ["ean_13", "ean_8", "upc_a", "upc_e", "code_128"];
  const INTERVALO_NATIVO_MS = 120;
  let zxing = null;
  let leituraAtual = null;

  // ------------------------------------------------------------ validação (GTIN)
  function gtinValido(codigo) {
    const corpo = codigo.slice(0, -1);
    let soma = 0;
    for (let i = 0; i < corpo.length; i++) {
      const digito = Number(corpo[corpo.length - 1 - i]);
      soma += digito * (i % 2 === 0 ? 3 : 1);
    }
    return (10 - (soma % 10)) % 10 === Number(codigo.slice(-1));
  }

  // Leituras parciais da câmera costumam falhar no dígito verificador: só aceita as válidas.
  function leituraAceitavel(codigo) {
    if (!codigo) return false;
    if (!/^\d+$/.test(codigo)) return codigo.length >= 4; // Code 128 alfanumérico
    if ([8, 12, 13, 14].includes(codigo.length)) return gtinValido(codigo);
    return codigo.length >= 6;
  }

  // ------------------------------------------------------------ motores de leitura
  async function detectorNativo() {
    if (!("BarcodeDetector" in window)) return null;
    try {
      const suportados = await window.BarcodeDetector.getSupportedFormats();
      const formatos = FORMATOS_NATIVOS.filter((f) => suportados.includes(f));
      if (!formatos.includes("ean_13")) return null;
      return new window.BarcodeDetector({ formats: formatos });
    } catch (e) {
      return null;
    }
  }

  function carregarZxing(url) {
    if (window.ZXingBrowser) return Promise.resolve(window.ZXingBrowser);
    if (!zxing) {
      zxing = new Promise((resolve, reject) => {
        const script = document.createElement("script");
        script.src = url;
        script.onload = () => resolve(window.ZXingBrowser);
        script.onerror = () => {
          zxing = null;
          reject(new Error("Não foi possível carregar o leitor."));
        };
        document.head.appendChild(script);
      });
    }
    return zxing;
  }

  function mensagemDeErro(erro) {
    const nome = erro && erro.name;
    if (nome === "NotAllowedError" || nome === "SecurityError")
      return "Sem permissão para usar a câmera. Libere o acesso nas configurações do navegador.";
    if (nome === "NotFoundError" || nome === "OverconstrainedError")
      return "Nenhuma câmera encontrada neste aparelho.";
    if (nome === "NotReadableError")
      return "A câmera está sendo usada por outro aplicativo.";
    return "Não foi possível abrir a câmera.";
  }

  // ------------------------------------------------------------ leitura
  class Leitura {
    constructor(dialogo, resolver) {
      this.dialogo = dialogo;
      this.resolver = resolver;
      this.ativa = true;
      this.stream = null;
      this.controles = null;
      this.timer = null;
      this.video = dialogo.querySelector("video");
      this.status = dialogo.querySelector("[data-status]");
      this.botaoLanterna = dialogo.querySelector("[data-lanterna]");
      this.lanternaLigada = false;
    }

    avisar(texto, erro = false) {
      if (!this.status) return;
      this.status.textContent = texto;
      this.status.classList.toggle("text-danger", erro);
      this.status.classList.toggle("text-muted", !erro);
    }

    async iniciar() {
      this.avisar("Abrindo a câmera...");
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: false,
        video: {
          facingMode: { ideal: "environment" },
          width: { ideal: 1280 },
          height: { ideal: 720 },
        },
      });
      if (!this.ativa) {
        stream.getTracks().forEach((t) => t.stop());
        return;
      }
      this.stream = stream;
      this.prepararLanterna();

      const nativo = await detectorNativo();
      if (nativo) {
        this.video.srcObject = stream;
        await this.video.play();
        this.avisar("Aponte a câmera para o código de barras.");
        this.lerComDetector(nativo);
        return;
      }

      this.avisar("Preparando o leitor...");
      const ZX = await carregarZxing(this.dialogo.querySelector("[data-url-zxing]").dataset.urlZxing);
      if (!this.ativa) return;
      const leitor = new ZX.BrowserMultiFormatOneDReader(undefined, {
        delayBetweenScanAttempts: 100,
        delayBetweenScanSuccess: 300,
      });
      this.controles = await leitor.decodeFromStream(stream, this.video, (resultado) => {
        if (resultado && this.ativa) {
          const codigo = resultado.getText();
          if (leituraAceitavel(codigo)) this.concluir(codigo);
        }
      });
      if (!this.ativa) this.controles.stop();
      else this.avisar("Aponte a câmera para o código de barras.");
    }

    lerComDetector(detector) {
      const tentar = async () => {
        if (!this.ativa) return;
        try {
          const achados = await detector.detect(this.video);
          const codigo = achados.map((a) => a.rawValue).find(leituraAceitavel);
          if (codigo) return this.concluir(codigo);
        } catch (e) {
          /* quadro ainda não disponível: tenta de novo */
        }
        this.timer = setTimeout(tentar, INTERVALO_NATIVO_MS);
      };
      tentar();
    }

    prepararLanterna() {
      if (!this.botaoLanterna) return;
      const trilha = this.stream.getVideoTracks()[0];
      const recursos = (trilha && trilha.getCapabilities && trilha.getCapabilities()) || {};
      this.botaoLanterna.hidden = !recursos.torch;
      this.botaoLanterna.setAttribute("aria-pressed", "false");
    }

    async alternarLanterna() {
      const trilha = this.stream && this.stream.getVideoTracks()[0];
      if (!trilha) return;
      this.lanternaLigada = !this.lanternaLigada;
      try {
        await trilha.applyConstraints({ advanced: [{ torch: this.lanternaLigada }] });
        this.botaoLanterna.setAttribute("aria-pressed", String(this.lanternaLigada));
      } catch (e) {
        this.lanternaLigada = false;
      }
    }

    concluir(codigo) {
      if (!this.ativa) return;
      if (navigator.vibrate) navigator.vibrate(60);
      this.encerrar(codigo);
    }

    encerrar(codigo = null) {
      if (!this.ativa) return;
      this.ativa = false;
      clearTimeout(this.timer);
      if (this.controles) this.controles.stop();
      if (this.stream) this.stream.getTracks().forEach((t) => t.stop());
      this.video.srcObject = null;
      if (this.botaoLanterna) this.botaoLanterna.hidden = true;
      if (leituraAtual === this) leituraAtual = null;
      if (this.dialogo.open) this.dialogo.close();
      this.resolver(codigo);
    }
  }

  function lerCodigo() {
    const dialogo = document.getElementById("leitor-camera");
    if (!dialogo) return Promise.resolve(null);
    if (!window.isSecureContext || !navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      window.Stahl.toast(
        "A câmera só funciona em conexão segura (HTTPS). Use o leitor ou digite o código.",
        "erro",
      );
      return Promise.resolve(null);
    }
    if (leituraAtual) leituraAtual.encerrar(null);

    return new Promise((resolve) => {
      const leitura = new Leitura(dialogo, resolve);
      leituraAtual = leitura;
      dialogo.addEventListener("close", () => leitura.encerrar(null), { once: true });
      dialogo.showModal();
      leitura.iniciar().catch((erro) => {
        if (leitura.ativa) leitura.avisar(mensagemDeErro(erro), true);
      });
    });
  }

  // Botão da lanterna (dentro do diálogo do leitor).
  document.addEventListener("click", (e) => {
    if (e.target.closest("[data-lanterna]") && leituraAtual) leituraAtual.alternarLanterna();
  });

  window.Stahl = Object.assign(window.Stahl || {}, { lerCodigo, codigoGtinValido: gtinValido });

  // ------------------------------------------------------------ Alpine
  document.addEventListener("alpine:init", () => {
    window.Alpine.data("campoCodigo", () => ({
      async abrirCamera() {
        const codigo = await lerCodigo();
        if (!codigo) return;
        const campo = this.$refs.campo;
        campo.value = codigo;
        campo.dispatchEvent(new Event("input", { bubbles: true }));
        campo.focus();
        this.confirmar();
      },

      // Enter (o leitor USB manda Enter no fim) ou leitura pela câmera.
      confirmar() {
        const campo = this.$refs.campo;
        campo.dispatchEvent(
          new CustomEvent("codigo-lido", { bubbles: true, detail: { codigo: campo.value.trim() } }),
        );
      },
    }));
  });
})();
