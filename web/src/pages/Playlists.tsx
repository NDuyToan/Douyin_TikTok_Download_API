import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useSearchParams } from 'wouter'

import { Button, Card, Input, PageHeader, Select, useToast } from '@/components'
import { useApiQuery, useInvalidate, useSession } from '@/hooks'
import { apiGet, apiPost } from '@/lib/api'
import { API_V1, paths } from '@/lib/endpoints'
import { atLeast } from '@/lib/roles'
import { LibraryPagination } from './LibraryPagination'
import { csvCell, saveFile, withBackoff } from './libraryResearch'
import { eachInTurn, NO_TALLY } from './downloadRuns'
import { playlistLink } from './playlistLink'
import styles from './Playlists.module.css'

const path = paths.archive.playlists
interface Mix {
  mix_id: string
  name?: string | null
  item_count?: number | null
  owner_name?: string | null
}
interface Episode {
  content_id: string
  episode: number
  title: string | null
  date: string | null
  cover: string | null
  likes: number | null
  shares: number | null
  kind: string | null
  new: boolean
  stored: { download_id: string; video: string | null } | null
}
interface Detail {
  items: Episode[]
  name: string | null
  author: string | null
  running: boolean
  failed: boolean
  version: string
  expected: number | null
  numbered: boolean
  interval: number
  auto: boolean
  missed: number
  progress: number
}
interface MixPage {
  items: Mix[]
  cursor: string | null
  has_more: boolean
}

async function channelMixes(channel: string) {
  const mixes = new Map<string, Mix>()
  const cursors = new Set<string>()
  let cursor = '0'
  while (!cursors.has(cursor) && cursors.size < 100) {
    cursors.add(cursor)
    const page: MixPage = await withBackoff(() =>
      apiGet<MixPage>(API_V1 + '/douyin/user/mixes', {
        params: { sec_user_id: channel, count: 20, cursor },
      }),
    )
    for (const m of page.items) mixes.set(m.mix_id, m)
    if (!page.has_more) return Array.from(mixes.values())
    if (!page.cursor) break
    cursor = page.cursor
  }
  throw new Error('Invalid playlist cursor')
}

export default function Playlists() {
  const { t } = useTranslation('console')
  const toast = useToast()
  const [params, setParams] = useSearchParams()
  const mid = params.get('mix')
  const manage = atLeast(useSession().data?.role, 'operator')
  const [input, setInput] = useState('')
  const [choices, setChoices] = useState<Mix[] | null>(null)
  const [busy, setBusy] = useState(false)
  const saved = useApiQuery<{ items: Mix[] }>({ key: ['playlists'], path })
  const invalidate = useInvalidate()
  const open = async (mix: Mix) => {
    if (!saved.data?.items.some((m) => m.mix_id === mix.mix_id && m.item_count)) {
      await apiPost(path, {
        action: 'open',
        mix_id: mix.mix_id,
        name: mix.name?.slice(0, 128),
        expected: mix.item_count,
      })
    }
    setParams(new URLSearchParams({ mix: mix.mix_id }))
    void invalidate(['playlists'])
  }
  async function submit(fn: () => Promise<void>) {
    setBusy(true)
    try {
      await fn()
    } catch (error) {
      toast.apiError(error)
    } finally {
      setBusy(false)
    }
  }
  async function resolve() {
    const target = playlistLink(input)
    if (!target) {
      toast.error(t('playlists.invalid'))
      return
    }
    setChoices(null)
    if (target.mix) return open({ mix_id: target.mix })
    if (target.video) {
      let mix: string | undefined
      try {
        const local = await apiGet<{ mix_id: string | null }>(path, {
          params: { aweme_id: target.video },
        })
        mix =
          local.mix_id ??
          (
            await withBackoff(() =>
              apiGet<{ mix_id?: string }>(API_V1 + '/douyin/video', {
                params: { aweme_id: target.video },
              }),
            )
          ).mix_id
      } catch (error) {
        if (!target.channel) throw error
      }
      if (mix && /^\d{1,24}$/.test(mix)) return open({ mix_id: mix })
      if (!target.channel) {
        toast.error(t('playlists.noMix'))
        return
      }
    }
    if (target.channel) {
      setParams(new URLSearchParams())
      setChoices(await channelMixes(target.channel))
    }
  }
  return (
    <div className="u-page">
      <PageHeader title={t('nav.playlists')} description={t('playlists.hint')} />
      {manage && (
        <Card title={t('playlists.find')}>
          <form
            className={styles.row}
            onSubmit={(e) => {
              e.preventDefault()
              void submit(resolve)
            }}
          >
            <div className={styles.grow}>
              <Input
                aria-label={t('playlists.find')}
                placeholder="https://www.douyin.com/collection/…"
                value={input}
                onChange={(e) => setInput(e.target.value)}
              />
            </div>
            <Button type="submit" disabled={busy || !input.trim()}>
              {t(busy ? 'playlists.loading' : 'playlists.open')}
            </Button>
          </form>
          {choices && (
            <div className={styles.grid}>
              {choices.length === 0 && t('playlists.empty')}
              {choices.map((m) => (
                <Button key={m.mix_id} disabled={busy} onClick={() => void submit(() => open(m))}>
                  {m.name || m.mix_id} · {m.item_count ?? '—'}
                </Button>
              ))}
            </div>
          )}
        </Card>
      )}
      {saved.error && <p role="alert">{saved.error.message}</p>}
      {!!saved.data?.items.length && (
        <details open={!mid}>
          <summary>
            {t('playlists.saved')} · {saved.data.items.length}
          </summary>
          <div className={styles.grid}>
            {saved.data.items.map((m) => (
              <Link key={m.mix_id} href={'/playlists?mix=' + m.mix_id}>
                {m.name || m.mix_id} · {m.owner_name} · {m.item_count}
              </Link>
            ))}
          </div>
        </details>
      )}
      {mid && <Playlist key={mid} mid={mid} manage={manage} />}
    </div>
  )
}

