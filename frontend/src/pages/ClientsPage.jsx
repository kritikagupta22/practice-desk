import React, { useState } from 'react'
import { Link } from 'react-router-dom'
import { FolderPlus, ArrowRight, FileText, MessageSquareText } from 'lucide-react'
import { api } from '../api/client'
import { useAuth } from '../context/AuthContext'

export default function ClientsPage() {
  const { activeFirm, clients, selectClient, refreshClients } = useAuth()
  const [name, setName] = useState('')
  const [code, setCode] = useState('')
  const [gstin, setGstin] = useState('')
  const [description, setDescription] = useState('')
  const [error, setError] = useState('')
  const [creating, setCreating] = useState(false)

  const canCreate = activeFirm && (activeFirm.role === 'OWNER' || activeFirm.role === 'ADMIN')

  const handleCreate = async (e) => {
    e.preventDefault()
    if (!activeFirm) return
    setError('')
    setCreating(true)
    try {
      const ws = await api.createClient({
        firm_id: activeFirm.id,
        name,
        code: code || undefined,
        gstin: gstin || undefined,
        description: description || undefined,
      })
      setName('')
      setCode('')
      setGstin('')
      setDescription('')
      await refreshClients(activeFirm.id)
      selectClient(ws.id)
    } catch (err) {
      setError(err.message)
    } finally {
      setCreating(false)
    }
  }

  return (
    <div className="max-w-5xl space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Client Workspaces</h1>
          <p className="text-sm text-slate-600">
            Firm: <span className="font-medium text-slate-800">{activeFirm?.name || 'None'}</span>
          </p>
        </div>
      </div>

      {canCreate && (
        <form onSubmit={handleCreate} className="bg-white p-5 rounded-xl border border-slate-200 shadow-sm space-y-3">
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-900">
            <FolderPlus className="w-4 h-4 text-blue-600" />
            New Client Workspace
          </div>
          {error && <div className="text-xs text-red-600">{error}</div>}
          <div className="grid md:grid-cols-4 gap-3">
            <input
              type="text"
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Client name (e.g. Acme Logistics)"
              className="px-3 py-2 border border-slate-300 rounded-lg text-sm"
            />
            <input
              type="text"
              value={code}
              onChange={(e) => setCode(e.target.value)}
              placeholder="Code (optional)"
              className="px-3 py-2 border border-slate-300 rounded-lg text-sm"
            />
            <input
              type="text"
              value={gstin}
              onChange={(e) => setGstin(e.target.value)}
              placeholder="Client GSTIN (optional)"
              className="px-3 py-2 border border-slate-300 rounded-lg text-sm"
            />
            <input
              type="text"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Notes / industry"
              className="px-3 py-2 border border-slate-300 rounded-lg text-sm"
            />
          </div>
          <button
            type="submit"
            disabled={creating}
            className="px-4 py-2 bg-blue-600 hover:bg-blue-700 text-white rounded-lg text-xs font-medium"
          >
            {creating ? 'Creating...' : 'Create Client Workspace'}
          </button>
        </form>
      )}

      {clients.length === 0 ? (
        <div className="bg-white p-8 rounded-xl border border-slate-200 text-center text-sm text-slate-500">
          No client workspaces assigned to your account in this firm yet.
        </div>
      ) : (
        <div className="grid md:grid-cols-2 gap-4">
          {clients.map((ws) => (
            <div key={ws.id} className="bg-white p-5 rounded-xl border border-slate-200 shadow-sm flex flex-col justify-between">
              <div>
                <div className="flex items-center justify-between">
                  <h3 className="font-semibold text-slate-900">{ws.name}</h3>
                  <span className="text-xs px-2 py-0.5 rounded bg-slate-100 text-slate-600 font-mono">
                    {ws.code}
                  </span>
                </div>
                <p className="text-xs text-slate-500 mt-1">{ws.description || 'Accounting & legal document workspace'}</p>
                <div className="text-[11px] text-slate-400 mt-2">
                  Index version: <span className="font-mono text-slate-700">v{ws.index_version}</span> · ID:{' '}
                  <span className="font-mono">{ws.id.slice(0, 8)}...</span>
                </div>
              </div>
              <div className="mt-4 pt-3 border-t border-slate-100 flex items-center gap-3">
                <Link
                  to={`/clients/${ws.id}`}
                  onClick={() => selectClient(ws.id)}
                  className="inline-flex items-center gap-1.5 text-xs font-medium text-blue-600 hover:text-blue-800"
                >
                  <FileText className="w-3.5 h-3.5" />
                  Documents
                  <ArrowRight className="w-3 h-3" />
                </Link>
                <Link
                  to={`/clients/${ws.id}/chat`}
                  onClick={() => selectClient(ws.id)}
                  className="inline-flex items-center gap-1.5 text-xs font-medium text-emerald-700 hover:text-emerald-900"
                >
                  <MessageSquareText className="w-3.5 h-3.5" />
                  Workspace Chat
                </Link>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
