export interface Target {
  mix?: string
  channel?: string
  video?: string
}

// IDs exceed Number.MAX_SAFE_INTEGER. A modal video takes precedence over the
// profile's vid, which may still refer to the previously opened video.
export function playlistLink(text: string): Target | null {
  let url: URL
  try {
    url = new URL(text.trim())
  } catch {
    return null
  }
  if (
    !['https:', 'http:'].includes(url.protocol) ||
    !/^(?:www\.)?(?:ies)?douyin\.com$/.test(url.hostname) ||
    url.username ||
    url.password ||
    url.port
  )
    return null
  const path = url.pathname
  const mix =
    path.match(/^\/(?:share\/)?(?:collection|mix(?:\/detail)?)\/(\d{1,24})(?:\/\d+)?\/?$/)?.[1] ??
    url.searchParams.get('mix_id')
  if (mix && /^\d{1,24}$/.test(mix)) return { mix }
  const channel = path.match(/^\/(?:share\/)?user\/(MS4w[\w-]{1,124})\/?$/)?.[1]
  const video =
    path.match(/^\/(?:share\/)?video\/(\d{1,24})\/?$/)?.[1] ??
    (channel && (url.searchParams.get('modal_id') || url.searchParams.get('vid')))
  if (video && /^\d{1,24}$/.test(video)) return { channel, video }
  return channel ? { channel } : null
}
