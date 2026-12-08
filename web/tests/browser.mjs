import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { existsSync } from 'node:fs';
import { mkdir, mkdtemp, rm } from 'node:fs/promises';
import { createServer } from 'node:net';
import { join } from 'node:path';
import { after, before, test } from 'node:test';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { chromium, expect } from '@playwright/test';

const root = fileURLToPath(new URL('../../', import.meta.url));
const prototypeFile = pathToFileURL(join(root, 'docs/2026-12-02/frontend/prototype.html'));
let workspace, server, browser, url, today;
const header = {'X-Workbench-Request': '1'};
let logs = '';

async function call(path, method = 'GET', data, revision) {
  const response = await fetch(url + '/api/v1/' + path, {
    method, headers: {...header, ...(data && {'Content-Type': 'application/json'}),
      ...(revision && {'If-Match': String.fromCharCode(34) + revision + String.fromCharCode(34)})},
    body: data && JSON.stringify(data),
  });
  assert.ok(response.ok, await response.clone().text());
  return response.status === 204 ? null : response.json();
}

const createTask = data => call('tasks', 'POST', {status: 'todo', priority: 'low', ...data});
const navLabels = ['首页', '项目', '任务', '归档', '知识库', '设置'];

before(async () => {
  await mkdir(join(root, 'dist'), {recursive: true});
  workspace = await mkdtemp(join(root, 'dist', 'procat-browser-'));
  const port = await new Promise(resolve => {
    const probe = createServer().listen(0, '127.0.0.1', () => {
      const {port} = probe.address();
      probe.close(() => resolve(port));
    });
  });
  url = 'http://127.0.0.1:' + port;
  const args = ['serve', '--foreground', '--port', String(port), '--no-open', '--data-dir', join(workspace, 'workspace')];
  const python = process.env.PROCAT_PYTHON;
  server = python
    ? spawn(python, ['-c', 'from personal_workbench.cli import main; raise SystemExit(main())', ...args], {cwd: root})
    : spawn(process.env.PROCAT_CLI || 'personal-workbench', args, {cwd: root});
  server.stderr.on('data', data => { logs += data; });
  await new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('Server startup timed out ' + logs)), 12000);
    server.once('error', error => {clearTimeout(timer); reject(error);});
    server.once('exit', code => {clearTimeout(timer); reject(new Error('Server exited ' + code + ' ' + logs));});
    server.stdout.on('data', chunk => {
      if (chunk.toString().includes(url)) {clearTimeout(timer); resolve();}
    });
  });
  browser = await chromium.launch(process.env.PROCAT_CHROME ? {executablePath: process.env.PROCAT_CHROME} : {});
  today = (await call('settings')).today;
});

after(async () => {
  await browser?.close();
  if (server?.pid && server.exitCode === null) {
    const exited = new Promise(resolve => server.once('exit', resolve));
    server.kill();
    await exited;
  }
  if (workspace) await rm(workspace, {force: true, recursive: true, maxRetries: 5, retryDelay: 100});
});

async function pageAt(width, height, path = '/', timezoneId = 'UTC') {
  const context = await browser.newContext({viewport: {width, height}, acceptDownloads: true, timezoneId});
  await context.route('**/*', route => route.request().url().startsWith(url) || route.request().url().startsWith('blob:')
    ? route.continue() : route.abort());
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  await page.goto(url + path);
  return page;
}

async function expectContentActions(dialog, mode = '编辑') {
  const actions = dialog.locator('.content-actions');
  await expect(actions.getByRole('button')).toHaveText([mode, '保存', '删除']);
  const positions = await actions.getByRole('button').evaluateAll(buttons =>
    buttons.map(button => button.getBoundingClientRect().top));
  assert.equal(new Set(positions).size, 1);
}

