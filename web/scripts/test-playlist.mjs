import assert from 'node:assert/strict'
import { playlistLink } from '../src/pages/playlistLink.ts'

const mix = '7713948515969271851'
const channel = 'MS4wLjABAAAAabc'
const video = '7686465537497709049'
const site = 'https://www.douyin.com'
assert.deepEqual(playlistLink(site+'/user/'+channel+'?modal_id='+video+'&showSubTab=compilation&vid=7696150127816329146'), { channel, video })
assert.deepEqual(playlistLink(site+'/user/'+channel), { channel })
assert.deepEqual(playlistLink(site+'/collection/'+mix+'/1'), { mix })
assert.deepEqual(playlistLink('https://www.iesdouyin.com/share/mix/detail/'+mix), { mix })
assert.equal(playlistLink(site+'.example.com/collection/'+mix), null)
