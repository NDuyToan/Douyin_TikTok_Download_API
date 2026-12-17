export interface StoredVideo {
  id: string
  key: string
  name: string
  bytes: number
  cover_bytes: number
  cover_ext: string | null
}

export interface Transfer {
  name: string
  url: string
  bytes: number
  videos: StoredVideo[]
  mode: 'zip' | 'mp4' | 'cover'
}

// Each ZIP stands alone. Never split a video from its own thumbnail.
export function transfers(
  base: string,
  items: StoredVideo[],
  naming: string,
  covers: boolean,
  zip: boolean,
  maxBytes = 1024 ** 3,
): Transfer[] {
  const result: Transfer[] = []
  function add(videos: StoredVideo[], mode: Transfer['mode'], name: string, bytes: number) {
    const ids = videos.map((v) => v.id).join(',')
    result.push({
      videos,
      mode,
      name,
      bytes,
      url:
        base +
        '?ids=' +
        ids +
        '&naming=' +
        naming +
        '&mode=' +
        mode +
        '&covers=' +
        covers +
        '&part=' +
        (result.length + 1),
    })
  }
  let group: StoredVideo[] = []
  let size = 0
  function flush() {
    if (!group.length) return
    add(group, 'zip', 'dtk-' + String(result.length + 1).padStart(3, '0') + '.zip', size)
    size = 0
    group = []
  }
  for (const v of items) {
    if (!zip) {
      add([v], 'mp4', v.name + '.mp4', v.bytes)
      if (covers && v.cover_ext) add([v], 'cover', v.name + v.cover_ext, v.cover_bytes)
      continue
    }
    const bytes = v.bytes + (covers ? v.cover_bytes : 0)
    if (group.length === 100 || size + bytes > maxBytes) flush()
    group.push(v)
    size += bytes
  }
  flush()
  return result
}

type Picker = (opts: { mode: 'readwrite' }) => Promise<FileSystemDirectoryHandle>
export const picker = () =>
  (window as Window & { showDirectoryPicker?: Picker }).showDirectoryPicker

async function readTransfer(url: string, signal: AbortSignal) {
  for (let attempt = 0; ; attempt++) {
    const response = await fetch(url, { signal, credentials: 'same-origin', redirect: 'error' })
    if (response.status !== 429 || attempt >= 3) return response
    await response.body?.cancel()
    const seconds = Math.max(1, Number(response.headers.get('Retry-After')) || 60)
    await new Promise<void>((resolve, reject) => {
      signal.throwIfAborted()
      const timer = setTimeout(() => {
        signal.removeEventListener('abort', cancel)
        resolve()
      }, seconds * 1000)
      function cancel() {
        clearTimeout(timer)
        reject(signal.reason)
      }
      signal.addEventListener('abort', cancel, { once: true })
    })
  }
}

export async function saveToDirectory(
  dir: FileSystemDirectoryHandle,
  file: Transfer,
  signal: AbortSignal,
  invalid: string,
) {
  // Never truncate an existing file, including one from a previous export.
  try {
    await dir.getFileHandle(file.name)
    throw new Error(file.name)
  } catch (e) {
    if (!(e instanceof DOMException && e.name === 'NotFoundError')) throw e
  }
  const response = await readTransfer(file.url, signal)
  const type = file.mode === 'zip' ? 'application/zip' : 'application/octet-stream'
  if (!response.ok || !response.body || !response.headers.get('content-type')?.startsWith(type))
    throw new Error(invalid + ' (' + response.status + ')')
  const handle = await dir.getFileHandle(file.name, { create: true })
  const writer = await handle.createWritable()
  let count = 0
  let tail = new Uint8Array(0)
  const verify = new TransformStream<Uint8Array, Uint8Array>({
    transform(chunk, controller) {
      count += chunk.length
      if (file.mode === 'zip') {
        const end = new Uint8Array(Math.min(22, tail.length + chunk.length))
        const keep = Math.max(0, end.length - chunk.length)
        if (keep) end.set(tail.subarray(-keep))
        end.set(chunk.subarray(-22), keep)
        tail = end
      }
      controller.enqueue(chunk)
    },
    flush() {
      // The server emits a ZIP without a comment. A truncated transfer has no final record.
      if (
        file.mode === 'zip'
          ? count < file.bytes ||
            tail.length !== 22 ||
            new DataView(tail.buffer).getUint32(0) !== 0x504b0506
          : count !== file.bytes
      )
        throw new Error(invalid)
    },
  })
  try {
    await response.body.pipeThrough(verify).pipeTo(writer, { signal })
  } catch (error) {
    if ((await handle.getFile()).size === 0) await dir.removeEntry(file.name).catch(() => undefined)
    throw error
  }
}