function Playlist({ mid, manage }: { mid: string; manage: boolean }) {
  const { t } = useTranslation('console')
  const toast = useToast()
  const invalidate = useInvalidate()
  const [saving, setSaving] = useState(false)
  const [pollUntil, setPollUntil] = useState(0)
  const detail = useApiQuery<Detail>({
    key: ['playlists', mid],
    path,
    params: { mix_id: mid },
    refetchInterval: (q) =>
      q.state.data?.running ? 2500 : saving || pollUntil > Date.now() ? 5000 : false,
  })
  const data = detail.data
  const [pending, setPending] = useState(false)
  async function command(action: string, interval = 0, auto = false) {
    setPending(true)
    try {
      await apiPost(path, { mix_id: mid, action, interval, auto })
      await invalidate(['playlists'])
      void invalidate(['admin', 'watchlist'])
    } catch (error) {
      toast.apiError(error)
    } finally {
      setPending(false)
    }
  }
  if (!data) return <p>{detail.error?.message ?? t('playlists.loading')}</p>
  return (
    <Card title={data.name || mid} description={data.author || ''}>
      <div className={styles.row}>
        <strong>
          {data.items.length} {data.expected ? ' / ' + data.expected : ''} ·{' '}
          {t('playlists.episodes')}
        </strong>
        {manage && (
          <Button
            disabled={pending || data.running || saving}
            onClick={() => void command('refresh')}
          >
            {t('playlists.refresh')}
          </Button>
        )}
        <Button disabled={detail.isFetching} onClick={() => void detail.refetch()}>
          {t('playlists.status')}
        </Button>
        {data.running && (
          <span role="status">
            {t('playlists.loading')} · {data.progress}
          </span>
        )}
        {data.failed && <span role="alert">{t('playlists.failed')}</span>}
      </div>
      {detail.error && <p role="alert">{detail.error.message}</p>}
      {data.items.length > 0 && (
        <>
          {(!data.numbered || (!!data.expected && data.expected !== data.items.length)) && (
            <p className={styles.warn}>
              {!data.numbered ? t('playlists.source') : t('playlists.partial')}
            </p>
          )}
          {!!data.missed && (
            <p className={styles.warn}>
              {t('playlists.missed')} · {data.missed}
            </p>
          )}
          {manage && (
            <form
              className={styles.row}
              key={data.interval + '-' + String(data.auto)}
              onSubmit={(e) => {
                e.preventDefault()
                const form = new FormData(e.currentTarget)
                const interval = Number(form.get('interval'))
                const auto = !!interval && form.has('auto')
                if (!auto || window.confirm(t('playlists.confirm')))
                  void command('schedule', interval, auto)
              }}
            >
              <Select label={t('playlists.schedule')} name="interval" defaultValue={data.interval}>
                {[...new Set([0, 7200, 21600, 86400, data.interval])].map((n) => (
                  <option key={n} value={n}>
                    {n ? n / 3600 + ' h' : t('playlists.off')}
                  </option>
                ))}
              </Select>
              <label>
                <input type="checkbox" name="auto" defaultChecked={!!data.auto} />{' '}
                {t('playlists.auto')}
              </label>
              <Button type="submit" disabled={pending || data.running}>
                {t('playlists.apply')}
              </Button>
            </form>
          )}
          <Episodes
            key={data.version}
            data={data}
            mid={mid}
            manage={manage}
            saving={saving}
            setSaving={setSaving}
            poll={() => setPollUntil(Date.now() + 300000)}
          />
        </>
      )}
    </Card>
  )
}

