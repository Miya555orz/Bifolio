import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { ChangeEvent, DragEvent, FormEvent, ReactNode } from 'react'
import {
  BookOpen, Check, ChevronDown, ChevronRight, CircleHelp, Copy, Download, FileText, Folder, FolderInput,
  GitFork, Globe, Image, Images, Languages, Library, List, Maximize2, Moon, Network, NotebookPen, PanelLeftClose, PanelRightClose, PanelRightOpen, RefreshCw, ScanLine, Settings, Sigma,
  Sparkles, Sun, Table2, Upload, X,
} from 'lucide-react'
import { getCopy } from './i18n'
import type { Lang } from './i18n'
import Mindmap from './Mindmap'
import Reader from './Reader'
import MathText from './MathText'
import ResearchPanel from './ResearchPanel'
import LibraryHub from './LibraryHub'
import VaultPane from './VaultPane'
import PaperGraph from './PaperGraph'
import NotesPanel, { ExportActions } from './NotesPanel'
import type { NotesMode } from './NotesPanel'
import type { SelectionAction } from './SelectionTools'
import { annotationMarkdown, newAnnotation } from './annotation'
import { providerMessage } from './research'
import { useReadingAi } from './readingAi'
import { usePdfTranslate } from './usePdfTranslate'
import { summaryMarkdown } from './SummaryCard'
import type { Destination, Evidence, ProviderIssue, ReadingMode, Selection, TextResult, Translation } from './research'
import { api, ApiError, jsonPost, staticDemo } from './types'
import { LocalAiSettings } from './LocalAiSettings'
import type { Anchor, Annotation, AnnotationDraft, HighlightRect, IdeaHighlight, LLMSettings, Paper, PaperItem } from './types'

const icons = { figure: Image, table: Table2, equation: Sigma }
type InspectorTab = 'anchor' | 'gallery' | 'digest' | 'notes'
type GalleryFilter = 'all' | 'figure' | 'table' | 'equation'
type ModalValue = { kind: 'settings' | 'arxiv' | 'library' | 'graph' } | { kind: 'image'; anchor: Anchor }

function Dialog({ title, closeLabel, close, children, wide = false }: { title: string; closeLabel: string; close: () => void; children: ReactNode; wide?: boolean }) {
  const element = useRef<HTMLDialogElement>(null)
  useEffect(() => { element.current?.showModal() }, [])
  return <dialog ref={element} className={wide ? 'dialog wide' : 'dialog'} onCancel={event => { event.preventDefault(); close() }}
    onClick={event => { if (event.target === event.currentTarget) close() }} aria-labelledby="dialog-title">
    <div className="dialog-body">
      <header><h2 id="dialog-title">{title}</h2><button className="icon-button" aria-label={closeLabel} onClick={close}><X size={18} /></button></header>
      {children}
    </div>
  </dialog>
}

const defaultSettings = { base_url: '', api_key: '', model: '' }
const providerPresets = [
  ['providerDeepSeek', 'https://api.deepseek.com/v1', 'deepseek-chat'],
  ['providerQwen', 'https://dashscope.aliyuncs.com/compatible-mode/v1', 'qwen-plus'],
  ['providerSiliconFlow', 'https://api.siliconflow.cn/v1', 'Qwen/Qwen2.5-72B-Instruct'],
  ['providerOpenAI', 'https://api.openai.com/v1', 'gpt-4o-mini'],
] as const

function savedSettings(): LLMSettings {
  try {
    const saved = JSON.parse(localStorage.getItem('paperlens.llm') || '{}')
    return { base_url: typeof saved.base_url === 'string' ? saved.base_url : '',
      api_key: typeof saved.api_key === 'string' ? saved.api_key : '',
      model: typeof saved.model === 'string' ? saved.model : '' }
  } catch {
    return defaultSettings
  }
}

