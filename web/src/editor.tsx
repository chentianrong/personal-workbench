import { useEffect, useMemo, useRef, useState } from 'preact/hooks';
import { marked } from 'marked';
import DOMPurify from 'dompurify';
import 'github-markdown-css/github-markdown-light.css';
import { all, api, ApiError, attachmentUrl, endpoints, upload, type Attachment, type Entry, type Kind, type Project, type Tag, type Task } from './api';
import { Empty, ErrorLine, Icon, IconButton, labels, priorities, statuses, taskDefaults, useResource } from './shared';
import { readFrontMatter } from './front-matter';
import { loadMermaidRenderer } from './mermaid-frame';

type Detail = {kind: Kind; id?: string; projectId?: string};
type RecordData = Project | Task | Entry | Tag;
type Draft = {title: string; description: string; body: string; url: string; project_id: string; due_date: string; status: string; priority: string; tag_ids: string[]};
type Confirmation = {message: string; label: string; action: () => Promise<void>};
const noFiles: Attachment[] = [];

function draftFor(detail: Detail, data?: RecordData): Draft {
  const item = (data ?? {}) as Partial<Project & Task & Entry & Tag>;
  return {
    title: item.title ?? item.name ?? '', description: item.description ?? '', body: item.body ?? '',
    url: item.url ?? '', project_id: item.project_id ?? detail.projectId ?? '', due_date: item.due_date ?? '',
    status: item.status ?? taskDefaults.status, priority: item.priority ?? taskDefaults.priority, tag_ids: item.tag_ids ?? [],
  };
}

