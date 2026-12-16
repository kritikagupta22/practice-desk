import React from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import {
  Building2,
  FolderKanban,
  FileText,
  MessageSquareText,
  Users,
  LayoutDashboard,
  LogOut,
  ShieldCheck,
} from 'lucide-react'
import { useAuth } from '../context/AuthContext'

export default function Layout({ children }) {
  const { user, firms, activeFirm, clients, activeClient, selectFirm, selectClient, logout } = useAuth()
  const location = useLocation()
  const navigate = useNavigate()

  const handleFirmChange = async (e) => {
    const newFirmId = e.target.value
    await selectFirm(newFirmId)
    navigate('/clients')
  }

  const handleClientChange = (e) => {
    const newClientId = e.target.value
    selectClient(newClientId)
    if (newClientId) {
      if (location.pathname.includes('/chat')) {
        navigate(`/clients/${newClientId}/chat`)
      } else if (location.pathname.includes('/clients/')) {
        navigate(`/clients/${newClientId}`)
      }
    }
  }

  const navItems = [
    { to: '/dashboard', label: 'Dashboard', icon: LayoutDashboard },
    { to: '/clients', label: 'Client Workspaces', icon: FolderKanban },
    ...(activeClient
      ? [
          { to: `/clients/${activeClient.id}`, label: 'Documents & Upload', icon: FileText },
          { to: `/clients/${activeClient.id}/chat`, label: 'Workspace Chat / RAG', icon: MessageSquareText },
        ]
      : []),
    ...(activeFirm && (activeFirm.role === 'OWNER' || activeFirm.role === 'ADMIN')
      ? [{ to: '/settings/members', label: 'Members & Access', icon: Users }]
      : []),
  ]

  return (
    <div className="min-h-screen flex bg-slate-50">
      <aside className="w-64 bg-slate-900 text-slate-100 flex flex-col shrink-0">
        <div className="p-4 border-b border-slate-800 flex items-center gap-2.5">
          <div className="w-8 h-8 rounded-lg bg-blue-600 flex items-center justify-center font-bold text-white">
            PD
          </div>
          <div>
            <div className="font-semibold text-sm tracking-tight">Practice Desk</div>
            <div className="text-[11px] text-slate-400">Multi-Tenant Accounting AI</div>
          </div>
        </div>

        <div className="p-3 space-y-3 border-b border-slate-800">
          <div>
            <label className="block text-[10px] uppercase tracking-wider text-slate-400 mb-1">
              Active Firm (Tenant)
            </label>
            <div className="relative">
              <select
                value={activeFirm?.id || ''}
                onChange={handleFirmChange}
                className="w-full bg-slate-800 border border-slate-700 rounded-md px-2.5 py-1.5 text-xs text-slate-100 focus:outline-none focus:ring-1 focus:ring-blue-500"
              >
                {firms.length === 0 && <option value="">No firm yet</option>}
                {firms.map((f) => (
                  <option key={f.id} value={f.id}>
                    {f.name} ({f.role})
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div>
            <label className="block text-[10px] uppercase tracking-wider text-slate-400 mb-1">
              Active Client Workspace
            </label>
            <select
              value={activeClient?.id || ''}
              onChange={handleClientChange}
              className="w-full bg-slate-800 border border-slate-700 rounded-md px-2.5 py-1.5 text-xs text-slate-100 focus:outline-none focus:ring-1 focus:ring-blue-500"
            >
              {clients.length === 0 && <option value="">No assigned workspace</option>}
              {clients.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name} ({c.code})
                </option>
              ))}
            </select>
          </div>
        </div>

        <nav className="flex-1 p-3 space-y-1">
          {navItems.map((item) => {
            const Icon = item.icon
            const active =
              location.pathname === item.to ||
              (item.to !== '/clients' && location.pathname.startsWith(item.to + '/') && !location.pathname.includes('/chat'))
            return (
              <Link
                key={item.to}
                to={item.to}
                className={`flex items-center gap-2.5 px-3 py-2 rounded-md text-sm transition-colors ${
                  active
                    ? 'bg-blue-600 text-white font-medium'
                    : 'text-slate-300 hover:bg-slate-800 hover:text-white'
                }`}
              >
                <Icon className="w-4 h-4 shrink-0" />
                <span className="truncate">{item.label}</span>
              </Link>
            )
          })}
        </nav>

        <div className="p-3 border-t border-slate-800 text-xs">
          <div className="text-slate-200 font-medium truncate">{user?.full_name}</div>
          <div className="text-slate-400 truncate mb-2">{user?.email}</div>
          <button
            onClick={() => {
              logout()
              navigate('/login')
            }}
            className="w-full flex items-center justify-center gap-1.5 px-2.5 py-1.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-200"
          >
            <LogOut className="w-3.5 h-3.5" />
            Sign out
          </button>
        </div>
      </aside>

      <div className="flex-1 flex flex-col min-w-0">
        <header className="bg-white border-b border-slate-200 px-6 py-3 flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-3 text-xs">
            <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-slate-100 text-slate-800 font-medium border border-slate-200">
              <Building2 className="w-3.5 h-3.5 text-blue-600" />
              Firm: {activeFirm ? `${activeFirm.name} (${activeFirm.role})` : 'None'}
            </span>
            <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-blue-50 text-blue-900 font-medium border border-blue-200">
              <FolderKanban className="w-3.5 h-3.5 text-blue-600" />
              Client: {activeClient ? `${activeClient.name} (idx v${activeClient.index_version})` : 'None selected'}
            </span>
          </div>
          <div className="flex items-center gap-1.5 text-xs text-slate-500">
            <ShieldCheck className="w-4 h-4 text-emerald-600" />
            Server-enforced 2-level isolation
          </div>
        </header>

        <main className="flex-1 p-6 overflow-y-auto">{children}</main>
      </div>
    </div>
  )
}
