type Diagram = {svg: string; width: number; label: string};
type Renderer = (source: string) => Promise<Diagram>;

let renderer: Promise<Renderer> | undefined;

export function loadMermaidRenderer() {
  if (!renderer) {
    renderer = new Promise<Renderer>((resolve, reject) => {
      const frame = document.createElement('iframe');
      frame.className = 'mermaid-renderer';
      frame.title = 'Mermaid 渲染器';
      frame.tabIndex = -1;
      frame.setAttribute('aria-hidden', 'true');
      frame.setAttribute('sandbox', 'allow-scripts allow-same-origin');
      const failed = () => {
        frame.remove();
        reject(new Error('Could not load Mermaid renderer'));
      };
      frame.addEventListener('error', failed, {once: true});
      frame.addEventListener('load', () => {
        const render = (frame.contentWindow as (Window & {renderMermaid?: Renderer}) | null)?.renderMermaid;
        if (render) resolve(render);
        else failed();
      }, {once: true});
      frame.src = '/assets/mermaid-preview.html';
      document.body.append(frame);
    }).catch(error => {
      renderer = undefined;
      throw error;
    });
  }
  return renderer;
}