test('desktop dashboard and navigation history', async () => {
  const matching = await call('projects', 'POST', {name: '首页匹配项目'});
  const unrelated = await call('projects', 'POST', {name: '首页其他项目'});
  const due = await createTask({title: '本日优先', due_date: today, priority: 'high'});
  await createTask({title: '项目今日任务', project_id: matching.id, due_date: today});
  await createTask({title: '超期项目', project_id: matching.id, due_date: '2000-01-01', status: 'in_progress', priority: 'medium'});
  await createTask({title: '无截止日期的进行中任务', project_id: matching.id, status: 'in_progress'});
  await createTask({title: '已经完成', status: 'done'});
  const page = await pageAt(1440, 900);
  try {
    await expect(page.getByRole('heading', {name: '首页'})).toBeVisible();
    const todo = page.getByRole('region', {name: '未开始', exact: true});
    const ongoing = page.getByRole('region', {name: '进行中', exact: true});
    const overdue = page.getByRole('region', {name: '已逾期', exact: true});
    const dueRow = todo.locator('article').filter({has: page.getByRole('button', {name: '本日优先', exact: true})});
    await expect(dueRow.getByText('今日到期')).toBeVisible();
    await expect(dueRow.getByText('未开始', {exact: true})).toBeVisible();
    await expect(dueRow.locator('[data-kind="task"]')).toHaveText('任务');
    await expect(todo.locator('article').filter({has: page.getByRole('button', {name: matching.name, exact: true})})
      .locator('[data-kind="project"]')).toHaveText('项目');
    const collapse = todo.getByRole('button', {name: '折叠 ' + matching.name});
    await collapse.focus();
    await page.keyboard.press('Space');
    await expect(todo.getByRole('button', {name: '展开 ' + matching.name})).toHaveAttribute('aria-expanded', 'false');
    await expect(todo.getByRole('button', {name: '项目今日任务'})).toHaveCount(0);
    await expect(ongoing.getByRole('button', {name: '无截止日期的进行中任务', exact: true})).toBeVisible();
    await expect(ongoing.getByRole('button', {name: '超期项目', exact: true})).toHaveCount(0);
    await expect(overdue.getByRole('button', {name: '超期项目', exact: true})).toBeVisible();
    await todo.getByRole('button', {name: '展开 ' + matching.name}).click();
    await expect(page.getByText('已经完成')).toHaveCount(0);
    await expect(page.locator('[data-priority="high"]')).toBeVisible();
    await expect(page.getByRole('region', {name: '截止日期月历'}).locator('.date-button')).not.toHaveCount(7);
    await page.getByRole('button', {name: '下个月'}).click();
    await page.getByRole('button', {name: '上个月'}).click();
    await page.getByRole('button', {name: today, exact: true}).click();
    await expect(todo.getByRole('button', {name: matching.name, exact: true})).toBeVisible();
    await expect(todo.locator('.group-head span')).toHaveText('2');
    await expect(ongoing.locator('.group-head span')).toHaveText('0');
    await expect(page.getByRole('button', {name: '超期项目', exact: true})).toHaveCount(0);
    await page.getByRole('button', {name: '全部', exact: true}).click();
    await expect(page.getByRole('button', {name: unrelated.name})).toBeVisible();
    await expect(todo.getByRole('button', {name: unrelated.name})).toHaveCount(0);
    await todo.getByRole('button', {name: matching.name, exact: true}).click();
    await expect(page.getByRole('heading', {name: matching.name})).toBeVisible();
    await page.getByRole('button', {name: '返回上一页'}).click();
    await todo.getByRole('button', {name: '项目今日任务', exact: true}).click();
    await expect(page.getByRole('dialog', {name: '任务详情'})).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(page.getByRole('button', {name: '超期项目', exact: true})).toBeVisible();
    await page.getByRole('textbox', {name: '快速添加任务'}).fill('键盘录入');
    await page.getByRole('textbox', {name: '快速添加任务'}).press('Enter');
    await expect(page.getByRole('button', {name: '键盘录入', exact: true})).toBeVisible();
    await expect(todo.locator('.task-row').filter({hasText: '键盘录入'}).locator('[data-priority="low"]')).toBeVisible();
    await expect(page.getByRole('textbox', {name: '快速添加任务'})).toBeFocused();
    await page.getByRole('button', {name: '完成 本日优先'}).click();
    await expect(page.getByText('本日优先')).toHaveCount(0);
    const topbar = page.getByRole('banner');
    const nav = topbar.getByRole('navigation', {name: '工作台导航'});
    await expect(nav.getByRole('button')).toHaveText(navLabels);
    const navBox = await nav.boundingBox();
    const searchBox = await topbar.getByRole('button', {name: '搜索工作台'}).boundingBox();
    assert.ok(navBox.x + navBox.width < searchBox.x);
    await nav.getByRole('button', {name: '任务', exact: true}).click();
    await expect(page).toHaveURL(url + '/tasks');
    const quick = page.getByRole('textbox', {name: '快速添加任务'});
    await quick.fill('独立任务快速录入');
    await quick.press('Enter');
    const quickRow = page.locator('.task-row').filter({hasText: '独立任务快速录入'});
    await expect(quickRow.locator('[data-priority="low"]')).toBeVisible();
    await expect(quickRow).toContainText('无截止日期');
    await page.getByRole('combobox', {name: '任务状态'}).selectOption('done');
    await expect(page.getByRole('button', {name: '本日优先', exact: true})).toBeVisible();
    await page.getByRole('button', {name: '归档', exact: true}).click();
    await page.getByRole('button', {name: '返回上一页'}).click();
    await expect(page.getByRole('combobox', {name: '任务状态'})).toHaveValue('done');
    await page.goForward();
    await expect(page.getByRole('heading', {name: '归档', exact: true})).toBeVisible();
    await page.getByRole('button', {name: '重新打开 本日优先'}).click();
    await expect.poll(async () => (await call('tasks/' + due.id)).status).toBe('todo');
  } finally { await page.context().close(); }
});

test('project, read-only archive, and retaining a changed draft', async () => {
  const project = await call('projects', 'POST', {name: '可归档项目'});
  const task = await createTask({title: '并发编辑', priority: 'none'});
  const note = await call('notes', 'POST', {title: '项目文件', project_id: project.id});
  const completed = await createTask({title: '项目已完成任务', project_id: project.id, status: 'done'});
  const page = await pageAt(1024, 768, '/tasks');
  try {
    await page.getByRole('button', {name: '并发编辑', exact: true}).click();
    await expect(page.getByRole('combobox', {name: '优先级', exact: true})).toHaveValue('none');
    await page.getByLabel('标题', {exact: true}).fill('我的草稿');
    await page.getByLabel('所属项目').selectOption(project.id);
    await call('tasks/' + task.id, 'PATCH', {title: '其他客户端'}, task.revision);
    await page.getByRole('button', {name: '保存', exact: true}).click();
    await expect(page.getByRole('alert')).toContainText('此记录已更新');
    await expect(page.getByLabel('标题', {exact: true})).toHaveValue('我的草稿');
    await page.getByRole('button', {name: '重新载入版本并保留草稿'}).click();
    await page.getByRole('button', {name: '保存', exact: true}).click();
    await expect(page.getByRole('dialog', {name: '任务详情'})).toHaveCount(0);
    const changed = await call('tasks/' + task.id);
    assert.equal(changed.project_id, project.id);
    await page.goto(url + '/projects/' + project.id);
    await expect(page.getByRole('button', {name: '未完成', exact: true})).toHaveAttribute('aria-pressed', 'true');
    await expect(page.getByRole('button', {name: '我的草稿', exact: true})).toBeVisible();
    await page.getByRole('button', {name: '已完成', exact: true}).click();
    await expect(page.getByRole('button', {name: completed.title, exact: true})).toBeVisible();
    await expect(page.getByRole('button', {name: '我的草稿', exact: true})).toHaveCount(0);
    await expect(page.getByRole('button', {name: '已经完成', exact: true})).toHaveCount(0);
    await page.getByRole('button', {name: '知识库', exact: true}).click();
    await page.goBack();
    await expect(page.getByRole('button', {name: '已完成', exact: true})).toHaveAttribute('aria-pressed', 'true');
    await page.getByRole('button', {name: '项目操作'}).click();
    await page.getByRole('button', {name: '归档项目', exact: true}).click();
    await expect(page.getByText('已归档 · 只读')).toBeVisible();
    for (const [tab, title] of [['未完成', '我的草稿'], ['已完成', completed.title]]) {
      await page.getByRole('button', {name: tab, exact: true}).click();
      await page.getByRole('button', {name: title, exact: true}).click();
      await expect(page.getByRole('dialog', {name: '任务详情'}).getByLabel('标题', {exact: true})).toBeDisabled();
      await page.keyboard.press('Escape');
    }
    await page.getByRole('button', {name: '资料', exact: true}).click();
    await page.getByRole('button', {name: note.title, exact: true}).click();
    await expect(page.getByLabel('标题', {exact: true})).toBeDisabled();
    await page.keyboard.press('Escape');
    await expect(page.getByRole('button', {name: note.title, exact: true})).toBeFocused();
    await page.getByRole('button', {name: '项目操作'}).click();
    await page.getByRole('button', {name: '恢复项目', exact: true}).click();
    await expect(page.locator('main').getByText('已归档 · 只读')).toHaveCount(0);
    await page.getByRole('button', {name: '项目操作'}).click();
    await page.getByRole('button', {name: '移除项目', exact: true}).click();
    await expect(page.getByRole('dialog', {name: '移除项目'})).toContainText('2 项任务将成为独立任务');
    await page.getByRole('dialog', {name: '移除项目'}).getByRole('button', {name: '移除项目'}).click();
    await expect(page).toHaveURL(url + '/projects');
    assert.equal((await call('notes/' + note.id)).project_id, null);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 1024);
  } finally { await page.context().close(); }
});

