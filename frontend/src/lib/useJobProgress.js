import { useEffect, useState } from 'react'
import { openJobStream } from './jobStream.js'
import { getToken as defaultGetToken } from './authToken.js'
import { connectionOf, initialProgress, reduceProgress } from './jobProgress.js'

// Live progress of a job: { status, stage, pct, events, connection, questions, refund,
// errorCode }. With no jobId nothing is opened. The stream closes on unmount, when the
// jobId changes, and at a terminal event.
export function useJobProgress(jobId, { getToken = defaultGetToken, open = openJobStream } = {}) {
  const [progress, setProgress] = useState(initialProgress)
  const [connection, setConnection] = useState('live')

  useEffect(() => {
    setProgress(initialProgress)
    setConnection('live')
    if (!jobId) return undefined
    const stream = open({
      jobId,
      getToken,
      onEvent: (ev) => setProgress((p) => reduceProgress(p, ev)),
      onState: (s) => { if (s !== 'closed') setConnection(connectionOf(s)) },
    })
    return () => stream.close()
  }, [jobId])

  return { ...progress, connection }
}
