import { useEffect, useState } from 'preact/hooks';
import { api, request, type Settings } from './api';
import { ErrorLine, Icon } from './shared';

export function SettingsView({settings, refresh}: {settings: Settings; refresh: () => void}) {
  const [timezone, setTimezone] = useState(settings.timezone);
  const [revision, setRevision] = useState(settings.revision);
  const [backupError, setBackupError] = useState<unknown>();
  const [restoreError, setRestoreError] = useState<unknown>();
  const [zoneError, setZoneError] = useState<unknown>();
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState('');
  const [restoreFile, setRestoreFile] = useState<File>();
  const [restored, setRestored] = useState<{data_dir: string; id: string}>();
  const [stopError, setStopError] = useState<unknown>();
  const [stopping, setStopping] = useState(false);
  useEffect(() => setRevision(settings.revision), [settings.revision]);

  async function download() {
    setBusy('backup'); setBackupError(undefined);
    let fileStream: FileSystemWritableFileStream | undefined;
    try {
      const picker = (window as Window & {
        showSaveFilePicker?: (options: {suggestedName: string}) => Promise<FileSystemFileHandle>;
      }).showSaveFilePicker;
      if (picker) fileStream = await (await picker.call(window, {suggestedName: 'procat-backup.zip'})).createWritable();
      const response = await request('backups', {method: 'POST'});
      if (fileStream && response.body) {
        await response.body.pipeTo(fileStream);
        fileStream = undefined;
      } else {
        const href = URL.createObjectURL(await response.blob());
        const link = document.createElement('a');
        link.download = 'procat-backup.zip';
        link.href = href;
        link.click();
        window.setTimeout(() => URL.revokeObjectURL(href), 1000);
      }
    } catch (error) {
      await fileStream?.abort().catch(() => {});
      if (!(error instanceof DOMException && error.name === 'AbortError')) setBackupError(error);
    } finally { setBusy(''); }
  }
  async function restore() {
    if (!restoreFile) return;
    setBusy('restore'); setRestoreError(undefined); setRestored(undefined);
    try {
      const data = new FormData();
      data.set('file', restoreFile);
      const result = await api<{data_dir: string; id: string}>('restores', {method: 'POST', data});
      setRestored(result);
    } catch (error) { setRestoreError(error); }
    finally { setBusy(''); }
  }

  async function stop() {
    if (!window.confirm('退出工作台？当前工作台的所有页面都会断开连接。')) return;
    setBusy('stop'); setStopError(undefined);
    try {
      await api('workspace/stop', {method: 'POST'});
      setStopping(true);
    } catch (error) {
      setStopError(error);
      setBusy('');
    }
  }

  return <><section class="settings-section">
    <h2>数据目录</h2><code>{settings.data_dir}</code>
  </section><section class="settings-section">
    <h2>工作台时区</h2>
    <form id="timezone-form" onSubmit={async event => {
      event.preventDefault(); setSaved(false); setZoneError(undefined); setBusy('zone');
      try {
        const value = await api<Settings>('settings', {method: 'PATCH', revision, data: {timezone}});
        setTimezone(value.timezone); setRevision(value.revision); setSaved(true); refresh();
      } catch (error) { setZoneError(error); }
      finally { setBusy(''); }
    }}>
      <label class="field"><span class="sr-only">IANA 时区</span><input aria-invalid={!!zoneError} aria-label="IANA 时区" required
        value={timezone} placeholder="Asia/Shanghai" onInput={event => { setTimezone(event.currentTarget.value); setSaved(false); }}/></label>
      <button class="button" disabled={!!busy}><Icon name="check"/>保存时区</button>
      {saved && <span role="status">已保存</span>}
    </form><ErrorLine error={zoneError} retry={refresh}/>
  </section><section class="settings-section">
    <h2>备份与恢复</h2>
    <div class="settings-inline"><button class="button" disabled={!!busy} onClick={() => void download()}>
      <Icon name="download"/>{busy === 'backup' ? '正在备份…' : '下载备份'}
    </button></div><ErrorLine error={backupError}/>
    <form class="settings-inline restore-form" onSubmit={event => { event.preventDefault(); void restore(); }}>
      <label class="field"><span>备份文件</span><input type="file" accept=".zip,application/zip" required
        onChange={event => setRestoreFile(event.currentTarget.files?.[0])}/></label>
      <button class="button" disabled={!!busy || !restoreFile}><Icon name="upload"/>{busy === 'restore' ? '正在恢复…' : '恢复到新目录'}</button>
    </form><ErrorLine error={restoreError}/>
    {restored && <div class="note" role="status"><p>已恢复到 <code>{restored.data_dir}</code></p>
      <code>procat workspace start --workspace "{restored.id}" --open</code></div>}
  </section><section class="settings-section">
    <h2>运行状态</h2>
    <button class="button" disabled={!!busy} onClick={() => void stop()}>退出工作台</button>
    {stopping && <p role="status">已请求退出，可以关闭此页面。</p>}
    <ErrorLine error={stopError}/>
  </section></>;
}
