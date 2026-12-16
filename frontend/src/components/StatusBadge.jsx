import React from 'react'

const STYLES = {
  QUEUED: 'bg-slate-100 text-slate-700 border-slate-300',
  PROCESSING: 'bg-amber-50 text-amber-800 border-amber-300',
  EXTRACTING: 'bg-amber-50 text-amber-800 border-amber-300',
  INDEXING: 'bg-blue-50 text-blue-800 border-blue-300',
  READY: 'bg-emerald-50 text-emerald-800 border-emerald-300',
  FAILED: 'bg-red-50 text-red-800 border-red-300',
  FAILED_EXTRACTION: 'bg-red-50 text-red-800 border-red-300',
  FAILED_INDEXING: 'bg-red-50 text-red-800 border-red-300',
  HIT: 'bg-emerald-50 text-emerald-700 border-emerald-300',
  MISS: 'bg-indigo-50 text-indigo-700 border-indigo-300',
}

export default function StatusBadge({ status, label }) {
  const cls = STYLES[status] || 'bg-slate-100 text-slate-700 border-slate-200'
  return (
    <span className={`inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium border ${cls}`}>
      {label || status}
    </span>
  )
}
