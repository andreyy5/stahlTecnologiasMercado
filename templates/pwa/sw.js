{% autoescape off %}/* Service worker do Stahl (apps/core/pwa.py). Versão {{ versao }}.
 * Guarda só o visual (CSS, JS, fontes, ícones) e a página "sem conexão".
 * Telas e dados vêm sempre do servidor: nada de venda ou cliente fica no aparelho.
 */
const CACHE = "stahl-{{ versao }}";
const OFFLINE = "{{ offline }}";
const PRECACHE = {{ precache_json }};
const PREFIXO_STATIC = "{{ prefixo_static }}";

self.addEventListener("install", (evento) => {
  evento.waitUntil(
    caches.open(CACHE).then((cache) => cache.addAll(PRECACHE)).then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (evento) => {
  evento.waitUntil(
    caches
      .keys()
      .then((nomes) => Promise.all(nomes.filter((n) => n !== CACHE).map((n) => caches.delete(n))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (evento) => {
  const pedido = evento.request;
  if (pedido.method !== "GET") return;
  const url = new URL(pedido.url);
  if (url.origin !== self.location.origin) return;

  // Telas: sempre do servidor; sem conexão, a página "sem conexão".
  if (pedido.mode === "navigate") {
    evento.respondWith(fetch(pedido).catch(() => caches.match(OFFLINE)));
    return;
  }

  // Visual: responde do cache na hora e atualiza em segundo plano.
  if (url.pathname.startsWith(PREFIXO_STATIC)) {
    evento.respondWith(
      caches.open(CACHE).then((cache) =>
        cache.match(pedido).then((guardado) => {
          const daRede = fetch(pedido)
            .then((resposta) => {
              if (resposta.ok) cache.put(pedido, resposta.clone());
              return resposta;
            })
            .catch(() => guardado);
          return guardado || daRede;
        })
      )
    );
  }
  // O resto (buscas, fotos, HTMX) vai direto ao servidor.
});
{% endautoescape %}
