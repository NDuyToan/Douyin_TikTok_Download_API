import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'wouter'

import { Button, Card, ConfirmDialog, Input, Select, Textarea, useToast } from '@/components'
import { useApiMutation, useInvalidate, useFormatters } from '@/hooks'
import { apiPost, isApiError } from '@/lib/api'
import { paths } from '@/lib/endpoints'
import { SEC_UID } from '@/lib/targets'

import styles from './Watchlist.module.css'

export interface Channel {
  target_id: string
  category: string | null
  unread: number
  videos: number
}

export function feedHref(author = '', category = '', unread = false) {
  const params = new URLSearchParams({
    feed: unread ? 'new' : 'all',
    platform: 'douyin',
    kind: 'video',
  })
  if (author) params.set('author', author)
  if (category) params.set('category', category)
  return '/library?' + params.toString()
}

export function useReadVideos() {
  const invalidate = useInvalidate()
  const toast = useToast()
  return useApiMutation<
    { marked: number },
    { category?: string; author_id?: string; content_id?: string; all_unread?: boolean }
  >((body) => apiPost(paths.watchlist.read, body), {
    onSuccess: () => {
      void invalidate(['admin', 'watchlist'])
      void invalidate(['archive'])
    },
    onError: (error) => toast.apiError(error),
  })
}

function channelId(input: string) {
  if (SEC_UID.test(input)) return input
  const id = /^https?:\/\/(?:www\.)?douyin\.com\/user\/([\w-]+)\/?(?:[?#].*)?$/i.exec(input)?.[1]
  return id && SEC_UID.test(id) ? id : null
}

export function Following({
  channels,
  category,
  choose,
  floor,
  manage,
  refresh,
}: {
  channels: Channel[]
  category: string
  choose: (category: string) => void
  floor: number
  manage: boolean
  refresh: () => void
}) {
  const { t } = useTranslation('console')
  const toast = useToast()
  const formatters = useFormatters()
  const [urls, setUrls] = useState('')
  const [group, setGroup] = useState('')
  const [seconds, setSeconds] = useState(7200)
  const [confirm, setConfirm] = useState(false)
  const [report, setReport] = useState('')
  const mark = useReadVideos()
  const categories = [...new Set(channels.map((row) => row.category || '').filter(Boolean))].sort()
  const selected = category && categories.includes(category) ? category : ''
  const matching = channels.filter((row) => !selected || row.category === selected)
  const unread = (items: Channel[]) => items.reduce((sum, row) => sum + row.unread, 0)
  const lines = urls
    .split(/\r?\n/)
    .map((text) => text.trim())
    .filter(Boolean)
  const batch = useApiMutation<void, void>(
    async () => {
      const known = new Set(channels.map((row) => row.target_id))
      const failed = []
      let added = 0
      let skipped = 0
      for (const [index, line] of lines.entries()) {
        const id = channelId(line)
        if (!id || id.length > 128) {
          failed.push(line)
          continue
        }
        if (known.has(id)) {
          skipped++
          continue
        }
        try {
          await apiPost(paths.watchlist.create, {
            platform: 'douyin',
            kind: 'author',
            target_id: id,
            category: group.trim() || null,
            interval_seconds: Math.max(seconds, floor),
            pages: 5,
          })
          known.add(id)
          added++
        } catch (error) {
          if (isApiError(error) && error.details['target_id'] === id) skipped++
          else {
            failed.push(line)
            toast.apiError(error)
            failed.push(...lines.slice(index + 1))
            break
          }
        }
      }
      setReport(t('following.report', { added, skipped, left: failed.length }))
      setUrls(failed.join('\n'))
      if (added) choose(group.trim())
      refresh()
    },
    { onError: (error) => toast.apiError(error) },
  )

  return (
    <Card title={t('following.channels')} description={t('following.hint')}>
      <div className="u-stack">
        <div className="u-row u-row-wrap">
          {['', ...categories].map((name) => (
            <Button
              key={name}
              size="sm"
              aria-pressed={selected === name}
              variant={selected === name ? 'primary' : 'secondary'}
              onClick={() => choose(name)}
            >
              {name || t('following.all')} ·{' '}
              {unread(channels.filter((row) => !name || row.category === name))}
            </Button>
          ))}
        </div>
        <div className="u-row u-row-wrap">
          <Link className={styles.feedLink} href={feedHref('', selected, true)}>
            {t('following.unread')} · {unread(matching)}
          </Link>
          <Link className={styles.feedLink} href={feedHref('', selected)}>
            {t('following.videos')} · {matching.reduce((n, row) => n + row.videos, 0)}
          </Link>
          <Button size="sm" disabled={!unread(matching)} onClick={() => setConfirm(true)}>
            {t('following.markAll')}
          </Button>
        </div>
        {manage && (
          <details open={!channels.length || !!report}>
            <summary className={styles.summary}>{t('following.import')}</summary>
            <div className="u-stack">
              <Textarea
                label={t('following.lines')}
                rows={4}
                value={urls}
                disabled={batch.isPending}
                placeholder="https://www.douyin.com/user/MS4wLjABAAAA…"
                onChange={(event) => setUrls(event.target.value)}
              />
              <div className="u-row u-row-wrap">
                <Input
                  label={t('following.category')}
                  maxLength={64}
                  list="follow-categories"
                  value={group}
                  disabled={batch.isPending}
                  onChange={(event) => setGroup(event.target.value)}
                />
                <datalist id="follow-categories">
                  {categories.map((name) => (
                    <option key={name} value={name} />
                  ))}
                </datalist>
                <Select
                  label={t('watchlist.field.interval')}
                  disabled={batch.isPending}
                  value={Math.max(seconds, floor)}
                  onChange={(event) => setSeconds(Number(event.target.value))}
                >
                  {[...new Set([Math.max(7200, floor), 3600, 7200, 21600, 43200, 86400])]
                    .filter((n) => n >= floor)
                    .sort((a, b) => a - b)
                    .map((n) => (
                      <option key={n} value={n}>
                        {formatters.duration(n * 1000)}
                      </option>
                    ))}
                </Select>
                <Button
                  variant="primary"
                  loading={batch.isPending}
                  disabled={!lines.length || lines.length > 50}
                  onClick={() => batch.mutate()}
                >
                  {t('following.follow')} ({lines.length})
                </Button>
              </div>
              <span role="status" className="u-xs u-muted">
                {report}
              </span>
            </div>
          </details>
        )}
      </div>
      <ConfirmDialog
        open={confirm}
        title={t('following.markAll')}
        description={t('following.confirm', { name: selected || t('following.all') })}
        confirmLabel={t('following.markAll')}
        loading={mark.isPending}
        onCancel={() => setConfirm(false)}
        onConfirm={() =>
          mark.mutate(
            { all_unread: true, ...(selected ? { category: selected } : {}) },
            { onSuccess: () => setConfirm(false) },
          )
        }
      />
    </Card>
  )
}
