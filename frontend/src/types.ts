import type { Digest } from './research'

export type Anchor = {
  type: 'figure' | 'table' | 'equation'
  label: string
  caption: string
  page: number
  image_url: string
  latex?: string | null
}
export type Reference = { start: number; end: number; text: string; anchor_ids: string[]; targets: string[] }
export type Paragraph = { id: string; text: string; page: number; references: Reference[]; table_rows?: string[][] | null; latex?: string | null }
export type Section = { id: string; title: string; page: number; paragraphs: Paragraph[] }
export type PaperLink = { target_id: string; label: string }
export type PaperMetadata = {
  authors: string[]
  year: string
  venue: string
  doi: string
  arxiv_id: string
  url: string
  zotero_key: string
  zotero_version: number
  bibtex_key: string
}
export type PaperItem = {
  paper_id: string
  title: string
  source_filename: string
  page_count: number
  parser_engine: 'pymupdf' | 'mineru'
  tags?: string[]
  folder?: string
  links?: PaperLink[]
  metadata?: PaperMetadata
  annotation_count?: number
}
export type AnnotationTag = 'key' | 'method' | 'question' | 'translation'
export type AnnotationColor = 'amber' | 'sky' | 'emerald' | 'rose'
export type AnnotationFields = {
  quote: string; translation: string; comment: string; tag: AnnotationTag; color: AnnotationColor
}
export type HighlightRect = { x: number; y: number; w: number; h: number }
export type IdeaHighlight = { page: number; quote: string; rects: HighlightRect[]; translation?: string; reason?: string }
export type PaperSummary = {
  tldr: string; background: string; method_points: string[]; results: string
  source: 'llm' | 'offline'; idea_highlights?: IdeaHighlight[] | null
  reviewer_walkthrough?: string
}
export type AnnotationDraft = AnnotationFields & {
  page: number; section_id: string; paragraph_id: string; rects?: HighlightRect[]; kind?: 'text' | 'area'
}
export type Annotation = AnnotationDraft & { id: string; created_at: string }

export type Paper = PaperItem & {
  stats: { figures: number; tables: number; equations: number; total_mentions: number; linked_mentions: number; link_coverage_pct: number }
  sections: Section[]
  anchors: Record<string, Anchor>
  mindmap_markdown: string
  mindmap_zh?: Record<string, string>
  mindmap_zh_complete?: boolean
  ai_summary?: PaperSummary | null
  mindmap_source: 'offline' | 'llm'
  notes: string
  annotations?: Annotation[]
  tags?: string[]
  folder?: string
  links?: PaperLink[]
  metadata?: PaperMetadata
  has_pdf: boolean
  page_sizes?: [number, number][]
  translations?: Record<string, Record<string, string>>
  digests?: Record<string, Digest>
}
export type LLMSettings = { base_url: string; api_key: string; model: string }

export const staticDemo = import.meta.env.VITE_STATIC_DEMO === 'true'
const demoRoot = import.meta.env.BASE_URL + 'demo/'
export const pageImage = (id: string, page: number) => staticDemo
  ? demoRoot + id + '/pages/' + page + '.png'
  : '/api/papers/' + id + '/page/' + page

export class ApiError extends Error {
  constructor(public status: number, message: string, public reason?: string) { super(message) }
}

export async function api<T>(path: string, options?: RequestInit): Promise<T> {
  if (staticDemo) {
    const annotationRoute = path.match(/^\/([a-z0-9-]+)\/annotations(?:\/([a-z0-9-]+))?$/)
    if (annotationRoute) {
      const [, paperId, id] = annotationRoute
      const key = 'paperlens.demo.annotations.' + paperId
      const items = JSON.parse(localStorage.getItem(key) || '[]') as Annotation[]
      const existing = items.find(item => item.id === id)
      let result: Annotation | undefined
      if (options?.method === 'POST' && !id) {
        const draft = JSON.parse(String(options.body)) as AnnotationDraft
        result = { ...draft, id: Array.from(crypto.getRandomValues(new Uint8Array(8)), byte => byte.toString(16).padStart(2, '0')).join(''), created_at: new Date().toISOString() }
        items.push(result)
      } else if (existing && options?.method === 'PATCH') {
        const fields = JSON.parse(String(options.body)) as Partial<AnnotationFields>
        result = { ...existing, ...fields }
        items[items.indexOf(existing)] = result
      } else if (existing && options?.method === 'DELETE') {
        items.splice(items.indexOf(existing), 1)
      } else {
        throw new ApiError(404, 'Annotation unavailable')
      }
      localStorage.setItem(key, JSON.stringify(items))
      return result as T
    }
    const match = path.match(/^\/([a-z0-9-]+)(?:\/(notes))?$/)
    if (match?.[2] === 'notes') {
      const notes = JSON.parse(String(options?.body)).notes as string
      localStorage.setItem('paperlens.demo.notes.' + match[1], notes)
      return { notes } as T
    }
    const response = await fetch(demoRoot + (match ? match[1] + '/paper.json' : 'index.json'))
    if (!response.ok) throw new ApiError(response.status, 'Static paper unavailable')
    const data = await response.json()
    if (match) {
      const paper = data as Paper
      const prefix = demoRoot + match[1] + '/'
      for (const anchor of Object.values(paper.anchors)) {
        if (anchor.image_url) anchor.image_url = prefix + anchor.image_url
      }
      paper.notes = localStorage.getItem('paperlens.demo.notes.' + match[1]) || ''
      paper.annotations = JSON.parse(localStorage.getItem('paperlens.demo.annotations.' + match[1]) || '[]')
    }
    return data as T
  }
  return backendApi<T>('/api/papers' + path, options)
}

export async function backendApi<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch(path, options)
  if (!response.ok) {
    const detail = (await response.json().catch(() => null))?.detail
    throw new ApiError(response.status, typeof detail === 'string' ? detail : detail?.error || `Request failed (${response.status}).`, detail?.reason)
  }
  return response.status === 204 ? undefined as T : response.json()
}

export function jsonPost(payload: unknown): RequestInit {
  return { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) }
}
