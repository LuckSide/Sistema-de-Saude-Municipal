/**
 * Impressão isolada de um único documento (comprovante, termo, laudo).
 *
 * O `window.print()` tradicional imprime a página inteira: além do documento,
 * o navegador precisa processar toda a aplicação (menus, modais, gráficos,
 * overlays com blur e animações). Em impressoras mais lentas isso gera um
 * spool enorme e o trabalho fica "recebendo dados" sem terminar.
 *
 * Aqui clonamos apenas o conteúdo do documento para um iframe próprio, com o
 * mesmo CSS da aplicação, e imprimimos esse iframe. O trabalho enviado à
 * impressora passa a conter somente o comprovante.
 */

const PRINT_FRAME_ID = "print-document-frame";

function escapeHtml(value: string): string {
  return value
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function collectHeadStyles(): string {
  // Somente o <head>: estilos declarados dentro de componentes (por exemplo
  // regras `body * { visibility: hidden }`) não devem vazar para o documento.
  return Array.from(document.head.querySelectorAll('style, link[rel="stylesheet"]'))
    .map((node) => node.outerHTML)
    .join("\n");
}

export interface PrintDocumentOptions {
  /** Título do documento (também usado como nome sugerido no "Salvar PDF"). */
  title?: string;
  /** CSS extra específico do documento impresso. */
  extraCss?: string;
}

/**
 * Imprime apenas `target` em um documento isolado.
 * Retorna `false` quando não foi possível montar o iframe (o chamador pode
 * cair no `window.print()` como último recurso).
 */
export function printDocumentIsolated(
  target: HTMLElement | null,
  options: PrintDocumentOptions = {},
): boolean {
  if (!target || typeof document === "undefined") return false;

  document.getElementById(PRINT_FRAME_ID)?.remove();

  const iframe = document.createElement("iframe");
  iframe.id = PRINT_FRAME_ID;
  iframe.setAttribute("aria-hidden", "true");
  iframe.setAttribute("tabindex", "-1");
  iframe.style.position = "fixed";
  iframe.style.left = "-10000px";
  iframe.style.top = "0";
  iframe.style.width = "1px";
  iframe.style.height = "1px";
  iframe.style.border = "0";
  iframe.style.opacity = "0";
  iframe.style.pointerEvents = "none";
  document.body.appendChild(iframe);

  const win = iframe.contentWindow;
  const doc = iframe.contentDocument || win?.document;
  if (!win || !doc) {
    iframe.remove();
    return false;
  }

  const clone = target.cloneNode(true) as HTMLElement;
  clone.querySelectorAll(".no-print, [data-print-hidden]").forEach((node) => node.remove());
  clone.querySelectorAll("img").forEach((img) => {
    img.loading = "eager";
  });

  // Garante que o conteúdo não fique preso ao tamanho de tela (scroll/max-h)
  // nem a posicionamentos usados apenas no modal.
  Object.assign(clone.style, {
    position: "static",
    inset: "auto",
    width: "100%",
    maxWidth: "100%",
    height: "auto",
    maxHeight: "none",
    overflow: "visible",
    margin: "0",
    padding: "0",
    borderRadius: "0",
    boxShadow: "none",
    background: "#ffffff",
  });

  const title = options.title || document.title || "documento";

  const baseCss = `
    @page { size: A4 portrait; margin: 8mm 10mm; }
    html, body {
      width: auto !important;
      height: auto !important;
      min-height: 0 !important;
      margin: 0 !important;
      padding: 0 !important;
      background: #ffffff !important;
    }
    body {
      -webkit-print-color-adjust: exact !important;
      print-color-adjust: exact !important;
      font-family: "Public Sans", system-ui, -apple-system, sans-serif;
    }
    body * {
      animation: none !important;
      transition: none !important;
      -webkit-print-color-adjust: exact !important;
      print-color-adjust: exact !important;
    }
    .no-print, [data-print-hidden] { display: none !important; }
    table { width: 100% !important; border-collapse: collapse; }
    thead { display: table-header-group; }
    tr, img { break-inside: avoid; page-break-inside: avoid; }
    /* Nunca manter "break-inside: avoid" no documento inteiro: quando o
       conteúdo é maior que a folha isso faz o navegador gerar páginas
       repetidas/em branco e travar o spool. */
    #area-comprovante-print,
    #comprovante-a4-impressao {
      break-inside: auto !important;
      page-break-inside: auto !important;
    }
    ${options.extraCss || ""}
  `;

  try {
    doc.open();
    doc.write(
      `<!doctype html><html lang="pt-BR"><head><meta charset="utf-8" />` +
        `<title>${escapeHtml(title)}</title>` +
        collectHeadStyles() +
        `<style>${baseCss}</style>` +
        `</head><body></body></html>`,
    );
    doc.close();
    doc.body.appendChild(clone);
  } catch {
    iframe.remove();
    return false;
  }

  let printed = false;
  const cleanup = () => {
    window.setTimeout(() => {
      iframe.remove();
    }, 800);
  };

  const doPrint = () => {
    if (printed) return;
    printed = true;
    try {
      win.focus();
      win.print();
    } catch {
      iframe.remove();
    }
  };

  const waitForAssets = () => {
    const images = Array.from(doc.images || []);
    const pending = images
      .filter((img) => !img.complete)
      .map(
        (img) =>
          new Promise<void>((resolve) => {
            const done = () => resolve();
            img.addEventListener("load", done, { once: true });
            img.addEventListener("error", done, { once: true });
          }),
      );
    // Não deixa uma imagem problemática segurar a impressão para sempre.
    Promise.race([
      Promise.all(pending),
      new Promise<void>((resolve) => window.setTimeout(resolve, 2000)),
    ]).then(() => window.setTimeout(doPrint, 60));
  };

  const tryPrint = () => {
    if (doc.readyState !== "complete") return;
    waitForAssets();
  };

  win.addEventListener("afterprint", cleanup, { once: true });
  win.addEventListener("load", tryPrint, { once: true });
  window.setTimeout(tryPrint, 50);
  // Se o usuário fechar/cancelar o diálogo em navegadores sem afterprint.
  window.setTimeout(() => {
    if (!printed) tryPrint();
  }, 1500);
  window.setTimeout(cleanup, 120000);

  return true;
}
