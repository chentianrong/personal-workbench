import type { ComponentChildren } from 'preact';
import { useEffect, useState } from 'preact/hooks';
import { icons } from './icons';
import type { Priority, Status } from './api';

export const statuses: Record<Status, string> = {todo: '未开始', in_progress: '进行中', done: '已完成'};
export const priorities: Record<Priority, string> = {none: '无优先级', low: '低', medium: '中', high: '高'};
export const taskDefaults = {status: 'todo', priority: 'low'} as const;
export const labels = {project: '项目', task: '任务', note: '笔记', bookmark: '书签', tag: '标签'};

export function Icon({name, size = 17}: {name: keyof typeof icons; size?: number}) {
  return <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none"
    stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"
    dangerouslySetInnerHTML={{__html: icons[name]}} />;
}

export function IconButton({icon, label, onClick, disabled = false, className = ''}: {
  icon: keyof typeof icons; label: string; onClick: () => void; disabled?: boolean; className?: string;
}) {
  return <button type="button" class={'icon-button ' + className} aria-label={label} title={label}
    onClick={onClick} disabled={disabled}><Icon name={icon}/></button>;
}

export function Tabs({values, value, change, label}: {
  values: Record<string, string>; value: string; change: (value: string) => void; label: string;
}) {
  return <div class="tabs" role="group" aria-label={label}>{Object.entries(values).map(([key, text]) =>
    <button type="button" key={key} aria-pressed={value === key} onClick={() => change(key)}>{text}</button>
  )}</div>;
}

export function Select({label, value, options, change}: {
  label: string; value: string; options: Record<string, string>; change: (value: string) => void;
}) {
  return <label>{label}<select aria-label={label} value={value} onChange={event => change(event.currentTarget.value)}>
    {Object.entries(options).map(([key, text]) => <option key={key} value={key}>{text}</option>)}
  </select></label>;
}

export function ErrorLine({error, retry}: {error: unknown; retry?: () => void}) {
  if (!error) return null;
  return <div class="failure" role="alert">{error instanceof Error ? error.message : '操作失败，请重试。'}
    {retry && <button type="button" class="button" onClick={retry}>重试</button>}
  </div>;
}

export function useResource<T>(load: (signal: AbortSignal) => Promise<T>, key: string, version = 0) {
  const [state, set] = useState<{key: string; data?: T; error?: unknown}>({key: ''});
  const [retryCount, retry] = useState(0);
  useEffect(() => {
    const control = new AbortController();
    load(control.signal).then(data => { if (!control.signal.aborted) set({key, data}); },
      error => { if (!control.signal.aborted) set({key, error}); });
    return () => control.abort();
  }, [key, version, retryCount]);
  return {...(state.key === key ? state : {key}), retry: () => retry(n => n + 1)};
}

export function Heading({title, children}: {title: string; children?: ComponentChildren}) {
  return <div class="page-heading"><h1>{title}</h1><div class="heading-actions">{children}</div></div>;
}

export function Empty({children}: {children: ComponentChildren}) {
  return <p class="empty">{children}</p>;
}
