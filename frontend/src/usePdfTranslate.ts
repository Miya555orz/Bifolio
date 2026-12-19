import { useCallback, useEffect, useRef, useState } from 'react'
import { providerMessage } from './research'
import type { ProviderIssue } from './research'
import type { Copy } from './i18n'
import { api, jsonPost, staticDemo } from './types'
import type { LLMSettings, Paper } from './types'

export const PDF_TARGET_LANGUAGES = [
  { code: 'zh', label: '简体中文' },
  { code: 'en', label: 'English' },
  { code: 'ja', label: '日本語' },
  { code: 'ko', label: '한국어' },
  { code: 'fr', label: 'Français' },
  { code: 'de', label: 'Deutsch' },
  { code: 'es', label: 'Español' },
] as const

export type PdfTargetLang = typeof PDF_TARGET_LANGUAGES[number]['code']

type StatusResponse = { lang: string; page_count: number; cached_pages: number[] }
type PageResult = ProviderIssue & { ok: boolean; page: number; lang: string; cached?: boolean; url?: string }

export type SplitPdfState = {
  lang: PdfTargetLang
  langLabel: string
  setLang: (lang: PdfTargetLang) => void
  readyPages: Set<number>
  loadingPages: Set<number>
  errors: Record<number, string>
  versions: Record<number, number>
  translatePage: (page: number, force?: boolean) => void
  translateAll: () => void
  stopAll: () => void
  batchRunning: boolean
  exportTranslatedPdf: (layout?: 'single' | 'dual') => Promise<void>
  exportingTranslated: boolean
  autoTranslate: boolean
  openSettings: () => void
}

