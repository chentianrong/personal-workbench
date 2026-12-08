import { render } from 'preact';
import { useEffect, useRef, useState } from 'preact/hooks';
import { all, api, type Entry, type Kind, type Project, type SearchResult, type Settings, type Tag, type Task } from './api';
import { Empty, ErrorLine, Heading, Icon, IconButton, Select, Tabs, labels, priorities, statuses, taskDefaults, useResource } from './shared';
import { Editor } from './editor';
import { SettingsView } from './settings';
import './procat.css';

const navigation = [
  ['/', '首页', 'house'], ['/projects', '项目', 'folder'], ['/tasks', '任务', 'list-todo'],
  ['/archive', '归档', 'archive'], ['/library', '知识库', 'library-big'], ['/settings', '设置', 'settings'],
] as const;
type Detail = {kind: Kind; id?: string; projectId?: string};
type Visit = {index: number; scroll: number};
const visit = (): Visit => history.state?.procat ?? {index: 0, scroll: 0};
const readLocation = () => ({path: location.pathname, search: new URLSearchParams(location.search)});
history.scrollRestoration = 'manual';
history.replaceState({procat: visit()}, '');

function daysInView(month: string) {
  const [y, m] = month.split('-').map(Number);
  const day = (date: number) => new Date(Date.UTC(y, m - 1, date));
  const before = (day(1).getUTCDay() + 6) % 7;
  const count = new Date(Date.UTC(y, m, 0)).getUTCDate();
  return Array.from({length: Math.ceil((count + before) / 7) * 7}, (_, i) => day(i - before + 1).toISOString().slice(0, 10));
}

function Calendar({today, month, selected, tasks, onChange}: {
  today: string; month: string; selected: string; tasks: Task[];
  onChange: (key: string, value: string) => void;
}) {
  const days = daysInView(month);
  const due = new Set(tasks.map(item => item.due_date));
  function move(amount: number) {
    const [year, monthNumber] = month.split('-').map(Number);
    onChange('month', new Date(Date.UTC(year, monthNumber - 1 + amount, 1)).toISOString().slice(0, 7));
  }
  return <section class="calendar" aria-label="截止日期月历">
    <div class="calendar-head"><h2>{month.slice(0, 4)} 年 {Number(month.slice(5))} 月</h2>
      <div class="cal-actions">
        <IconButton icon="chevron-left" label="上个月" onClick={() => move(-1)} />
        <button class="button" aria-pressed={!selected} onClick={() => onChange('date', '')}>全部</button>
        <IconButton icon="chevron-right" label="下个月" onClick={() => move(1)} />
      </div>
    </div>
    <div class="calendar-grid">
      {['一', '二', '三', '四', '五', '六', '日'].map(day => <span key={day} class="weekday-label">{day}</span>)}
      {days.map(day => <button key={day} class={'date-button' + (day.startsWith(month) ? '' : ' outside-month')}
        aria-label={day} aria-current={day === today ? 'date' : undefined} aria-pressed={day === selected}
        onClick={() => onChange('date', day)}>{Number(day.slice(-2))}
        <span class={'date-dot' + (due.has(day) ? '' : ' clear')} aria-hidden="true"/>
      </button>)}
    </div>
    <footer><Icon name="clock-3" size={14}/> {selected || '全部截止日期'}</footer>
  </section>;
}

function ArchiveTime({value, format}: {value: string | null; format: Intl.DateTimeFormat}) {
  const date = value ? new Date(value) : null;
  return date && Number.isFinite(date.getTime())
    ? <span class="archive-time">归档于 <time dateTime={value!}>{format.format(date)}</time></span>
    : <span class="archive-time">归档时间未知</span>;
}

function TypeTag({kind}: {kind: 'task' | 'project'}) {
  return <span class="type-tag" data-kind={kind}>{labels[kind]}</span>;
}