function video(e: Episode) {
  return 'https://www.douyin.com/video/' + e.content_id
}
function Episodes({
  data,
  mid,
  manage,
  saving,
  setSaving,
  poll,
}: {
  data: Detail
  mid: string
  manage: boolean
  saving: boolean
  setSaving: (v: boolean) => void
  poll: () => void
}) {
  const { t } = useTranslation('console')
  const [selected, select] = useState(new Set<string>())
  const [sort, setSort] = useState('episode')
  const [page, setPage] = useState(1)
  const [limit, setLimit] = useState('50')
  const [first, setFirst] = useState('1')
  const [last, setLast] = useState(String(data.items.at(-1)?.episode))
  const [report, setReport] = useState<typeof NO_TALLY | null>(null)
  const stop = useRef({ stopped: false })
  const chosen = data.items.filter((e) => selected.has(e.content_id))
  const ready = chosen.filter((e) => e.stored?.video)
  const visible = [...data.items]
    .sort((a, b) => {
      if (sort === 'likes' || sort === 'shares') return (b[sort] ?? -1) - (a[sort] ?? -1)
      if (sort === 'date') return (b.date ?? '').localeCompare(a.date ?? '')
      return a.episode - b.episode
    })
    .slice((page - 1) * Number(limit), page * Number(limit))
  function pick(rows: Episode[]) {
    select(new Set(rows.filter((e) => e.kind === 'video').map((e) => e.content_id)))
  }
  async function save() {
    setSaving(true)
    setReport(NO_TALLY)
    stop.current = { stopped: false }
    try {
      await eachInTurn(
        chosen,
        async (e) => {
          if (e.stored?.video) return 'skipped'
          const result = await withBackoff(
            () =>
              apiPost<{ reused?: string }>(
                paths.downloads.create,
                { platform: 'douyin', content_id: e.content_id, skip_existing: true },
                { awaitTask: false },
              ),
            stop.current,
          )
          return result.reused ? 'skipped' : 'done'
        },
        stop.current,
        setReport,
      )
    } finally {
      poll()
      setSaving(false)
    }
  }
  function csv() {
    saveFile(
      [
        '\uFEFFepisode,title,likes,shares,date,url\r\n',
        ...chosen.map(
          (e) =>
            [e.episode, e.title, e.likes, e.shares, e.date, video(e)].map(csvCell).join(',') +
            '\r\n',
        ),
      ],
      'douyin-' + mid + '.csv',
      'text/csv;charset=utf-8',
    )
  }
  const zip =
    path +
    '/zip?mix_id=' +
    mid +
    '&version=' +
    data.version +
    '&episodes=' +
    chosen.map((e) => e.episode).join(',')
  return (
    <>
      <div className={styles.row}>
        <Select
          label={t('playlists.sort')}
          value={sort}
          onChange={(e) => {
            setSort(e.target.value)
            setPage(1)
          }}
        >
          {['episode', 'date', 'likes', 'shares'].map((s) => (
            <option value={s} key={s}>
              {t(`playlists.${s}`)}
            </option>
          ))}
        </Select>
        <div className={styles.range}>
          <Input
            type="number"
            min={1}
            aria-label={t('playlists.from')}
            value={first}
            onChange={(e) => setFirst(e.target.value)}
          />
        </div>
        –
        <div className={styles.range}>
          <Input
            type="number"
            min={1}
            aria-label={t('playlists.to')}
            value={last}
            onChange={(e) => setLast(e.target.value)}
          />
        </div>
        <Button
          disabled={saving || +first < 1 || +last < +first}
          onClick={() => pick(data.items.filter((e) => e.episode >= +first && e.episode <= +last))}
        >
          {t('playlists.range')}
        </Button>
        <Button disabled={saving} onClick={() => pick(visible)}>
          {t('playlists.page')}
        </Button>
        <Button disabled={saving} onClick={() => pick(data.items)}>
          {t('playlists.all')}
        </Button>
        <Button disabled={saving} onClick={() => pick([])}>
          {t('playlists.clear')}
        </Button>
      </div>
      <div className={styles.row}>
        <strong>
          {t('playlists.selected')} · {chosen.length}
        </strong>
        {manage && (
          <Button
            disabled={!chosen.length || saving || ready.length === chosen.length}
            onClick={() => void save()}
          >
            {t('playlists.save')}
          </Button>
        )}
        {saving && (
          <Button
            onClick={() => {
              stop.current.stopped = true
            }}
          >
            {t('playlists.stop')}
          </Button>
        )}
        <Button disabled={!chosen.length} onClick={csv}>
          CSV
        </Button>
        {chosen.length > 500 ? (
          t('playlists.limit')
        ) : chosen.length && ready.length === chosen.length ? (
          <a href={zip} download>
            {t('playlists.zip')}
          </a>
        ) : (
          <span>
            {t('playlists.ready')} · {ready.length}/{chosen.length}
          </span>
        )}
        <Link href="/downloads">{t('nav.downloads')} ↗</Link>
      </div>
      {report && (
        <p role="status">
          {t('playlists.queued')} {report.done} · {t('playlists.skipped')} {report.skipped} ·{' '}
          {t('playlists.errors')} {report.failed} {report.firstError}
        </p>
      )}
      <p className="u-muted">{t('playlists.tip')}</p>
      <div className={styles.scroll}>
        <table className={styles.table}>
          <thead>
            <tr>
              {['episode', 'title', 'date', 'likes', 'shares', 'ready'].map((k) => (
                <th key={k}>{t(`playlists.${k}`)}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {visible.map((e) => (
              <tr key={e.content_id}>
                <td>
                  <label>
                    <input
                      type="checkbox"
                      disabled={saving || e.kind !== 'video'}
                      checked={selected.has(e.content_id)}
                      onChange={() => {
                        const next = new Set(selected)
                        if (!next.delete(e.content_id)) next.add(e.content_id)
                        select(next)
                      }}
                    />{' '}
                    {e.episode}
                  </label>
                </td>
                <td>
                  <a className={styles.post} href={video(e)} target="_blank" rel="noreferrer">
                    {e.cover && (
                      <img loading="lazy" referrerPolicy="no-referrer" src={e.cover} alt="" />
                    )}
                    {e.new && <b>{t('playlists.new')}</b>}
                    {e.title || e.content_id}
                  </a>
                </td>
                <td>{e.date ? new Date(e.date).toLocaleDateString() : '—'}</td>
                <td>{e.likes?.toLocaleString() ?? '—'}</td>
                <td>{e.shares?.toLocaleString() ?? '—'}</td>
                <td>
                  {e.stored?.video ? (
                    <a href={paths.downloads.file(e.stored.download_id, e.stored.video)}>✓ {t('playlists.ready')}</a>
                  ) : (
                    '—'
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <LibraryPagination
        page={page}
        pages={Math.ceil(data.items.length / Number(limit))}
        limit={limit}
        onPage={setPage}
        onLimit={(value) => {
          setPage(1)
          setLimit(value)
        }}
      />
    </>
  )
}
