import React from 'react'
import { Link } from 'react-router-dom'
import { ShieldAlert } from 'lucide-react'

export default function AccessDeniedPage({ message }) {
  return (
    <div className="max-w-lg mx-auto mt-12 bg-white p-8 rounded-xl border border-red-200 shadow-sm text-center space-y-4">
      <div className="w-12 h-12 rounded-full bg-red-50 text-red-600 flex items-center justify-center mx-auto">
        <ShieldAlert className="w-6 h-6" />
      </div>
      <h1 className="text-xl font-bold text-slate-900">Access Denied (403)</h1>
      <p className="text-sm text-slate-600">
        {message || 'You do not have permission to access this firm or client workspace resource.'}
      </p>
      <div className="pt-2">
        <Link
          to="/clients"
          className="inline-block px-4 py-2 bg-slate-900 text-white rounded-lg text-xs font-medium"
        >
          Return to Authorized Workspaces
        </Link>
      </div>
    </div>
  )
}