test('breadcrumb links navigate across project levels without losing the tab', async () => {
  const project = await call('projects', 'POST', {name: '面包屑项目'.repeat(10)});
  const path = '/projects/' + project.id + '?tab=completed';
  const page = await pageAt(390, 844, path);
  try {
    const crumbs = page.getByRole('navigation', {name: '页面路径'});
    const current = crumbs.getByRole('link', {name: project.name, exact: true});
    await expect(current).toHaveAttribute('aria-current', 'page');
    await expect(current).toHaveAttribute('href', path);
    await page.setViewportSize({width: 320, height: 800});
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 320);
    await page.setViewportSize({width: 390, height: 844});
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 390);
    await current.press('Enter');
    await expect(page.locator('main')).toBeFocused();
    await expect(page).toHaveURL(url + path);

    await crumbs.getByRole('link', {name: '项目', exact: true}).press('Enter');
    await expect(page).toHaveURL(url + '/projects');
    await expect(page.locator('main')).toBeFocused();
    await page.goBack();
    await expect(page.getByRole('button', {name: '已完成', exact: true})).toHaveAttribute('aria-pressed', 'true');
    await crumbs.getByRole('link', {name: '工作台', exact: true}).click();
    await expect(page.getByRole('heading', {name: '首页', exact: true})).toBeVisible();

    for (const route of ['/tasks', '/projects', '/library', '/archive', '/search', '/settings']) {
      await page.goto(url + route);
      await expect(page.locator('main h1')).toBeVisible();
      await expect(crumbs.getByRole('link', {name: '工作台', exact: true})).toBeVisible();
      await expect(page.getByText('加载中…')).toHaveCount(0);
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 390, route);
    }
  } finally { await page.context().close(); }
});

test('library tags wrap before a fixed type column and show at most five', async () => {
  const tags = [];
  for (const name of ['Harness', 'Skill', '工具链', '工程规范'.repeat(12), '文档', '参考']) {
    tags.push(await call('tags', 'POST', {name}));
  }
  const note = await call('notes', 'POST', {title: '多标签笔记', tag_ids: tags.map(tag => tag.id)});
  const plain = await call('notes', 'POST', {title: '无标签笔记'});
  const bookmark = await call('bookmarks', 'POST', {title: '测试书签', url: 'https://example.com', tag_ids: tags.slice(0, 2).map(tag => tag.id)});
  const page = await pageAt(1280, 800, '/library');
  try {
    const row = title => page.locator('.entry-row').filter({has: page.getByRole('button', {name: title, exact: true})});
    const noteRow = row(note.title);
    const chips = noteRow.locator('.entry-tag');
    await expect(chips).toHaveCount(5);
    await expect(noteRow.locator('.entry-type')).toHaveText('笔记');
    await expect(row(plain.title).locator('.entry-type')).toHaveText('笔记');
    await expect(row(plain.title).locator('.entry-tag')).toHaveCount(0);
    await expect(row(bookmark.title).locator('.entry-type')).toHaveText('书签');
    const bookmarkTags = row(bookmark.title).locator('.entry-tag');
    await expect(bookmarkTags).toHaveCount(2);
    await expect(bookmarkTags.filter({hasText: /^Harness$/})).toHaveCSS('background-color', 'rgb(252, 231, 243)');
    await expect(bookmarkTags.filter({hasText: /^Skill$/})).toHaveCSS('color', 'rgb(157, 23, 77)');
    const types = page.locator('.entry-type');
    for (const width of [1280, 320]) {
      await page.setViewportSize({width, height: 800});
      const typeEdges = await types.evaluateAll(elements => elements.map(element => element.getBoundingClientRect().right));
      assert.equal(new Set(typeEdges).size, 1);
      const typeLeft = (await noteRow.locator('.entry-type').boundingBox()).x;
      const chipEdges = await chips.evaluateAll(elements => elements.map(element => element.getBoundingClientRect().right));
      assert.ok(chipEdges.every(edge => edge <= typeLeft));
      if (width === 320) {
        const lines = await chips.evaluateAll(elements => elements.map(element => element.getBoundingClientRect().top));
        assert.ok(new Set(lines).size > 1);
      }
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), width);
    }
  } finally { await page.context().close(); }
});

