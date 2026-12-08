import mermaid from 'mermaid';
import DOMPurify from 'dompurify';

mermaid.initialize({
  startOnLoad: false,
  securityLevel: 'strict',
  suppressErrorRendering: true,
  htmlLabels: false,
  secure: ['secure', 'securityLevel', 'startOnLoad', 'suppressErrorRendering', 'htmlLabels',
    'maxTextSize', 'maxEdges', 'themeCSS', 'fontFamily', 'altFontFamily'],
  fontFamily: 'system-ui, "Microsoft YaHei UI", sans-serif',
});

let nextId = 0;
Object.assign(window, {
  async renderMermaid(source: string) {
    const container = document.createElement('div');
    document.body.append(container);
    try {
      const {svg} = await mermaid.render('diagram-' + nextId++, source, container);
      const clean = DOMPurify.sanitize(svg, {
        USE_PROFILES: {svg: true, svgFilters: true},
        ADD_TAGS: ['style'],
        FORBID_TAGS: ['a', 'foreignObject', 'image'],
      });
      const output = new DOMParser().parseFromString(clean, 'image/svg+xml').documentElement;
      const [, , width, height] = (output.getAttribute('viewBox') ?? '').split(/[\s,]+/).map(Number);
      if (output.localName !== 'svg' || !Number.isFinite(width) || !Number.isFinite(height) || width <= 0 || height <= 0) {
        throw new Error('Invalid Mermaid output');
      }
      output.setAttribute('width', String(Math.ceil(width)));
      output.setAttribute('height', String(Math.ceil(height)));
      output.removeAttribute('style');
      return {svg: new XMLSerializer().serializeToString(output), width: Math.ceil(width),
        label: output.getAttribute('aria-label') || output.querySelector('title')?.textContent || 'Mermaid 图表'};
    } finally {
      container.remove();
    }
  },
});
