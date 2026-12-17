import { useRef, useState, useSyncExternalStore } from 'react'
import { useTranslation } from 'react-i18next'
import { Button, Modal, Select, useToast } from '@/components'
import { useFormatters, useSession } from '@/hooks'
import { apiGet, apiPost, type QueryParams } from '@/lib/api'
import { paths } from '@/lib/endpoints'
import { atLeast } from '@/lib/roles'
import { readStoredJson, writeStoredJson } from '@/lib/storage'
import { type refOf, withBackoff, SELECTION_CHUNK } from './libraryResearch'
import { picker, saveToDirectory, transfers, type StoredVideo } from './mediaTransfer'

type Source = { ids: string[] } | { items: ReturnType<typeof refOf>[] } | { filters: QueryParams }
const base = paths.downloads.export
const changed = 'dtk-exported'
const subscribe = (fn: () => void) => {
  window.addEventListener(changed, fn)
  window.addEventListener('storage', fn)
  return () => {
    window.removeEventListener(changed, fn)
    window.removeEventListener('storage', fn)
  }
}
const historyKey = (user: string) => 'exports.' + user
let cacheKey = ''
let marks = new Set<string>()
function history(user: string) {
  const key = historyKey(user)
  if (cacheKey !== key) {
    const values = readStoredJson<string[]>(key, [])
    marks = new Set(Array.isArray(values) ? values : [])
    cacheKey = key
  }
  return marks
}
window.addEventListener('storage', () => {
  cacheKey = ''
})
function remember(user: string, videos: StoredVideo[], saved = true) {
  cacheKey = ''
  const current = history(user)
  for (const v of videos) {
    current.delete(v.key)
    if (saved) current.add(v.key)
  }
  writeStoredJson(historyKey(user), Array.from(current).slice(-10000))
  window.dispatchEvent(new Event(changed))
}
export function Exported({ post }: { post: string }) {
  const user = useSession().data?.id
  const { t } = useTranslation('console')
  const saved = useSyncExternalStore(subscribe, () => !!user && history(user).has(post))
  return saved ? (
    <small className="u-muted" title={t('computer.history')}>
      ✓ {t('computer.exported')}
    </small>
  ) : null
}

async function preview(source: Source, naming: string) {
  const items = new Map<string, StoredVideo>()
  const keys =
    'filters' in source
      ? (await apiGet<{ ids: string[] }>(base + '/ids', { params: source.filters })).ids
      : 'ids' in source
        ? source.ids
        : source.items
  for (let i = 0; i < keys.length; i += SELECTION_CHUNK) {
    const batch = keys.slice(i, i + SELECTION_CHUNK)
    const data = await withBackoff(() =>
      apiPost<{ items: StoredVideo[] }>(base, {
        naming,
        ...('items' in source ? { items: batch } : { ids: batch }),
      }),
    )
    for (const v of data.items) if (!items.has(v.key)) items.set(v.key, v)
  }
  return {
    items: [...items.values()],
    total: keys.length,
    source: 'filters' in source ? { ids: keys as string[] } : source,
  }
}