function TaskList({items, projects, today, open, toggle, showType, archiveFormat}: {
  items: Task[]; projects: Project[]; today: string; open: (detail: Detail) => void; toggle: (task: Task) => void;
  showType?: boolean; archiveFormat?: Intl.DateTimeFormat;
}) {
  return items.length ? <div>{items.map(task => {
    const project = projects.find(item => item.id === task.project_id);
    const done = task.status === 'done';
    return <article key={task.id} class={'task-row' + (done ? ' done' : '')}>
      <button type="button" class="check" aria-label={(done ? '重新打开 ' : '完成 ') + task.title}
        aria-pressed={done} disabled={!!project?.archived_at} onClick={() => toggle(task)}>
        <span>{done && <Icon name="check" size={13}/>}</span>
      </button>
      <div class="row-body"><div class="task-title">
        <button class="row-title" onClick={() => open({kind: 'task', id: task.id})}>{task.title}</button>
        {showType && <TypeTag kind="task"/>}
        {!done && task.due_date === today && <span class="due-tag">今日到期</span>}
      </div><div class="meta"><span>{project?.name ?? '独立任务'}</span>
        <span>{task.due_date ?? '无截止日期'}</span>
        {archiveFormat && done && <ArchiveTime value={task.completed_at} format={archiveFormat}/>}
      </div></div>
      <div class="row-side">
        <span class="status" data-status={task.status}>{statuses[task.status]}</span>
        {task.priority !== 'none' && <span class="priority" data-priority={task.priority}><Icon name="flag" size={13}/>{priorities[task.priority]}</span>}
      </div>
    </article>;
  })}</div> : <Empty>暂无任务</Empty>;
}

function RecordRow({kind, title, caption, entryTags, onClick, showType, archive, disclosure}: {
  kind: Kind; title: string; caption?: string | null; onClick: () => void;
  entryTags?: string[];
  showType?: boolean; archive?: {value: string | null; format: Intl.DateTimeFormat};
  disclosure?: {id: string; expanded: boolean; toggle: () => void};
}) {
  const icon = {project: 'folder', note: 'file-text', bookmark: 'bookmark', task: 'list-todo', tag: 'flag'} as const;
  return <article class={entryTags ? 'record-row entry-row' : 'record-row'}>{disclosure
    ? <button type="button" class="icon-button project-disclosure" aria-expanded={disclosure.expanded}
        aria-controls={disclosure.id} aria-label={(disclosure.expanded ? '折叠 ' : '展开 ') + title} onClick={disclosure.toggle}>
        <Icon name="chevron-right"/>
      </button>
    : <Icon name={icon[kind]}/>}
    <div class="row-body"><div class="task-title"><button type="button" class="row-title" onClick={onClick}>{title}</button>
      {showType && kind === 'project' && <TypeTag kind={kind}/>}
    </div>{archive && <div class="meta"><ArchiveTime {...archive}/></div>}</div>
    {entryTags ? <div class="entry-meta">
      {entryTags.length > 0 && <div class="entry-tags">
        {entryTags.slice(0, 5).map(name => <span class="entry-tag" key={name} title={name}>{name}</span>)}
      </div>}
      <span class="entry-type">{labels[kind]}</span>
    </div> : <span>{caption ?? labels[kind]}</span>}
  </article>;
}

const homeSections = [['todo', '未开始'], ['in_progress', '进行中'], ['overdue', '已逾期']] as const;
const openStatuses = ['todo', 'in_progress'] as const;

async function loadArchive(projects: Project[], signal: AbortSignal) {
  const completed = all<Task>('tasks', {status: 'done', include_archived: true}, signal);
  const archived = projects.filter(project => project.archived_at);
  const unfinished = async () => {
    const items: Task[] = [];
    for (let i = 0; i < archived.length; i += 4) {
      const batch = archived.slice(i, i + 4);
      const pages = await Promise.all(batch.flatMap(project => openStatuses.map(status =>
        all<Task>('tasks', {project_id: project.id, status, include_archived: true}, signal))));
      for (const page of pages) items.push(...page);
    }
    return items;
  };
  const [done, open] = await Promise.all([completed, unfinished()]);
  return [...new Map([...open, ...done].map(task => [task.id, task])).values()]
    .sort((a, b) => b.updated_at.localeCompare(a.updated_at) || a.id.localeCompare(b.id));
}

