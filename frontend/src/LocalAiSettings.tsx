import { useEffect, useRef, useState } from 'react'
import type { Copy } from './i18n'
import { backendApi, jsonPost } from './types'
import type { LLMSettings } from './types'

type ServerStatus = {
  binary_available: boolean
  models: string[]
  state: 'stopped' | 'starting' | 'running'
  active_model: string | null
  model_id: string | null
  port: number | null
  error: string | null
}

type DownloadStatus = {
  state: 'idle' | 'downloading' | 'complete' | 'error'
  model: string
  downloaded_bytes: number
  total_bytes: number | null
  error: string | null
}

const endpoint = '/api/local-llm'

export function LocalAiSettings({ copy, disabled, onUse }: {
  copy: Copy
  disabled: boolean
  onUse: (settings: LLMSettings) => void
}) {
  const [status, setStatus] = useState<ServerStatus | null>(null)
  const [download, setDownload] = useState<DownloadStatus | null>(null)
  const [selected, setSelected] = useState('')
  const [serverAction, setServerAction] = useState<'start' | 'stop' | null>(null)
  const actionVersion = useRef(0)
  const [downloadBusy, setDownloadBusy] = useState(false)
  const [pollFailed, setPollFailed] = useState(false)
  const [actionError, setActionError] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    let timer: number | undefined
    async function refresh() {
      const version = actionVersion.current
      try {
        const options = { signal: controller.signal }
        const [server, task] = await Promise.all([
          backendApi<ServerStatus>(endpoint + '/status', options),
          backendApi<DownloadStatus>(endpoint + '/download/status', options),
        ])
        if (!controller.signal.aborted) {
          if (version === actionVersion.current) setStatus(server)
          setDownload(task)
          setPollFailed(false)
        }
      } catch {
        if (!controller.signal.aborted) setPollFailed(true)
      } finally {
        if (!controller.signal.aborted) timer = window.setTimeout(() => void refresh(), 1200)
      }
    }
    void refresh()
    return () => {
      controller.abort()
      window.clearTimeout(timer)
    }
  }, [])

  const running = status?.state === 'running'
  const starting = status?.state === 'starting'
  const modelId = status?.model_id
  const serverBusy = !!serverAction
  const models = status?.models ?? []
  const active = status?.active_model
  const modelOptions = active && !models.includes(active) ? [active, ...models] : models
  const model = status?.active_model || (status?.models.includes(selected) ? selected : status?.models[0] || '')
  const downloading = downloadBusy || download?.state === 'downloading'
  const starterInstalled = !!download && !!status?.models.includes(download.model)
  const serverInfo = starting ? copy.localAiStarting : running ? copy.localAiRunning : copy.localAiStopped

  async function controlServer(action: 'start' | 'stop') {
    const version = ++actionVersion.current
    setServerAction(action)
    setActionError('')
    try {
      const next = await backendApi<ServerStatus>(endpoint + '/' + action, jsonPost({ model }))
      if (version === actionVersion.current) setStatus(next)
    } catch (error) {
      if (version === actionVersion.current) setActionError(error instanceof Error ? error.message : copy.providerConnection)
    } finally {
      if (version === actionVersion.current) setServerAction(null)
    }
  }

  async function downloadStarter() {
    setDownloadBusy(true)
    setActionError('')
    try {
      setDownload(await backendApi<DownloadStatus>(endpoint + '/download', jsonPost({})))
    } catch (error) {
      setActionError(error instanceof Error ? error.message : copy.providerConnection)
    } finally {
      setDownloadBusy(false)
    }
  }

  const downloadedMiB = Math.floor((download?.downloaded_bytes ?? 0) / 1024 ** 2)
  const totalMiB = download?.total_bytes ? Math.ceil(download.total_bytes / 1024 ** 2) : null

  return <section className="settings-form precision-settings">
    <h3>{copy.localAiTitle}</h3>
    <p role="status">{status
      ? copy.localAiServer + ' · ' + serverInfo + (running ? ' · ' + copy.localAiPort + ' ' + status.port : '')
      : pollFailed ? copy.providerConnection : copy.researchWorking}</p>
    {status && !status.binary_available && <p>{copy.localAiBinaryMissing}</p>}
    <label>{copy.localAiInstalledModels}
      <select value={model} disabled={!status?.models.length || serverBusy || running || starting}
        onChange={event => setSelected(event.target.value)}>
        {!modelOptions.length && <option value="">{copy.localAiNoModels}</option>}
        {modelOptions.map(name => <option key={name} value={name}>{name}</option>)}
      </select>
    </label>
    <div className="settings-actions">
      <button type="button" className="button" disabled={disabled || !download || downloading || starterInstalled}
        onClick={() => void downloadStarter()}>
        {starterInstalled ? copy.localAiStarterInstalled : copy.localAiDownload}
      </button>
      {running || starting
        ? <button type="button" className="button" disabled={disabled || serverAction === 'stop'}
            onClick={() => void controlServer('stop')}>{copy.localAiStop}</button>
        : <button type="button" className="button" disabled={disabled || serverBusy || !status?.binary_available || !model}
            onClick={() => void controlServer('start')}>{serverBusy ? copy.localAiStarting : copy.localAiStart}</button>}
      {running && status.port && modelId && <button type="button" className="button primary"
        disabled={disabled || serverBusy} onClick={() => onUse({
          base_url: 'http://127.0.0.1:' + status.port + '/v1', api_key: '', model: modelId,
        })}>{copy.localAiUse}</button>}
    </div>
    {downloading && <label>{copy.localAiDownloading} · {downloadedMiB}{totalMiB ? ' / ' + totalMiB : ''} MiB
      <progress value={download?.total_bytes ? download.downloaded_bytes : undefined}
        max={download?.total_bytes || undefined} />
    </label>}
    {(actionError || status?.error || download?.error) &&
      <p role="alert" className="provider-test-result">{actionError || status?.error || download?.error}</p>}
  </section>
}

