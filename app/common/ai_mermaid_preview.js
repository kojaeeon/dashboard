// The Mermaid code comes from an AI answer. It is inert until the user
// opens a preview, and never becomes HTML or a script in the chat page.
(event) => {
  const button = event.target.closest('button[data-ai-diagram-mode]');
  if (!button || !event.currentTarget.contains(button)) return;
  const figure = button.closest('.ai-snippet');
  const code = figure.querySelector('code[data-ai-code]');
  const preview = figure.querySelector('[data-ai-diagram-preview]');
  const rendering = button.dataset.aiDiagramMode === 'render';
  code.closest('pre').hidden = rendering;
  preview.hidden = !rendering;
  for (const control of figure.querySelectorAll('button[data-ai-diagram-mode]')) {
    control.setAttribute('aria-pressed', String(control === button));
  }
  if (!rendering || preview.dataset.initialized) return;
  preview.dataset.initialized = 'true';

  const source = code.textContent || '';
  const unavailable = '다이어그램을 렌더링할 수 없어요. 텍스트 모드에서 원본을 볼 수 있어요.';
  // Render static diagrams only. Reject configuration, image nodes, and
  // external references before Mermaid sees them, in addition to the CSP.
  const config = /^\s*---|%%\s*\{/;
  const external = /(?:https?:|data:|blob:|file:|ftp:|\/\/|\burl\s*\(|\bimg["\x27]?\s*:|@import\b|\\|(?:&?#\d+|&#x[0-9a-f]+);|<\s*(?:img|image|iframe|link|script|style)\b)/i;
  if (!source.trim() || source.length > 16000 || config.test(source) || external.test(source)) {
    preview.textContent = unavailable;
    return;
  }

  let bundle;
  try {
    const imports = JSON.parse(document.querySelector('script[type="importmap"]').textContent).imports;
    bundle = new URL(imports['nicegui-mermaid'], document.baseURI);
    if (bundle.origin !== location.origin ||
        !/\/_nicegui\/[\w.-]+\/esm\/[\w.-]+\/index\.js$/.test(bundle.pathname)) throw Error();
  } catch {
    preview.textContent = unavailable;
    return;
  }

  // Allow only the installed Mermaid module and its sibling chunks, never
  // model-supplied scripts, images, fonts, connections, frames or forms.
  const nonce = Array.from(crypto.getRandomValues(new Uint8Array(16)), x => x.toString(16).padStart(2, '0')).join('');
  const scripts = new URL('.', bundle).href;
  const policy = "default-src 'none'; base-uri 'none'; form-action 'none'; " +
    "script-src 'nonce-" + nonce + "' " + scripts + "; script-src-attr 'none'; " +
    "style-src 'unsafe-inline'; img-src blob: data:;";
  const literal = value => JSON.stringify(value).replace(/</g, '\\u003c');
  const frame = document.createElement('iframe');
  frame.title = 'Mermaid 다이어그램';
  frame.className = 'ai-mermaid-frame';
  frame.setAttribute('sandbox', 'allow-scripts allow-same-origin');
  frame.referrerPolicy = 'no-referrer';
  frame.srcdoc = '<!doctype html><html lang="ko"><meta charset="utf-8">' +
    '<meta http-equiv="Content-Security-Policy" content="' + policy + '">' +
    '<style>body{margin:0;padding:12px;font:14px system-ui;color:#243249;background:#fff}' +
    'img{display:block;max-width:100%;margin:auto}#stage{width:100%}</style>' +
    '<p id="status" role="status">다이어그램을 그리는 중…</p><div id="stage"></div>' +
    '<script type="module" nonce="' + nonce + '">' +
    'const stage = document.getElementById("stage"), status = document.getElementById("status");' +
    'try { const {mermaid} = await import(' + literal(bundle.href) + ');' +
    'mermaid.initialize({startOnLoad:false,securityLevel:"strict",theme:"default",htmlLabels:false,' +
    'maxTextSize:16000,maxEdges:300,suppressErrorRendering:true});' +
    'const {svg} = await mermaid.render("aiDiagram", ' + literal(source) + ', stage);' +
    'const url = URL.createObjectURL(new Blob([svg], {type:"image/svg+xml"}));' +
    'const img = new Image(); img.alt = "Mermaid 다이어그램";' +
    'img.onload = () => { stage.replaceChildren(img); status.remove(); URL.revokeObjectURL(url); };' +
    'img.onerror = () => { URL.revokeObjectURL(url); stage.replaceChildren(); status.textContent = ' + literal(unavailable) + '; };' +
    'img.src = url;' +
    '} catch { stage.replaceChildren(); status.textContent = ' + literal(unavailable) + '; }' +
    '</scr' + 'ipt></html>';
  preview.replaceChildren(frame);
}