test('mobile, notes, search, attachments, and settings', async () => {
  const tag = await call('tags', 'POST', {name: '资料标签'});
  const note = await call('notes', 'POST', {title: '月报资料', body: '# 月报', tag_ids: [tag.id]});
  const page = await pageAt(390, 844, '/library');
  try {
    await expect(page.getByRole('heading', {name: '知识库'})).toBeVisible();
    await expect(page.getByRole('button', {name: '打开导航'})).toBeVisible();
    await page.getByLabel('标签', {exact: true}).selectOption(tag.id);
    await page.getByRole('button', {name: note.title, exact: true}).click();
    await expect(page.getByLabel('标题', {exact: true})).toBeVisible();
    await expect(page.locator('.markdown h1')).toHaveText('月报');
    assert.equal((await page.locator('.content-drawer').boundingBox()).width, 390);
    await expectContentActions(page.getByRole('dialog', {name: '笔记详情'}));
    await page.locator('.drawer input[type=file]').setInputFiles({name: '预览.png', mimeType: 'image/png',
      buffer: Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jB0sAAAAASUVORK5CYII=', 'base64')});
    await expect(page.getByRole('link', {name: '预览.png'})).toBeVisible();
    await page.getByRole('button', {name: '插入附件引用 预览.png'}).click();
    await page.getByRole('button', {name: '预览', exact: true}).click();
    await expect(page.locator('.markdown img')).toHaveAttribute('src', /^blob:/);
    const download = page.waitForEvent('download');
    await page.locator('.attachments').getByRole('link', {name: '预览.png'}).click();
    assert.equal((await download).suggestedFilename(), '预览.png');
    await page.keyboard.press('Escape');
    await page.getByRole('dialog', {name: '放弃更改'}).getByRole('button', {name: '放弃更改'}).click();
    await expect(page.getByRole('button', {name: note.title, exact: true})).toBeFocused();
    await page.getByRole('button', {name: '搜索工作台'}).click();
    await page.getByRole('searchbox').fill('月报');
    await page.getByRole('button', {name: '搜索', exact: true}).click();
    await expect(page.getByRole('button', {name: note.title, exact: true})).toBeVisible();
    const topbar = page.getByRole('banner');
    const menu = topbar.getByRole('button', {name: '打开导航'});
    const menuBox = await menu.boundingBox();
    const searchBox = await topbar.getByRole('button', {name: '搜索工作台'}).boundingBox();
    assert.ok(menuBox.x + menuBox.width < searchBox.x);
    await menu.click();
    const nav = topbar.getByRole('navigation', {name: '工作台导航'});
    await expect(nav.getByRole('button')).toHaveText(navLabels);
    await nav.getByRole('button', {name: '设置', exact: true}).click();
    await page.getByLabel('IANA 时区').fill('invalid/timezone');
    await page.getByRole('button', {name: '保存时区'}).click();
    await expect(page.getByRole('alert')).toContainText('IANA 时区');
    await page.getByLabel('IANA 时区').fill('Asia/Shanghai');
    await page.getByRole('button', {name: '保存时区'}).click();
    await expect(page.getByText('已保存', {exact: true})).toBeVisible();
    assert.equal((await call('settings')).timezone, 'Asia/Shanghai');
    await page.evaluate(() => { window.showSaveFilePicker = undefined; });
    const backupDownload = page.waitForEvent('download');
    await page.getByRole('button', {name: '下载备份'}).click();
    const backup = await backupDownload;
    assert.equal(backup.suggestedFilename(), 'procat-backup.zip');
    const longName = 'procat-' + 'very-long-backup-name-'.repeat(6) + '.zip';
    const bytes = await (await backup.createReadStream()).toArray();
    await page.getByLabel('备份文件').setInputFiles({name: longName, mimeType: 'application/zip', buffer: Buffer.concat(bytes)});
    await expect(page.getByText(longName, {exact: true})).toBeVisible();
    await page.getByRole('button', {name: '恢复到新目录'}).click();
    await expect(page.getByText(/procat workspace start --workspace/)).toBeVisible();
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 390);
  } finally { await page.context().close(); }
});

test('Markdown properties and Mermaid render locally and preserve the draft', async () => {
  const fence = String.fromCharCode(96).repeat(3);
  const graph = [
    'flowchart TD',
    'Q["同一道题"] --> T["同一个教师模型采样 4 份参考答案"]',
    'Q --> S["当前学生模型生成 8 份答案"]',
    'Q --> R["Rubricator 对照教师和学生的答案"]',
    'T --> R',
    'S --> R',
    'R --> C["生成一套共享评分细则（Rubric）<br/>4–12 条，每条权重 1–5"]',
    'Q --> V["Verifier 每次只看题目、细则和一份学生答案<br/>逐条判通过或失败"]',
    'C --> V',
    'S --> V',
    'V --> W["每份答案的奖励 = 通过项权重之和 / 总权重"]',
    'W --> G["GRPO 根据同题 8 份答案的相对得分更新学生模型"]',
    'G -. "更新后的学生继续生成答案" .-> S',
  ];
  const source = 'https://arxiv.org/abs/' + 'long-source-'.repeat(12);
  const body = ['\uFEFF---', 'title: ROPD', 'created: 2026-12-08', 'arxiv_id: 00123',
    'source: ' + source, 'tags: [黑盒蒸馏, rubric]', 'details: {setting: offline}',
    'literal: "<strong>属性文本</strong>"', '---', '',
    '# ROPD 正文', '', fence + 'mermaid', ...graph, fence, '',
    fence + 'mermaid', 'flowchart LR', 'A[第一步] --> B[第二步] --> C[第三步] --> D[第四步] --> E[第五步] --> F[第六步]', fence, '',
    fence + 'mermaid', 'flowchart TD', 'A -->', fence, '',
    fence + 'mermaid', 'flowchart LR', 'A@{ img: "https://example.com/procat-diagram.png", label: "资源测试" } --> B',
    fence, '', fence + 'sh', 'procat --help', fence, '', '正文结束'].join('\r\n');
  const note = await call('notes', 'POST', {title: 'ROPD 图表样例', body});
  const plain = await call('notes', 'POST', {title: '普通 Markdown 样例', body: '---\n普通分隔线\n\n# 正文'});
  const page = await pageAt(390, 844, '/library');
  const requests = [];
  page.on('request', request => requests.push(request.url()));
  const failed = [];
  page.on('requestfailed', request => failed.push([request.url(), request.failure()?.errorText]));
  try {
    const open = title => page.getByRole('button', {name: title, exact: true}).click();
    await open(plain.title);
    await expect(page.locator('.markdown hr')).toBeVisible();
    await expect(page.locator('.markdown-properties')).toHaveCount(0);
    assert.ok(!requests.some(url => url.includes('mermaid-preview')));
    await page.keyboard.press('Escape');

    await open(note.title);
    const drawer = page.getByRole('dialog', {name: '笔记详情'});
    const properties = drawer.locator('.markdown-properties');
    await expect(properties.locator('dt')).toHaveText(['title', 'created', 'arxiv_id', 'source', 'tags', 'details', 'literal']);
    await expect(properties.locator('dd').nth(1)).toHaveText('2026-12-08');
    await expect(properties.locator('dd').nth(2)).toHaveText('00123');
    await expect(properties.locator('dd').nth(3)).toHaveText(source);
    await expect(properties.locator('li')).toHaveText(['黑盒蒸馏', 'rubric']);
    await expect(properties.locator('dd').nth(5)).toHaveText('{setting: offline}');
    await expect(properties.locator('dd').nth(6)).toHaveText('<strong>属性文本</strong>');
    await expect(properties.locator('strong')).toHaveCount(0);
    await expect(drawer.locator('.markdown h1')).toHaveText('ROPD 正文');
    const diagram = drawer.locator('.markdown-diagram img').first();
    await expect(diagram).toBeVisible();
    await expect.poll(() => diagram.evaluate(img => img.naturalWidth)).toBeGreaterThan(0);
    const svg = await diagram.evaluate(async img => {
      const xml = new DOMParser().parseFromString(await (await fetch(img.src)).text(), 'image/svg+xml');
      return [...xml.querySelectorAll('text')].map(text => [...text.querySelectorAll(':scope > tspan')].map(line => line.textContent));
    });
    const label = svg.find(lines => lines[0]?.startsWith('生成一套共享评分'));
    const lineBreak = label?.findIndex(line => line.startsWith('4–12'));
    assert.ok(lineBreak > 0, JSON.stringify(svg));
    assert.equal(label.slice(0, lineBreak).join(''), '生成一套共享评分细则（Rubric）');
    assert.equal(label.slice(lineBreak).join(' '), '4–12 条，每条权重 1–5');
    const viewport = drawer.locator('.markdown-diagram').nth(1);
    await expect.poll(() => viewport.evaluate(element => element.scrollWidth - element.clientWidth)).toBeGreaterThan(0);
    assert.ok(await viewport.evaluate(element => {
      element.scrollLeft = element.scrollWidth;
      return element.scrollLeft > 0;
    }));
    await expect(drawer.locator('.markdown-diagram-error').first()).toHaveText('无法渲染 Mermaid 图表');
    await expect(drawer.locator('pre').filter({hasText: 'A -->'})).toBeVisible();
    await expect(drawer.locator('pre').filter({hasText: 'procat --help'})).toBeVisible();
    await expect(drawer.getByText('正文结束')).toBeVisible();
    const overflow = await drawer.locator('.dialog-work').evaluate(work => work.scrollWidth - work.clientWidth);
    assert.equal(overflow, 0);
    await expect.poll(() => failed).toContainEqual(['https://example.com/procat-diagram.png', 'csp']);

    const actions = drawer.locator('.content-actions');
    await actions.getByRole('button', {name: '编辑'}).click();
    const editor = drawer.getByRole('textbox', {name: '内容'});
    await expect(editor).toHaveValue(body.replaceAll('\r\n', '\n'));
    const revised = body.replaceAll('\r\n', '\n').replace('# ROPD 正文', '# 更新后的正文');
    await editor.fill(revised);
    await actions.getByRole('button', {name: '预览'}).click();
    await actions.getByRole('button', {name: '编辑'}).click();
    await expect(editor).toHaveValue(revised);
    await actions.getByRole('button', {name: '保存'}).click();
    await open(note.title);
    await expect(drawer.locator('.markdown h1')).toHaveText('更新后的正文');
    await expect(diagram).toBeVisible();
    assert.equal((await call('notes/' + note.id)).body, revised);
    await page.keyboard.press('Escape');

    const task = await createTask({title: '图表任务样例', description: revised});
    await page.goto(url + '/tasks');
    await open(task.title);
    const taskDrawer = page.getByRole('dialog', {name: '任务详情'});
    await expect(taskDrawer.locator('.markdown-properties')).toBeVisible();
    await expect(taskDrawer.locator('.markdown-diagram img').first()).toBeVisible();
    const taskActions = taskDrawer.locator('.content-actions');
    await taskActions.getByRole('button', {name: '编辑'}).click();
    const taskEditor = taskDrawer.getByRole('textbox', {name: '内容'});
    await expect(taskEditor).toHaveValue(revised);
    const invalid = '---\ntags: [\n---\n\n# 无效属性之后的正文';
    await taskEditor.fill(invalid);
    await taskActions.getByRole('button', {name: '预览'}).click();
    await expect(taskDrawer.locator('.markdown-properties')).toHaveCount(0);
    await expect(taskDrawer.locator('.markdown h1')).toHaveText('无效属性之后的正文');
    await taskActions.getByRole('button', {name: '编辑'}).click();
    await taskEditor.fill(revised.replace('更新后的正文', '任务保存后的正文'));
    await taskActions.getByRole('button', {name: '保存'}).click();
    await open(task.title);
    await expect(taskDrawer.locator('.markdown h1')).toHaveText('任务保存后的正文');
    await expect(taskDrawer.locator('.markdown-diagram img').first()).toBeVisible();
  } finally { await page.context().close(); }
});

test('desktop content preview, resize and discard confirmation', async () => {
  const description = ['# 安装指南', '', '第一行', '第二行', '', '- 本地安装', '', '> 离线阅读', '', '| 项目 | 状态 |',
    '| --- | --- |', '| SDK | 就绪 |', '', '~~~sh', 'procat --help', '~~~', '',
    '[文档](https://example.com)', '', '![远程图](https://example.com/demo.png)', '',
    '<script>window.invalidContent = true</script>'].join('\n');
  const task = await createTask({title: '内容预览验证', description});
  const page = await pageAt(1280, 800, '/tasks');
  try {
    const opener = page.getByRole('button', {name: task.title, exact: true});
    await opener.click();
    const drawer = page.getByRole('dialog', {name: '任务详情'});
    const content = drawer.getByRole('region', {name: '内容'});
    await expect(content.getByRole('heading', {name: '安装指南'})).toBeVisible();
    await expectContentActions(drawer);
    await expect(content.locator('.markdown p').filter({hasText: '第一行'}).locator('br')).toHaveCount(1);
    await expect(content.locator('ul, blockquote, table, pre')).toHaveCount(4);
    await expect(content.getByRole('link', {name: '远程图'})).toHaveAttribute('href', 'https://example.com/demo.png');
    await expect(content.locator('img, script')).toHaveCount(0);
    const handle = drawer.getByRole('separator');
    const initial = await drawer.boundingBox();
    assert.equal(initial.width, 640);
    await page.mouse.move(initial.x + 5, 200);
    await page.mouse.down();
    await page.mouse.move(480, 200, {steps: 5});
    await page.mouse.up();
    await expect(handle).toHaveAttribute('aria-valuenow', '63');
    await handle.press('ArrowRight');
    await expect(handle).toHaveAttribute('aria-valuenow', '58');
    await content.getByRole('button', {name: '编辑'}).click();
    await expectContentActions(drawer, '预览');
    const editor = content.getByRole('textbox', {name: '内容'});
    await expect(editor).toHaveValue(description);
    await editor.fill('## 当前草稿');
    await content.getByRole('button', {name: '预览'}).click();
    await expect(content.getByRole('heading', {name: '当前草稿'})).toBeVisible();
    await page.mouse.click(30, 200);
    await page.getByRole('dialog', {name: '放弃更改'}).getByRole('button', {name: '取消'}).click();
    await expect(content.getByRole('heading', {name: '当前草稿'})).toBeVisible();
    await content.getByRole('button', {name: '编辑'}).click();
    await expect(editor).toHaveValue('## 当前草稿');
    await drawer.getByRole('button', {name: '保存', exact: true}).click();
    await opener.click();
    await expect(content.getByRole('heading', {name: '当前草稿'})).toBeVisible();
    await page.mouse.click(30, 200);
    await expect(opener).toBeFocused();
    await page.getByRole('button', {name: '新建任务'}).click();
    const newTask = page.getByRole('dialog', {name: '新建任务'});
    await expect(newTask.getByRole('textbox', {name: '内容'})).toBeVisible();
    const status = newTask.getByRole('combobox', {name: '状态', exact: true});
    const priority = newTask.getByRole('combobox', {name: '优先级', exact: true});
    await expect(status).toHaveValue('todo');
    await expect(priority).toHaveValue('low');
    await expect(newTask.getByLabel('截止日期')).toHaveValue('');
    await newTask.getByLabel('标题', {exact: true}).fill('表单状态与优先级');
    await status.selectOption('in_progress');
    await priority.selectOption('high');
    await newTask.getByLabel('截止日期').fill(today);
    await newTask.getByRole('button', {name: '创建', exact: true}).click();
    const newRow = page.locator('.task-row').filter({hasText: '表单状态与优先级'});
    await expect(newRow.locator('[data-status="in_progress"]')).toBeVisible();
    await expect(newRow.locator('[data-priority="high"]')).toBeVisible();
    await expect(newRow).toContainText(today);
  } finally { await page.context().close(); }
});

test('unified archive groups all archived children and only completed active children', async () => {
  const project = await call('projects', 'POST', {name: '完整归档项目'});
  const empty = await call('projects', 'POST', {name: '空归档项目'});
  await call('projects/' + empty.id + '/archive', 'POST', undefined, empty.revision);
  const todo = await createTask({title: '归档未开始', project_id: project.id});
  const earlier = await createTask({title: '归档未开始第二项', project_id: project.id});
  const ongoing = await createTask({title: '归档进行中', project_id: project.id, status: 'in_progress'});
  const done = await createTask({title: '归档已完成', project_id: project.id, status: 'done'});
  const archived = await call('projects/' + project.id + '/archive', 'POST', undefined, project.revision);
  const page = await pageAt(390, 844, '/archive');
  try {
    await page.route('**/api/v1/tasks?**', route => {
      const query = new URL(route.request().url());
      if (query.searchParams.get('project_id') !== project.id) return route.continue();
      query.searchParams.set('limit', '1');
      return route.continue({url: query.href});
    });
    await page.reload();
    const expand = page.getByRole('button', {name: '展开 ' + project.name, exact: true});
    await expect(expand).toHaveAttribute('aria-expanded', 'false');
    await expect(page.getByRole('button', {name: empty.name, exact: true})).toBeVisible();
    await expect(page.getByRole('button', {name: todo.title, exact: true})).toHaveCount(0);
    await expand.click();
    for (const task of [todo, earlier, ongoing, done]) {
      const row = page.locator('.task-row').filter({has: page.getByRole('button', {name: task.title, exact: true})});
      await expect(row).toHaveCount(1);
      await expect(row.locator('[data-status]')).toHaveAttribute('data-status', task.status);
      await expect(row.locator('button.check')).toBeDisabled();
      await expect(row.locator('time')).toHaveCount(task.status === 'done' ? 1 : 0);
    }
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
    await page.getByRole('button', {name: todo.title, exact: true}).click();
    await expect(page.getByRole('dialog').getByLabel('标题', {exact: true})).toBeDisabled();
    await page.keyboard.press('Escape');
    await page.getByRole('button', {name: project.name, exact: true}).click();
    await page.getByRole('button', {name: '项目操作'}).click();
    await page.getByRole('button', {name: '恢复项目', exact: true}).click();
    await expect.poll(async () => (await call('projects/' + project.id)).archived_at).toBeNull();
    assert.ok(archived.archived_at);
    await page.getByRole('button', {name: '返回上一页'}).click();
    await expect(page.getByRole('button', {name: done.title, exact: true})).toBeVisible();
    await expect(page.getByRole('button', {name: todo.title, exact: true})).toHaveCount(0);
    await expect(page.getByRole('button', {name: ongoing.title, exact: true})).toHaveCount(0);
    await page.getByRole('button', {name: '重新打开 ' + done.title}).click();
    await expect(page.getByRole('button', {name: project.name, exact: true})).toHaveCount(0);
    await page.getByRole('link', {name: '工作台', exact: true}).click();
    const todoSection = page.getByRole('region', {name: '未开始', exact: true});
    await expect(todoSection.getByRole('button', {name: todo.title, exact: true})).toBeVisible();
    await expect(todoSection.getByRole('button', {name: done.title, exact: true})).toBeVisible();
  } finally { await page.context().close(); }
});

test('archive timestamps follow workspace timezone and current lifecycle event', async () => {
  const task = await createTask({title: '归档时钟任务', status: 'done'});
  const project = await call('projects', 'POST', {name: '归档时钟项目'});
  const archived = await call('projects/' + project.id + '/archive', 'POST', undefined, project.revision);
  const settings = await call('settings');
  const instant = new Date(task.completed_at);
  const timezone = instant.getUTCHours() < 12 ? 'Pacific/Honolulu' : 'Pacific/Kiritimati';
  const otherZone = timezone === 'Pacific/Honolulu' ? 'Pacific/Kiritimati' : 'Pacific/Honolulu';
  await call('settings', 'PATCH', {timezone}, settings.revision);
  const page = await pageAt(1280, 800, '/archive', otherZone);
  try {
    const fmt = new Intl.DateTimeFormat('zh-CN', {timeZone: timezone, dateStyle: 'medium', timeStyle: 'short', hourCycle: 'h23'});
    const taskRow = page.locator('article').filter({has: page.getByRole('button', {name: task.title, exact: true})});
    await expect(taskRow.locator('time')).toHaveText(fmt.format(instant));
    await expect(taskRow.locator('time')).toHaveAttribute('datetime', task.completed_at);
    await taskRow.getByRole('button', {name: '重新打开 ' + task.title}).click();
    await expect(taskRow).toHaveCount(0);
    const reopened = await call('tasks/' + task.id);
    const recompleted = await call('tasks/' + task.id, 'PATCH', {status: 'done'}, reopened.revision);
    assert.notEqual(recompleted.completed_at, task.completed_at);
    await page.reload();
    await expect(taskRow.locator('time')).toHaveAttribute('datetime', recompleted.completed_at);
    const projectRow = page.locator('article').filter({has: page.getByRole('button', {name: project.name, exact: true})});
    await expect(projectRow.locator('time')).toHaveText(fmt.format(new Date(archived.archived_at)));
    const restored = await call('projects/' + project.id + '/restore', 'POST', undefined, archived.revision);
    const rearchived = await call('projects/' + project.id + '/archive', 'POST', undefined, restored.revision);
    assert.notEqual(rearchived.archived_at, archived.archived_at);
    await page.reload();
    await expect(projectRow.locator('time')).toHaveAttribute('datetime', rearchived.archived_at);
    const tasksUrl = '**/api/v1/tasks?**';
    await page.route(tasksUrl, async route => {
      const response = await route.fetch();
      const data = await response.json();
      const record = data.items.find(item => item.id === task.id);
      if (record) record.completed_at = null;
      await route.fulfill({response, json: data});
    });
    await page.reload();
    await expect(taskRow).toContainText('归档时间未知');
  } finally {
    await page.context().close();
    const latest = await call('settings');
    await call('settings', 'PATCH', {timezone: settings.timezone}, latest.revision);
  }
});

test('local prototype mirrors desktop and mobile interactions offline', {
  skip: !existsSync(prototypeFile) && 'Local prototype is outside the tracked files',
}, async () => {
  const context = await browser.newContext({viewport: {width: 1280, height: 800}, offline: true, acceptDownloads: true});
  const page = await context.newPage();
  page.setDefaultTimeout(8000);
  try {
    await page.goto(prototypeFile.href);
    const ongoing = page.getByRole('region', {name: '进行中'});
    await expect(ongoing.locator('[data-kind="task"].type-tag').first()).toHaveText('任务');
    const project = ongoing.locator('.record-row').getByRole('button', {name: '工作台 SDK', exact: true});
    await expect(project).toBeVisible();
    await page.locator('.date-button[data-day="2026-12-04"]').click();
    await expect(project).toHaveCount(0);
    await page.getByRole('button', {name: '查看全部日期', exact: true}).click();
    await project.click();
    await expect(page.getByRole('button', {name: '未完成', exact: true})).toHaveAttribute('aria-pressed', 'true');
    await page.getByRole('button', {name: '已完成', exact: true}).click();
    await expect(page.getByRole('button', {name: '整理首版范围', exact: true})).toBeVisible();
    const crumbs = page.getByRole('navigation', {name: '页面路径'});
    await expect(crumbs.getByRole('button', {name: '工作台', exact: true})).toBeVisible();
    await expect(crumbs.getByRole('button', {name: '工作台 SDK'})).toHaveAttribute('aria-current', 'page');
    await crumbs.getByRole('button', {name: '项目', exact: true}).click();
    await expect(page.getByRole('heading', {name: '项目', exact: true})).toBeVisible();
    await page.goBack();
    await expect(page.getByRole('button', {name: '已完成', exact: true})).toHaveAttribute('aria-pressed', 'true');
    await page.getByRole('button', {name: '资料', exact: true}).click();
    const entry = page.locator('.entry-row').filter({has: page.getByRole('button', {name: 'SDK 首版接口约定'})});
    await expect(entry.locator('.entry-type')).toHaveText('笔记');
    await expect(entry.locator('.entry-tag')).toHaveCount(2);
    await page.getByRole('button', {name: 'SDK 首版接口约定'}).click();
    const drawer = page.getByRole('dialog', {name: '笔记详情'});
    await expect(drawer.getByRole('heading', {name: '接口约定', exact: true})).toBeVisible();
    await expectContentActions(drawer);
    const initial = await drawer.boundingBox();
    assert.equal(initial.width, 640);
    await page.mouse.move(initial.x + 5, 200);
    await page.mouse.down();
    await page.mouse.move(492, 200, {steps: 3});
    await page.mouse.up();
    assert.ok((await drawer.boundingBox()).width > initial.width);
    await drawer.getByRole('button', {name: '编辑', exact: true}).click();
    await drawer.getByRole('textbox', {name: '内容'}).fill('# 本地预览\n\n第一行\n第二行');
    await drawer.getByRole('button', {name: '预览', exact: true}).click();
    await expect(drawer.getByRole('heading', {name: '本地预览'})).toBeVisible();
    await expect(drawer.locator('.markdown p').filter({hasText: '第一行'}).locator('br')).toHaveCount(1);
    await page.mouse.click(35, 200);
    await page.getByRole('dialog', {name: '放弃更改'}).getByRole('button', {name: '取消'}).click();
    await expect(drawer.getByRole('heading', {name: '本地预览'})).toBeVisible();
    await page.keyboard.press('Escape');
    await page.getByRole('dialog', {name: '放弃更改'}).getByRole('button', {name: '放弃更改'}).click();
    await page.getByRole('button', {name: '归档', exact: true}).click();
    const archivedProjectRow = page.locator('.record-row').filter({has: page.getByRole('button', {name: '笔记迁移', exact: true})});
    await expect(archivedProjectRow.locator('.archive-time time')).toBeVisible();
    await page.getByRole('button', {name: '展开 笔记迁移', exact: true}).click();
    await expect(page.getByRole('button', {name: '核对旧笔记索引', exact: true})).toBeVisible();
    await expect(page.getByRole('button', {name: '合并旧目录', exact: true})).toBeVisible();
    const completedRow = page.locator('.task-row').filter({has: page.getByRole('button', {name: '合并旧目录', exact: true})});
    await expect(completedRow.locator('.archive-time time')).toBeVisible();
    await page.getByRole('button', {name: '设置', exact: true}).click();
    await page.setViewportSize({width: 390, height: 844});
    await expect(page.getByRole('heading', {name: '数据目录'})).toBeVisible();
    await page.getByLabel('IANA 时区').fill('UTC');
    await page.getByRole('button', {name: '保存时区'}).click();
    await expect(page.getByText('已保存', {exact: true})).toBeVisible();
    const downloaded = page.waitForEvent('download');
    await page.getByRole('button', {name: '下载示例备份'}).click();
    const backup = await downloaded;
    await page.getByLabel('备份文件').setInputFiles({
      name: backup.suggestedFilename(), mimeType: 'application/json',
      buffer: Buffer.concat(await (await backup.createReadStream()).toArray()),
    });
    await expect(page.locator('#backup-filename')).toHaveText(backup.suggestedFilename());
    await page.getByRole('button', {name: '恢复到新目录'}).click();
    await expect(page.getByText(/personal-workbench serve --data-dir/)).toBeVisible();
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 390);
  } finally { await context.close(); }
});

