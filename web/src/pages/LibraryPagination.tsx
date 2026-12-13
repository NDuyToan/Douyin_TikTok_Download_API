import { useTranslation } from 'react-i18next'

import { ChevronLeftIcon, ChevronRightIcon, Select } from '@/components'

import styles from './Library.module.css'

interface Props {
  page: number
  pages: number
  limit: string
  onPage: (page: number) => void
  onLimit: (limit: string) => void
}

// Keep the endpoints visible and never replace a single number with an ellipsis.
function pageWindow(page: number, pages: number) {
  const start = Math.max(1, Math.min(page - 2, pages - 4))
  const end = Math.min(pages, start + 4)
  const slots: Array<number | 'back' | 'forward'> = []
  if (start > 1) slots.push(1)
  if (start > 2) slots.push(start === 3 ? 2 : 'back')
  for (let n = start; n <= end; n++) slots.push(n)
  if (end < pages - 1) slots.push(end === pages - 2 ? pages - 1 : 'forward')
  if (end < pages) slots.push(pages)
  return slots
}

export function LibraryPagination({ page, pages, limit, onPage, onLimit }: Props) {
  const { t } = useTranslation('console')
  return (
    <nav className={styles.pagination} aria-label={t('library.page.label')}>
      <button
        type="button"
        disabled={page <= 1}
        aria-label={t('library.page.previous')}
        onClick={() => onPage(page - 1)}
      >
        <ChevronLeftIcon size={14} />
      </button>
      {pageWindow(page, pages).map((slot) => {
        const target = typeof slot === 'number'
          ? slot
          : slot === 'back' ? Math.max(1, page - 5) : Math.min(pages, page + 5)
        const label = t('library.page.number', { page: target })
        return (
          <button
            key={slot}
            type="button"
            aria-current={slot === page ? 'page' : undefined}
            aria-label={label}
            title={label}
            onClick={() => onPage(target)}
          >
            {typeof slot === 'number' ? slot : <span className="u-muted">•••</span>}
          </button>
        )
      })}
      <button
        type="button"
        disabled={page >= pages}
        aria-label={t('library.page.next')}
        onClick={() => onPage(page + 1)}
      >
        <ChevronRightIcon size={14} />
      </button>
      <Select
        aria-label={t('library.research.size')}
        value={limit}
        onChange={(event) => onLimit(event.target.value)}
        options={['10', '20', '50', '100'].map((value) => ({
          value,
          label: t('library.page.size', { size: value }),
        }))}
        style={{ width: '116px', height: '32px' }}
      />
    </nav>
  )
}