function parseMarkdown(body: string) {
  const {markdown, properties} = readFrontMatter(body);
  const diagrams: string[] = [];
  const renderer = new marked.Renderer();
  renderer.html = () => '';
  renderer.code = function(token) {
    const code = marked.Renderer.prototype.code.call(this, token);
    if (token.lang?.trim().split(/\s+/, 1)[0].toLowerCase() !== 'mermaid') return code;
    const index = diagrams.push(token.text) - 1;
    return '<div data-diagram="' + index + '">' + code + '</div>';
  };
  renderer.image = ({href, text}) => {
    const placeholder = document.createElement('span');
    placeholder.dataset.source = href;
    placeholder.textContent = text || '图片';
    return placeholder.outerHTML;
  };
  const rendered = marked.parse(markdown, {async: false, breaks: true, renderer});
  const html = DOMPurify.sanitize(rendered, {
    ALLOWED_TAGS: ['a', 'blockquote', 'br', 'code', 'del', 'div', 'em', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'hr', 'li', 'ol', 'p', 'pre', 'span', 'strong', 'table', 'tbody', 'td', 'th', 'thead', 'tr', 'ul'],
    ALLOWED_ATTR: ['href', 'title', 'data-source', 'data-diagram'],
    ALLOWED_URI_REGEXP: /^(?:https?:\/\/|attachment:|#)/i,
  });
  return {html, properties, diagrams};
}

function Markdown({body, files}: {body: string; files: Attachment[]}) {
  const element = useRef<HTMLDivElement>(null);
  const {html, properties, diagrams} = useMemo(() => parseMarkdown(body), [body]);
  useEffect(() => {
    const control = new AbortController();
    const urls: string[] = [];
    const container = element.current;
    if (!container) return;
    container.innerHTML = html;
    for (const link of container.querySelectorAll('a')) {
      const href = link.getAttribute('href') ?? '';
      if (/^https?:\/\//i.test(href)) { link.target = '_blank'; link.rel = 'noopener noreferrer'; }
      else if (!href.startsWith('#')) link.removeAttribute('href');
    }
    for (const placeholder of container.querySelectorAll<HTMLDivElement>('div[data-diagram]')) {
      const source = diagrams[Number(placeholder.dataset.diagram)];
      void loadMermaidRenderer().then(async render => {
        if (control.signal.aborted) return;
        const diagram = await render(source);
        if (control.signal.aborted) return;
        const url = URL.createObjectURL(new Blob([diagram.svg], {type: 'image/svg+xml'}));
        urls.push(url);
        const image = document.createElement('img');
        image.src = url;
        image.alt = diagram.label;
        image.width = diagram.width;
        placeholder.className = 'markdown-diagram';
        placeholder.replaceChildren(image);
        placeholder.setAttribute('role', 'region');
        placeholder.setAttribute('aria-label', diagram.label);
        placeholder.tabIndex = 0;
      }).catch(() => {
        if (control.signal.aborted) return;
        const message = document.createElement('p');
        message.className = 'markdown-diagram-error';
        message.textContent = '无法渲染 Mermaid 图表';
        placeholder.prepend(message);
      });
    }
    for (const replace of container.querySelectorAll('span[data-source]')) {
      const src = replace.getAttribute('data-source') ?? '';
      const alt = replace.textContent || '图片';
      if (/^https?:\/\//i.test(src)) {
        const link = document.createElement('a');
        link.href = src; link.target = '_blank'; link.rel = 'noopener noreferrer'; link.textContent = alt;
        replace.replaceWith(link);
      } else {
        const file = files.find(file => src === 'attachment:' + file.id);
        if (!file) continue;
        void fetch(attachmentUrl(file.id), {signal: control.signal}).then(async response => {
          if (!response.ok) return;
          const data = await response.blob();
          const bytes = new Uint8Array(await data.slice(0, 12).arrayBuffer());
          const tag = (from: number, to: number) => String.fromCharCode(...bytes.slice(from, to));
          const type = bytes[0] === 137 && tag(1, 4) === 'PNG' && tag(4, 8) === '\r\n\x1a\n' ? 'png'
            : bytes[0] === 255 && bytes[1] === 216 && bytes[2] === 255 ? 'jpeg'
            : ['GIF87a', 'GIF89a'].includes(tag(0, 6)) ? 'gif'
            : tag(0, 4) === 'RIFF' && tag(8, 12) === 'WEBP' ? 'webp' : '';
          if (!type || control.signal.aborted) return;
          const url = URL.createObjectURL(new Blob([data], {type: 'image/' + type}));
          urls.push(url);
          const image = document.createElement('img');
          image.src = url; image.alt = alt;
          replace.replaceWith(image);
        }).catch(() => {});
      }
    }
    return () => { control.abort(); urls.forEach(url => URL.revokeObjectURL(url)); };
  }, [html, files, diagrams]);
  return body.trim() ? <div class="markdown-body markdown">
    {!!properties?.length && <dl class="markdown-properties" aria-label="文档属性">
      {properties.map(({name, value, tags}, index) => <div key={index}>
        <dt>{name}</dt>
        <dd>{tags?.length ? <ul>{tags.map((tag, index) => <li key={index}>{tag}</li>)}</ul> : value}</dd>
      </div>)}
    </dl>}
    <div ref={element}/>
  </div> : <Empty>暂无内容</Empty>;
}

export function Editor({detail, projects, tags, close, refresh, onProjectRemoved}: {
  detail: Detail; projects: Project[]; tags: Tag[]; close: () => void; refresh: () => void; onProjectRemoved: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const confirmDialog = useRef<HTMLDialogElement>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const originalDraft = useRef<Draft>();
  const backdropPressed = useRef(false);
  const [selectedTag, setSelectedTag] = useState('');
  const id = detail.kind === 'tag' ? selectedTag : detail.id;
  const path = endpoints[detail.kind] + (id ? '/' + id : '');
  const entry = detail.kind === 'note' || detail.kind === 'bookmark';
  const hasContent = detail.kind === 'task' || detail.kind === 'note';
  const contentField = detail.kind === 'task' ? 'description' : 'body';
  const key = path;
  const record = useResource(signal => id ? api<RecordData>(path, {signal}) : Promise.resolve(null), key);
  const [draft, setDraft] = useState(() => draftFor(detail));
  const [saved, setSaved] = useState<RecordData | null>(null);
  const [ready, setReady] = useState('');
  const [error, setError] = useState<unknown>();
  const [saving, setSaving] = useState(false);
  const [view, setView] = useState(!!id);
  const [width, setWidth] = useState(50);
  const [confirmation, confirm] = useState<Confirmation>();
  const [filesVersion, fileChanged] = useState(0);
  const [progress, setProgress] = useState<number>();
  const attachmentPath = path + '/attachments';
  const attached = useResource(signal => id && entry ? all<Attachment>(attachmentPath, {}, signal) : Promise.resolve([]),
    key + ':' + filesVersion);
  const files = attached.data;
  const archived = detail.kind === 'project' ? !!(saved as Project | null)?.archived_at
    : !!projects.find(p => p.id === (saved as Task | Entry | null)?.project_id)?.archived_at;
  const fields = error instanceof ApiError ? [error.details.field, ...(error.details.fields ?? []).map(f => f.field)] : [];
  const title = detail.kind === 'tag' ? '管理标签' : (id ? labels[detail.kind] + '详情' : '新建' + labels[detail.kind]);

  useEffect(() => {
    const active = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const el = dialog.current!;
    el.showModal();
    return () => {
      el.close();
      queueMicrotask(() => { if (active?.isConnected) active.focus({preventScroll: true}); });
    };
  }, []);

  useEffect(() => {
    if (record.data === undefined) return;
    const initial = draftFor(detail, record.data ?? undefined);
    originalDraft.current = initial;
    setDraft(initial);
    setSaved(record.data); setReady(key); setView(!!id); setError(undefined);
  }, [record.data, key]);

  useEffect(() => {
    if (confirmation) confirmDialog.current?.showModal();
    else confirmDialog.current?.close();
  }, [confirmation]);

  useEffect(() => {
    if (ready !== key) return;
    dialog.current?.querySelector<HTMLInputElement>(archived ? '.dialog-head button' : '[name="title"]')?.focus();
  }, [ready, key]);

  function value(field: Exclude<keyof Draft, 'tag_ids'>, text: string) {
    setDraft(current => ({...current, [field]: text}));
  }

  function requestClose() {
    if (saving) return;
    if (hasContent && ready === key && !archived && JSON.stringify(draft) !== JSON.stringify(originalDraft.current)) {
      confirm({label: '放弃更改', message: '关闭后，本次未保存的更改将丢失。', action: async () => close()});
    } else close();
  }

  function outside(event: MouseEvent) {
    const bounds = dialog.current!.getBoundingClientRect();
    return event.target === dialog.current && (event.clientX < bounds.left || event.clientX >= bounds.right);
  }

  function resize(percent: number) {
    setWidth(Math.min(90, Math.max(35, percent)));
  }

  function updateFiles() { fileChanged(n => n + 1); }

  async function run(action: () => Promise<void>) {
    setSaving(true); setError(undefined);
    try { await action(); }
    catch (error) { setError(error); }
    finally { setSaving(false); }
  }

  async function save() {
    let data: object;
    if (detail.kind === 'project' || detail.kind === 'tag') {
      data = {name: draft.title, ...(detail.kind === 'project' && {description: draft.description})};
    } else if (detail.kind === 'task') {
      data = {title: draft.title, description: draft.description, status: draft.status,
        priority: draft.priority, project_id: draft.project_id || null, due_date: draft.due_date || null};
    } else {
      data = {title: draft.title, body: draft.body, project_id: draft.project_id || null, tag_ids: draft.tag_ids,
        ...(detail.kind === 'bookmark' && {url: draft.url})};
    }
    await api<RecordData>(path, {method: id ? 'PATCH' : 'POST', data, revision: saved?.revision});
    refresh(); close();
  }

  function remove() {
    const project = saved as Project;
    confirm({
      label: detail.kind === 'project' ? '移除项目' : '删除',
      message: detail.kind === 'project'
        ? `将移除「${draft.title}」。${project.task_count} 项任务将成为独立任务，${project.entry_count} 份资料将列入知识库。`
        : `将删除「${draft.title}」${entry ? '及其附件' : ''}。此操作无法撤销。`,
      action: async () => {
        await api(path, {method: 'DELETE', revision: saved?.revision});
        refresh(); close();
        if (detail.kind === 'project') onProjectRemoved();
      },
    });
  }

  function selectField(field: 'status' | 'priority' | 'project_id', label: string, options: Record<string, string>) {
    return <label class="field">{label}<select name={field} value={draft[field]} aria-invalid={fields.includes(field)}
      onChange={event => value(field, event.currentTarget.value)}>
      {Object.entries(options).map(([id, text]) => <option key={id} value={id}>{text}</option>)}
    </select></label>;
  }
  function input(field: 'title' | 'url' | 'due_date', label: string, type = 'text') {
    return <label class="field">{label}<input name={field} type={type} value={draft[field]}
      maxLength={field === 'title' ? (detail.kind === 'tag' ? 64 : 200) : field === 'url' ? 4096 : undefined}
      required={field !== 'due_date'} aria-invalid={fields.includes(field) || (field === 'title' && fields.includes('name'))}
      onInput={event => value(field, event.currentTarget.value)}/></label>;
  }
  const projectChoices = {'': '无所属项目', ...Object.fromEntries(projects.filter(p => !p.archived_at || p.id === draft.project_id).map(p => [p.id, p.name]))};

  return <><dialog class={'drawer' + (hasContent ? ' content-drawer' : '')} ref={dialog}
    style={hasContent ? {'--drawer-width': width + 'vw'} : undefined} aria-labelledby="dialog-title"
    onCancel={event => {event.preventDefault(); requestClose();}}
    onPointerDown={event => {backdropPressed.current = event.button === 0 && outside(event);}}
    onPointerCancel={() => {backdropPressed.current = false;}}
    onClick={event => {
      if (hasContent && backdropPressed.current && outside(event)) requestClose();
      backdropPressed.current = false;
    }}>
    {hasContent && <div class="drawer-handle" role="separator" tabIndex={0} aria-label="调整详情宽度"
      aria-orientation="vertical" aria-valuemin={35} aria-valuemax={90} aria-valuenow={Math.round(width)}
      onPointerDown={event => {
        if (event.button !== 0) return;
        event.currentTarget.setPointerCapture(event.pointerId);
      }}
      onPointerMove={event => {
        if (event.currentTarget.hasPointerCapture(event.pointerId)) resize(100 * (1 - event.clientX / window.innerWidth));
      }}
      onKeyDown={event => {
        if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
        event.preventDefault();
        resize(width + (event.key === 'ArrowLeft' ? 5 : -5));
      }}/>}
    <div class="dialog-head"><h2 id="dialog-title">{title}</h2><IconButton icon="x" label="关闭" onClick={requestClose} disabled={saving}/></div>
    <div class="dialog-work">
      {detail.kind === 'tag' && <label class="field">标签<select value={selectedTag} onChange={event => setSelectedTag(event.currentTarget.value)}>
        <option value="">新建标签</option>{tags.map(tag => <option key={tag.id} value={tag.id}>{tag.name}</option>)}
      </select></label>}
      <ErrorLine error={record.error} retry={record.retry}/>
      {ready !== key ? !record.error && <p role="status">加载中…</p> : <>
        {archived && <p class="note">已归档 · 只读</p>}
        <form onSubmit={event => { event.preventDefault(); if (!saving) void run(save); }}>
          <fieldset class="data-fields" disabled={saving || archived}>
            {input('title', detail.kind === 'project' ? '项目名称' : detail.kind === 'tag' ? '标签名称' : '标题')}
            {detail.kind === 'project' && <label class="field">描述<textarea name="description"
              value={draft.description} onInput={event => value('description', event.currentTarget.value)}/></label>}
            {(entry || detail.kind === 'task') && selectField('project_id', '所属项目', projectChoices)}
            {detail.kind === 'task' && <><div class="field-grid">{selectField('status', '状态', statuses)}
              {selectField('priority', '优先级', priorities)}</div>{input('due_date', '截止日期', 'date')}</>}
            {detail.kind === 'bookmark' && input('url', '地址', 'url')}
            {hasContent && <section class="content-field" aria-labelledby="content-label">
              <div class="content-head"><h3 id="content-label">内容</h3>
                {!archived && <div class="content-actions">
                  <button type="button" class="button" onClick={() => setView(view => !view)}>
                    <Icon name={view ? 'file-text' : 'eye'}/>{view ? '编辑' : '预览'}
                  </button>
                  <button type="submit" class="button primary">{id ? '保存' : '创建'}</button>
                  {saved && <button type="button" class="button danger" onClick={remove}>删除</button>}
                </div>}
              </div>
              {view || archived ? <Markdown body={draft[contentField]} files={detail.kind === 'note' ? files ?? noFiles : noFiles}/>
                : <textarea name={contentField} aria-labelledby="content-label" aria-invalid={fields.includes(contentField)}
                  value={draft[contentField]} onInput={event => value(contentField, event.currentTarget.value)}/>}
            </section>}
            {entry && <>
              {detail.kind === 'bookmark' && <label class="field">备注<textarea name="body"
                aria-invalid={fields.includes('body')} value={draft.body} onInput={event => value('body', event.currentTarget.value)}/></label>}
              {tags.length > 0 && <fieldset class="tag-picker"><legend>标签</legend>{tags.map(tag => <label key={tag.id}>
                <input type="checkbox" checked={draft.tag_ids.includes(tag.id)} onChange={event => {
                  const checked = event.currentTarget.checked;
                  setDraft(old => ({...old, tag_ids: checked ? [...old.tag_ids, tag.id] : old.tag_ids.filter(id => id !== tag.id)}));
                }}/><span>{tag.name}</span></label>)}</fieldset>}
            </>}
            {!hasContent && !archived && <div class="form-actions">
              <button type="submit" class="button primary" disabled={saving}>{id ? '保存' : '创建'}</button>
            </div>}
          </fieldset>
        </form>
        {detail.kind === 'bookmark' && saved && /^https?:\/\//i.test((saved as Entry).url ?? '') &&
          <a href={(saved as Entry).url!} target="_blank" rel="noopener noreferrer">打开书签</a>}
        {!hasContent && saved && (detail.kind === 'project' || !archived) && <div class="form-actions">
          <button type="button" class="button danger" onClick={remove} disabled={saving}>{detail.kind === 'project' ? '移除项目' : '删除'}</button>
          {detail.kind === 'project' && <button type="button" class="button" disabled={saving} onClick={() => void run(async () => {
            await api(path + (archived ? '/restore' : '/archive'), {method: 'POST', revision: saved.revision});
            refresh(); close();
          })}><Icon name={archived ? 'archive-restore' : 'archive'}/>{archived ? '恢复项目' : '归档项目'}</button>}
        </div>}
        {id && entry && <div class="attachments">
          <h3>附件</h3><ErrorLine error={attached.error} retry={attached.retry}/>
          {files?.length === 0 && <Empty>暂无附件</Empty>}
          {files?.map(file => <div class="attachment" key={file.id}>
            <Icon name="paperclip"/><a href={attachmentUrl(file.id)}>{file.filename}</a>
            {!archived && <>{detail.kind === 'note' && <IconButton icon="paperclip" label={'插入附件引用 ' + file.filename}
              disabled={saving} onClick={() => {
                setDraft(old => ({...old, body: old.body + '\n\n![' + file.filename.replace(/[\[\]\\]/g, '') + '](attachment:' + file.id + ')'}));
                setView(false);
              }}/> }
              <IconButton icon="trash-2" label={'删除附件 ' + file.filename} disabled={saving} onClick={() => confirm({
                label: '删除附件', message: '将永久删除「' + file.filename + '」。', action: async () => {
                  await api('attachments/' + file.id, {method: 'DELETE'}); updateFiles();
                },
              })}/></>}
          </div>)}
          {!archived && <>
            <input type="file" ref={fileInput} hidden onChange={event => {
              const file = event.currentTarget.files?.[0];
              event.currentTarget.value = '';
              if (file) void run(async () => {
                setProgress(0);
                try { await upload(attachmentPath, file, setProgress); updateFiles(); }
                finally { setProgress(undefined); }
              });
            }}/>
            <button type="button" class="button" disabled={saving} onClick={() => fileInput.current?.click()}><Icon name="upload"/>上传附件</button>
            {progress !== undefined && <progress aria-label="上传进度" value={progress} max={100}/>}
          </>}
        </div>}
        <ErrorLine error={error}/>
        {error instanceof ApiError && error.code === 'revision_conflict' && <button class="button" onClick={() => void run(async () => {
          setSaved(await api<RecordData>(path));
        })}>重新载入版本并保留草稿</button>}
      </>}
    </div>
  </dialog>
  <dialog class="confirm" ref={confirmDialog} aria-labelledby="confirm-title" onCancel={event => { event.preventDefault(); confirm(undefined); }}>
    {confirmation && <><h2 id="confirm-title">{confirmation.label}</h2><p>{confirmation.message}</p>
      <div class="form-actions"><button type="button" class="button" autoFocus onClick={() => confirm(undefined)}>取消</button>
        <button type="button" class="button danger" onClick={() => {
          confirmDialog.current?.close();
          confirm(undefined);
          void run(confirmation.action);
        }}>{confirmation.label}</button>
      </div></>}
  </dialog></>;
}
