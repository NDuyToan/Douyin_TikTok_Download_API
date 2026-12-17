import assert from 'node:assert/strict'
import { transfers, saveToDirectory } from '../src/pages/mediaTransfer.ts'
const videos = Array.from({ length: 101 }, (_, i) => ({
  id: String(i),
  name: 'video-' + i,
  bytes: 10,
  cover_bytes: 2,
  cover_ext: '.jpg',
}))
const make = (covers, zip, max) => transfers('/api', videos, 'title', covers, zip, max)
assert.deepEqual(
  make(false, true).map((x) => x.videos.length),
  [100, 1],
)
assert.equal(make(true, true, 24)[0].bytes, 24)
assert.equal(make(true, true, 22)[0].videos.length, 1)
assert.equal(make(true, true, 22).length, 101)
assert.equal(make(false, true, 22)[0].videos.length, 2)
assert.deepEqual(
  make(true, false)
    .slice(0, 2)
    .map((x) => x.name),
  ['video-0.mp4', 'video-0.jpg'],
)
assert.equal(make(false, false).length, 101)
assert.equal(make(true, true, 1).length, 101)
const dir = {
  getFileHandle: async (name, options) => {
    if (!options) throw new DOMException('missing', 'NotFoundError')
    return { createWritable: async () => new WritableStream(), getFile: async () => ({ size: 1 }) }
  },
}
const file = make(false, false)[0]
const signal = new AbortController().signal
const fetchFile =
  (b, type = 'application/octet-stream') =>
  async () =>
    new Response(b, { headers: { 'content-type': type } })
globalThis.fetch = fetchFile('0123456789')
await saveToDirectory(dir, file, signal, 'invalid')
globalThis.fetch = fetchFile('short')
await assert.rejects(saveToDirectory(dir, file, signal, 'invalid'), /invalid/)
globalThis.fetch = fetchFile('0123456789', 'text/html')
await assert.rejects(saveToDirectory(dir, file, signal, 'invalid'), /invalid/)
const tail = new Uint8Array(22)
tail.set([80, 75, 5, 6])
const zip = make(false, true, 10)[0]
globalThis.fetch = fetchFile(tail, 'application/zip')
await saveToDirectory(dir, zip, signal, 'invalid')
globalThis.fetch = fetchFile(new Uint8Array(128), 'application/zip')
await assert.rejects(saveToDirectory(dir, zip, signal, 'invalid'), /invalid/)
let requests = 0
globalThis.fetch = async () =>
  ++requests === 1
    ? new Response(null, { status: 429, headers: { 'Retry-After': '1' } })
    : fetchFile('0123456789')()
await saveToDirectory(dir, file, signal, 'invalid')
assert.equal(requests, 2)
