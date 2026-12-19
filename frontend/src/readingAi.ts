import { useCallback, useEffect, useRef, useState } from 'react'
import type { Dispatch, SetStateAction } from 'react'
import type { ProviderIssue } from './research'
import { api, jsonPost, staticDemo } from './types'
import type { LLMSettings, Paper, PaperSummary } from './types'

type Job = { pending: boolean; issue?: ProviderIssue }
type SummaryResult = PaperSummary & ProviderIssue & { available: boolean }
type WalkthroughResult = ProviderIssue & { walkthrough: string; source: 'llm' | 'offline'; available: boolean }
type MapResult = ProviderIssue & { translations: Record<string, string>; complete: boolean }

function isLoopbackProvider(baseUrl: string) {
  try {
    const url = new URL(baseUrl.trim())
    return ['http:', 'https:'].includes(url.protocol) &&
      ['localhost', '127.0.0.1', '[::1]'].includes(url.hostname)
  } catch {
    return false
  }
}

export function useReadingAi(paper: Paper | null, settings: LLMSettings, setPaper: Dispatch<SetStateAction<Paper | null>>) {
  const [serverKey, setServerKey] = useState(false)
  const [checked, setChecked] = useState(false)
  const [jobs, setJobs] = useState<Record<string, Job>>({})
  const running = useRef(new Set<string>())
  const summaries = useRef(new Set<string>())
  const walkthroughs = useRef(new Set<string>())
  const maps = useRef(new Map<string, string>())
  const available = !staticDemo && (!!settings.api_key.trim() || isLoopbackProvider(settings.base_url) || serverKey)

  useEffect(() => {
    if (staticDemo) return
    let active = true
    void api<{ available: boolean }>('/ai/status').then(result => {
      if (active) setServerKey(result.available)
    }).catch(() => {}).finally(() => { if (active) setChecked(true) })
    return () => { active = false }
  }, [])

  const resetAttempts = useCallback((id?: string) => {
    if (id) {
      summaries.current.delete(id)
      walkthroughs.current.delete(id)
      maps.current.delete(id)
    } else {
      summaries.current.clear()
      walkthroughs.current.clear()
      maps.current.clear()
    }
  }, [])

  const summarize = useCallback(async (current: Paper, force = false) => {
    if (staticDemo) return
    const id = current.paper_id
    const key = id + '/summary'
    if (running.current.has(key)) return
    running.current.add(key)
    summaries.current.add(id)
    setJobs(previous => ({ ...previous, [key]: { pending: true } }))
    let issue: ProviderIssue | undefined
    try {
      const result = await api<SummaryResult>('/' + key, jsonPost({ settings, force }))
      issue = result.reason ? result : undefined
      const { tldr, background, method_points, results, source, idea_highlights, reviewer_walkthrough } = result
      setPaper(existing => existing?.paper_id === id
        ? {
            ...existing,
            ai_summary: {
              tldr, background, method_points, results, source, idea_highlights,
              reviewer_walkthrough: reviewer_walkthrough || existing.ai_summary?.reviewer_walkthrough || '',
            },
          } : existing)
    } catch {
      issue = { reason: 'connection' }
    } finally {
      running.current.delete(key)
      setJobs(previous => ({ ...previous, [key]: { pending: false, issue } }))
    }
  }, [settings, setPaper])

  const generateWalkthrough = useCallback(async (current: Paper, force = false) => {
    if (staticDemo) return
    const id = current.paper_id
    const key = id + '/walkthrough'
    if (running.current.has(key)) return
    running.current.add(key)
    walkthroughs.current.add(id)
    setJobs(previous => ({ ...previous, [key]: { pending: true } }))
    let issue: ProviderIssue | undefined
    try {
      const result = await api<WalkthroughResult>('/' + key, jsonPost({ settings, force }))
      issue = result.reason ? result : undefined
      if (result.walkthrough) {
        setPaper(existing => existing?.paper_id === id ? {
          ...existing,
          ai_summary: {
            tldr: existing.ai_summary?.tldr || '',
            background: existing.ai_summary?.background || '',
            method_points: existing.ai_summary?.method_points || [],
            results: existing.ai_summary?.results || '',
            source: existing.ai_summary?.source || result.source,
            idea_highlights: existing.ai_summary?.idea_highlights,
            reviewer_walkthrough: result.walkthrough,
          },
        } : existing)
      }
    } catch {
      issue = { reason: 'connection' }
    } finally {
      running.current.delete(key)
      setJobs(previous => ({ ...previous, [key]: { pending: false, issue } }))
    }
  }, [settings, setPaper])

  const translateMap = useCallback(async (current: Paper) => {
    if (staticDemo) return
    const { paper_id: id, mindmap_markdown: markdown } = current
    const key = id + '/mindmap/bilingual'
    if (running.current.has(key)) return
    running.current.add(key)
    maps.current.set(id, markdown)
    setJobs(previous => ({ ...previous, [key]: { pending: true } }))
    let issue: ProviderIssue | undefined
    try {
      const result = await api<MapResult>('/' + key, jsonPost({ settings }))
      issue = result.reason ? result : undefined
      setPaper(existing => existing?.paper_id === id && existing.mindmap_markdown === markdown
        ? { ...existing, mindmap_zh: result.translations, mindmap_zh_complete: result.complete } : existing)
    } catch {
      issue = { reason: 'connection' }
    } finally {
      running.current.delete(key)
      setJobs(previous => ({ ...previous, [key]: { pending: false, issue } }))
    }
  }, [settings, setPaper])

  const id = paper?.paper_id
  const summaryJob = id ? jobs[id + '/summary'] : undefined
  const walkthroughJob = id ? jobs[id + '/walkthrough'] : undefined
  const mapJob = id ? jobs[id + '/mindmap/bilingual'] : undefined

  useEffect(() => {
    if (staticDemo || !paper || !id) return
    const staleIdeas = !!paper.ai_summary?.idea_highlights?.some(item => !item.reason)
    const missingIdeaTranslation = available && !!paper.ai_summary?.idea_highlights?.some(
      item => !item.translation?.trim() && /[A-Za-z]{4,}/.test(item.quote)
    )
    const needsSummary = (available && paper.ai_summary?.source !== 'llm')
      || missingIdeaTranslation
      || (checked && (paper.ai_summary?.idea_highlights == null || staleIdeas))
    if (needsSummary && !summaries.current.has(id)) void summarize(paper, missingIdeaTranslation)
    if (available && paper.ai_summary?.source === 'llm' && !paper.ai_summary?.reviewer_walkthrough
      && !walkthroughs.current.has(id) && !summaryJob?.pending) {
      void generateWalkthrough(paper, false)
    }
    if (available && !paper.mindmap_zh_complete && paper.mindmap_markdown
      && maps.current.get(id) !== paper.mindmap_markdown) void translateMap(paper)
  }, [paper, id, available, checked, summarize, generateWalkthrough, translateMap, summaryJob?.pending, walkthroughJob?.pending, mapJob?.pending])

  return { available, summaryJob, walkthroughJob, mapJob, summarize, generateWalkthrough, resetAttempts }
}
