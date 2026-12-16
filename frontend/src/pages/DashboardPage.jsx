import React, { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Building2, FolderKanban, MessageSquareText, Upload, Users, Activity } from 'lucide-react'
import { api } from '../api/client'
import { useAuth } from '../context/AuthContext'

export default function DashboardPage() {
  const { user, activeFirm, activeClient, clients, firms, refreshContext } = useAuth()
  const [health, setHealth] = useState(null)
  const [newFirmName, setNewFirmName] = useState('')
  const [isSolo, setIsSolo] = useState(false)
  const [creatingFirm, setCreatingFirm] = useState(false)

  useEffect(() => {
    api.health().then(setHealth).catch(() => {})
  }, [])

  const handleCreateFirm = async (e) => {
    e.preventDefault()
    if (!newFirmName.trim()) return
    setCreatingFirm(true)
    try {
      await api.createFirm({ name: newFirmName.trim(), is_solo_practice: isSolo })
      setNewFirmName('')
      await refreshContext()
    } finally {
      setCreatingFirm(false)
    }
  }

  return (
    <div className="max-w-5xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">Welcome, {user?.full_name}</h1>
        <p className="text-sm text-slate-600 mt-1">
          Active practice context and multi-tenant isolation overview.
        </p>
      </div>

      <div className="grid md:grid-cols-3 gap-4">
        <div className="bg-white p-5 rounded-xl border border-slate-200 shadow-sm">
          <div className="flex items-center gap-2 text-xs font-medium text-slate-500 mb-2">
            <Building2 className="w-4 h-4 text-blue-600" />
            Active Firm Tenant
          </div>
          <div className="text-lg font-semibold text-slate-900">
            {activeFirm ? activeFirm.name : 'No firm selected'}
          </div>
          <div className="text-xs text-slate-500 mt-1">
            Role: <span className="font-medium text-slate-700">{activeFirm?.role || 'N/A'}</span> | Firms: {firms.length}
          </div>
        </div>

        <div className="bg-white p-5 rounded-xl border border-slate-200 shadow-sm">
          <div className="flex items-center gap-2 text-xs font-medium text-slate-500 mb-2">
            <FolderKanban className="w-4 h-4 text-emerald-600" />
            Accessible Client Workspaces
          </div>
          <div className="text-lg font-semibold text-slate-900">{clients.length}</div>
          <div className="text-xs text-slate-500 mt-1">
            Active: <span className="font-medium text-slate-700">{activeClient?.name || 'None'}</span>
          </div>
        </div>

        <div className="bg-white p-5 rounded-xl border border-slate-200 shadow-sm">
          <div className="flex items-center gap-2 text-xs font-medium text-slate-500 mb-2">
            <Activity className="w-4 h-4 text-indigo-600" />
            Service Status
          </div>
          <div className="text-sm font-semibold text-slate-900">
            {health?.status === 'ok' ? 'API Online' : 'Checking...'}
          </div>
          <div className="text-xs text-slate-500 mt-1">
            Workspace-scoped async OCR &amp; RAG active
          </div>
        </div>
      </div>

      <div className="grid md:grid-cols-2 gap-6">
        <div className="bg-white p-5 rounded-xl border border-slate-200 shadow-sm space-y-3">
          <h2 className="font-semibold text-slate-900">Quick Actions</h2>
          <div className="grid grid-cols-2 gap-3 text-sm">
            <Link
              to="/clients"
              className="p-3 rounded-lg border border-slate-200 hover:border-blue-400 hover:bg-blue-50/40 flex items-center gap-2"
            >
              <FolderKanban className="w-4 h-4 text-blue-600" />
              Browse Clients
            </Link>
            {activeClient && (
              <>
                <Link
                  to={`/clients/${activeClient.id}`}
                  className="p-3 rounded-lg border border-slate-200 hover:border-blue-400 hover:bg-blue-50/40 flex items-center gap-2"
                >
                  <Upload className="w-4 h-4 text-blue-600" />
                  Upload & Extract
                </Link>
                <Link
                  to={`/clients/${activeClient.id}/chat`}
                  className="p-3 rounded-lg border border-slate-200 hover:border-blue-400 hover:bg-blue-50/40 flex items-center gap-2"
                >
                  <MessageSquareText className="w-4 h-4 text-blue-600" />
                  Ask Workspace RAG
                </Link>
              </>
            )}
            {(activeFirm?.role === 'OWNER' || activeFirm?.role === 'ADMIN') && (
              <Link
                to="/settings/members"
                className="p-3 rounded-lg border border-slate-200 hover:border-blue-400 hover:bg-blue-50/40 flex items-center gap-2"
              >
                <Users className="w-4 h-4 text-blue-600" />
                Manage Members
              </Link>
            )}
          </div>
        </div>

        <div className="bg-white p-5 rounded-xl border border-slate-200 shadow-sm">
          <h2 className="font-semibold text-slate-900 mb-2">Create Additional Practice / Firm</h2>
          <p className="text-xs text-slate-500 mb-3">
            Spin up another completely isolated accounting practice tenant under your account.
          </p>
          <form onSubmit={handleCreateFirm} className="space-y-3">
            <input
              type="text"
              value={newFirmName}
              onChange={(e) => setNewFirmName(e.target.value)}
              placeholder="New firm name..."
              className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm"
            />
            <label className="flex items-center gap-2 text-xs text-slate-600">
              <input type="checkbox" checked={isSolo} onChange={(e) => setIsSolo(e.target.checked)} />
              Solo one-person practice
            </label>
            <button
              type="submit"
              disabled={creatingFirm}
              className="px-4 py-2 bg-slate-900 hover:bg-slate-800 text-white rounded-lg text-xs font-medium"
            >
              {creatingFirm ? 'Creating...' : 'Create Firm'}
            </button>
          </form>
        </div>
      </div>
    </div>
  )
}
