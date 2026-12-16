import React, { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Shield, Sparkles } from 'lucide-react'
import { api } from '../api/client'
import { useAuth } from '../context/AuthContext'

const DEMO_ACCOUNTS = [
  { label: 'Firm A Owner (Aarav)', email: 'owner.a@practicedesk.example', role: 'Full Firm A access' },
  { label: 'Firm A Accountant (Alice)', email: 'alice.a@practicedesk.example', role: 'Juniper & Cedar only' },
  { label: 'Firm A Accountant (Bob)', email: 'bob.a@practicedesk.example', role: 'Meridian only (blocked elsewhere)' },
  { label: 'Firm A Client User (Juniper)', email: 'client.juniper@practicedesk.example', role: 'Juniper Transit only' },
  { label: 'Firm B Owner (Priya)', email: 'owner.b@practicedesk.example', role: 'Firm B (Harbor Retail)' },
]

export default function LoginPage() {
  const { loginWithAuthResponse } = useAuth()
  const navigate = useNavigate()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [info, setInfo] = useState('')
  const [loading, setLoading] = useState(false)

  const handleSubmit = async (e) => {
    e.preventDefault()
    setError('')
    setLoading(true)
    try {
      const resp = await api.login({ email, password })
      await loginWithAuthResponse(resp)
      navigate('/dashboard')
    } catch (err) {
      setError(err.message || 'Login failed')
    } finally {
      setLoading(false)
    }
  }

  const handleSeedDemo = async () => {
    setError('')
    setInfo('')
    try {
      const res = await api.seedDemo()
      setInfo(res.seeded ? 'Demo firms, workspaces, and role accounts ready! Click any account below.' : res.detail)
    } catch (err) {
      setError(err.message)
    }
  }

  return (
    <div className="min-h-screen bg-slate-100 flex items-center justify-center p-4">
      <div className="max-w-3xl w-full grid md:grid-cols-2 bg-white rounded-xl shadow-sm border border-slate-200 overflow-hidden">
        <div className="p-8">
          <div className="flex items-center gap-2 mb-6">
            <div className="w-9 h-9 rounded-lg bg-blue-600 text-white font-bold flex items-center justify-center">
              PD
            </div>
            <div>
              <h1 className="font-bold text-lg text-slate-900">Practice Desk</h1>
              <p className="text-xs text-slate-500">Sign in to your accounting practice</p>
            </div>
          </div>

          {error && (
            <div className="mb-4 p-3 rounded-lg bg-red-50 border border-red-200 text-xs text-red-700">{error}</div>
          )}
          {info && (
            <div className="mb-4 p-3 rounded-lg bg-emerald-50 border border-emerald-200 text-xs text-emerald-700">{info}</div>
          )}

          <form onSubmit={handleSubmit} className="space-y-4">
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1">Work Email</label>
              <input
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@firm.example"
                className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1">Password</label>
              <input
                type="password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••"
                className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
              />
            </div>
            <button
              type="submit"
              disabled={loading}
              className="w-full py-2.5 bg-blue-600 hover:bg-blue-700 text-white rounded-lg text-sm font-medium disabled:opacity-50"
            >
              {loading ? 'Signing in...' : 'Sign in'}
            </button>
          </form>

          <p className="mt-6 text-xs text-slate-500 text-center">
            New firm or solo accountant?{' '}
            <Link to="/signup" className="text-blue-600 font-medium hover:underline">
              Create a practice account
            </Link>
          </p>
        </div>

        <div className="bg-slate-900 text-slate-100 p-8 flex flex-col justify-between">
          <div>
            <div className="flex items-center gap-2 text-blue-400 text-xs font-semibold uppercase tracking-wider mb-2">
              <Shield className="w-4 h-4" />
              Multi-Tenant QA Sandbox
            </div>
            <p className="text-xs text-slate-300 mb-4 leading-relaxed">
              Seed two independent firms (Firm A & Firm B) with separate client workspaces and RBAC roles to verify
              cross-firm and unassigned-workspace isolation.
            </p>
            <button
              type="button"
              onClick={handleSeedDemo}
              className="w-full mb-4 flex items-center justify-center gap-1.5 py-2 px-3 rounded-lg bg-blue-600 hover:bg-blue-500 text-xs font-medium text-white"
            >
              <Sparkles className="w-3.5 h-3.5" />
              Initialize / Verify Demo Firms
            </button>

            <div className="space-y-2">
              {DEMO_ACCOUNTS.map((acc) => (
                <button
                  key={acc.email}
                  type="button"
                  onClick={() => {
                    setEmail(acc.email)
                    setPassword('DemoPass123!')
                  }}
                  className="w-full text-left p-2.5 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 transition-colors"
                >
                  <div className="text-xs font-medium text-white">{acc.label}</div>
                  <div className="text-[11px] text-slate-400">
                    {acc.email} — <span className="text-blue-300">{acc.role}</span>
                  </div>
                </button>
              ))}
            </div>
          </div>
          <div className="text-[11px] text-slate-400 mt-4">
            Demo password: <code className="text-slate-200">DemoPass123!</code>
          </div>
        </div>
      </div>
    </div>
  )
}
