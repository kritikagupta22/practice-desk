import React, { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ExternalLink, MessageSquarePlus, Send, Sparkles } from 'lucide-react'
import { api, ApiError } from '../api/client'
import StatusBadge from '../components/StatusBadge'
import { useAuth } from '../context/AuthContext'
import AccessDeniedPage from './AccessDeniedPage'

export default function ChatPage() {
  const { clientId } = useParams()
  const { selectClient } = useAuth()
  const [workspace, setWorkspace] = useState(null)
  const [docs, setDocs] = useState([])
  const [sessions, setSessions] = useState([])
  const [activeSessionId, setActiveSessionId] = useState('')
  const [messages, setMessages] = useState([])
  const [selectedDocId, setSelectedDocId] = useState('')
  const [question, setQuestion] = useState('')
  const [sending, setSending] = useState(false)
  const [error, setError] = useState('')
  const [accessDenied, setAccessDenied] = useState('')

  // Reset chat state completely whenever switching client workspace!
  const loadWorkspaceChat = useCallback(async () => {
    setActiveSessionId('')
    setMessages([])
    setSelectedDocId('')
    setError('')
    try {
      const [ws, docList, sessList] = await Promise.all([
        api.getClient(clientId),
        api.listDocuments(clientId),
        api.listChatSessions(clientId),
      ])
      setWorkspace(ws)
      setDocs(docList.filter((d) => d.status === 'READY'))
      setSessions(sessList)
      setAccessDenied('')
      selectClient(clientId)
      if (sessList.length > 0) {
        setActiveSessionId(sessList[0].id)
        const detail = await api.getChatSession(clientId, sessList[0].id)
        setMessages(detail.messages || [])
      }
    } catch (err) {
      if (err instanceof ApiError && err.status === 403) {
        setAccessDenied(err.message)
      } else {
        setError(err.message)
      }
    }
  }, [clientId, selectClient])

  useEffect(() => {
    loadWorkspaceChat()
  }, [loadWorkspaceChat])

  if (accessDenied) {
    return <AccessDeniedPage message={accessDenied} />
  }

  const handleSelectSession = async (sessId) => {
    setActiveSessionId(sessId)
    const detail = await api.getChatSession(clientId, sessId)
    setMessages(detail.messages || [])
  }

  const handleNewSession = async () => {
    const sess = await api.createChatSession(clientId)
    setSessions((prev) => [sess, ...prev])
    setActiveSessionId(sess.id)
    setMessages([])
  }

  const handleAsk = async (e) => {
    e.preventDefault()
    if (!question.trim() || sending) return
    setError('')
    setSending(true)
    try {
      const resp = await api.sendChatQuestion(clientId, {
        question: question.trim(),
        session_id: activeSessionId || undefined,
        document_id: selectedDocId || undefined,
      })
      if (!activeSessionId || activeSessionId !== resp.session_id) {
        setActiveSessionId(resp.session_id)
        const sessList = await api.listChatSessions(clientId)
        setSessions(sessList)
      }
      setMessages((prev) => [...prev, resp.user_message, resp.assistant_message])
      setQuestion('')
    } catch (err) {
      setError(err.message)
    } finally {
      setSending(false)
    }
  }

  return (
    <div className="max-w-6xl grid lg:grid-cols-4 gap-5 h-[calc(100vh-8rem)]">
      {/* Left: Client-Scoped Sessions */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-sm flex flex-col overflow-hidden">
        <div className="p-3 border-b border-slate-200 flex items-center justify-between">
          <div>
            <div className="text-xs font-semibold text-slate-900">Client Chat History</div>
            <div className="text-[11px] text-slate-500">{workspace?.name || '...'}</div>
          </div>
          <button
            onClick={handleNewSession}
            className="p-1.5 rounded-lg bg-blue-50 hover:bg-blue-100 text-blue-700"
            title="New client-scoped chat"
          >
            <MessageSquarePlus className="w-4 h-4" />
          </button>
        </div>
        <div className="flex-1 overflow-y-auto p-2 space-y-1">
          {sessions.length === 0 ? (
            <div className="text-xs text-slate-400 p-3 text-center">No chats yet for this client.</div>
          ) : (
            sessions.map((s) => (
              <button
                key={s.id}
                onClick={() => handleSelectSession(s.id)}
                className={`w-full text-left px-3 py-2 rounded-lg text-xs transition-colors ${
                  activeSessionId === s.id
                    ? 'bg-blue-600 text-white font-medium'
                    : 'hover:bg-slate-100 text-slate-700'
                }`}
              >
                <div className="truncate">{s.title}</div>
              </button>
            ))
          )}
        </div>
      </div>

      {/* Right: Chat & Citations */}
      <div className="lg:col-span-3 bg-white rounded-xl border border-slate-200 shadow-sm flex flex-col overflow-hidden">
        <div className="px-4 py-3 border-b border-slate-200 flex flex-wrap items-center justify-between gap-3 bg-slate-50">
          <div className="flex items-center gap-2 text-xs">
            <Sparkles className="w-4 h-4 text-blue-600" />
            <span className="font-semibold text-slate-900">
              Evidence-Backed Q&A — {workspace?.name}
            </span>
            <span className="text-slate-500 font-mono">idx v{workspace?.index_version ?? 1}</span>
          </div>
          <select
            value={selectedDocId}
            onChange={(e) => setSelectedDocId(e.target.value)}
            className="border border-slate-300 rounded-lg px-2.5 py-1 text-xs bg-white"
          >
            <option value="">All READY documents ({docs.length})</option>
            {docs.map((d) => (
              <option key={d.id} value={d.id}>
                {d.original_filename}
              </option>
            ))}
          </select>
        </div>

        <div className="flex-1 overflow-y-auto p-4 space-y-4">
          {error && (
            <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-xs text-red-700">{error}</div>
          )}

          {messages.length === 0 ? (
            <div className="h-full flex flex-col items-center justify-center text-center text-slate-400 text-sm px-6">
              <p className="font-medium text-slate-600 mb-1">Ask a question about {workspace?.name}&apos;s READY documents</p>
              <p className="text-xs max-w-md">
                Every factual answer is grounded in indexed chunks from this client workspace only. Unsupported questions return &quot;Not found in the indexed documents.&quot;
              </p>
            </div>
          ) : (
            messages.map((m) => (
              <div key={m.id} className={`flex ${m.role === 'user' ? 'justify-end' : 'justify-start'}`}>
                <div
                  className={`max-w-[85%] rounded-xl p-3.5 text-sm ${
                    m.role === 'user'
                      ? 'bg-blue-600 text-white'
                      : 'bg-slate-50 border border-slate-200 text-slate-800'
                  }`}
                >
                  {m.role === 'assistant' && (
                    <div className="flex items-center gap-2 mb-2 text-[11px]">
                      {m.cache_status && <StatusBadge status={m.cache_status} label={`CACHE ${m.cache_status}`} />}
                      {m.retrieval_metadata_json?.provider_used && (
                        <span className="text-slate-500 font-mono">
                          {m.retrieval_metadata_json.provider_used}
                        </span>
                      )}
                      {m.retrieval_metadata_json?.index_version !== undefined && (
                        <span className="text-slate-400 font-mono">
                          idx v{m.retrieval_metadata_json.index_version}
                        </span>
                      )}
                    </div>
                  )}

                  <div className="whitespace-pre-wrap leading-relaxed text-xs sm:text-sm">{m.content}</div>

                  {m.citations && m.citations.length > 0 && (
                    <div className="mt-3 pt-3 border-t border-slate-200 space-y-2">
                      <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                        Evidence Citations
                      </div>
                      {m.citations.map((cit) => (
                        <div
                          key={cit.id}
                          className="bg-white border border-slate-200 rounded-lg p-2.5 text-xs space-y-1"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-semibold text-slate-900">
                              {cit.document_name} — Page {cit.page_number}
                              {cit.section_heading ? ` · ${cit.section_heading}` : ''}
                            </span>
                            <Link
                              to={`/clients/${clientId}/documents/${cit.document_id}?page=${cit.page_number}`}
                              className="inline-flex items-center gap-1 text-blue-600 hover:underline font-medium shrink-0"
                            >
                              Open evidence
                              <ExternalLink className="w-3 h-3" />
                            </Link>
                          </div>
                          <div className="text-[11px] text-slate-600 italic">&ldquo;{cit.supporting_passage}&rdquo;</div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            ))
          )}
        </div>

        <form onSubmit={handleAsk} className="p-3 border-t border-slate-200 flex gap-2 bg-white">
          <input
            type="text"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder={`Ask about ${workspace?.name || 'this client'}...`}
            className="flex-1 px-3 py-2 border border-slate-300 rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
          />
          <button
            type="submit"
            disabled={sending || !question.trim()}
            className="inline-flex items-center gap-1.5 px-4 py-2 bg-blue-600 hover:bg-blue-700 text-white rounded-lg text-sm font-medium disabled:opacity-50"
          >
            <Send className="w-4 h-4" />
            {sending ? 'Searching...' : 'Ask'}
          </button>
        </form>
      </div>
    </div>
  )
}
