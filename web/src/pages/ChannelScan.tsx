import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Button, Card, Input, useToast } from '@/components'
import { useApiMutation, useApiQuery, useInvalidate, useLocalStorageState } from '@/hooks'
import { apiPost } from '@/lib/api'
import { paths } from '@/lib/endpoints'
import { resolveLink, SEC_UID } from '@/lib/targets'

type Action = 'full' | 'resume' | 'update' | 'pause'
interface Progress {
  state: 'idle' | 'running' | 'paused' | 'done'
  pages: number | null
  posts: number | null
  error: string | null
  nickname: string | null
}

export function ChannelScan({ onBrowse }: { onBrowse: (id: string) => void }) {
  const { t } = useTranslation('console')
  const toast = useToast()
  const invalidate = useInvalidate()
  const client = useQueryClient()
  const [author, setAuthor] = useLocalStorageState('library.channel', '')
  const [url, setUrl] = useState(author)
  const [openedUrl, setOpenedUrl] = useState(author)
  const [resolving, setResolving] = useState(false)
  const progress = useApiQuery<Progress>({
    key: ['channel', author],
    path: paths.archive.channel,
    params: { author_id: author },
    enabled: Boolean(author),
    refetchInterval: (query) => (query.state.data?.state === 'running' ? 4000 : false),
  })
  const watched = useApiQuery<{
    items: Array<{ target_id: string }>
    min_interval_seconds: number
  }>({
    key: ['admin', 'watchlist', 'douyin'],
    path: paths.watchlist.list,
    params: { platform: 'douyin', kind: 'author', limit: '500' },
    enabled: Boolean(author),
  })
  const following = watched.data?.items.some((row) => row.target_id === author)
  const follow = useApiMutation<unknown, string>(
    (id) =>
      apiPost(paths.watchlist.create, {
        platform: 'douyin',
        kind: 'author',
        target_id: id,
        pages: 5,
        interval_seconds: Math.max(7200, watched.data?.min_interval_seconds ?? 0),
      }),
    {
      onSuccess: () => {
        void invalidate(['admin', 'watchlist'])
        toast.success(t('watchlist.toast.added'))
      },
      onError: (error) => toast.apiError(error),
    },
  )
  const data = progress.data
  useEffect(() => {
    if (data?.state === 'done' || data?.state === 'paused')
      void client.invalidateQueries({ queryKey: ['archive'] })
  }, [data?.state, client])
  const command = useApiMutation<Progress, { id: string; action: Action }>(
    ({ id, action }) => apiPost(paths.archive.channel, { author_id: id, action }),
    {
      onSuccess: (_, args) => {
        void invalidate(['channel', args.id])
      },
      onError: (error) => toast.apiError(error),
    },
  )
  const open = async () => {
    setResolving(true)
    try {
      const input = url.trim()
      if (!SEC_UID.test(input) && !/^https?:\/\/(?:www\.)?douyin\.com\/user\//i.test(input))
        throw new Error()
      const target = SEC_UID.test(input)
        ? { platform: 'douyin', id: input }
        : await resolveLink(input, 'user')
      if (target.platform !== 'douyin' || !SEC_UID.test(target.id)) throw new Error()
      setOpenedUrl(input)
      setAuthor(target.id)
      void invalidate(['channel', target.id])
    } catch {
      toast.error(t('library.scan.invalid'))
    } finally {
      setResolving(false)
    }
  }
  const actionButton = (action: Action) => (
    <Button
      variant={action === 'pause' ? 'secondary' : 'primary'}
      disabled={command.isPending}
      onClick={() => command.mutate({ id: author, action })}
    >
      {t(`library.scan.${action}`)}
    </Button>
  )
  return (
    <Card title={t('library.scan.title')} description={t('library.scan.hint')}>
      <div className="u-stack">
        <form
          className="u-row u-row-wrap"
          onSubmit={(e) => {
            e.preventDefault()
            void open()
          }}
        >
          <Input
            aria-label={t('library.scan.title')}
            placeholder="https://www.douyin.com/user/…"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
          />
          <Button type="submit" loading={resolving || progress.isLoading} disabled={!url.trim()}>
            {t('library.scan.open')}
          </Button>
        </form>
        {progress.error && <span role="alert">{progress.error.message}</span>}
        {data && openedUrl === url.trim() && (
          <div className="u-row u-row-wrap">
            <Button variant="ghost" title={author} onClick={() => onBrowse(author)}>
              {data.nickname || author.slice(0, 20) + '…'} ↗
            </Button>
            <Button
              size="sm"
              disabled={following || watched.isLoading}
              loading={follow.isPending}
              onClick={() => follow.mutate(author)}
            >
              {t(following ? 'following.following' : 'following.follow')}
            </Button>
            <span role="status">
              {t(`library.scan.${data.state}`)} ·{' '}
              {t('library.scan.progress', { pages: data.pages ?? 0, posts: data.posts ?? 0 })}{' '}
              {data.error}
            </span>
            {data.state === 'running' ? (
              actionButton('pause')
            ) : (
              <>
                {data.state === 'paused' && actionButton('resume')}
                {data.state === 'done' && actionButton('update')}
                {actionButton('full')}
              </>
            )}
          </div>
        )}
      </div>
    </Card>
  )
}