export function usePdfTranslate(
  paper: Paper | null,
  active: boolean,
  settings: LLMSettings,
  aiAvailable: boolean,
  copy: Copy,
  openSettings: () => void,
  onError: (msg: string) => void,
): SplitPdfState {
  const [lang, setLangState] = useState<PdfTargetLang>(() => {
    const saved = localStorage.getItem('paperlens.pdfLang')
    return PDF_TARGET_LANGUAGES.some(item => item.code === saved) ? saved as PdfTargetLang : 'zh'
  })
  const [readyPages, setReadyPages] = useState<Set<number>>(new Set())
  const [loadingPages, setLoadingPages] = useState<Set<number>>(new Set())
  const [errors, setErrors] = useState<Record<number, string>>({})
  const [versions, setVersions] = useState<Record<number, number>>({})
  const [batchRunning, setBatchRunning] = useState(false)
  const [exportingTranslated, setExportingTranslated] = useState(false)

  const inFlight = useRef(new Set<string>())
  const queued = useRef<Array<{ page: number; force: boolean }>>([])
  const activeCount = useRef(0)
  const batchCancelled = useRef(false)
  const contextRef = useRef({ paperId: '', lang: 'zh' as PdfTargetLang })

  const paperId = paper?.paper_id || ''
  const pageCount = paper?.page_count || 0

  useEffect(() => {
    localStorage.setItem('paperlens.pdfLang', lang)
  }, [lang])

  useEffect(() => {
    contextRef.current = { paperId, lang }
    inFlight.current.clear()
    queued.current = []
    batchCancelled.current = true
    setBatchRunning(false)
    setReadyPages(new Set())
    setLoadingPages(new Set())
    setErrors({})
    setVersions({})
    if (!active || !paperId || staticDemo) return
    let alive = true
    void api<StatusResponse>('/' + paperId + '/pdf/translate/status?lang=' + encodeURIComponent(lang))
      .then(result => {
        if (!alive) return
        setReadyPages(new Set(result.cached_pages || []))
      })
      .catch(() => {})
    return () => { alive = false }
  }, [paperId, lang, active])

  const drain = useCallback(() => {
    const { paperId: currentPaper, lang: currentLang } = contextRef.current
    if (!currentPaper || staticDemo) return
    const isLocalUrl = /^https?:\/\/(?:127\.0\.0\.1|localhost|\[::1\])(?::\d+)?(?:\/|$)/i.test(settings.base_url.trim())
    const maxConcurrency = isLocalUrl ? 2 : 4
    while (activeCount.current < maxConcurrency && queued.current.length > 0) {
      const next = queued.current.shift()!
      const jobKey = `${currentPaper}:${currentLang}:${next.page}`
      if (inFlight.current.has(jobKey)) continue
      inFlight.current.add(jobKey)
      activeCount.current += 1
      setLoadingPages(prev => new Set(prev).add(next.page))
      setErrors(prev => {
        if (!(next.page in prev)) return prev
        const copyMap = { ...prev }
        delete copyMap[next.page]
        return copyMap
      })
      void api<PageResult>('/' + currentPaper + '/pdf/translate/page',
        jsonPost({ page: next.page, lang: currentLang, force: next.force, settings }))
        .then(result => {
          if (contextRef.current.paperId !== currentPaper || contextRef.current.lang !== currentLang) return
          if (result.ok) {
            setReadyPages(prev => new Set(prev).add(next.page))
            setVersions(prev => ({ ...prev, [next.page]: (prev[next.page] || 0) + 1 }))
          } else {
            const msg = providerMessage(copy, result)
            setErrors(prev => ({ ...prev, [next.page]: msg }))
            if (result.reason === 'missing_api_key') {
              batchCancelled.current = true
              queued.current = []
              setBatchRunning(false)
            }
          }
        })
        .catch(() => {
          if (contextRef.current.paperId !== currentPaper || contextRef.current.lang !== currentLang) return
          setErrors(prev => ({ ...prev, [next.page]: copy.providerConnection }))
        })
        .finally(() => {
          inFlight.current.delete(jobKey)
          activeCount.current = Math.max(0, activeCount.current - 1)
          if (contextRef.current.paperId === currentPaper && contextRef.current.lang === currentLang) {
            setLoadingPages(prev => {
              const updated = new Set(prev)
              updated.delete(next.page)
              return updated
            })
            if (queued.current.length === 0 && activeCount.current === 0) {
              setBatchRunning(false)
            }
          }
          drain()
        })
    }
  }, [settings, copy])

  const translatePage = useCallback((page: number, force = false) => {
    if (!paperId || staticDemo) return
    const jobKey = `${paperId}:${lang}:${page}`
    if (inFlight.current.has(jobKey)) return
    if (!force && readyPages.has(page)) return
    if (queued.current.some(item => item.page === page)) return
    queued.current.push({ page, force })
    drain()
  }, [paperId, lang, readyPages, drain])

  const translateAll = useCallback(() => {
    if (!paperId || !pageCount || staticDemo) return
    batchCancelled.current = false
    setBatchRunning(true)
    for (let p = 1; p <= pageCount; p++) {
      if (!readyPages.has(p) && !queued.current.some(item => item.page === p)) {
        queued.current.push({ page: p, force: false })
      }
    }
    if (queued.current.length === 0) {
      setBatchRunning(false)
      return
    }
    drain()
  }, [paperId, pageCount, readyPages, drain])

  const stopAll = useCallback(() => {
    batchCancelled.current = true
    queued.current = []
    setBatchRunning(false)
  }, [])

  const exportTranslatedPdf = useCallback(async (layout: 'single' | 'dual' = 'single') => {
    if (!paper || staticDemo) return
    setExportingTranslated(true)
    try {
      const response = await fetch(
        '/api/papers/' + paper.paper_id + '/export/translated-pdf?lang=' + encodeURIComponent(lang)
        + '&layout=' + layout + '&annotations=true'
      )
      if (!response.ok) throw new Error()
      const encoded = response.headers.get('Content-Disposition')?.match(/filename\*=UTF-8''([^;]+)/i)?.[1]
      const blob = await response.blob()
      const link = document.createElement('a')
      link.href = URL.createObjectURL(blob)
      link.download = encoded ? decodeURIComponent(encoded) : `Bifolio_${layout}_${lang}.pdf`
      link.click()
      window.setTimeout(() => URL.revokeObjectURL(link.href), 1000)
    } catch {
      onError(copy.exportPdfFailed)
    } finally {
      setExportingTranslated(false)
    }
  }, [paper, lang, onError, copy.exportPdfFailed])

  const langLabel = PDF_TARGET_LANGUAGES.find(item => item.code === lang)?.label || '简体中文'

  return {
    lang,
    langLabel,
    setLang: setLangState,
    readyPages,
    loadingPages,
    errors,
    versions,
    translatePage,
    translateAll,
    stopAll,
    batchRunning,
    exportTranslatedPdf,
    exportingTranslated,
    autoTranslate: aiAvailable && !staticDemo,
    openSettings,
  }
}
