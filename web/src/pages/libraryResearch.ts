import { apiGet, apiText, isApiError, type QueryParams } from '@/lib/api'
import { paths } from '@/lib/endpoints'
import type { StopFlag } from './downloadRuns'
import type { ArchivedRow } from './Library'

export const METRICS = [
  'digg_count',
  'comment_count',
  'share_count',
  'collect_count',
  'play_count',
] as const
export type Metric = (typeof METRICS)[number]
/** Posts per call to the selection endpoints - the API's own ceiling. */
export const SELECTION_CHUNK = 500

/** The key a selected post is held under. Neither half is unique on its own. */
export function keyOf(row: { platform: string; content_id: string }): string {
  return `${row.platform}:${row.content_id}`
}

/** Back to the pair the API takes. */
export function refOf(key: string): { platform: string; content_id: string } {
  const cut = key.indexOf(':')
  return { platform: key.slice(0, cut), content_id: key.slice(cut + 1) }
}

// Only retry refused submissions. A successful enqueue may already have side effects.
export async function withBackoff<T>(send: () => Promise<T>, flag?: StopFlag): Promise<T> {
  for (let attempt = 0; ; attempt++) {
    try {
      return await send()
    } catch (error) {
      if (
        !isApiError(error) ||
        !['RATE_LIMITED', 'QUEUE_FULL'].includes(error.code) ||
        attempt >= 3
      )
        throw error
      const until =
        Date.now() +
        1000 * Math.max(1, error.retryAfter ?? (error.code === 'RATE_LIMITED' ? 60 : 10))
      while (Date.now() < until) {
        if (flag?.stopped) throw error
        await new Promise((resolve) =>
          window.setTimeout(resolve, Math.min(500, until - Date.now())),
        )
      }
    }
  }
}

export function csvCell(value: string | number | null): string {
  const text = String(value ?? '')
  const guarded = /^\s*[=+@-]/.test(text) ? "'" + text : text
  return '"' + guarded.replaceAll('"', '""') + '"'
}

export function saveFile(rows: string[], filename: string, type = 'application/x-ndjson'): void {
  const href = URL.createObjectURL(new Blob(rows, { type }))
  const anchor = document.createElement('a')
  anchor.href = href
  anchor.download = filename
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  window.setTimeout(() => {
    URL.revokeObjectURL(href)
  }, 1_000)
}

export async function matchingKeys(params: QueryParams) {
  const keys = new Set<string>()
  let next: string | null = null
  do {
    const result: { cursor: string | null; items: ReturnType<typeof refOf>[] } = await withBackoff(
      () =>
        apiGet(paths.archive.list, {
          params: { ...params, ...(next ? { cursor: next } : {}), limit: '200', keys_only: 'true' },
        }),
    )
    for (const row of result.items) keys.add(keyOf(row))
    next = result.cursor
  } while (next)
  return keys
}
// Fetch only one selection chunk at a time, then restore the order requested by the user.
export async function exportCsv(refs: ReturnType<typeof refOf>[]): Promise<number> {
  const parts = [
    '\uFEFF' +
      [
        'platform',
        'content_id',
        'title',
        'author',
        'author_uid',
        'created_at',
        'duration_ms',
        ...METRICS,
        'web_url',
      ].join(',') +
      '\r\n',
  ]
  let count = 0
  for (let i = 0; i < refs.length; i += SELECTION_CHUNK) {
    const chunk = refs.slice(i, i + SELECTION_CHUNK)
    const text = await withBackoff(() => apiText(paths.archive.export, { body: { items: chunk } }))
    const rows = new Map<string, ArchivedRow>()
    for (const line of text.split('\n')) {
      if (!line) continue
      const row = JSON.parse(line) as ArchivedRow
      rows.set(keyOf(row), row)
    }
    for (const ref of chunk) {
      const row = rows.get(keyOf(ref))
      if (!row) continue
      parts.push(
        [
          row.platform,
          row.content_id,
          row.title || row.description,
          row.author.nickname,
          row.author.uid,
          row.created_at,
          row.duration_ms,
          ...METRICS.map((m) => row.stats[m]),
          row.web_url,
        ]
          .map(csvCell)
          .join(',') + '\r\n',
      )
      count++
    }
  }
  saveFile(parts, `archive-${Date.now()}.csv`, 'text/csv;charset=utf-8')
  return count
}
