import crypto from 'crypto'
import fs from 'fs'
import path from 'path'

const manifestPath = path.join(process.cwd(), '.audio/manifest.json')
const audioDirectory = path.join(process.cwd(), 'public/audio')
const postsDirectory = path.join(process.cwd(), 'content/blog')

type ManifestEntry = {
  file: string
  source: string
  duration: number
}

export type PostAudio = {
  src: string
  duration: number
}

export function getPostAudio(slug: string): PostAudio | null {
  try {
    const manifest = JSON.parse(fs.readFileSync(manifestPath, 'utf8')) as Record<string, ManifestEntry>
    const entry = manifest[slug]
    if (!entry || !fs.existsSync(path.join(audioDirectory, entry.file))) {
      return null
    }

    // The manifest can be older than the post, and audio of an earlier text must not be shown.
    const source = fs.readFileSync(path.join(postsDirectory, `${slug}.md`))
    if (crypto.createHash('sha256').update(source).digest('hex') !== entry.source) {
      return null
    }

    return { src: `/audio/${entry.file}`, duration: entry.duration }
  } catch {
    return null
  }
}
