import React, { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import {
  AlertTriangle,
  Download,
  Eye,
  FileUp,
  MessageSquareText,
  RefreshCw,
  RotateCcw,
} from 'lucide-react'
import { api, ApiError, fetchAuthorizedBlobUrl } from '../api/client'
import StatusBadge from '../components/StatusBadge'
import { useAuth } from '../context/AuthContext'
import AccessDeniedPage from './AccessDeniedPage'

export default function WorkspaceDetailPage() {
  const { clientId } = useParams()
  const { selectClient } = useAuth()
  const [workspace, setWorkspace] = useState(null)
  const [docs, setDocs] = useState([])
  const [files, setFiles] = useState([])
  const [simulateFail, setSimulateFail] = useState(0)
  const [simulateStage, setSimulateStage] = useState('EXTRACTING')
  const [uploading, setUploading] = useState(false)
  const [uploadResults, setUploadResults] = useState([])
  const [error, setError] = useState('')
  const [accessDeniedMsg, setAccessDeniedMsg] = useState('')

  const loadData = useCallback(async () => {
    try {
      const [ws, docList] = await Promise.all([api.getClient(clientId), api.listDocuments(clientId)])
      setWorkspace(ws)
      setDocs(docList)
      setAccessDeniedMsg('')
      selectClient(clientId)
    } catch (err) {
      if (err instanceof ApiError && err.status === 403) {
        setAccessDeniedMsg(err.message)
      } else {
        setError(err.message)
      }
    }
  }, [clientId, selectClient])

  useEffect(() => {
    loadData()
  }, [loadData])

  // Poll while any document is QUEUED or PROCESSING
  useEffect(() => {
    const hasPending = docs.some((d) => d.status === 'QUEUED' || d.status === 'PROCESSING')
    if (!hasPending) return
    const t = setInterval(loadData, 2000)
    return () => clearInterval(t)
  }, [docs, loadData])

  if (accessDeniedMsg) {
    return <AccessDeniedPage message={accessDeniedMsg} />
  }

  const handleUpload = async (e) => {
    e.preventDefault()
    if (!files.length) return
    setError('')
    setUploadResults([])
    setUploading(true)
    try {
      const fd = new FormData()
      for (const f of files) {
        fd.append('files', f)
      }
      if (simulateFail > 0) {
        fd.append('simulate_transient_failures', String(simulateFail))
        fd.append('simulate_stage', simulateStage)
      }
      const res = await api.uploadDocuments(clientId, fd)
      setUploadResults(res.results || [])
      setFiles([])
      await loadData()
    } catch (err) {
      setError(err.message)
    } finally {
      setUploading(false)
    }
  }

  const handleRetry = async (docId) => {
    setError('')
    try {
      await api.retryDocument(docId, {})
      await loadData()
    } catch (err) {
      setError(err.message)
    }
  }

  const handleDownloadJson = async (doc) => {
    try {
      const url = await fetchAuthorizedBlobUrl(`/documents/${doc.id}/export`)
      const a = document.createElement('a')
      a.href = url
      a.download = `${doc.original_filename}.extraction.json`
      a.click()
      URL.revokeObjectURL(url)
    } catch (err) {
      setError(err.message)
    }
  }

  return (
    <div className="max-w-6xl space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">{workspace?.name || 'Client Workspace'}</h1>
          <p className="text-xs text-slate-500 mt-1">
            Code: <span className="font-mono">{workspace?.code}</span> · Index Version:{' '}
            <span className="font-mono font-semibold text-slate-700">v{workspace?.index_version ?? 1}</span>
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={loadData}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-xs font-medium"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Refresh
          </button>
          <Link
            to={`/clients/${clientId}/chat`}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-medium"
          >
            <MessageSquareText className="w-3.5 h-3.5" />
            Ask Workspace RAG
          </Link>
        </div>
      </div>

      {error && (
        <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-xs text-red-700 flex items-center gap-2">
          <AlertTriangle className="w-4 h-4 shrink-0" />
          {error}
        </div>
      )}

      <form onSubmit={handleUpload} className="bg-white p-5 rounded-xl border border-slate-200 shadow-sm space-y-4">
        <div className="flex items-center justify-between flex-wrap gap-2">
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-900">
            <FileUp className="w-4 h-4 text-blue-600" />
            Batch Upload Documents (PDF, PNG, JPEG — max 50 per workspace)
          </div>
          <div className="flex items-center gap-2 text-xs text-slate-500">
            <label className="flex items-center gap-1">
              Simulate transient fails:
              <select
                value={simulateFail}
                onChange={(e) => setSimulateFail(Number(e.target.value))}
                className="border border-slate-300 rounded px-1.5 py-0.5 text-xs"
              >
                <option value={0}>0 (normal)</option>
                <option value={1}>1 (recovers attempt 2)</option>
                <option value={2}>2 (recovers attempt 3)</option>
                <option value={4}>4 (exhausts retries)</option>
              </select>
            </label>
            {simulateFail > 0 && (
              <select
                value={simulateStage}
                onChange={(e) => setSimulateStage(e.target.value)}
                className="border border-slate-300 rounded px-1.5 py-0.5 text-xs"
              >
                <option value="EXTRACTING">EXTRACTING</option>
                <option value="INDEXING">INDEXING</option>
              </select>
            )}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <input
            type="file"
            multiple
            accept=".pdf,.png,.jpg,.jpeg,application/pdf,image/png,image/jpeg"
            onChange={(e) => setFiles(Array.from(e.target.files || []))}
            className="text-xs file:mr-3 file:py-2 file:px-4 file:rounded-lg file:border-0 file:text-xs file:font-medium file:bg-blue-50 file:text-blue-700 hover:file:bg-blue-100"
          />
          <button
            type="submit"
            disabled={uploading || files.length === 0}
            className="px-4 py-2 bg-blue-600 hover:bg-blue-700 text-white rounded-lg text-xs font-medium disabled:opacity-50"
          >
            {uploading ? 'Uploading...' : `Upload ${files.length || ''} File(s)`}
          </button>
        </div>

        {uploadResults.length > 0 && (
          <div className="space-y-1.5 pt-2 border-t border-slate-100">
            {uploadResults.map((r, i) => (
              <div key={i} className="text-xs flex items-center justify-between bg-slate-50 px-3 py-1.5 rounded">
                <span className="font-medium text-slate-800">{r.document.original_filename}</span>
                <span className={r.deduplicated ? 'text-amber-700 font-medium' : 'text-emerald-700'}>
                  {r.deduplicated ? 'DEDUPLICATED: ' : ''}
                  {r.message}
                </span>
              </div>
            ))}
          </div>
        )}
      </form>

      <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
        <div className="px-5 py-3.5 border-b border-slate-200 flex items-center justify-between">
          <h2 className="font-semibold text-sm text-slate-900">Workspace Documents ({docs.length})</h2>
          <span className="text-xs text-slate-500">Only READY documents participate in RAG search</span>
        </div>

        {docs.length === 0 ? (
          <div className="p-8 text-center text-sm text-slate-500">
            No documents uploaded yet. Upload PDFs, PNGs, or JPEGs above to start async extraction.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 text-slate-600 border-b border-slate-200">
                <tr>
                  <th className="py-2.5 px-4 font-medium">Document</th>
                  <th className="py-2.5 px-4 font-medium">Type</th>
                  <th className="py-2.5 px-4 font-medium">Pages</th>
                  <th className="py-2.5 px-4 font-medium">Status / Stage</th>
                  <th className="py-2.5 px-4 font-medium">SHA-256</th>
                  <th className="py-2.5 px-4 font-medium text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {docs.map((doc) => (
                  <tr key={doc.id} className="hover:bg-slate-50/70">
                    <td className="py-3 px-4">
                      <div className="font-medium text-slate-900">{doc.original_filename}</div>
                      {doc.error_message && (
                        <div className="text-[11px] text-red-600 mt-0.5">
                          [{doc.failure_stage || doc.detailed_stage}] {doc.error_message}
                        </div>
                      )}
                    </td>
                    <td className="py-3 px-4 text-slate-600">{doc.document_type || doc.mime_type}</td>
                    <td className="py-3 px-4 text-slate-600">{doc.page_count ?? '—'}</td>
                    <td className="py-3 px-4">
                      <div className="flex items-center gap-1.5">
                        <StatusBadge status={doc.status} />
                        {doc.detailed_stage !== doc.status && (
                          <StatusBadge status={doc.detailed_stage} />
                        )}
                      </div>
                    </td>
                    <td className="py-3 px-4 font-mono text-[11px] text-slate-500">
                      {doc.sha256.slice(0, 12)}...
                    </td>
                    <td className="py-3 px-4 text-right space-x-2 whitespace-nowrap">
                      <Link
                        to={`/clients/${clientId}/documents/${doc.id}`}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-slate-100 hover:bg-slate-200 text-slate-800 font-medium"
                      >
                        <Eye className="w-3 h-3" />
                        Inspect
                      </Link>
                      {doc.status === 'READY' && (
                        <button
                          onClick={() => handleDownloadJson(doc)}
                          className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-blue-50 hover:bg-blue-100 text-blue-700 font-medium"
                        >
                          <Download className="w-3 h-3" />
                          JSON
                        </button>
                      )}
                      {(doc.status === 'FAILED' || doc.status === 'READY') && (
                        <button
                          onClick={() => handleRetry(doc.id)}
                          className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-amber-50 hover:bg-amber-100 text-amber-800 font-medium"
                        >
                          <RotateCcw className="w-3 h-3" />
                          Retry
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}
