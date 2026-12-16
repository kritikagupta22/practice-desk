import React, { useCallback, useEffect, useState } from 'react'
import { UserPlus, Shield } from 'lucide-react'
import { api } from '../api/client'
import { useAuth } from '../context/AuthContext'

export default function MembersPage() {
  const { activeFirm, clients } = useAuth()
  const [members, setMembers] = useState([])
  const [selectedClientId, setSelectedClientId] = useState('')
  const [wsMembers, setWsMembers] = useState([])

  const [email, setEmail] = useState('')
  const [fullName, setFullName] = useState('')
  const [password, setPassword] = useState('')
  const [firmRole, setFirmRole] = useState('ACCOUNTANT')

  const [assignUserId, setAssignUserId] = useState('')
  const [assignRole, setAssignRole] = useState('ACCOUNTANT')
  const [msg, setMsg] = useState('')
  const [error, setError] = useState('')

  const loadMembers = useCallback(async () => {
    if (!activeFirm) return
    try {
      const m = await api.listFirmMembers(activeFirm.id)
      setMembers(m)
      if (!selectedClientId && clients.length > 0) {
        setSelectedClientId(clients[0].id)
      }
    } catch (err) {
      setError(err.message)
    }
  }, [activeFirm, clients, selectedClientId])

  useEffect(() => {
    loadMembers()
  }, [loadMembers])

  useEffect(() => {
    if (!selectedClientId) return
    api.listClientMembers(selectedClientId).then(setWsMembers).catch(() => setWsMembers([]))
  }, [selectedClientId])

  const handleAddMember = async (e) => {
    e.preventDefault()
    setError('')
    setMsg('')
    try {
      await api.addFirmMember(activeFirm.id, {
        email,
        full_name: fullName || undefined,
        password: password || undefined,
        role: firmRole,
      })
      setEmail('')
      setFullName('')
      setPassword('')
      setMsg('Firm member added/updated')
      await loadMembers()
    } catch (err) {
      setError(err.message)
    }
  }

  const handleAssignWorkspace = async (e) => {
    e.preventDefault()
    if (!selectedClientId || !assignUserId) return
    setError('')
    setMsg('')
    try {
      await api.assignClientMember(selectedClientId, {
        user_id: assignUserId,
        role: assignRole,
      })
      const updated = await api.listClientMembers(selectedClientId)
      setWsMembers(updated)
      setMsg('Workspace assignment saved')
    } catch (err) {
      setError(err.message)
    }
  }

  return (
    <div className="max-w-5xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">Firm Members & Workspace Access</h1>
        <p className="text-xs text-slate-500 mt-1">Firm: {activeFirm?.name}</p>
      </div>

      {error && <div className="p-3 rounded bg-red-50 border border-red-200 text-xs text-red-700">{error}</div>}
      {msg && <div className="p-3 rounded bg-emerald-50 border border-emerald-200 text-xs text-emerald-700">{msg}</div>}

      <div className="grid md:grid-cols-2 gap-6">
        <div className="bg-white p-5 rounded-xl border border-slate-200 shadow-sm space-y-4">
          <div className="flex items-center gap-2 text-sm font-semibold">
            <UserPlus className="w-4 h-4 text-blue-600" />
            Invite / Add Firm Member
          </div>
          <form onSubmit={handleAddMember} className="space-y-3 text-xs">
            <input
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="Member email"
              className="w-full px-3 py-2 border border-slate-300 rounded-lg"
            />
            <input
              type="text"
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
              placeholder="Full name (for new user)"
              className="w-full px-3 py-2 border border-slate-300 rounded-lg"
            />
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Initial password (min 8 chars for new user)"
              className="w-full px-3 py-2 border border-slate-300 rounded-lg"
            />
            <select
              value={firmRole}
              onChange={(e) => setFirmRole(e.target.value)}
              className="w-full px-3 py-2 border border-slate-300 rounded-lg"
            >
              <option value="ADMIN">ADMIN</option>
              <option value="ACCOUNTANT">ACCOUNTANT</option>
              <option value="CLIENT_USER">CLIENT_USER</option>
            </select>
            <button className="px-4 py-2 bg-blue-600 text-white rounded-lg font-medium">
              Add / Update Member
            </button>
          </form>

          <div className="pt-3 border-t border-slate-100 space-y-2">
            <div className="text-xs font-semibold text-slate-700">Firm Roster ({members.length})</div>
            {members.map((m) => (
              <div key={m.membership_id} className="flex items-center justify-between text-xs bg-slate-50 p-2 rounded">
                <div>
                  <div className="font-medium text-slate-800">{m.full_name}</div>
                  <div className="text-slate-500">{m.email}</div>
                </div>
                <span className="px-2 py-0.5 rounded bg-white border border-slate-200 font-mono text-[11px]">
                  {m.role}
                </span>
              </div>
            ))}
          </div>
        </div>

        <div className="bg-white p-5 rounded-xl border border-slate-200 shadow-sm space-y-4">
          <div className="flex items-center gap-2 text-sm font-semibold">
            <Shield className="w-4 h-4 text-emerald-600" />
            Client Workspace Assignments
          </div>
          <div className="space-y-3 text-xs">
            <select
              value={selectedClientId}
              onChange={(e) => setSelectedClientId(e.target.value)}
              className="w-full px-3 py-2 border border-slate-300 rounded-lg"
            >
              {clients.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name} ({c.code})
                </option>
              ))}
            </select>

            <form onSubmit={handleAssignWorkspace} className="flex gap-2">
              <select
                value={assignUserId}
                onChange={(e) => setAssignUserId(e.target.value)}
                className="flex-1 px-2.5 py-2 border border-slate-300 rounded-lg"
              >
                <option value="">Select firm member...</option>
                {members.map((m) => (
                  <option key={m.user_id} value={m.user_id}>
                    {m.full_name} ({m.role})
                  </option>
                ))}
              </select>
              <select
                value={assignRole}
                onChange={(e) => setAssignRole(e.target.value)}
                className="px-2.5 py-2 border border-slate-300 rounded-lg"
              >
                <option value="ACCOUNTANT">ACCOUNTANT</option>
                <option value="CLIENT_USER">CLIENT_USER</option>
              </select>
              <button className="px-3 py-2 bg-emerald-600 text-white rounded-lg font-medium">Assign</button>
            </form>

            <div className="pt-2 border-t border-slate-100 space-y-1.5">
              <div className="font-semibold text-slate-700">Assigned Users ({wsMembers.length})</div>
              {wsMembers.map((wm) => (
                <div key={wm.id} className="flex items-center justify-between bg-slate-50 p-2 rounded">
                  <span>{wm.full_name} ({wm.email})</span>
                  <span className="font-mono text-[11px] text-emerald-700">{wm.workspace_role}</span>
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
