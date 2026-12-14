import { useState, useEffect } from 'react'
import { api } from '../api.js'
import { errorMessage } from '../lib/apiErrors.js'

const TIERS = [
  { name: 'Starter',  credits: 50,  cvs: '~5 CVs',  price: '৳ 99',  desc: '' },
  { name: 'Popular',  credits: 150, cvs: '~15 CVs', price: '৳ 249', desc: 'Best value', featured: true },
  { name: 'Pro',      credits: 500, cvs: '~50 CVs', price: '৳ 699', desc: '' },
]

const HISTORY_FAILED = 'Could not load your history.'

// Holds and releases leave the balance alone, so they show the held change instead.
function TxnAmount({ amount, heldChange }) {
  if (!amount && heldChange) {
    return (
      <span style={{ fontSize: 13, color: 'var(--muted)' }}>
        {Math.abs(heldChange)} {heldChange > 0 ? 'held' : 'released'}
      </span>
    )
  }
  const pos = amount > 0
  return (
    <span className={pos ? 'txn-amount-pos' : 'txn-amount-neg'}>
      {pos ? '+' : ''}{amount ?? 0}
    </span>
  )
}

export default function BillingTab({ token }) {
  const [account, setAccount] = useState(null)
  const [transactions, setTransactions] = useState([])
  const [nextCursor, setNextCursor] = useState(null)
  const [historyError, setHistoryError] = useState('')
  const [loading, setLoading] = useState(true)
  const [loadingMore, setLoadingMore] = useState(false)

  async function fetchPage(cursor) {
    try {
      const res = await api.getLedger(token, cursor)
      if (!res.ok) {
        setHistoryError(errorMessage(res, HISTORY_FAILED))
        return
      }
      setHistoryError('')
      setTransactions(prev => (cursor ? [...prev, ...res.data.items] : res.data.items))
      setNextCursor(res.data.next_cursor)
    } catch {
      setHistoryError(HISTORY_FAILED)
    }
  }

  useEffect(() => {
    const balance = api.getBalance(token)
      .then(({ data, ok }) => { if (ok) setAccount(data) })
      .catch(() => {})
    Promise.all([balance, fetchPage(null)]).then(() => setLoading(false))
  }, [token])

  async function handleLoadMore() {
    setLoadingMore(true)
    await fetchPage(nextCursor)
    setLoadingMore(false)
  }

  if (loading) return <div className="page" style={{ color: 'var(--muted)' }}>Loading…</div>

  return (
    <div className="page">
      <h2 className="page-title">Billing</h2>
      <p className="page-sub">Credits are used each time you generate a CV.</p>

      {/* ── Balance ────────────────────────────────────────────────────────── */}
      <div style={{ display: 'flex', gap: 12, marginBottom: 28 }}>
        <div className="score-cell" style={{ flex: 'none', minWidth: 140 }}>
          <div className="score-value">{account?.balance ?? '—'}</div>
          <div className="score-label">Your balance</div>
        </div>
        {account?.held > 0 && (
          <div className="score-cell" style={{ flex: 'none', minWidth: 140 }}>
            <div className="score-value">{account.held}</div>
            <div className="score-label">Held for running CVs</div>
          </div>
        )}
        <div className="score-cell" style={{ flex: 'none', minWidth: 140 }}>
          <div className="score-value">{account?.cost_per_cv ?? '—'}</div>
          <div className="score-label">Standard CV price</div>
        </div>
      </div>

      {/* ── Tiers ──────────────────────────────────────────────────────────── */}
      <div className="section-title">Buy credits</div>
      {account?.buy_credits_live ? (
        <div className="tier-grid">
          {TIERS.map(t => (
            <div key={t.name} className={`tier-card${t.featured ? ' featured' : ''}`}>
              <div className="tier-name">{t.name}{t.desc ? ` · ${t.desc}` : ''}</div>
              <div className="tier-price">{t.price}</div>
              <div className="tier-coins">{t.credits} credits &mdash; {t.cvs}</div>
              <button className="btn btn-secondary btn-full" disabled style={{ fontSize: 13 }}>
                Coming soon
              </button>
            </div>
          ))}
        </div>
      ) : (
        <div className="card" style={{ marginBottom: 12 }}>
          <button className="btn btn-secondary btn-full" disabled style={{ fontSize: 13 }}>
            Buy credits — coming soon
          </button>
        </div>
      )}
      <p style={{ fontSize: 13, color: 'var(--muted)', marginBottom: 28 }}>
        bKash and Nagad payments coming soon. Contact us to top up manually in the meantime.
      </p>

      {/* ── Transactions ───────────────────────────────────────────────────── */}
      <div className="section-title">Transaction history</div>
      {historyError && <div className="alert alert-error">{historyError}</div>}
      {transactions.length === 0 ? (
        !historyError && (
          <div className="empty-state" style={{ padding: '24px 0' }}>
            <p>No transactions yet.</p>
          </div>
        )
      ) : (
        <div className="card" style={{ padding: '4px 20px' }}>
          {transactions.map(t => (
            <div key={t.id} className="txn-row">
              <span style={{ flex: 1, fontSize: 14 }}>{t.description || 'Transaction'}</span>
              <span style={{ fontSize: 12, color: 'var(--muted)', marginRight: 16 }}>
                {(t.created_at || '').slice(0, 10)}
              </span>
              <TxnAmount amount={t.amount} heldChange={t.held_change} />
            </div>
          ))}
        </div>
      )}
      {nextCursor && (
        <button
          className="btn btn-secondary btn-full"
          style={{ marginTop: 12 }}
          disabled={loadingMore}
          onClick={handleLoadMore}
        >
          {loadingMore ? 'Loading…' : 'Load more'}
        </button>
      )}
    </div>
  )
}
