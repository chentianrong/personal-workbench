import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { mkdir, mkdtemp, rm } from 'node:fs/promises';
import { createServer } from 'node:net';
import { join } from 'node:path';
import { after, before, test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { chromium, expect } from '@playwright/test';

const root = fileURLToPath(new URL('../../', import.meta.url));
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

async function pageAt(width, height, path = '/') {
  const context = await browser.newContext({viewport: {width, height}, acceptDownloads: true});
  await context.route('**/*', route => route.request().url().startsWith(url) || route.request().url().startsWith('blob:')
    ? route.continue() : route.abort());
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  await page.goto(url + path);
  return page;
}

test('desktop dashboard and navigation history', async () => {
  const due = await call('tasks', 'POST', {title: '本日优先', due_date: today, priority: 'high'});
  await call('tasks', 'POST', {title: '超期项目', due_date: '2000-01-01', status: 'in_progress', priority: 'medium'});
  await call('tasks', 'POST', {title: '已经完成', status: 'done'});
  const page = await pageAt(1440, 900);
  try {
    await expect(page.getByRole('heading', {name: '首页'})).toBeVisible();
    await expect(page.getByText('今日到期')).toBeVisible();
    await expect(page.getByText('未开始', {exact: true})).toBeVisible();
    await expect(page.getByText('已经完成')).toHaveCount(0);
    await expect(page.locator('[data-priority="high"]')).toBeVisible();
    await expect(page.getByRole('region', {name: '截止日期月历'}).locator('.date-button')).not.toHaveCount(7);
    await page.getByRole('button', {name: '下个月'}).click();
    await page.getByRole('button', {name: '上个月'}).click();
    await page.getByRole('button', {name: today, exact: true}).click();
    await expect(page.getByRole('button', {name: '超期项目', exact: true})).toHaveCount(0);
    await page.getByRole('button', {name: '全部', exact: true}).click();
    await expect(page.getByRole('button', {name: '超期项目', exact: true})).toBeVisible();
    await page.getByRole('textbox', {name: '快速添加任务'}).fill('键盘录入');
    await page.getByRole('textbox', {name: '快速添加任务'}).press('Enter');
    await expect(page.getByRole('button', {name: '键盘录入', exact: true})).toBeVisible();
    await expect(page.getByRole('textbox', {name: '快速添加任务'})).toBeFocused();
    await page.getByRole('button', {name: '完成 本日优先'}).click();
    await expect(page.getByText('本日优先')).toHaveCount(0);
    await page.getByRole('button', {name: '独立任务', exact: true}).click();
    await page.getByRole('combobox', {name: '任务状态'}).selectOption('done');
    await expect(page.getByRole('button', {name: '本日优先', exact: true})).toBeVisible();
    await page.getByRole('button', {name: '归档', exact: true}).click();
    await page.getByRole('button', {name: '归档项目', exact: true}).click();
    await page.getByRole('button', {name: '返回上一页'}).click();
    await expect(page.getByRole('combobox', {name: '任务状态'})).toHaveValue('done');
    await page.goForward();
    await expect(page.getByRole('button', {name: '归档项目'})).toHaveAttribute('aria-pressed', 'true');
    await page.getByRole('button', {name: '归档任务'}).click();
    await page.getByRole('button', {name: '重新打开 本日优先'}).click();
    await expect.poll(async () => (await call('tasks/' + due.id)).status).toBe('todo');
  } finally { await page.context().close(); }
});

test('project, read-only archive, and retaining a changed draft', async () => {
  const project = await call('projects', 'POST', {name: '可归档项目'});
  const task = await call('tasks', 'POST', {title: '并发编辑'});
  const note = await call('notes', 'POST', {title: '项目文件', project_id: project.id});
  const page = await pageAt(1024, 768, '/tasks');
  try {
    await page.getByRole('button', {name: '并发编辑', exact: true}).click();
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
    await page.getByRole('button', {name: '项目操作'}).click();
    await page.getByRole('button', {name: '归档项目', exact: true}).click();
    await expect(page.getByText('已归档 · 只读')).toBeVisible();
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
    await expect(page.getByRole('dialog', {name: '移除项目'})).toContainText('1 项任务将成为独立任务');
    await page.getByRole('dialog', {name: '移除项目'}).getByRole('button', {name: '移除项目'}).click();
    await expect(page).toHaveURL(url + '/projects');
    assert.equal((await call('notes/' + note.id)).project_id, null);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 1024);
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
    await page.locator('.drawer input[type=file]').setInputFiles({name: '预览.png', mimeType: 'image/png',
      buffer: Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jB0sAAAAASUVORK5CYII=', 'base64')});
    await expect(page.getByRole('link', {name: '预览.png'})).toBeVisible();
    await page.getByRole('button', {name: '插入附件引用 预览.png'}).click();
    await page.getByRole('button', {name: '预览 Markdown'}).click();
    await expect(page.locator('.markdown img')).toHaveAttribute('src', /^blob:/);
    const download = page.waitForEvent('download');
    await page.getByRole('link', {name: '预览.png'}).click();
    assert.equal((await download).suggestedFilename(), '预览.png');
    await page.keyboard.press('Escape');
    await expect(page.getByRole('button', {name: note.title, exact: true})).toBeFocused();
    await page.getByRole('button', {name: '搜索工作台'}).click();
    await page.getByRole('searchbox').fill('月报');
    await page.getByRole('button', {name: '搜索', exact: true}).click();
    await expect(page.getByRole('button', {name: note.title, exact: true})).toBeVisible();
    await page.getByRole('button', {name: '打开导航'}).click();
    await page.getByRole('button', {name: '设置', exact: true}).click();
    await page.getByLabel('IANA 时区').fill('Asia/Shanghai');
    await page.getByRole('button', {name: '保存时区'}).click();
    await expect(page.getByText('已保存', {exact: true})).toBeVisible();
    assert.equal((await call('settings')).timezone, 'Asia/Shanghai');
    const response = await fetch(url + '/api/v1/backups', {method: 'POST', headers: header});
    const bytes = Buffer.from(await response.arrayBuffer());
    await page.getByLabel('备份文件').setInputFiles({name: 'backup.zip', mimeType: 'application/zip', buffer: bytes});
    await page.getByRole('button', {name: '恢复到新目录'}).click();
    await expect(page.getByText(/procat workspace start --workspace/)).toBeVisible();
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 390);
  } finally { await page.context().close(); }
});

test('offline API docs can issue a write', async () => {
  const page = await pageAt(1440, 900, '/docs');
  try {
    await expect(page.getByRole('heading', {name: /ProCat/})).toBeVisible();
    const operation = page.locator('.opblock-post').filter({has: page.locator('.opblock-summary-path', {hasText: /^\/api\/v1\/tasks$/})});
    await operation.locator('.opblock-summary-control').click();
    await operation.getByRole('button', {name: 'Try it out'}).click();
    await operation.locator('textarea').fill(JSON.stringify({title: '通过离线文档创建'}));
    await operation.getByRole('button', {name: 'Execute', exact: true}).click();
    await expect.poll(async () => (await call('search?q=' + encodeURIComponent('通过离线文档创建'))).total).toBe(1);
  } finally { await page.context().close(); }
});

test('long lists restore scroll and load subsequent pages', async () => {
  for (let i = 0; i < 205; i++) {
    await call('tasks', 'POST', {title: '分页任务 ' + i, status: 'done'});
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