export default function App() {
  const [lang, setLang] = useState<Lang>(() => localStorage.getItem('paperlens.lang') === 'en' ? 'en' : 'zh')
  const copy = useMemo(() => getCopy(lang), [lang])

  const [library, setLibrary] = useState<PaperItem[]>([])
  const [paper, setPaper] = useState<Paper | null>(null)
  const [busy, setBusy] = useState<string>(() => getCopy(localStorage.getItem('paperlens.lang') === 'en' ? 'en' : 'zh').openingLibrary)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [left, setLeft] = useState<'vault' | 'map' | 'outline'>('map')
  const [right, setRight] = useState<InspectorTab>('anchor')
  const [notesMode, setNotesMode] = useState<NotesMode>('cards')
  const [quickDraft, setQuickDraft] = useState<AnnotationDraft | null>(null)
  const [focusedAnnotation, setFocusedAnnotation] = useState<{ id: string } | null>(null)
  const [focusedIdea, setFocusedIdea] = useState<{ index: number; seq: number } | null>(null)
  const [currentPage, setCurrentPage] = useState(1)
  const [exporting, setExporting] = useState(false)
  const [galleryFilter, setGalleryFilter] = useState<GalleryFilter>('all')
  const [mobilePane, setMobilePane] = useState<'navigation' | 'reader' | 'inspector'>('reader')
  const [selected, setSelected] = useState<string[]>([])
  const [sectionId, setSectionId] = useState('')
  const [flash, setFlash] = useState('')
  const [width, setWidth] = useState(26)
  const [leftCollapsed, setLeftCollapsed] = useState(() => localStorage.getItem('paperlens.leftCollapsed') === 'true')
  const [rightCollapsed, setRightCollapsed] = useState(() => localStorage.getItem('paperlens.rightCollapsed') === 'true')
  const [modal, setModal] = useState<ModalValue | null>(null)
  const [mode, setMode] = useState<ReadingMode>('pdf')
  const [splitPanelsOpen, setSplitPanelsOpen] = useState(false)
  const [destination, setDestination] = useState<Destination | null>(null)
  const [bilingual, setBilingual] = useState(false)
  const [translations, setTranslations] = useState<Record<string, string>>({})
  const [translationStatus, setTranslationStatus] = useState('')
  const [explanation, setExplanation] = useState<{ term: string; text: string; page: number } | null>(null)
  const [identifier, setIdentifier] = useState('')
  const [modalError, setModalError] = useState('')
  const [precisionMode, setPrecisionMode] = useState<'local' | 'cloud'>('local')
  const [precisionToken, setPrecisionToken] = useState('')
  const [settings, setSettings] = useState<LLMSettings>(savedSettings)
  const readingAi = useReadingAi(paper, settings, setPaper)
  const openSettingsRef = useRef<() => void>(() => {})
  const splitPdf = usePdfTranslate(paper, mode === 'split', settings, readingAi.available, copy, () => openSettingsRef.current(), setError)
  const [draftSettings, setDraftSettings] = useState<LLMSettings>(settings)
  const [testingSettings, setTestingSettings] = useState(false)
  const [testResult, setTestResult] = useState<{ ok: boolean; message: string } | null>(null)
  const [drafts, setDrafts] = useState<Record<string, string>>({})
  const [saving, setSaving] = useState(false)
  const [draggingPdf, setDraggingPdf] = useState(false)
  const [theme, setTheme] = useState<'light' | 'dark'>(() =>
    localStorage.getItem('paperlens.theme') === 'dark' ? 'dark' : 'light'
  )

  const exportMenu = useRef<HTMLDetailsElement>(null)
  const upload = useRef<HTMLInputElement>(null)
  const folder = useRef<HTMLInputElement>(null)
  const viewport = useRef<HTMLDivElement>(null)
  const workspace = useRef<HTMLDivElement>(null)
  const flashTimer = useRef<number | undefined>(undefined)
  const toastTimer = useRef<number | undefined>(undefined)
  const dragDepth = useRef(0)
  const attemptedTranslation = useRef(new Set<string>())
  const currentPaperId = useRef('')

  useEffect(() => {
    document.documentElement.dataset.theme = theme
    localStorage.setItem('paperlens.theme', theme)
  }, [theme])

  useEffect(() => {
    document.documentElement.lang = lang === 'zh' ? 'zh-CN' : 'en'
    localStorage.setItem('paperlens.lang', lang)
  }, [lang])

  useEffect(() => {
    localStorage.setItem('paperlens.leftCollapsed', String(leftCollapsed))
  }, [leftCollapsed])

  useEffect(() => {
    localStorage.setItem('paperlens.rightCollapsed', String(rightCollapsed))
  }, [rightCollapsed])

  useEffect(() => {
    const onShortcut = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key === '\\') {
        event.preventDefault()
        setLeftCollapsed(value => !value)
      }
    }
    window.addEventListener('keydown', onShortcut)
    return () => window.removeEventListener('keydown', onShortcut)
  }, [])

  useEffect(() => {
    function closeExport(event: PointerEvent) {
      const menu = exportMenu.current
      if (menu?.open && !menu.contains(event.target as Node)) menu.open = false
    }
    document.addEventListener('pointerdown', closeExport)
    return () => document.removeEventListener('pointerdown', closeExport)
  }, [])

  function showNotice(message: string) {
    setNotice(message)
    window.clearTimeout(toastTimer.current)
    toastTimer.current = window.setTimeout(() => setNotice(''), 3200)
  }

  function open(document: Paper) {
    currentPaperId.current = document.paper_id
    readingAi.resetAttempts(document.paper_id)
    attemptedTranslation.current.clear()
    setDestination(null)
    setQuickDraft(null)
    setFocusedAnnotation(null)
    setFocusedIdea(null)
    setNotesMode('cards')
    setCurrentPage(1)
    setMode(document.has_pdf ? 'pdf' : 'reflow')
    setBilingual(false)
    setTranslations(Object.assign({}, ...Object.values(document.translations || {})))
    setTranslationStatus('')
    setExplanation(null)
    setPaper(document)
    setSelected(Object.keys(document.anchors).slice(0, 1))
    setRight('anchor')
    setGalleryFilter('all')
    setMobilePane('reader')
    setSectionId(document.sections[0]?.id || '')
    setFlash('')
    setNotice('')
    localStorage.setItem('paperlens.paper', document.paper_id)
  }

  useEffect(() => {
    async function start() {
      try {
        const items = await api<PaperItem[]>('')
        setLibrary(items)
        const last = localStorage.getItem('paperlens.paper')
        const first = items.find(item => item.paper_id === last) || items[0]
        if (first) open(await api<Paper>('/' + first.paper_id))
      } catch (failure) {
        setError(String((failure as Error).message))
      } finally {
        setBusy('')
      }
    }
    void start()
    return () => {
      window.clearTimeout(flashTimer.current)
      window.clearTimeout(toastTimer.current)
    }
  }, [])

  async function load(id: string) {
    if (!id || id === paper?.paper_id) return
    setBusy(copy.openingPaper)
    setError('')
    try {
      open(await api<Paper>('/' + id))
    } catch (failure) {
      setError((failure as Error).message)
    } finally {
      setBusy('')
    }
  }

  async function uploadPdfFile(file: File) {
    setError('')
    setBusy(copy.parsingPdf)
    const data = new FormData()
    data.append('file', file)
    try {
      const result = await api<Paper>('/upload', { method: 'POST', body: data })
      open(result)
      setLibrary(await api<PaperItem[]>(''))
      showNotice(copy.pdfAdded)
    } catch (failure) {
      setError((failure as Error).message)
    } finally {
      setBusy('')
    }
  }

  async function importFiles(event: ChangeEvent<HTMLInputElement>, mineru: boolean) {
    const files = Array.from(event.target.files || [])
    event.target.value = ''
    if (!files.length) return
    if (!mineru) {
      await uploadPdfFile(files[0])
      return
    }
    setError('')
    setBusy(copy.importingMineru)
    const data = new FormData()
    for (const file of files) data.append('files', file, file.webkitRelativePath || file.name)
    try {
      const result = await api<Paper>('/import/mineru', { method: 'POST', body: data })
      open(result)
      setLibrary(await api<PaperItem[]>(''))
      showNotice(copy.mineruImported)
    } catch (failure) {
      setError((failure as Error).message)
    } finally {
      setBusy('')
    }
  }

  function handleDragEnter(event: DragEvent<HTMLDivElement>) {
    if (staticDemo || !event.dataTransfer.types.includes('Files')) return
    event.preventDefault()
    dragDepth.current += 1
    setDraggingPdf(true)
  }

  function handleDragLeave(event: DragEvent<HTMLDivElement>) {
    if (!event.dataTransfer.types.includes('Files')) return
    event.preventDefault()
    dragDepth.current = Math.max(0, dragDepth.current - 1)
    if (dragDepth.current === 0) setDraggingPdf(false)
  }

  function handleDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault()
    dragDepth.current = 0
    setDraggingPdf(false)
    if (staticDemo) return
    const dropped = Array.from(event.dataTransfer.files || []).find(f => f.name.toLowerCase().endsWith('.pdf'))
    if (dropped) void uploadPdfFile(dropped)
    else setError(copy.dropError)
  }

  function jump(id: string, evidence?: Evidence) {
    if (!paper) return
    const section = paper.sections.find(item => item.id === id)
    if (!section) return
    const targetMode: ReadingMode = evidence ? 'reflow' : mode
    setMobilePane('reader')
    setMode(targetMode)
    setSectionId(id)
    setFlash(id)
    setDestination({ mode: targetMode, id: targetMode === 'reflow' ? evidence?.paragraph_id || id : 'pdf-page-' + section.page })
    window.clearTimeout(flashTimer.current)
    flashTimer.current = window.setTimeout(() => setFlash(''), 1600)
  }

  function switchMode(next: ReadingMode) {
    if (mode === next || !paper) return
    const section = paper.sections.find(item => item.id === sectionId)
    if (next === 'split') setSplitPanelsOpen(false)
    setMode(next)
    if (!section || (viewport.current && viewport.current.scrollTop < 12)) {
      if (viewport.current) viewport.current.scrollTop = 0
      setDestination(null)
    } else {
      setDestination({ mode: next, id: next === 'reflow' ? section.id : 'pdf-page-' + section.page })
    }
  }

  useEffect(() => {
    if (!bilingual || mode !== 'reflow' || !paper?.paper_id || !sectionId) return
    const id = paper.paper_id
    const section = paper.sections.find(item => item.id === sectionId)
    if (!section?.paragraphs.length || section.paragraphs.every(p => !p.text.trim() || translations[p.id])) {
      setTranslationStatus('')
      return
    }
    if (staticDemo) {
      setTranslationStatus(copy.translationUnavailable)
      return
    }
    const key = id + '/' + sectionId
    if (attemptedTranslation.current.has(key)) return
    attemptedTranslation.current.add(key)
    let showStatus = true
    setTranslationStatus(copy.translationWorking)
    void api<Translation>('/' + id + '/translate', jsonPost({ section_id: sectionId, settings, lang }))
      .then(response => {
        if (currentPaperId.current !== id) return
        if (Object.keys(response.paragraphs).length) setTranslations(existing => ({ ...existing, ...response.paragraphs }))
        if (showStatus) setTranslationStatus(response.error ? providerMessage(copy, response) :
          response.missing ? copy.partialTranslation : response.available ? '' : copy.translationUnavailable)
      })
      .catch(() => { if (showStatus) setTranslationStatus(copy.translationUnavailable) })
    return () => { showStatus = false }
  }, [bilingual, mode, paper?.paper_id, sectionId, settings, lang, translations, copy])

  const showAnchor = useCallback((ids: string[], navigate = false) => {
    setSelected(ids)
    setRight('anchor')
    if (navigate) setMobilePane('inspector')
  }, [])

  async function saveNotes(current: Paper, notes: string) {
    setSaving(true)
    setError('')
    try {
      await api('/' + current.paper_id + '/notes', jsonPost({ notes }))
      setPaper(existing => existing?.paper_id === current.paper_id ? { ...existing, notes } : existing)
      showNotice(copy.notesSaved)
      return true
    } catch (failure) {
      setError((failure as Error).message)
      return false
    } finally {
      setSaving(false)
    }
  }

  async function download(format: 'pdf' | 'markdown' = 'markdown') {
    if (!paper || (format === 'pdf' && pdfDisabled)) return
    if (exportMenu.current) exportMenu.current.open = false
    const notes = drafts[paper.paper_id] ?? paper.notes
    if (notes !== paper.notes && !await saveNotes(paper, notes)) return
    const link = document.createElement('a')
    if (format === 'pdf') {
      setExporting(true)
      try {
        const response = await fetch('/api/papers/' + paper.paper_id + '/export/pdf')
        if (!response.ok) throw new Error()
        const encoded = response.headers.get('Content-Disposition')?.match(/filename\*=UTF-8''([^;]+)/i)?.[1]
        const file = await response.blob()
        link.href = URL.createObjectURL(file)
        link.download = encoded ? decodeURIComponent(encoded) : 'Bifolio_annotated.pdf'
        link.click()
        window.setTimeout(() => URL.revokeObjectURL(link.href), 1000)
      } catch {
        setError(copy.exportPdfFailed)
      } finally {
        setExporting(false)
      }
      return
    }
    if (staticDemo) {
      const takeaways = paper.sections.find(section => /^(abstract|摘要)$/i.test(section.title))?.paragraphs
        .slice(0, 3).map(p => '- ' + p.text).join('\n') || ''
      const references = Object.values(paper.anchors).map(anchor => {
        const name = anchor.image_url ? '[' + anchor.label + '](' + new URL(anchor.image_url, location.href).href + ')' : anchor.label
        return '- ' + name + ' · ' + formatPage(anchor.page) + ' — ' + anchor.caption.replaceAll('\n', ' ')
      }).join('\n')
      const tree = paper.mindmap_markdown.split('\n').slice(1)
        .map(line => line.replace(/^(#+)/, '#$1').replace(/\s*\[sec:sec_\d+\]/g, '')).join('\n')
      link.href = URL.createObjectURL(new Blob(['# ' + paper.title + '\n\n' + summaryMarkdown(paper.ai_summary, copy) + '## ' + copy.logicMap + '\n' + tree
        + '\n\n## ' + copy.digestSummary + '\n' + takeaways + '\n\n## ' + copy.anchor + '\n' + references
        + '\n\n## ' + copy.notes + '\n' + notes + annotationMarkdown(paper.annotations || [], copy, formatPage)], { type: 'text/markdown;charset=utf-8' }))
      link.download = paper.title.replace(/[<>:"/\\|?*]/g, '').trim().slice(0, 100) + '.md'
      link.click()
      window.setTimeout(() => URL.revokeObjectURL(link.href), 1000)
    } else {
      link.href = '/api/papers/' + paper.paper_id + '/export?origin=' + encodeURIComponent(window.location.origin)
      link.download = ''
      link.click()
    }
  }

  async function runRegenerate(payload: LLMSettings) {
    if (!paper) return
    setBusy(copy.generatingMap)
    setError('')
    try {
      const result = await api<Paper>('/' + paper.paper_id + '/mindmap', jsonPost(payload))
      const { mindmap_markdown, mindmap_source, mindmap_zh, mindmap_zh_complete } = result
      readingAi.resetAttempts(result.paper_id)
      setPaper(existing => existing?.paper_id === result.paper_id
        ? { ...existing, mindmap_markdown, mindmap_source, mindmap_zh, mindmap_zh_complete } : existing)
      setLeft('map')
      showNotice(result.mindmap_source === 'llm' ? copy.aiMapUpdated : copy.offlineMapUpdated)
      setModal(null)
    } catch (failure) {
      setError((failure as Error).message)
    } finally {
      setBusy('')
    }
  }

  function changeSettings(update: Partial<LLMSettings>) {
    setDraftSettings(current => ({ ...current, ...update }))
    setTestResult(null)
  }

  function openSettings() {
    setModalError('')
    setTestResult(null)
    setDraftSettings(settings)
    setModal({ kind: 'settings' })
  }
  openSettingsRef.current = openSettings

  function persistSettings(selected: LLMSettings = draftSettings) {
    const next = { base_url: selected.base_url.trim(), api_key: selected.api_key.trim(), model: selected.model.trim() }
    localStorage.setItem('paperlens.llm', JSON.stringify(next))
    attemptedTranslation.current.clear()
    readingAi.resetAttempts()
    setSettings(next)
    setTranslationStatus('')
    setModal(null)
    showNotice(copy.settingsSaved)
  }

  async function testConnection() {
    setTestingSettings(true)
    setTestResult(null)
    try {
      const result = await api<ProviderIssue & { ok: boolean; model?: string; latency_ms?: number }>('/llm/test', jsonPost(draftSettings))
      setTestResult({ ok: result.ok, message: result.ok ? copy.connectionOkay + ' · ' + result.model
        + ' · ' + result.latency_ms + ' ms' : providerMessage(copy, result) })
    } catch {
      setTestResult({ ok: false, message: copy.providerConnection })
    } finally {
      setTestingSettings(false)
    }
  }

  async function regenerate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    await runRegenerate(draftSettings)
  }

  async function startArxiv(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(copy.arxivImporting)
    setModalError('')
    try {
      open(await api<Paper>('/import/arxiv', jsonPost({ identifier })))
      setLibrary(await api<PaperItem[]>(''))
      setModal(null)
      showNotice(copy.arxivImported)
    } catch (failure) {
      setModalError(failure instanceof ApiError && failure.status === 422 ? copy.arxivInvalid : copy.arxivFailed)
    } finally {
      setBusy('')
    }
  }

  async function upgradePrecision() {
    if (!paper || !paper.has_pdf || staticDemo) return
    setBusy(copy.precisionBusy)
    setModalError('')
    try {
      const result = await api<Paper>('/' + paper.paper_id + '/precision', jsonPost({ mode: precisionMode, token: precisionToken }))
      open(result)
      setLibrary(await api<PaperItem[]>(''))
      setModal(null)
      showNotice(copy.precisionDone)
    } catch {
      setModalError(copy.precisionFailed)
    } finally {
      setBusy('')
    }
  }

  const openAnnotation = useCallback((id: string) => {
    setFocusedIdea(null)
    setFocusedAnnotation({ id })
    setNotesMode('cards')
    setRight('notes')
    setRightCollapsed(false)
    setSplitPanelsOpen(true)
    setMobilePane('inspector')
  }, [])

  const openIdea = useCallback((index: number) => {
    setFocusedAnnotation(null)
    setFocusedIdea({ index, seq: Date.now() })
    setNotesMode('cards')
    setRight('notes')
    setRightCollapsed(false)
    setSplitPanelsOpen(true)
    setMobilePane('inspector')
  }, [])

  const annotatePage = useCallback((page: number) => {
    setQuickDraft(newAnnotation(page))
    setNotesMode('cards')
    setRight('notes')
    setRightCollapsed(false)
    setSplitPanelsOpen(true)
    setMobilePane('inspector')
  }, [])

  async function saveAnnotation(draft: AnnotationDraft, id?: string) {
    if (!paper) return
    const { quote, translation, comment, tag, color } = draft
    const path = '/' + paper.paper_id + '/annotations' + (id ? '/' + id : '')
    let result: Annotation
    try {
      result = await api<Annotation>(path, id ? { ...jsonPost({ quote, translation, comment, tag, color }), method: 'PATCH' } : jsonPost(draft))
    } catch {
      throw new Error(copy.annotationFailed)
    }
    if (currentPaperId.current !== paper.paper_id) return
    setPaper(existing => {
      if (!existing || existing.paper_id !== paper.paper_id) return existing
      const annotations = existing.annotations || []
      return { ...existing, annotations: id ? annotations.map(item => item.id === id ? result : item) : [...annotations, result] }
    })
    openAnnotation(result.id)
    showNotice(copy.annotationSaved)
  }

  async function translateDraft(quote: string, context = '') {
    if (!paper || staticDemo) throw new Error(copy.annotationDemoTranslation)
    if (!quote.trim()) throw new Error(copy.annotationQuoteRequired)
    if (quote.length > 4000) throw new Error(copy.annotationQuoteTooLong)
    let response: TextResult
    try {
      response = await api<TextResult>('/' + paper.paper_id + '/translate',
        jsonPost({ text: quote, context, target: 'zh', settings, lang }))
    } catch {
      throw new Error(copy.translationUnavailable)
    }
    if (!response.available || !response.text?.trim() || response.text.length > 4000) throw new Error(providerMessage(copy, response))
    return response.text.trim()
  }

  async function translateCard(id: string) {
    if (!paper || staticDemo) throw new Error(copy.annotationDemoTranslation)
    let result: Annotation
    try {
      result = await api<Annotation>('/' + paper.paper_id + '/annotations/' + id + '/translate', jsonPost({ settings, lang }))
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 409) throw new Error(copy.annotationChanged)
      if (failure instanceof ApiError && failure.status === 422) throw new Error(copy.annotationApiKey)
      if (failure instanceof ApiError) throw new Error(providerMessage(copy, { reason: failure.reason, error: failure.message }))
      throw new Error(copy.translationUnavailable)
    }
    if (currentPaperId.current !== paper.paper_id) return
    setPaper(existing => existing?.paper_id === paper.paper_id ? { ...existing,
      annotations: existing.annotations?.map(item => item.id === id ? result : item) } : existing)
    showNotice(copy.annotationTranslationSaved)
  }

  async function deleteCard(id: string) {
    if (!paper) return
    try {
      await api('/' + paper.paper_id + '/annotations/' + id, { method: 'DELETE' })
    } catch {
      throw new Error(copy.annotationFailed)
    }
    if (currentPaperId.current !== paper.paper_id) return
    setPaper(existing => existing?.paper_id === paper.paper_id ? { ...existing,
      annotations: existing.annotations?.filter(item => item.id !== id) } : existing)
    setFocusedAnnotation(current => current?.id === id ? null : current)
    showNotice(copy.annotationDeleted)
  }

  function jumpAnnotation(item: Annotation) {
    if (!paper) return
    const matches = paper.sections.flatMap(section => section.paragraphs.filter(p => p.page === item.page)
      .map(paragraph => ({ paragraph, section })))
    const normalize = (text: string) => text.toLowerCase().replace(/\s+/g, ' ').trim()
    const quote = normalize(item.quote)
    const destination = matches.find(({ paragraph }) => paragraph.id === item.paragraph_id && (!quote || normalize(paragraph.text).includes(quote)))
      || (quote && matches.find(({ paragraph }) => normalize(paragraph.text).includes(quote))) || matches[0]
    if (mode === 'reflow' && destination && item.kind !== 'area') {
      jump(destination.section.id, { section_id: destination.section.id,
        paragraph_id: destination.paragraph.id, page: item.page, text: destination.paragraph.text })
    } else if (paper.has_pdf) {
      const pdfMode: ReadingMode = mode === 'split' ? 'split' : 'pdf'
      setMode(pdfMode)
      setMobilePane('reader')
      setCurrentPage(item.page)
      setDestination({ mode: pdfMode, id: 'pdf-page-' + item.page })
    } else {
      showNotice(copy.noTextOnPage)
    }
  }

  async function selectionAction(action: SelectionAction, selection: Selection) {
    if (!paper) return null
    if (staticDemo) return copy.selectionUnavailable
    try {
      const response = await api<TextResult>('/' + paper.paper_id + '/' + action,
        jsonPost({ text: selection.text, context: selection.context, settings, lang }))
      if (currentPaperId.current !== paper.paper_id) return null
      if (!response.available || !response.text) return providerMessage(copy, response)
      setExplanation({ term: selection.text, text: response.text, page: selection.page })
      setRight('digest')
      setMobilePane('inspector')
      return null
    } catch {
      return copy.researchError
    }
  }

  const orderedIdeas = useMemo(() => {
    const items = (paper?.ai_summary?.idea_highlights || []).filter(item => item.rects?.length)
    return [...items].sort((a, b) => (a.page - b.page) || ((a.rects[0]?.y ?? 0) - (b.rects[0]?.y ?? 0)))
  }, [paper?.ai_summary?.idea_highlights])

  function jumpIdea(index: number) {
    const idea = orderedIdeas[index]
    if (!paper || !idea) return
    setFocusedAnnotation(null)
    setFocusedIdea({ index, seq: Date.now() })
    if (paper.has_pdf) {
      const pdfMode: ReadingMode = mode === 'split' ? 'split' : 'pdf'
      setMode(pdfMode)
      setMobilePane('reader')
      setCurrentPage(idea.page)
      setDestination({ mode: pdfMode, id: 'pdf-idea-' + index })
    } else {
      showNotice(copy.noTextOnPage)
    }
  }

  async function translateIdea(index: number) {
    const idea = orderedIdeas[index]
    if (!idea || !paper) return
    const translatedText = await translateDraft(idea.quote)
    if (currentPaperId.current !== paper.paper_id) return
    setPaper(existing => {
      if (!existing || existing.paper_id !== paper.paper_id || !existing.ai_summary?.idea_highlights) return existing
      const nextIdeas = existing.ai_summary.idea_highlights.map(item =>
        item.page === idea.page && item.quote === idea.quote ? { ...item, translation: translatedText } : item
      )
      return { ...existing, ai_summary: { ...existing.ai_summary, idea_highlights: nextIdeas } }
    })
    showNotice(copy.annotationTranslationSaved)
  }

  async function saveIdeaAsAnnotation(idea: IdeaHighlight) {
    await saveAnnotation(newAnnotation(idea.page, {
      quote: idea.quote,
      translation: idea.translation || '',
      comment: idea.reason ? `${copy.aiIdeaReason}：${idea.reason}` : '',
      tag: 'key',
      color: 'emerald',
      rects: idea.rects,
      kind: 'text',
    }))
  }

  const anchor = paper?.anchors[selected[0]]
  const stats = paper?.stats
  const draft = paper ? drafts[paper.paper_id] ?? paper.notes : ''
  const dirty = !!(paper && draft !== paper.notes)
  const pdfDisabled = staticDemo ? copy.demoPdfExport : !paper?.has_pdf ? copy.noOriginalForExport : ''

  const anchorEntries = useMemo(() => Object.entries(paper?.anchors || {}), [paper?.anchors])
  const filteredGallery = useMemo(
    () => galleryFilter === 'all' ? anchorEntries : anchorEntries.filter(([, item]) => item.type === galleryFilter),
    [anchorEntries, galleryFilter],
  )

  const formatPage = (n: number) => lang === 'zh' ? `${copy.pagePrefix} ${n} ${copy.pageSuffix}` : `${copy.pagePrefix}${n}`

  const navigateContext = (target: Anchor) => {
    if (!paper) return
    if (paper.has_pdf) {
      setMode('pdf')
      setMobilePane('reader')
      setDestination({ mode: 'pdf', id: 'pdf-page-' + target.page })
    }
    else {
      const samePage = paper.sections.find(section => section.page === target.page || section.paragraphs.some(p => p.page === target.page))
      if (samePage) jump(samePage.id)
      else showNotice(copy.noTextOnPage)
    }
  }

  async function copyCaption(target: Anchor) {
    try {
      await navigator.clipboard.writeText(`${target.label}: ${target.caption}`)
      showNotice(copy.captionCopied)
    } catch {
      showNotice(copy.clipboardFailed)
    }
  }

  return <div className="app-shell"
    onDragEnter={handleDragEnter}
    onDragOver={event => { if (event.dataTransfer.types.includes('Files')) event.preventDefault() }}
    onDragLeave={handleDragLeave}
    onDrop={handleDrop}>

    <div className="ambient-backdrop" aria-hidden="true" />

    {draggingPdf && <div className="drop-overlay" aria-live="polite">
      <div className="drop-card">
        <Upload size={34} />
        <h2>{copy.dropTitle}</h2>
        <p>{copy.dropDesc}</p>
      </div>
    </div>}

    <header className="topbar obsidian-titlebar">
      <div className="wordmark"><span className="logo"><ScanLine size={16} strokeWidth={2.2} /></span><span>Bifolio</span></div>
      <div className="library-select">
        <BookOpen size={14} />
        <select aria-label={copy.paperLibrary} value={paper?.paper_id || ''} disabled={!!busy || !library.length}
          onChange={event => void load(event.target.value)}>
          {!paper && <option value="">{copy.paperLibrary}</option>}
          {library.map(item => <option key={item.paper_id} value={item.paper_id}>{item.title}</option>)}
        </select>
        <ChevronDown size={13} className="select-chevron" />
      </div>
      {!staticDemo && <>
        <input hidden ref={upload} accept=".pdf,application/pdf" type="file" onChange={event => void importFiles(event, false)} />
        <input hidden ref={folder} type="file" {...{ webkitdirectory: '' }} multiple onChange={event => void importFiles(event, true)} />
      </>}
      <div className="top-spacer" />
      {paper && <details className="top-export-menu" ref={exportMenu} onKeyDown={event => {
        if (event.key === 'Escape' && exportMenu.current) {
          exportMenu.current.open = false
          exportMenu.current.querySelector('summary')?.focus()
        }
      }}>
        <summary className="button top-export" aria-label={copy.exportMenu}><Download size={13} /><span>{copy.exportMenu}</span><ChevronDown size={12} /></summary>
        <ExportActions copy={copy} busy={saving || exporting} pdfDisabled={pdfDisabled} compact download={format => void download(format)} />
      </details>}
      {paper && mode !== 'split' && <button type="button" className={'icon-button' + (rightCollapsed ? ' active' : '')}
        title={rightCollapsed ? copy.expandInspector : copy.collapseInspector}
        aria-label={rightCollapsed ? copy.expandInspector : copy.collapseInspector}
        aria-pressed={rightCollapsed} onClick={() => setRightCollapsed(v => !v)}>
        {rightCollapsed ? <PanelRightOpen size={16} /> : <PanelRightClose size={16} />}
      </button>}
    </header>

    {staticDemo && <div className="demo-banner">{copy.quietDemo}</div>}
    {error && <div className="banner error" role="alert"><span>{error}</span><button aria-label={copy.dismiss} onClick={() => setError('')}><X size={15} /></button></div>}
    {busy && <div className="banner" role="status"><span className="spinner" />{busy}</div>}

    {paper ? <>
      <nav className="mobile-nav" aria-label="Workspace panes">
        <button className={mobilePane === 'navigation' ? 'active' : ''} onClick={() => setMobilePane('navigation')}><GitFork size={15} />{copy.navigation}</button>
        <button className={mobilePane === 'reader' ? 'active' : ''} onClick={() => setMobilePane('reader')}><BookOpen size={15} />{copy.reader}</button>
        <button className={mobilePane === 'inspector' ? 'active' : ''} onClick={() => setMobilePane('inspector')}><Images size={15} />{copy.inspector}</button>
      </nav>
      <div className="workbench-body">
      <nav className="activity-rail" aria-label="Workspace actions">
        <div className="rail-group">
          <button type="button" className={'rail-btn' + (!leftCollapsed && left === 'vault' && mode !== 'split' ? ' active' : '')}
            title={copy.vaultTab} aria-label={copy.vaultTab}
            onClick={() => {
              if (mode === 'split') setMode('pdf')
              if (!leftCollapsed && left === 'vault') setLeftCollapsed(true)
              else { setLeft('vault'); setLeftCollapsed(false) }
            }}><Folder size={17} /></button>
          <button type="button" className={'rail-btn' + (!leftCollapsed && left === 'map' && mode !== 'split' ? ' active' : '')}
            title={copy.logicMap} aria-label={copy.logicMap}
            onClick={() => {
              if (mode === 'split') setMode('pdf')
              if (!leftCollapsed && left === 'map') setLeftCollapsed(true)
              else { setLeft('map'); setLeftCollapsed(false) }
            }}><GitFork size={17} /></button>
          <button type="button" className={'rail-btn' + (!leftCollapsed && left === 'outline' && mode !== 'split' ? ' active' : '')}
            title={copy.outline} aria-label={copy.outline}
            onClick={() => {
              if (mode === 'split') setMode('pdf')
              if (!leftCollapsed && left === 'outline') setLeftCollapsed(true)
              else { setLeft('outline'); setLeftCollapsed(false) }
            }}><List size={17} /></button>
        </div>
        <span className="rail-divider" />
        {!staticDemo && <div className="rail-group">
          <button type="button" className="rail-btn" title={copy.graphView} aria-label={copy.graphView} disabled={!!busy}
            onClick={() => setModal({ kind: 'graph' })}><Network size={17} /></button>
          <button type="button" className="rail-btn" title={copy.libraryHub} aria-label={copy.libraryHub} disabled={!!busy}
            onClick={() => setModal({ kind: 'library' })}><Library size={17} /></button>
        </div>}
        {!staticDemo && <>
          <span className="rail-divider" />
          <div className="rail-group">
            <button type="button" className="rail-btn" title={copy.uploadPdf} aria-label={copy.uploadPdf} disabled={!!busy}
              onClick={() => upload.current?.click()}><Upload size={17} /></button>
            <button type="button" className="rail-btn" title={copy.arxivTitle} aria-label={copy.arxivTitle} disabled={!!busy}
              onClick={() => { setModalError(''); setModal({ kind: 'arxiv' }) }}><Globe size={17} /></button>
            <button type="button" className="rail-btn" title={copy.importMineru} aria-label={copy.importMineru} disabled={!!busy}
              onClick={() => folder.current?.click()}><FolderInput size={17} /></button>
          </div>
        </>}
        <div className="rail-group rail-bottom">
          <button type="button" className="rail-btn" title={copy.toggleLang} aria-label={copy.toggleLang}
            onClick={() => setLang(current => current === 'zh' ? 'en' : 'zh')}><Languages size={17} /></button>
          <button type="button" className="rail-btn" title={theme === 'dark' ? copy.toggleThemeLight : copy.toggleThemeDark}
            aria-label="Toggle theme" onClick={() => setTheme(current => current === 'dark' ? 'light' : 'dark')}>
            {theme === 'dark' ? <Sun size={17} /> : <Moon size={17} />}
          </button>
          {!staticDemo && <button type="button" className="rail-btn" title={copy.settingsTitle} aria-label={copy.settingsTitle}
            onClick={openSettings}><Settings size={17} /></button>}
        </div>
      </nav>
      <div className={'workspace show-' + mobilePane + (mode === 'split'
        ? (splitPanelsOpen ? ' split-right-only' : ' split-focus')
        : (leftCollapsed ? ' left-collapsed' : '') + (rightCollapsed ? ' right-collapsed' : ''))}
        ref={workspace} style={mode === 'split' ? undefined : {
          gridTemplateColumns: leftCollapsed
            ? (rightCollapsed ? 'minmax(0, 1fr)' : 'minmax(0, 1fr) 28%')
            : (rightCollapsed ? width + '% 4px minmax(0, 1fr)' : width + '% 4px minmax(0, 1fr) 28%'),
        }}>
        <aside className="pane navigation" aria-label={copy.navigation}>
          <div className="pane-bar">
            <div className="segmented" role="tablist" aria-label={copy.navigation}>
              <button className={left === 'vault' ? 'active' : ''} aria-pressed={left === 'vault'} onClick={() => setLeft('vault')}><Folder size={13} />{copy.vaultTab}</button>
              <button className={left === 'map' ? 'active' : ''} aria-pressed={left === 'map'} onClick={() => setLeft('map')}><GitFork size={13} />{copy.logicMap}</button>
              <button className={left === 'outline' ? 'active' : ''} aria-pressed={left === 'outline'} onClick={() => setLeft('outline')}><List size={14} />{copy.outline}</button>
            </div>
            <div className="nav-bar-actions">
              {!staticDemo && <button className="icon-button mini-icon" title={copy.refreshMap} aria-label={copy.refreshMap} disabled={!!busy}
                onClick={() => void runRegenerate(settings)}>
                <RefreshCw size={13} />
              </button>}
              <button className="icon-button mini-icon" title={copy.collapseNav + ' (Ctrl+\\)'} aria-label={copy.collapseNav}
                onClick={() => setLeftCollapsed(true)}>
                <PanelLeftClose size={14} />
              </button>
            </div>
          </div>
          {left === 'vault' ? <VaultPane
            copy={copy}
            library={library}
            currentPaperId={paper.paper_id}
            onSelectPaper={id => void load(id)}
            onOpenGraph={() => setModal({ kind: 'graph' })}
            onRefreshLibrary={async () => {
              const items = await api<PaperItem[]>('')
              setLibrary(items)
            }}
          /> : left === 'map' ? <Mindmap paper={paper} jump={jump} theme={theme} copy={copy} /> : <nav className="outline" aria-label={copy.outline}>
            {paper.sections.map(section => <button key={section.id} className={sectionId === section.id ? 'current' : ''}
              onClick={() => jump(section.id)}><span>{section.title}</span><small>{formatPage(section.page)}</small></button>)}
          </nav>}
          <div className="pane-footer" role="status"
            title={readingAi.mapJob?.issue ? providerMessage(copy, readingAi.mapJob.issue) : undefined}>
            <span className="status-dot" />
            {readingAi.mapJob?.pending ? copy.mapTranslating
              : Object.keys(paper.mindmap_zh || {}).length ? copy.bilingualMap
              : readingAi.mapJob?.issue ? copy.mapTranslationUnavailable
              : paper.mindmap_source === 'offline' ? copy.offlineMapHint : copy.aiMapHint}
          </div>
        </aside>

        <div className="resize-handle" role="separator" aria-label="Resize navigation" aria-orientation="vertical"
          aria-valuemin={20} aria-valuemax={40} aria-valuenow={Math.round(width)} tabIndex={0}
          onKeyDown={event => {
            if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return
            event.preventDefault()
            setWidth(value => Math.min(40, Math.max(20, value + (event.key === 'ArrowLeft' ? -1 : 1))))
          }}
          onPointerDown={event => event.currentTarget.setPointerCapture(event.pointerId)}
          onPointerMove={event => {
            if (!event.currentTarget.hasPointerCapture(event.pointerId)) return
            const rect = workspace.current?.getBoundingClientRect()
            if (rect) setWidth(Math.min(40, Math.max(20, (event.clientX - rect.left) / rect.width * 100)))
          }} />

        <Reader key={paper.paper_id} paper={paper} viewport={viewport} sectionId={sectionId} flash={flash}
          mode={mode} changeMode={switchMode} destination={destination} bilingual={bilingual}
          summary={{
            data: paper.ai_summary, pending: !!readingAi.summaryJob?.pending,
            issue: readingAi.summaryJob?.issue && readingAi.summaryJob.issue.reason !== 'missing_api_key'
              ? providerMessage(copy, readingAi.summaryJob.issue) : undefined,
            needsSettings: !readingAi.available, staticMode: staticDemo,
            regenerate: () => void readingAi.summarize(paper, true), configure: openSettings,
            openWalkthrough: () => {
              setRightCollapsed(false)
              setRight('notes')
              setNotesMode('walkthrough')
              setMobilePane('inspector')
              if (!paper.ai_summary?.reviewer_walkthrough && !staticDemo) {
                void readingAi.generateWalkthrough(paper, false)
              }
            },
          }}
          toggleBilingual={() => {
            if (!bilingual) attemptedTranslation.current.clear()
            setTranslationStatus('')
            setBilingual(!bilingual)
          }} translated={translations} translationStatus={translationStatus} selectionAction={selectionAction}
          saveAnnotation={saveAnnotation} translateAnnotation={translateDraft} openAnnotation={openAnnotation}
          activeAnnotation={focusedAnnotation?.id || ''} orderedIdeas={orderedIdeas} openIdea={openIdea}
          activeIdea={focusedIdea?.index ?? null} splitPdf={splitPdf} splitPanelsOpen={splitPanelsOpen}
          toggleSplitPanels={() => setSplitPanelsOpen(value => !value)}
          leftCollapsed={leftCollapsed} toggleLeftCollapsed={() => setLeftCollapsed(value => !value)}
          saveArea={(page, rect: HighlightRect) => {
            void saveAnnotation(newAnnotation(page, { kind: 'area', rects: [rect] })).catch(() => setError(copy.annotationFailed))
          }} annotatePage={annotatePage} pageChange={setCurrentPage} activeAnchors={selected} copy={copy} lang={lang} changeSection={setSectionId} select={showAnchor} />

        <aside className="pane inspector" aria-label={copy.inspector}>
          <div className="pane-bar">
            <div className="segmented" role="tablist" aria-label={copy.inspector}>
              {([{ id: 'anchor', label: copy.anchor, icon: Image }, { id: 'gallery', label: copy.gallery, icon: Images },
                { id: 'digest', label: copy.digestTab, icon: Sparkles },
                { id: 'notes', label: dirty ? `${copy.notes} •` : copy.notes, icon: NotebookPen }] as const).map(tab => <button key={tab.id}
                  className={right === tab.id ? 'active' : ''} aria-pressed={right === tab.id} onClick={() => setRight(tab.id)}>
                  <tab.icon size={13} /><span className="inspector-tab-label">{tab.label}
                    {tab.id === 'gallery' && <span className="inspector-tab-count"> ({anchorEntries.length})</span>}
                  </span></button>)}
            </div>
          </div>

          <div className="inspector-content">
            {right === 'anchor' && (anchor ? <div className="anchor-view">
              {selected.length > 1 && <div className="anchor-options">{selected.map(id =>
                <button key={id} className={'button small ' + (id === selected[0] ? 'selected' : '')}
                  onClick={() => setSelected([id, ...selected.filter(item => item !== id)])}>{paper.anchors[id].label}</button>)}</div>}
              <div className="anchor-meta"><span className={'anchor-tag ' + anchor.type}><AnchorIcon anchor={anchor} />{anchor.label}</span><span>{formatPage(anchor.page)}</span></div>
              <button className="crop-preview" onClick={() => setModal({ kind: 'image', anchor })} aria-label={copy.zoom + ' ' + anchor.label}>
                <img src={anchor.image_url} alt={anchor.label + '. ' + anchor.caption} />
                <span className="zoom-badge"><Maximize2 size={12} />{copy.zoom}</span>
              </button>
              <p className="anchor-caption">{anchor.caption}</p>
              <div className="anchor-action-row">
                <button className="button context-button" onClick={() => navigateContext(anchor)}>
                  <FileText size={15} />{paper.has_pdf ? copy.viewOriginalPage : copy.findPageContext}<ChevronRight size={15} />
                </button>
                <button className="icon-button" title={copy.copyCaption} aria-label={copy.copyCaption} onClick={() => void copyCaption(anchor)}>
                  <Copy size={15} />
                </button>
              </div>
              <div className="inspector-tip"><CircleHelp size={15} /><p>{copy.inspectorTip}</p></div>
            </div> : <div className="empty-inspector"><Image size={26} /><p>{copy.emptyAnchor}</p></div>)}

            {right === 'gallery' && <div className="gallery-wrap">
              <div className="gallery-filters" role="group" aria-label={copy.gallery}>
                {([
                  ['all', `${copy.all} (${anchorEntries.length})`],
                  ['figure', `${copy.figs} (${stats?.figures || 0})`],
                  ['table', `${copy.tables} (${stats?.tables || 0})`],
                  ['equation', `${copy.eqs} (${stats?.equations || 0})`],
                ] as const).map(([key, label]) => (
                  <button key={key} type="button" className={'filter-pill ' + (galleryFilter === key ? 'active' : '')}
                    onClick={() => setGalleryFilter(key)}>{label}</button>
                ))}
              </div>
              <div className="gallery">
                {filteredGallery.map(([id, item]) => <button className={'gallery-item ' + (selected[0] === id ? 'active' : '')} key={id} onClick={() => showAnchor([id])}>
                  {item.image_url ? <img src={item.image_url} alt="" loading="lazy" /> : <Sigma size={22} />}
                  <span><strong>{item.label}</strong><small>{formatPage(item.page)}</small></span><ChevronRight size={15} />
                </button>)}
                {!filteredGallery.length && <p className="empty-inspector">{copy.emptyFilter}</p>}
              </div>
            </div>}

            {right === 'digest' && <ResearchPanel key={paper.paper_id} paper={paper} settings={settings} lang={lang} copy={copy}
              jump={item => jump(item.section_id, item)} explanation={explanation} clearExplanation={() => setExplanation(null)} />}
            {right === 'notes' && <NotesPanel key={paper.paper_id} copy={copy} annotations={paper.annotations || []}
              ideas={orderedIdeas} pageCount={paper.page_count} currentPage={currentPage} pageLabel={formatPage}
              focus={focusedAnnotation} focusIdea={focusedIdea}
              mode={notesMode} setMode={setNotesMode} quickDraft={quickDraft} closeDraft={() => setQuickDraft(null)}
              saveAnnotation={saveAnnotation} translateDraft={translateDraft} translateCard={translateCard}
              translateIdea={translateIdea} saveIdeaAsAnnotation={saveIdeaAsAnnotation} deleteCard={deleteCard}
              jump={jumpAnnotation} jumpIdea={jumpIdea} notes={draft} setNotes={notes => setDrafts(existing => ({ ...existing, [paper.paper_id]: notes }))}
              saveNotes={() => void saveNotes(paper, draft)} dirty={dirty} saving={saving || exporting}
              pdfDisabled={pdfDisabled} download={format => void download(format)}
              walkthrough={paper.ai_summary?.reviewer_walkthrough || ''}
              walkthroughPending={!!readingAi.walkthroughJob?.pending}
              walkthroughIssue={readingAi.walkthroughJob?.issue && readingAi.walkthroughJob.issue.reason !== 'missing_api_key'
                ? providerMessage(copy, readingAi.walkthroughJob.issue) : ''}
              generateWalkthrough={staticDemo ? undefined : force => void readingAi.generateWalkthrough(paper, force)}
              appendWalkthroughToNotes={() => {
                const content = paper.ai_summary?.reviewer_walkthrough?.trim()
                if (!content) return
                const next = draft.trim() ? draft.trimEnd() + '\n\n---\n\n' + content : content
                setDrafts(existing => ({ ...existing, [paper.paper_id]: next }))
                void saveNotes(paper, next)
                setNotesMode('free')
                showNotice(copy.walkthroughAppended)
              }} />}
          </div>
          <div className="pane-footer coverage">
            <span className="status-dot" />{stats!.figures} {copy.figs} · {stats!.tables} {copy.tables} · {stats!.equations} {copy.eqs}
            <span className="coverage-rate">{stats!.total_mentions ? stats!.link_coverage_pct + copy.linkedSuffix : copy.noRefs}</span>
          </div>
        </aside>
      </div>
      </div>
    </> : !busy && <main className="welcome"><BookOpen size={34} /><h1>{copy.welcomeTitle}</h1><p>{copy.welcomeDesc}</p>
      <button className="button primary" onClick={() => upload.current?.click()}><Upload size={16} />{copy.uploadPdf}</button></main>}

    {notice && <div className="toast" role="status"><Check size={15} />{notice}<button aria-label={copy.dismiss} onClick={() => setNotice('')}><X size={14} /></button></div>}

    {modal?.kind === 'settings' && <Dialog closeLabel={copy.close} title={copy.settingsTitle} close={() => setModal(null)}>
      <form className="settings-form" onSubmit={event => void regenerate(event)}>
        <p>{copy.settingsDesc}</p>
        <div className="provider-presets" role="group" aria-label={copy.presetProviders}>
          {providerPresets.map(([label, base_url, model]) => <button className="filter-pill" type="button" key={label}
            disabled={testingSettings} onClick={() => {
              const current = draftSettings.base_url.trim().replace(/\/chat\/completions\/?$/, '').replace(/\/$/, '')
              setDraftSettings({ base_url, model, api_key: current === base_url ? draftSettings.api_key : '' })
              setTestResult(null)
            }}>{copy[label]}</button>)}
        </div>
        <label>{copy.baseUrl}<input type="url" placeholder="https://api.deepseek.com/v1" value={draftSettings.base_url}
          onChange={event => changeSettings({ base_url: event.target.value })} /></label>
        <label>{copy.apiKey}<input type="password" autoComplete="off" value={draftSettings.api_key}
          onChange={event => changeSettings({ api_key: event.target.value })} /></label>
        <label>{copy.model}<input placeholder="deepseek-chat" value={draftSettings.model}
          onChange={event => changeSettings({ model: event.target.value })} /></label>
        {testResult && <p role={testResult.ok ? 'status' : 'alert'} className="provider-test-result">{testResult.message}</p>}
        <div className="settings-actions">
          <button type="button" className="button" disabled={testingSettings} onClick={() => void testConnection()}>
            {testingSettings ? copy.researchWorking : copy.testConnection}
          </button>
          <button type="button" className="button primary" disabled={testingSettings} onClick={() => persistSettings()}>{copy.saveSettings}</button>
          <button type="submit" className="button" disabled={!!busy || !paper}><Sparkles size={15} />{busy || copy.generateMapBtn}</button>
        </div>
      </form>
      {!staticDemo && <LocalAiSettings copy={copy} disabled={testingSettings} onUse={persistSettings} />}
      <div className="settings-form precision-settings">
        <h3>{copy.precisionTitle}</h3>
        <p>{copy.precisionDesc}</p>
        <label>{copy.precisionMode}<select value={precisionMode} onChange={event => setPrecisionMode(event.target.value as 'local' | 'cloud')}>
          <option value="local">{copy.precisionLocal}</option><option value="cloud">{copy.precisionCloud}</option>
        </select></label>
        {precisionMode === 'cloud' && <label>{copy.precisionToken}<input type="password" autoComplete="off" value={precisionToken}
          onChange={event => setPrecisionToken(event.target.value)} /></label>}
        {modalError && <p role="alert">{modalError}</p>}
        <button className="button primary" onClick={() => void upgradePrecision()}
          disabled={!!busy || !paper?.has_pdf || paper.parser_engine === 'mineru'}><Sparkles size={15} />{copy.precisionStart}</button>
      </div>
    </Dialog>}
    {modal?.kind === 'arxiv' && <Dialog closeLabel={copy.close} title={copy.arxivTitle} close={() => setModal(null)}>
      <form className="settings-form" onSubmit={event => void startArxiv(event)}>
        <label>{copy.arxivInput}<input autoFocus required maxLength={250} placeholder="1706.03762" value={identifier}
          onChange={event => setIdentifier(event.target.value)} /></label>
        {modalError && <p role="alert">{modalError}</p>}
        <button className="button primary" disabled={!!busy}><Download size={15} />{busy || copy.arxivTitle}</button>
      </form>
    </Dialog>}
    {modal?.kind === 'library' && <Dialog closeLabel={copy.close} wide title={copy.libraryHubTitle} close={() => setModal(null)}>
      <LibraryHub
        copy={copy}
        library={library}
        currentPaperId={paper?.paper_id || ''}
        settings={settings}
        pageLabel={formatPage}
        onRefreshLibrary={async () => {
          const items = await api<PaperItem[]>('')
          setLibrary(items)
          if (paper) {
            const refreshed = await api<Paper>('/' + paper.paper_id)
            setPaper(existing => existing?.paper_id === refreshed.paper_id
              ? { ...existing, tags: refreshed.tags, metadata: refreshed.metadata, notes: refreshed.notes } : existing)
          }
        }}
        onOpenPaper={id => { setModal(null); void load(id) }}
        onJumpHit={hit => {
          setModal(null)
          void (async () => {
            if (!paper || paper.paper_id !== hit.paper_id) {
              const loaded = await api<Paper>('/' + hit.paper_id)
              open(loaded)
              const targetMode: ReadingMode = loaded.has_pdf ? 'pdf' : 'reflow'
              setMode(targetMode)
              setCurrentPage(hit.page)
              setDestination({ mode: targetMode, id: targetMode === 'reflow' ? (hit.paragraph_id || hit.section_id) : 'pdf-page-' + hit.page })
            } else if (hit.section_id && mode === 'reflow') {
              jump(hit.section_id, hit.paragraph_id ? { section_id: hit.section_id, paragraph_id: hit.paragraph_id, page: hit.page, text: '' } : undefined)
            } else if (paper.has_pdf) {
              const pdfMode: ReadingMode = mode === 'split' ? 'split' : 'pdf'
              setMode(pdfMode)
              setCurrentPage(hit.page)
              setDestination({ mode: pdfMode, id: 'pdf-page-' + hit.page })
            }
          })()
        }}
        onImportArxiv={async arxivCode => {
          setBusy(copy.arxivImporting)
          try {
            const imported = await api<Paper>('/import/arxiv', jsonPost({ identifier: arxivCode }))
            setLibrary(await api<PaperItem[]>(''))
            open(imported)
            setModal(null)
            showNotice(copy.arxivImported)
          } finally {
            setBusy('')
          }
        }}
        onNotice={showNotice}
      />
    </Dialog>}
    {modal?.kind === 'graph' && <Dialog closeLabel={copy.close} wide title={copy.graphTitle} close={() => setModal(null)}>
      <PaperGraph
        copy={copy}
        currentPaperId={paper?.paper_id || ''}
        onOpenPaper={id => { setModal(null); void load(id) }}
        onRefreshLibrary={async () => {
          const items = await api<PaperItem[]>('')
          setLibrary(items)
        }}
      />
    </Dialog>}
    {modal?.kind === 'image' && <Dialog closeLabel={copy.close} wide title={modal.anchor.label} close={() => setModal(null)}>
      {modal.anchor.latex ? <MathText text={modal.anchor.latex} /> :
        <img className="lightbox-image" src={modal.anchor.image_url} alt={modal.anchor.caption} />}
      <p className="lightbox-caption">{modal.anchor.caption}</p>
    </Dialog>}
  </div>
}

function AnchorIcon({ anchor }: { anchor: Anchor }) {
  const Icon = icons[anchor.type]
  return <Icon size={14} />
}