export function MediaExport({ source, disabled }: { source: Source; disabled?: boolean }) {
  const { t } = useTranslation('console')
  const user = useSession().data
  const format = useFormatters()
  const toast = useToast()
  const [data, setData] = useState<Awaited<ReturnType<typeof preview>> | null>(null)
  const [loading, setLoading] = useState(false)
  const [naming, setNaming] = useState('author')
  const [covers, setCovers] = useState(false)
  const [zip, setZip] = useState(true)
  const [running, setRunning] = useState(false)
  const [saved, setSaved] = useState(0)
  const [message, setMessage] = useState('')
  const [links, setLinks] = useState(new Set<string>())
  const abort = useRef<AbortController | null>(null)
  if (!user || !atLeast(user.role, 'viewer')) return null
  const uid = user.id
  const items = data?.items ?? []
  const files = transfers(base, items, naming, covers, zip)
  const bytes = files.reduce((sum, f) => sum + f.bytes, 0)
  const title = t('computer.title')
  function reset() {
    setSaved(0)
    setMessage('')
    setLinks(new Set())
  }
  async function load(input: Source, name: string) {
    setLoading(true)
    try {
      const next = await preview(input, name)
      setData(next)
      setNaming(name)
      reset()
    } catch (e) {
      toast.apiError(e)
    } finally {
      setLoading(false)
    }
  }
  async function save() {
    const pick = picker()
    if (!pick) return
    const control = new AbortController()
    abort.current = control
    setRunning(true)
    reset()
    try {
      const root = await pick.call(window, { mode: 'readwrite' })
      const folder = 'DTK-' + crypto.randomUUID().slice(0, 12)
      const dir = await root.getDirectoryHandle(folder, { create: true })
      setMessage(folder)
      for (const [index, file] of files.entries()) {
        control.signal.throwIfAborted()
        await saveToDirectory(dir, file, control.signal, t('computer.invalid'))
        if (file.mode !== 'cover') remember(uid, file.videos)
        setSaved(index + 1)
      }
      setMessage(t('computer.complete') + ' · ' + folder)
    } catch (e) {
      const error =
        e instanceof DOMException && e.name === 'AbortError' ? t('computer.cancelled') : String(e)
      setMessage((prev) => [prev, error].filter(Boolean).join(' · '))
    } finally {
      abort.current = null
      setRunning(false)
    }
  }
  const busy = running || loading
  return (
    <>
      <Button
        size="sm"
        disabled={disabled || busy}
        loading={loading}
        variant={'filters' in source ? 'secondary' : 'primary'}
        onClick={() => void load(source, naming)}
      >
        {'filters' in source ? t('computer.all') : title}
      </Button>
      <Modal
        open={!!data}
        size="lg"
        title={title}
        onClose={() => {
          if (!busy) setData(null)
        }}
        description={t('computer.hint')}
      >
        <div className="u-stack">
          <strong>
            {t('computer.summary', {
              count: items.length,
              size: format.bytes(bytes),
              skipped: (data?.total ?? 0) - items.length,
            })}
          </strong>
          {!items.length ? (
            <p>{t('computer.empty')}</p>
          ) : (
            <>
              <div className="u-row-wrap">
                <Select
                  label={t('computer.format')}
                  disabled={busy}
                  value={zip ? 'zip' : 'mp4'}
                  onChange={(e) => {
                    setZip(e.target.value === 'zip')
                    reset()
                  }}
                >
                  <option value="zip">ZIP</option>
                  <option value="mp4">MP4</option>
                </Select>
                <Select
                  label={t('computer.naming')}
                  disabled={busy}
                  value={naming}
                  onChange={(e) => {
                    if (data) void load(data.source, e.target.value)
                  }}
                >
                  {['author', 'titleName', 'id'].map((k) => (
                    <option key={k} value={k === 'titleName' ? 'title' : k}>
                      {t(`computer.${k}`)}
                    </option>
                  ))}
                </Select>
                <label>
                  <input
                    type="checkbox"
                    disabled={busy}
                    checked={covers}
                    onChange={(e) => {
                      setCovers(e.target.checked)
                      reset()
                    }}
                  />{' '}
                  {t('computer.covers', { count: items.filter((v) => v.cover_bytes).length })}
                </label>
              </div>
              <div className="u-muted u-xs" style={{ overflowWrap: 'anywhere' }}>
                {items[0]?.name + '.mp4'}
              </div>
              {zip && <p className="u-muted">{t('computer.split', { count: files.length })}</p>}
              <div className="u-row-wrap">
                {running ? (
                  <Button onClick={() => abort.current?.abort()}>{t('computer.stop')}</Button>
                ) : (
                  picker() && (
                    <Button variant="primary" disabled={busy} onClick={() => void save()}>
                      {t('computer.folder')}
                    </Button>
                  )
                )}
                {running || message ? (
                  <span role="status">
                    {(running || saved > 0) && `${saved}/${files.length} · `}
                    {message}
                  </span>
                ) : null}
              </div>
              <div className="u-stack-sm" style={{ maxHeight: '30vh', overflow: 'auto' }}>
                {files.map((file) => (
                  <div key={file.url} className="u-row-between">
                    <a
                      href={busy ? undefined : file.url}
                      download
                      onClick={() => {
                        if (!busy && file.mode !== 'cover') setLinks(new Set([...links, file.url]))
                      }}
                      style={{ overflowWrap: 'anywhere' }}
                    >
                      {file.mode === 'zip' ? t('computer.link') + ' · ' : ''}
                      {file.name}
                    </a>
                    <small>{format.bytes(file.bytes)}</small>
                  </div>
                ))}
              </div>
              <p className="u-muted u-xs">{t('computer.history')}</p>
              <div className="u-row-wrap">
                <Button
                  size="sm"
                  disabled={busy || !links.size}
                  onClick={() => {
                    remember(
                      uid,
                      files
                        .filter((f) => links.has(f.url) && f.mode !== 'cover')
                        .flatMap((f) => f.videos),
                    )
                    setLinks(new Set())
                    setMessage(t('computer.marked'))
                  }}
                >
                  {t('computer.mark')}
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  disabled={busy}
                  onClick={() => {
                    remember(uid, items, false)
                    setMessage(t('computer.unmarked'))
                  }}
                >
                  {t('computer.unmark')}
                </Button>
              </div>
            </>
          )}
        </div>
      </Modal>
    </>
  )
}
