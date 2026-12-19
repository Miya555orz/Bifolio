import { Fragment, useEffect, useState } from 'react'
import { BookOpen, MessageCircle, Sparkles } from 'lucide-react'
import type { Copy, Lang } from './i18n'
import { api, jsonPost, staticDemo } from './types'
import type { LLMSettings, Paper } from './types'
import { localEvidence } from './research'
import type { Answer, Digest, Evidence } from './research'

export default function ResearchPanel({ paper, settings, lang, copy, jump, explanation, clearExplanation }: {
  paper: Paper; settings: LLMSettings; lang: Lang; copy: Copy; jump: (item: Evidence) => void;
  explanation: { term: string; text: string; page: number } | null; clearExplanation: () => void
}) {
  const [digest, setDigest] = useState<Digest | undefined>()
  const [question, setQuestion] = useState('')
  const [answer, setAnswer] = useState<Answer | null>(null)
  const [submitted, setSubmitted] = useState('')
  const [digestBusy, setDigestBusy] = useState(false)
  const [questionBusy, setQuestionBusy] = useState(false)
  const [error, setError] = useState('')
  const cache = paper.digests?.[lang + ':llm:v2'] || paper.digests?.[lang + ':offline:v2']
  const activeDigest = digest || cache

  useEffect(() => { setDigest(undefined); setAnswer(null); setSubmitted(''); setError('') }, [lang, paper.paper_id])

  async function getDigest() {
    if (staticDemo) return
    setDigestBusy(true)
    setError('')
    try {
      setDigest(await api<Digest>('/' + paper.paper_id + '/digest', jsonPost({ settings, lang })))
    } catch {
      setError(copy.researchError)
    } finally {
      setDigestBusy(false)
    }
  }

  async function ask() {
    const query = question.trim()
    if (!query) return
    setQuestionBusy(true)
    setError('')
    setSubmitted(query)
    setAnswer(null)
    try {
      setAnswer(staticDemo ? { answer: null, evidence: localEvidence(paper, query) } :
        await api<Answer>('/' + paper.paper_id + '/qa', jsonPost({ question: query, settings, lang })))
    } catch {
      setError(copy.researchError)
    } finally {
      setQuestionBusy(false)
    }
  }

  const citation = (item: Evidence) => <button type="button" className="evidence-badge" onClick={() => jump(item)}>
    {item.section_id} · {copy.pagePrefix}{lang === 'zh' ? ' ' : ''}{item.page}{lang === 'zh' ? ' ' + copy.pageSuffix : ''}
  </button>

  const groups = [
    ['tldr', copy.digestSummary], ['contributions', copy.digestContributions], ['method_points', copy.digestMethod],
    ['key_results', copy.digestResults], ['limitations', copy.digestLimitations],
  ] as const

  const inlineAnswer = answer?.answer?.split(/(\[p_\d+\])/g).map((part, index) => {
    const record = answer.evidence.find(item => '[' + item.paragraph_id + ']' === part)
    return <Fragment key={index}>{record ? citation(record) : part}</Fragment>
  })

  return <div className="research-panel">
    {explanation && <section className="research-card">
      <div className="research-heading"><h3>{copy.explain}</h3><button className="filter-pill" onClick={clearExplanation}>{copy.close}</button></div>
      <strong>{explanation.term}</strong><p>{explanation.text}</p>
    </section>}
    <section className="research-card">
      <h3><BookOpen size={15} />{copy.digestTitle}</h3>
      {!staticDemo && <button className="button small" disabled={digestBusy} onClick={() => void getDigest()}>
        <Sparkles size={13} />{digestBusy ? copy.researchWorking : copy.generateDigest}
      </button>}
      {!activeDigest && <p className="research-muted">{copy.digestEmpty}</p>}
      {activeDigest && groups.map(([id, label]) => <div className="digest-group" key={id}>
        <h4>{label}</h4>
        {activeDigest[id].length ? activeDigest[id].map((item, index) => <div className="evidence-item" key={item.paragraph_id + index}>
          <p>{item.text}</p>{citation(item)}
        </div>) : <p className="research-muted">{copy.noEvidence}</p>}
      </div>)}
    </section>
    <section className="research-card">
      <h3><MessageCircle size={15} />{copy.qaTitle}</h3>
      <form className="question-form" onSubmit={event => { event.preventDefault(); void ask() }}>
        <textarea aria-label={copy.questionPlaceholder} placeholder={copy.questionPlaceholder} maxLength={1500}
          value={question} onChange={event => setQuestion(event.target.value)}
          onKeyDown={event => {
            if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault()
              if (!questionBusy && question.trim()) void ask()
            }
          }} />
        <button className="button primary small" disabled={questionBusy || !question.trim()}>{questionBusy ? copy.researchWorking : copy.ask}</button>
      </form>
      {submitted && <h4>{submitted}</h4>}
      {inlineAnswer && <p className="qa-answer">{inlineAnswer}</p>}
      {answer && !answer.answer && <p className="research-muted">{answer.evidence.length ? copy.evidenceOnly : copy.noEvidence}</p>}
      {answer?.evidence.map(item => <div className="evidence-item" key={item.paragraph_id}>
        <p>{item.text.length > 580 ? item.text.slice(0, 580) + '…' : item.text}</p>{citation(item)}
      </div>)}
    </section>
    {error && <p role="alert" className="research-muted">{error}</p>}
  </div>
}
