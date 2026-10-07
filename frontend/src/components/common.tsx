import { useEffect, useState } from 'react'
import { Box, Chip, CircularProgress, Typography } from '@mui/material'
import type { SxProps, Theme } from '@mui/material'
import { api } from '../api/client'
import type { ReceiptStatus, TimesheetStatus } from '../api/types'
import { formatMinutes, formatPay } from '../utils/format'

type ChipColor = 'default' | 'info' | 'warning' | 'success' | 'error'

const STATUS: Record<ReceiptStatus, { label: string; color: ChipColor }> = {
  processing: { label: 'Reading…', color: 'info' },
  needs_review: { label: 'Needs review', color: 'warning' },
  confirmed: { label: 'Confirmed', color: 'success' },
  failed: { label: 'Failed', color: 'error' },
}

export function StatusChip({ status }: { status: ReceiptStatus }) {
  const s = STATUS[status]
  return <Chip size="small" label={s.label} color={s.color} variant="outlined" />
}

export function SubmittedChip() {
  return <Chip size="small" label="Submitted" color="info" />
}

const TIMESHEET_STATUS: Record<TimesheetStatus, { label: string; color: ChipColor }> = {
  draft: { label: 'Not submitted', color: 'default' },
  submitted: { label: 'Waiting for approval', color: 'info' },
  approved: { label: 'Approved', color: 'success' },
  returned: { label: 'Sent back', color: 'warning' },
}

export function TimesheetStatusChip({ status }: { status: TimesheetStatus }) {
  const s = TIMESHEET_STATUS[status]
  return <Chip size="small" label={s.label} color={s.color} variant={status === 'draft' ? 'outlined' : 'filled'} />
}

function Stat({ label, value, warn }: { label: string; value: string; warn: boolean }) {
  return (
    <Box>
      <Typography variant="overline" color="text.secondary">{label}</Typography>
      <Typography variant="h4" sx={{ fontVariantNumeric: 'tabular-nums', color: warn ? 'warning.dark' : undefined }}>
        {value}
      </Typography>
    </Box>
  )
}

export function HoursStat({ label, minutes, warn = false }: { label: string; minutes: number; warn?: boolean }) {
  return <Stat label={label} value={formatMinutes(minutes)} warn={warn} />
}

/** A money figure; null (a pay rate is not set) shows as a dash. */
export function MoneyStat({ label, cents, warn = false }: { label: string; cents: number | null; warn?: boolean }) {
  return <Stat label={label} value={formatPay(cents)} warn={warn} />
}

interface AuthImageProps {
  /** Fetches the image with the auth header. */
  load: () => Promise<Blob>
  /** Changes whenever `load` would fetch a different image. */
  cacheKey: string
  alt: string
  sx?: SxProps<Theme>
}

/** Image endpoints need the auth header, so fetch as a blob and show it via an object URL. */
export function AuthImage({ load, cacheKey, alt, sx }: AuthImageProps) {
  const [url, setUrl] = useState<string | null>(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    let objectUrl: string | null = null
    let cancelled = false
    setUrl(null)
    setFailed(false)
    load()
      .then((blob) => {
        if (cancelled) return
        objectUrl = URL.createObjectURL(blob)
        setUrl(objectUrl)
      })
      .catch(() => !cancelled && setFailed(true))
    return () => {
      cancelled = true
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
    // `load` is a new function on every render; `cacheKey` says when the image really changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cacheKey])

  if (failed) return <Typography color="text.secondary">Image unavailable</Typography>
  if (!url) return <CircularProgress size={24} />
  return (
    <Box
      component="img"
      src={url}
      alt={alt}
      sx={{ width: '100%', maxHeight: '75vh', objectFit: 'contain', borderRadius: 1, bgcolor: 'grey.100', ...sx }}
    />
  )
}

export function ReceiptImage({ receiptId }: { receiptId: number }) {
  return <AuthImage load={() => api.receiptImage(receiptId)} cacheKey={`receipt-${receiptId}`} alt="Receipt" />
}
