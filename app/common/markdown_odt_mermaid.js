async diagramId => {
  const deadline = performance.now() + 8000;
  let svg;
  do {
    const root = document.getElementById(`c${diagramId}`);
    svg = root?.querySelector('svg');
    if (svg) break;
    if (root?.querySelector('pre')) return null;
    await new Promise(resolve => setTimeout(resolve, 50));
  } while (performance.now() < deadline);
  if (!svg || svg.querySelector('.error-icon, .error-text')) return null;

  try {
    const bounds = svg.getBoundingClientRect();
    const viewBox = svg.viewBox.baseVal;
    const width = viewBox.width || bounds.width;
    const height = viewBox.height || bounds.height;
    if (width <= 0 || height <= 0) return null;

    const scale = Math.min(3, 1800 / width, 2400 / height);
    const canvas = document.createElement('canvas');
    canvas.width = Math.max(1, Math.round(width * scale));
    canvas.height = Math.max(1, Math.round(height * scale));

    const clone = svg.cloneNode(true);
    if (!viewBox.width || !viewBox.height) clone.setAttribute('viewBox', `0 0 ${width} ${height}`);
    clone.setAttribute('width', canvas.width);
    clone.setAttribute('height', canvas.height);
    clone.style.width = `${canvas.width}px`;
    clone.style.height = `${canvas.height}px`;
    clone.style.maxWidth = 'none';
    const image = new Image();
    image.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(new XMLSerializer().serializeToString(clone));
    await image.decode();

    const context = canvas.getContext('2d');
    context.fillStyle = '#ffffff';
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.drawImage(image, 0, 0, canvas.width, canvas.height);
    return canvas.toDataURL('image/png').split(',', 2)[1];
  } catch {
    return null;
  }
}