function QuickTask({refresh}: {refresh: () => void}) {
  const [title, setTitle] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<unknown>();
  const input = useRef<HTMLInputElement>(null);
  return <><form class="quick" onSubmit={async event => {
    event.preventDefault();
    if (!title.trim() || saving) return;
    setSaving(true); setError(undefined);
    try {
      await api('tasks', {method: 'POST', data: {title, ...taskDefaults}});
      setTitle(''); refresh();
    } catch (error) { setError(error); }
    finally { setSaving(false); input.current?.focus(); }
  }}>
    <Icon name="plus"/><input required maxLength={200} ref={input} placeholder="快速添加任务…" aria-label="快速添加任务"
      value={title} onInput={event => setTitle(event.currentTarget.value)}/>
    <button type="submit" class="button" disabled={saving}>添加</button>
  </form><ErrorLine error={error}/></>;
}

function App() {
  const [route, setRoute] = useState(readLocation);
  const [depth, setDepth] = useState(() => visit().index);
  const [detail, setDetail] = useState<Detail>();
  const [menu, setMenu] = useState(false);
  const [revision, reload] = useState(0);
  const [actionError, setActionError] = useState<unknown>();
  const [retryAction, setRetryAction] = useState<() => void>();
  const [restoreScroll, setRestoreScroll] = useState<number>();
  const [searchInput, setSearchInput] = useState(() => route.search.get('q') || '');
  const [expandedProjects, setExpandedProjects] = useState<Record<string, boolean>>({});
  const refresh = () => reload(value => value + 1);
  const current = route.path;
  const filter = (name: string, fallback = '') => route.search.get(name) || fallback;

  useEffect(() => {
    const saveScroll = () => history.replaceState({procat: {...visit(), scroll: window.scrollY}}, '');
    const change = () => {
      setRestoreScroll(visit().scroll); setDepth(visit().index); setRoute(readLocation());
      setDetail(undefined); setActionError(undefined); setMenu(false);
      setSearchInput(new URLSearchParams(location.search).get('q') || '');
    };
    const focus = () => { if (document.visibilityState === 'visible') refresh(); };
    window.addEventListener('scroll', saveScroll, {passive: true});
    window.addEventListener('popstate', change);
    document.addEventListener('visibilitychange', focus);
    return () => {
      window.removeEventListener('scroll', saveScroll);
      window.removeEventListener('popstate', change);
      document.removeEventListener('visibilitychange', focus);
    };
  }, []);

  function navigate(path: string) {
    if (path === current && !route.search.size) { setMenu(false); return; }
    history.replaceState({procat: {...visit(), scroll: window.scrollY}}, '');
    history.pushState({procat: {index: visit().index + 1, scroll: 0}}, '', path);
    setRoute(readLocation()); setDepth(visit().index); setMenu(false); setActionError(undefined);
    setSearchInput(''); setRestoreScroll(0);
    window.scrollTo(0, 0);
  }

  function setFilters(values: Record<string, string>) {
    const next = new URLSearchParams(location.search);
    for (const [key, value] of Object.entries(values)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    history.replaceState({procat: visit()}, '', current + (next.size ? '?' + next : ''));
    setRoute(readLocation());
  }
  const changeFilter = (key: string, value: string) => setFilters({[key]: value});
  const open = (value: Detail) => setDetail(value);

  const baseline = useResource(async signal => {
    const [settings, projects, tags] = await Promise.all([
      api<Settings>('settings', {signal}), all<Project>('projects', {include_archived: true}, signal),
      all<Tag>('tags', {}, signal),
    ]);
    return {settings, projects, tags};
  }, 'workspace', revision);

  const projectId = current.startsWith('/projects/') ? decodeURIComponent(current.slice('/projects/'.length)) : '';
  const projects = baseline.data?.projects ?? [];
  const archiveScope = current === '/archive' && baseline.data
    ? projects.filter(project => project.archived_at).map(project => project.id).sort().join(',')
    : null;
  const projectTabs = {tasks: '未完成', completed: '已完成', entries: '资料'};
  const requestedTab = filter('tab', 'tasks');
  const projectTab = Object.hasOwn(projectTabs, requestedTab) ? requestedTab : 'tasks';
  const listStatus = filter('status', 'open');
  const type = filter('type');
  const libraryProject = filter('project');
  const tagId = filter('tag');
  const q = filter('q');
  const include = filter('archived') === '1';
  const records = useResource(async signal => {
    let tasks: Task[] = [], entries: Entry[] = [], results: SearchResult[] = [];
    if (current === '/archive' && archiveScope !== null) {
      tasks = await loadArchive(projects, signal);
    }
    if (current === '/' || current === '/tasks' || (projectId && projectTab !== 'entries')) {
      const path = current === '/tasks' ? {view: 'inbox'} : {};
      const scopes = {...path, project_id: projectId, include_archived: !!projectId};
      const state = (projectId && projectTab === 'completed') ? 'done'
        : current === '/tasks' ? listStatus : 'open';
      const statuses = state === 'open' ? openStatuses : [state];
      tasks = (await Promise.all(statuses.map(status => all<Task>('tasks', {...scopes, status}, signal)))).flat()
        .sort((a, b) => b.updated_at.localeCompare(a.updated_at) || a.id.localeCompare(b.id));
    }
    if (current === '/library' || (projectId && projectTab === 'entries')) {
      const categories = type === 'note' ? ['notes'] : type === 'bookmark' ? ['bookmarks'] : ['notes', 'bookmarks'];
      entries = (await Promise.all(categories.map(path => all<Entry>(path, {
        project_id: projectId || (libraryProject === 'unassigned' ? '' : libraryProject),
        unassigned: libraryProject === 'unassigned', tag_id: tagId, include_archived: !!projectId,
      }, signal)))).flat().sort((a, b) => b.updated_at.localeCompare(a.updated_at) || a.id.localeCompare(b.id));
    }
    if (current === '/search' && q) {
      results = await all<SearchResult>('search', {q, kind: type, include_archived: include}, signal);
    }
    return {tasks, entries, results};
  }, JSON.stringify([current, projectTab, archiveScope, listStatus, type, libraryProject, tagId, q, include]), revision);

  useEffect(() => {
    if (restoreScroll === undefined || !records.data || !baseline.data) return;
    const frame = requestAnimationFrame(() => {
      window.scrollTo(0, restoreScroll);
      setRestoreScroll(undefined);
    });
    return () => cancelAnimationFrame(frame);
  }, [restoreScroll, records.data, baseline.data]);

  useEffect(() => {
    function shortcut(event: KeyboardEvent) {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
        if (detail) return;
        event.preventDefault();
        navigate('/search');
      }
    }
    window.addEventListener('keydown', shortcut);
    return () => window.removeEventListener('keydown', shortcut);
  }, [current, detail]);

  const active = projects.filter(project => !project.archived_at);
  const tags = baseline.data?.tags ?? [];
  const settings = baseline.data?.settings;
  const today = settings?.today ?? '';
  const project = projects.find(project => project.id === projectId);
  const title = project?.name ?? (current === '/search' ? '搜索' :
    navigation.find(([path]) => path === current)?.[1] ?? '项目');
  const breadcrumbs = current === '/' ? [{label: '首页', path: '/'}] : [
    {label: '工作台', path: '/'},
    ...(projectId ? [{label: '项目', path: '/projects'}] : []),
    {label: title, path: current + location.search},
  ];
  const selected = filter('date');
  const month = /^\d{4}-(0[1-9]|1[0-2])$/.test(filter('month')) ? filter('month') : today.slice(0, 7);
  const {tasks = [], entries = [], results = []} = records.data ?? {};

  function toggle(task: Task) {
    setActionError(undefined);
    setRetryAction(undefined);
    const status = task.status === 'done' ? 'todo' : 'done';
    api('tasks/' + task.id, {method: 'PATCH', revision: task.revision, data: {status}})
      .then(refresh, error => {
        setActionError(error);
        setRetryAction(() => () => api<Task>('tasks/' + task.id).then(current => {
          if (current.status === status) { setActionError(undefined); refresh(); }
          else toggle(current);
        }, setActionError));
      });
  }
  function newRecord(kind: Kind, projectId?: string) {
    return <button type="button" class="button primary" onClick={() => open({kind, projectId})}>
      <Icon name="plus"/>{kind === 'task' ? '新建任务' : '新建' + labels[kind]}
    </button>;
  }
  const taskRows = (items: Task[], options?: {showType?: boolean; archiveFormat?: Intl.DateTimeFormat}) =>
    <TaskList items={items} projects={projects} today={today} open={open} toggle={toggle} {...options}/>;
  const projectRows = (items: Project[]) => items.length ? items.map(item =>
    <RecordRow key={item.id} kind="project" title={item.name} caption={item.task_count + ' 项任务'}
      onClick={() => navigate('/projects/' + item.id)}/>) : <Empty>暂无项目</Empty>;

  function groupedTasks(items: Task[], scope: string, archiveFormat?: Intl.DateTimeFormat) {
    const byProject = new Map<string | null, Task[]>();
    for (const task of items) {
      const group = byProject.get(task.project_id);
      if (group) group.push(task);
      else byProject.set(task.project_id, [task]);
    }
    const groups = projects.filter(item => byProject.has(item.id) || (archiveFormat && item.archived_at));
    const independent = byProject.get(null) ?? [];
    const options = {showType: true, archiveFormat};
    if (!groups.length && !independent.length) return <Empty>{archiveFormat ? '暂无归档' : '暂无任务'}</Empty>;
    return <>{groups.map(item => {
      const children = byProject.get(item.id) ?? [];
      const id = scope + '-' + item.id;
      const expanded = expandedProjects[id] ?? !archiveFormat;
      return <div key={item.id} class="task-project">
        <RecordRow kind="project" title={item.name} caption={children.length + ' 项任务'} showType
          archive={archiveFormat && item.archived_at ? {value: item.archived_at, format: archiveFormat} : undefined}
          disclosure={children.length ? {id, expanded, toggle: () =>
            setExpandedProjects(previous => ({...previous, [id]: !expanded}))} : undefined}
          onClick={() => navigate('/projects/' + item.id)}/>
        {children.length > 0 && <div id={id} class="project-tasks" hidden={!expanded}>
          {taskRows(children, options)}
        </div>}
      </div>;
    })}{independent.length > 0 && taskRows(independent, options)}</>;
  }
  const entryRows = () => entries.length ? entries.map(item =>
    <RecordRow key={item.id} kind={item.kind} title={item.title}
      entryTags={item.tag_ids.flatMap(id => tags.find(tag => tag.id === id)?.name ?? [])}
      onClick={() => open({kind: item.kind, id: item.id})}/>) : <Empty>暂无资料</Empty>;

  function body() {
    if (current === '/settings') return settings && <SettingsView settings={settings} refresh={refresh}/>;
    if (current === '/') {
      const visible = tasks.filter(task => !selected || task.due_date === selected);
      const compareDue = (a: Task, b: Task) => (a.due_date ?? '9999-99-99').localeCompare(b.due_date ?? '9999-99-99');
      const groups = {todo: [] as Task[], in_progress: [] as Task[], overdue: [] as Task[]};
      for (const task of visible.sort(compareDue)) {
        if (task.status !== 'done') {
          const section = task.due_date && task.due_date < today ? 'overdue' : task.status;
          groups[section].push(task);
        }
      }
      return <div class="columns"><div><QuickTask refresh={refresh}/>
        {homeSections.map(([key, label]) => <section key={key} class="group" aria-label={label}>
          <div class="group-head"><h2>{label}</h2><span>{groups[key].length}</span></div>
          {groupedTasks(groups[key], key)}
        </section>)}
      </div><aside class="auxiliary">
        {today && <Calendar today={today} month={month} selected={selected} tasks={tasks} onChange={changeFilter}/>}
        <section><div class="utility-head"><h2>活跃项目</h2><IconButton icon="arrow-right" label="查看项目" onClick={() => navigate('/projects')}/></div>
          {active.length ? active.map(item => <button key={item.id} class="project-link" onClick={() => navigate('/projects/' + item.id)}>
            <Icon name="folder"/><span>{item.name}</span><span>{tasks.filter(task => task.project_id === item.id).length}</span>
          </button>) : <Empty>暂无活跃项目</Empty>}
        </section>
      </aside></div>;
    }
    if (current === '/tasks') return <><QuickTask refresh={refresh}/><div class="inbox-toolbar">
      <label class={'inbox-status' + (listStatus === 'open' ? '' : ' is-filtered')}>
        <span class="inbox-filter-icon"><Icon name="list-filter"/></span>
        <select aria-label="任务状态" value={listStatus} onChange={event => changeFilter('status', event.currentTarget.value)}>
          {Object.entries({open: '未完成', ...statuses}).map(([key, text]) => <option key={key} value={key}>{text}</option>)}
        </select><span class="inbox-filter-chevron"><Icon name="chevron-right"/></span>
      </label>
    </div>{taskRows(tasks)}</>;
    if (current === '/projects') return projectRows(active);
    if (projectId) {
      if (!project) return <Empty>找不到此项目</Empty>;
      return <>{project.description && <p class="project-description">{project.description}</p>}
        {project.archived_at && <p class="note">已归档 · 只读</p>}
        <Tabs label="项目内容" values={projectTabs} value={projectTab} change={value => changeFilter('tab', value)}/>
        {projectTab === 'entries' ? entryRows() : taskRows(tasks)}
      </>;
    }
    if (current === '/archive') {
      const archiveFormat = new Intl.DateTimeFormat('zh-CN', {
        timeZone: settings?.timezone ?? 'UTC', dateStyle: 'medium', timeStyle: 'short', hourCycle: 'h23',
      });
      return groupedTasks(tasks, 'archive', archiveFormat);
    }
    if (current === '/library') return <><div class="filters">
      <Select label="类型" options={{'': '全部资料', note: '笔记', bookmark: '书签'}} value={type} change={value => changeFilter('type', value)}/>
      <Select label="项目" options={{'': '全部项目', unassigned: '独立资料', ...Object.fromEntries(active.map(p => [p.id, p.name]))}}
        value={libraryProject} change={value => changeFilter('project', value)}/>
      <Select label="标签" options={{'': '全部标签', ...Object.fromEntries(tags.map(tag => [tag.id, tag.name]))}}
        value={tagId} change={value => changeFilter('tag', value)}/>
    </div>{entryRows()}</>;
    return <><form class="filters" onSubmit={event => {event.preventDefault(); changeFilter('q', searchInput.trim());}}>
      <input type="search" aria-label="搜索关键词" placeholder="搜索关键词" value={searchInput} autoFocus
        onInput={event => setSearchInput(event.currentTarget.value)}/>
      <button class="button primary"><Icon name="search"/>搜索</button>
      <Select label="类型" options={{'': '全部类型', project: '项目', task: '任务', note: '笔记', bookmark: '书签'}}
        value={type} change={value => changeFilter('type', value)}/>
      <label><input type="checkbox" checked={include} onChange={event => changeFilter('archived', event.currentTarget.checked ? '1' : '')}/>包含归档</label>
    </form>{!q ? null : results.length ? results.map(item => <RecordRow key={item.id} kind={item.kind} title={item.title} caption={item.project_name}
      onClick={() => item.kind === 'project' ? navigate('/projects/' + item.id) : open({kind: item.kind, id: item.id})}/>) : <Empty>没有匹配结果</Empty>}</>;
  }

  return <><a class="skip" href="#content">跳到主内容</a><div class="app">
    <header class="topbar">
      <button type="button" class="icon-button mobile-menu" aria-label={menu ? '关闭导航' : '打开导航'} aria-expanded={menu} aria-controls="main-nav"
        onClick={() => setMenu(value => !value)}><Icon name={menu ? 'x' : 'menu'}/></button>
      <button class="brand" aria-label="ProCat 首页" onClick={() => navigate('/')}><img src="/brand/shixu-cat.svg" width="32" height="32" alt=""/><span>ProCat</span></button>
      <nav class={'nav-group' + (menu ? ' open' : '')} id="main-nav" aria-label="工作台导航">{navigation.map(([path, text, icon]) => <button key={path} class="nav-button"
        aria-current={path === current || (path === '/projects' && projectId) ? 'page' : undefined} onClick={() => navigate(path)}>
        <Icon name={icon}/><span>{text}</span>
      </button>)}</nav>
      <button class="top-search" onClick={() => navigate('/search')} aria-label="搜索工作台" title="搜索工作台" aria-keyshortcuts="Control+K Meta+K"><Icon name="search"/><span>搜索工作台</span></button>
    </header>
    <div class="page-location">
      {(depth > 0 || projectId) && <IconButton className="page-back" icon="chevron-left" label="返回上一页" onClick={() => depth > 0 ? history.back() : navigate('/projects')}/>}
      <nav class="breadcrumb" aria-label="页面路径">
        {breadcrumbs.map(({label, path}, index) => {
          const isCurrent = index === breadcrumbs.length - 1;
          return <div class="breadcrumb-item" key={path}>
            {index > 0 && <Icon name="chevron-right" size={13}/>}
            <a href={path} aria-current={isCurrent ? 'page' : undefined} title={label}
              onClick={event => {
                if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || event.button !== 0) return;
                event.preventDefault();
                if (!isCurrent) navigate(path);
                document.getElementById('content')?.focus({preventScroll: true});
              }}>
              {index === 0 && <Icon name="house" size={15}/>}<span>{label}</span>
            </a>
          </div>;
        })}
      </nav>
    </div>
    <main class="content" id="content" tabIndex={-1}>
      <Heading title={title}>
        {(current === '/' || current === '/tasks') && newRecord('task')}
        {current === '/projects' && newRecord('project')}
        {current === '/library' && <>{newRecord('note')}<button class="button" onClick={() => open({kind: 'bookmark'})}><Icon name="bookmark"/>新建书签</button>
          <button class="button" onClick={() => open({kind: 'tag'})}>管理标签</button></>}
        {project && <>{!project.archived_at && (projectTab === 'entries'
          ? <>{newRecord('note', project.id)}<button class="button" onClick={() => open({kind: 'bookmark', projectId: project.id})}>新建书签</button></>
          : newRecord('task', project.id))}
          <button class="button" onClick={() => open({kind: 'project', id: project.id})}><Icon name="settings"/>项目操作</button></>}
      </Heading>
      <ErrorLine error={actionError} retry={retryAction}/>
      <ErrorLine error={baseline.error} retry={baseline.retry}/>
      <ErrorLine error={records.error} retry={records.retry}/>
      {(!baseline.data || !records.data) && !baseline.error && !records.error ? <p class="empty" role="status">加载中…</p> : body()}
    </main>
  </div>
  {detail && <Editor key={detail.kind + (detail.id ?? '')} detail={detail} projects={projects} tags={tags}
    close={() => setDetail(undefined)} refresh={refresh} onProjectRemoved={() => { if (projectId) navigate('/projects'); }}/>}
  </>;
}

render(<App/>, document.getElementById('app')!);