test('offline API docs can issue a write', async () => {
  const page = await pageAt(1440, 900, '/docs');
  try {
    await expect(page.getByRole('heading', {name: /ProCat/})).toBeVisible();
    const operation = page.locator('.opblock-post').filter({has: page.locator('.opblock-summary-path', {hasText: /^\/api\/v1\/tasks$/})});
    await operation.locator('.opblock-summary-control').click();
    await operation.getByRole('button', {name: 'Try it out'}).click();
    await operation.locator('textarea').fill(JSON.stringify({title: '通过离线文档创建', status: 'todo', priority: 'low'}));
    await operation.getByRole('button', {name: 'Execute', exact: true}).click();
    await expect.poll(async () => (await call('search?q=' + encodeURIComponent('通过离线文档创建'))).total).toBe(1);
  } finally { await page.context().close(); }
});

test('long lists restore scroll and load subsequent pages', async () => {
  for (let i = 0; i < 205; i++) {
    await createTask({title: '分页任务 ' + i, status: 'done'});
  }
  const page = await pageAt(1440, 900, '/tasks?status=done');
  try {
    await expect(page.getByRole('button', {name: '分页任务 204', exact: true})).toBeVisible();
    await expect(page.getByRole('button', {name: '分页任务 0', exact: true})).toBeAttached();
    await page.evaluate(() => window.scrollTo(0, 1400));
    await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(1400);
    await page.getByRole('button', {name: '知识库', exact: true}).click();
    await expect(page.getByRole('heading', {name: '知识库'})).toBeVisible();
    await page.getByRole('button', {name: '返回上一页'}).click();
    await expect(page.getByRole('combobox', {name: '任务状态'})).toHaveValue('done');
    await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(1400);
    await page.getByRole('button', {name: '归档', exact: true}).click();
    await expect(page.getByRole('button', {name: '分页任务 0', exact: true})).toBeAttached();
    await expect(page.getByRole('button', {name: '分页任务 204', exact: true})).toBeAttached();
  } finally { await page.context().close(); }
});

test('exit from settings shuts down the server cleanly', async () => {
  const page = await pageAt(1000, 800, '/settings');
  try {
    const exit = page.getByRole('button', {name: '退出工作台'});
    page.once('dialog', dialog => dialog.dismiss());
    await exit.click();
    await expect(exit).toBeEnabled();
    assert.equal((await call('health')).status, 'ready');
    const exited = new Promise(resolve => server.once('exit', resolve));
    page.once('dialog', dialog => dialog.accept());
    await exit.click();
    await expect(page.getByRole('status')).toHaveText('已请求退出，可以关闭此页面。');
    assert.equal(await exited, 0);
  } finally { await page.context().close(); }
});
