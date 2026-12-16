import React, { useEffect, useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { AlertTriangle, ArrowLeft, ChevronLeft, ChevronRight, Download, FileCheck2 } from 'lucide-react'
import { api, ApiError, fetchAuthorizedBlobUrl } from '../api/client'
import StatusBadge from '../components/StatusBadge'
import AccessDeniedPage from './AccessDeniedPage'

export default function DocumentInspectorPage() {
  const { clientId, documentId } = useParams()
  const [searchParams, setSearchParams] = useSearchParams()
  const initialPage = Math.max(1, Number(searchParams.get('page') || 1))

  const [data, setData] = useState(null)
  const [statusInfo, setStatusInfo] = useState(null)
  const [pageNum, setPageNum] = useState(initialPage)
  const [tab, setTab] = useState('transcription')
  const [imageUrl, setImageUrl] = useState('')
  const [imgError, setImgError] = useState('')
  const [accessDenied, setAccessDenied] = useState('')
  const [error, setError] = useState('')

  useEffect(() => {
    const requested = Math.max(1, Number(searchParams.get('page') || 1))
    setPageNum(requested)
  }, [documentId, searchParams])

  useEffect(() => {
    let active = true
    async function load() {
      try {
        const [ext, st] = await Promise.all([
          api.getDocumentExtraction(documentId),
          api.getDocumentStatus(documentId),
        ])
        if (!active) return
        setData(ext)
        setStatusInfo(st)
      } catch (err) {
        if (!active) return
        if (err instanceof ApiError && err.status === 403) {
          setAccessDenied(err.message)
        } else {
          setError(err.message)
        }
      }
    }
    load()
    return () => {
      active = false
    }
  }, [documentId])

  useEffect(() => {
    let urlToRevoke = ''
    setImgError('')
    async function loadPageImg() {
      if (!data?.document || data.document.status === 'FAILED') return
      try {
        const url = await fetchAuthorizedBlobUrl(`/documents/${documentId}/pages/${pageNum}/image`)
        urlToRevoke = url
        setImageUrl(url)
      } catch (err) {
        setImageUrl('')
        setImgError(err.message)
      }
    }
    loadPageImg()
    return () => {
      if (urlToRevoke) URL.revokeObjectURL(urlToRevoke)
    }
  }, [documentId, pageNum, data])

  if (accessDenied) {
    return <AccessDeniedPage message={accessDenied} />
  }

  if (error) {
    return <div className="p-6 text-sm text-red-600">{error}</div>
  }

  if (!data) {
    return <div className="p-6 text-sm text-slate-500">Loading document inspection...</div>
  }

  const { document: doc, pages, warnings, invoices, structured_data } = data
  const currentPage = pages.find((p) => p.page_number === pageNum) || pages[0]
  const totalPages = doc.page_count || pages.length || 1

  const goPage = (n) => {
    const clamped = Math.max(1, Math.min(totalPages, n))
    setPageNum(clamped)
    setSearchParams({ page: String(clamped) })
  }

  const handleExportJson = async () => {
    const url = await fetchAuthorizedBlobUrl(`/documents/${doc.id}/export`)
    const a = document.createElement('a')
    a.href = url
    a.download = `${doc.original_filename}.extraction.json`
    a.click()
    URL.revokeObjectURL(url)
  }

  const handleOpenOriginal = async () => {
    const url = await fetchAuthorizedBlobUrl(`/documents/${doc.id}/file`)
    window.open(url, '_blank', 'noopener,noreferrer')
  }

  return (
    <div className="max-w-7xl space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <Link
            to={`/clients/${clientId}`}
            className="inline-flex items-center gap-1 text-xs text-slate-600 hover:text-slate-900"
          >
            <ArrowLeft className="w-4 h-4" />
            Back to Workspace
          </Link>
          <h1 className="text-lg font-bold text-slate-900">{doc.original_filename}</h1>
          <StatusBadge status={doc.status} />
          <StatusBadge status={doc.detailed_stage} />
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={handleOpenOriginal}
            className="px-3 py-1.5 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-xs font-medium"
          >
            Open Original File
          </button>
          <button
            onClick={handleExportJson}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-medium"
          >
            <Download className="w-3.5 h-3.5" />
            Export JSON
          </button>
        </div>
      </div>

      {doc.error_message && (
        <div className="p-4 rounded-xl bg-red-50 border border-red-200 text-xs text-red-800">
          <div className="font-semibold">
            Processing Failed at stage: {doc.failure_stage || doc.detailed_stage} ({doc.error_code})
          </div>
          <div className="mt-1">{doc.error_message}</div>
        </div>
      )}

      {warnings.length > 0 && (
        <div className="p-4 rounded-xl bg-amber-50 border border-amber-200 space-y-1.5">
          <div className="flex items-center gap-1.5 text-xs font-semibold text-amber-900">
            <AlertTriangle className="w-4 h-4" />
            Extraction & Reconciliation Warnings ({warnings.length})
          </div>
          {warnings.map((w) => (
            <div key={w.id} className="text-xs text-amber-800">
              <span className="font-mono font-semibold">[Page {w.page_number ?? '—'} · {w.warning_type}]</span>{' '}
              {w.message}
            </div>
          ))}
        </div>
      )}

      <div className="grid lg:grid-cols-2 gap-5">
        {/* Left: Original Page Evidence Viewer */}
        <div className="bg-white rounded-xl border border-slate-200 shadow-sm flex flex-col overflow-hidden">
          <div className="px-4 py-3 border-b border-slate-200 flex items-center justify-between bg-slate-50">
            <span className="text-xs font-semibold text-slate-800">
              Original Document Page {pageNum} of {totalPages}
            </span>
            <div className="flex items-center gap-1">
              <button
                onClick={() => goPage(pageNum - 1)}
                disabled={pageNum <= 1}
                className="p-1 rounded border border-slate-300 bg-white disabled:opacity-40"
              >
                <ChevronLeft className="w-4 h-4" />
              </button>
              <button
                onClick={() => goPage(pageNum + 1)}
                disabled={pageNum >= totalPages}
                className="p-1 rounded border border-slate-300 bg-white disabled:opacity-40"
              >
                <ChevronRight className="w-4 h-4" />
              </button>
            </div>
          </div>
          <div className="p-4 bg-slate-100 flex-1 min-h-[520px] flex items-center justify-center overflow-auto">
            {imageUrl ? (
              <img
                src={imageUrl}
                alt={`Page ${pageNum}`}
                className="max-w-full shadow border border-slate-300 bg-white"
              />
            ) : (
              <div className="text-xs text-slate-500">
                {imgError || 'Preview unavailable for this document state.'}
              </div>
            )}
          </div>
        </div>

        {/* Right: Transcription, Structured Data, Provenance & Job History */}
        <div className="bg-white rounded-xl border border-slate-200 shadow-sm flex flex-col overflow-hidden">
          <div className="px-4 pt-3 border-b border-slate-200 flex gap-4 text-xs font-medium">
            {[
              { id: 'transcription', label: 'Page Transcription' },
              { id: 'structured', label: 'Structured Data & Tables' },
              { id: 'provenance', label: 'Provenance & Jobs' },
            ].map((t) => (
              <button
                key={t.id}
                onClick={() => setTab(t.id)}
                className={`pb-2.5 border-b-2 transition-colors ${
                  tab === t.id ? 'border-blue-600 text-blue-700' : 'border-transparent text-slate-500 hover:text-slate-800'
                }`}
              >
                {t.label}
              </button>
            ))}
          </div>

          <div className="p-4 overflow-y-auto max-h-[580px] space-y-4 text-xs">
            {tab === 'transcription' && currentPage && (
              <>
                <div className="flex flex-wrap gap-2 text-[11px]">
                  <span className="px-2 py-0.5 rounded bg-slate-100 border border-slate-200">
                    Method: <strong>{currentPage.extraction_method}</strong>
                  </span>
                  <span className="px-2 py-0.5 rounded bg-slate-100 border border-slate-200">
                    OCR Invoked: <strong>{currentPage.ocr_invoked ? `Yes (${currentPage.ocr_engine})` : 'No (selectable text)'}</strong>
                  </span>
                  {currentPage.ocr_confidence !== null && (
                    <span className="px-2 py-0.5 rounded bg-slate-100 border border-slate-200">
                      OCR Conf: <strong>{currentPage.ocr_confidence}</strong>
                    </span>
                  )}
                  {currentPage.rotation_applied !== 0 && (
                    <span className="px-2 py-0.5 rounded bg-amber-50 border border-amber-200 text-amber-800">
                      Auto-rotated: {currentPage.rotation_applied}°
                    </span>
                  )}
                </div>
                <pre className="whitespace-pre-wrap font-mono text-[11px] bg-slate-50 p-3 rounded-lg border border-slate-200 text-slate-800 leading-relaxed">
                  {currentPage.normalized_text || '(No text extracted on this page)'}
                </pre>
              </>
            )}

            {tab === 'structured' && (
              <div className="space-y-4">
                {invoices.map((inv) => (
                  <div key={inv.id} className="border border-slate-200 rounded-lg p-3 space-y-3">
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-slate-900 uppercase">
                        {inv.document_subtype} · {inv.invoice_number || 'Unnumbered'}
                      </span>
                      {inv.total_mismatch_flag ? (
                        <span className="px-2 py-0.5 rounded bg-amber-100 text-amber-900 font-semibold">
                          Total Mismatch Flagged
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1 text-emerald-700 font-medium">
                          <FileCheck2 className="w-3.5 h-3.5" /> Reconciled
                        </span>
                      )}
                    </div>
                    <div className="grid grid-cols-2 gap-2 text-[11px] bg-slate-50 p-2.5 rounded">
                      <div><strong>Vendor/Supplier:</strong> {inv.vendor_name ?? 'null'}</div>
                      <div><strong>Vendor GSTIN:</strong> {inv.vendor_gstin ?? 'null'}</div>
                      <div><strong>Manufacturer:</strong> {inv.manufacturer_name ?? 'null'}</div>
                      <div><strong>Manufacturer GSTIN:</strong> {inv.manufacturer_gstin ?? 'null'}</div>
                      <div><strong>Bill To:</strong> {inv.bill_to_name ?? 'null'}</div>
                      <div><strong>Reference:</strong> {inv.reference_number ?? 'null'}</div>
                      <div><strong>Date / Currency:</strong> {inv.invoice_date ?? 'null'} / {inv.currency ?? 'null'}</div>
                      <div>
                        <strong>Printed Total:</strong> {inv.displayed_total ?? 'null'} |{' '}
                        <strong>Calc Line Sum:</strong> {inv.calculated_line_total ?? 'null'}
                      </div>
                    </div>

                    {inv.line_items?.length > 0 && (
                      <div className="overflow-x-auto">
                        <table className="w-full text-[11px] border border-slate-200">
                          <thead className="bg-slate-100">
                            <tr>
                              <th className="p-1.5 text-left">Pg</th>
                              <th className="p-1.5 text-left">Description</th>
                              <th className="p-1.5 text-right">Qty</th>
                              <th className="p-1.5 text-right">Rate</th>
                              <th className="p-1.5 text-right">Amount</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-100">
                            {inv.line_items.map((li) => (
                              <tr key={li.id}>
                                <td className="p-1.5">{li.page_number}</td>
                                <td className="p-1.5">{li.description}</td>
                                <td className="p-1.5 text-right">{li.quantity === null ? 'null' : li.quantity}</td>
                                <td className="p-1.5 text-right">{li.unit_price === null ? 'null' : li.unit_price}</td>
                                <td className="p-1.5 text-right">{li.amount === null ? 'null' : li.amount}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>
                ))}

                {currentPage?.tables_json?.length > 0 && (
                  <div className="space-y-3">
                    <div className="font-semibold text-slate-800">
                      Page {currentPage.page_number} Extracted Tables ({currentPage.tables_json.length})
                    </div>
                    {currentPage.tables_json.map((tbl, idx) => (
                      <div key={idx} className="overflow-x-auto border border-slate-200 rounded">
                        <table className="w-full text-[11px]">
                          <thead className="bg-slate-100">
                            <tr>
                              {tbl.headers.map((h, hIdx) => (
                                <th key={hIdx} className="p-1.5 text-left font-medium">{h}</th>
                              ))}
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-100">
                            {tbl.rows.slice(0, 30).map((r, rIdx) => (
                              <tr key={rIdx}>
                                {r.cells.map((c, cIdx) => (
                                  <td key={cIdx} className="p-1.5">{c}</td>
                                ))}
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    ))}
                  </div>
                )}

                {invoices.length === 0 && (!currentPage?.tables_json || currentPage.tables_json.length === 0) && (
                  <pre className="bg-slate-50 p-3 rounded border border-slate-200 text-[11px] overflow-x-auto">
                    {JSON.stringify(structured_data, null, 2)}
                  </pre>
                )}
              </div>
            )}

            {tab === 'provenance' && (
              <div className="space-y-4">
                <div>
                  <h3 className="font-semibold text-slate-800 mb-2">Field Provenance</h3>
                  <pre className="bg-slate-50 p-3 rounded border border-slate-200 text-[11px] overflow-x-auto">
                    {JSON.stringify(invoices.map((i) => i.provenance_json), null, 2)}
                  </pre>
                </div>
                <div>
                  <h3 className="font-semibold text-slate-800 mb-2">Background Job History</h3>
                  <pre className="bg-slate-50 p-3 rounded border border-slate-200 text-[11px] overflow-x-auto">
                    {JSON.stringify(statusInfo?.jobs || [], null, 2)}
                  </pre>
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
