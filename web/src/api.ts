export type Status = 'todo' | 'in_progress' | 'done';
export type Priority = 'none' | 'low' | 'medium' | 'high';
export type EntryKind = 'note' | 'bookmark';
export type Kind = 'task' | 'project' | EntryKind | 'tag';
export interface RecordBase { id: string; revision: number; updated_at: string }
export interface Project extends RecordBase { name: string; description: string; archived_at: string | null; task_count: number; entry_count: number }
export interface Task extends RecordBase { title: string; description: string; project_id: string | null; status: Status; priority: Priority; due_date: string | null; completed_at: string | null }
export interface Entry extends RecordBase { kind: EntryKind; title: string; body: string; url: string | null; project_id: string | null; tag_ids: string[] }
export interface Tag extends RecordBase { name: string }
export interface Attachment { id: string; filename: string; size_bytes: number }
export interface Settings { revision: number; data_dir: string; schema_version: number; timezone: string; today: string }
export interface SearchResult { id: string; kind: Exclude<Kind, 'tag'>; title: string; project_name: string | null }
export interface Page<T> { items: T[]; total: number; next_offset: number | null }
export type Query = Record<string, string | boolean | number | null | undefined>;
export const endpoints: Record<Kind, string> = {project: 'projects', task: 'tasks', note: 'notes', bookmark: 'bookmarks', tag: 'tags'};
const translated: Record<string, string> = {
  storage_busy: '工作台正忙，请重试。', revision_conflict: '此记录已更新。可以保留草稿并重新载入版本。',
  project_archived: '请先恢复项目再编辑。', not_found: '找不到这条记录。',
  invalid_timezone: '请输入有效的 IANA 时区，例如 Asia/Shanghai。',
  tag_name_conflict: '此标签名已存在。', tag_in_use_by_archived_entry: '已归档的资料仍在使用此标签。',
  invalid_backup: '备份格式无效。', schema_incompatible: '此备份需要较新版本的 ProCat。',
  upload_too_large: '文件超过大小限制。', invalid_field: '请检查标记的字段。'
};
export class ApiError extends Error {
  constructor(public code: string, message: string, public details: {current_revision?: number; field?: string; fields?: {field: string}[]} = {}) {
    super(translated[code] ?? message);
  }
}

export async function request(path: string, {method = 'GET', data, revision, signal}: {
  method?: string; data?: object; revision?: number; signal?: AbortSignal;
} = {}) {
  const headers = new Headers();
  if (method !== 'GET') headers.set('X-Workbench-Request', '1');
  if (revision !== undefined) headers.set('If-Match', '"' + revision + '"');
  if (data && !(data instanceof FormData)) headers.set('Content-Type', 'application/json');
  const response = await fetch('/api/v1/' + path, {
    method, headers, signal, body: data instanceof FormData ? data : data && JSON.stringify(data),
  });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new ApiError(body?.error?.code ?? 'request_failed', body?.error?.message ?? '请求失败，请重试。', body?.error?.details);
  }
  return response;
}

export async function api<T>(path: string, options?: Parameters<typeof request>[1]): Promise<T> {
  const response = await request(path, options);
  return response.status === 204 ? undefined as T : response.json();
}

export function queryPath(path: string, query: Query): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && value !== null && value !== '') search.set(key, String(value));
  }
  return path + (search.size ? '?' + search : '');
}

export async function all<T>(path: string, query: Query = {}, signal?: AbortSignal): Promise<T[]> {
  const items: T[] = [];
  let offset: number | null = 0;
  while (offset !== null) {
    const page: Page<T> = await api(queryPath(path, {...query, offset, limit: 200}), {signal});
    items.push(...page.items);
    offset = page.next_offset;
  }
  return items;
}

export function attachmentUrl(id: string) {
  return '/api/v1/attachments/' + encodeURIComponent(id) + '/content';
}

export function upload(path: string, file: File, progress: (percent: number) => void) {
  return new Promise<Attachment>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    const body = new FormData();
    body.set('file', file);
    xhr.open('POST', '/api/v1/' + path);
    xhr.responseType = 'json';
    xhr.setRequestHeader('X-Workbench-Request', '1');
    xhr.upload.onprogress = event => {
      if (event.lengthComputable) progress(Math.round(event.loaded / event.total * 100));
    };
    xhr.onload = () => {
      const error = xhr.response?.error;
      if (xhr.status === 201) resolve(xhr.response);
      else reject(new ApiError(error?.code ?? 'request_failed', error?.message ?? '上传失败，请重试。'));
    };
    xhr.onerror = () => reject(new Error('上传失败，请重试。'));
    xhr.send(body);
  });
}
