import React, { createContext, useCallback, useContext, useEffect, useState } from 'react'
import { api, getStoredToken, setStoredToken } from '../api/client'

const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null)
  const [firms, setFirms] = useState([])
  const [activeFirmId, setActiveFirmId] = useState(() => localStorage.getItem('pd_firm_id') || '')
  const [clients, setClients] = useState([])
  const [activeClientId, setActiveClientId] = useState(() => localStorage.getItem('pd_client_id') || '')
  const [loading, setLoading] = useState(true)

  const refreshContext = useCallback(async () => {
    const token = getStoredToken()
    if (!token) {
      setUser(null)
      setFirms([])
      setClients([])
      setLoading(false)
      return
    }
    try {
      const me = await api.me()
      setUser(me.user)
      setFirms(me.firms)
      const savedFirm = localStorage.getItem('pd_firm_id')
      const resolvedFirm = me.firms.find((f) => f.id === savedFirm) || me.firms[0] || null
      if (resolvedFirm) {
        setActiveFirmId(resolvedFirm.id)
        localStorage.setItem('pd_firm_id', resolvedFirm.id)
        const ws = await api.listClients(resolvedFirm.id)
        setClients(ws)
        const savedClient = localStorage.getItem('pd_client_id')
        const resolvedClient = ws.find((c) => c.id === savedClient) || ws[0] || null
        if (resolvedClient) {
          setActiveClientId(resolvedClient.id)
          localStorage.setItem('pd_client_id', resolvedClient.id)
        } else {
          setActiveClientId('')
          localStorage.removeItem('pd_client_id')
        }
      } else {
        setActiveFirmId('')
        setClients([])
        setActiveClientId('')
      }
    } catch {
      setStoredToken(null)
      setUser(null)
      setFirms([])
      setClients([])
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    refreshContext()
  }, [refreshContext])

  const selectFirm = useCallback(async (firmId) => {
    setActiveFirmId(firmId)
    localStorage.setItem('pd_firm_id', firmId)
    const ws = await api.listClients(firmId)
    setClients(ws)
    const nextClient = ws[0] || null
    if (nextClient) {
      setActiveClientId(nextClient.id)
      localStorage.setItem('pd_client_id', nextClient.id)
    } else {
      setActiveClientId('')
      localStorage.removeItem('pd_client_id')
    }
  }, [])

  const selectClient = useCallback((clientId) => {
    setActiveClientId(clientId)
    if (clientId) {
      localStorage.setItem('pd_client_id', clientId)
    } else {
      localStorage.removeItem('pd_client_id')
    }
  }, [])

  const refreshClients = useCallback(async (firmIdOverride) => {
    const fId = firmIdOverride || activeFirmId
    if (!fId) return []
    const ws = await api.listClients(fId)
    setClients(ws)
    return ws
  }, [activeFirmId])

  const loginWithAuthResponse = useCallback(async (authResp) => {
    setStoredToken(authResp.access_token)
    setUser(authResp.user)
    setFirms(authResp.firms)
    const firstFirm = authResp.firms[0] || null
    if (firstFirm) {
      await selectFirm(firstFirm.id)
    } else {
      setActiveFirmId('')
      setClients([])
      setActiveClientId('')
    }
  }, [selectFirm])

  const logout = useCallback(() => {
    setStoredToken(null)
    localStorage.removeItem('pd_firm_id')
    localStorage.removeItem('pd_client_id')
    setUser(null)
    setFirms([])
    setClients([])
    setActiveFirmId('')
    setActiveClientId('')
  }, [])

  const activeFirm = firms.find((f) => f.id === activeFirmId) || null
  const activeClient = clients.find((c) => c.id === activeClientId) || null

  return (
    <AuthContext.Provider
      value={{
        user,
        firms,
        activeFirm,
        clients,
        activeClient,
        loading,
        selectFirm,
        selectClient,
        refreshClients,
        refreshContext,
        loginWithAuthResponse,
        logout,
      }}
    >
      {children}
    </AuthContext.Provider>
  )
}

export function useAuth() {
  return useContext(AuthContext)
}
