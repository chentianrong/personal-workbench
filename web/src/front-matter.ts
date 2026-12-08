import { isMap, isScalar, isSeq, parseDocument } from 'yaml';

export function readFrontMatter(body: string) {
  const opening = /^\uFEFF?---[ \t]*\r?\n/.exec(body);
  if (!opening) return {markdown: body};
  const afterOpening = body.slice(opening[0].length);
  const closing = /^---[ \t]*(?:\r?\n|$)/m.exec(afterOpening);
  if (!closing) return {markdown: body};

  const source = afterOpening.slice(0, closing.index);
  const document = parseDocument(source, {schema: 'failsafe', logLevel: 'silent'});
  if (document.errors.length || !isMap(document.contents)) return {markdown: body};

  // Use the YAML nodes directly to retain key order and the written form of scalars.
  const display = (node: unknown) => {
    if (isScalar(node)) return String(node.value ?? '');
    if (node && typeof node === 'object' && 'range' in node && Array.isArray(node.range)) {
      return source.slice(node.range[0], node.range[1]).trim();
    }
    return '';
  };
  const properties = document.contents.items.map(({key, value}) => {
    const name = display(key);
    return {
      name,
      value: display(value),
      tags: name === 'tags' && isSeq(value) ? value.items.map(display) : undefined,
    };
  });
  return {markdown: afterOpening.slice(closing.index + closing[0].length), properties};
}
