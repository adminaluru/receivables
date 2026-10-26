import { useEffect, useState } from 'react'
import { Box, Button, Chip, CircularProgress, Stack, Typography } from '@mui/material'
import DescriptionOutlinedIcon from '@mui/icons-material/DescriptionOutlined'
import DownloadOutlinedIcon from '@mui/icons-material/DownloadOutlined'
import OpenInNewIcon from '@mui/icons-material/OpenInNew'
import PictureAsPdfOutlinedIcon from '@mui/icons-material/PictureAsPdfOutlined'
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
      <Typography variant="h4" sx={{ fontFamily: (t) => t.typography.mono.fontFamily, fontWeight: 500, fontVariantNumeric: 'tabular-nums', color: warn ? 'warning.dark' : undefined }}>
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

interface AuthFileProps {
  /** Fetches the file with the auth header. */
  load: () => Promise<Blob>
  /** Changes whenever `load` would fetch a different file. */
  cacheKey: string
  /** Alt text, and the file name used for Download. */
  alt: string
  /** Small tile: PDFs and Word files show an icon instead of the document. */
  thumbnail?: boolean
  sx?: SxProps<Theme>
}

/** File endpoints need the auth header, so fetch as a blob and show it via an object URL.
 * Images are shown as images, PDFs in the browser's PDF viewer, anything else (Word) as a
 * card with a Download button. */
export function AuthFile({ load, cacheKey, alt, thumbnail, sx }: AuthFileProps) {
  const [file, setFile] = useState<{ url: string; type: string } | null>(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    let objectUrl: string | null = null
    let cancelled = false
    setFile(null)
    setFailed(false)
    load()
      .then((blob) => {
        if (cancelled) return
        objectUrl = URL.createObjectURL(blob)
        setFile({ url: objectUrl, type: blob.type })
      })
      .catch(() => !cancelled && setFailed(true))
    return () => {
      cancelled = true
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
    // `load` is a new function on every render; `cacheKey` says when the file really changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cacheKey])

  if (failed) return <Typography color="text.secondary">File unavailable</Typography>
  if (!file) return <CircularProgress size={24} />
  const frame = { width: '100%', borderRadius: 1, bgcolor: 'grey.100' }
  if (file.type.startsWith('image/')) {
    return <Box component="img" src={file.url} alt={alt} sx={{ ...frame, maxHeight: '75vh', objectFit: 'contain', ...sx } as SxProps<Theme>} />
  }

  const isPdf = file.type === 'application/pdf'
  const kind = isPdf ? 'PDF' : 'Word document'
  if (thumbnail || !isPdf) {
    const Icon = isPdf ? PictureAsPdfOutlinedIcon : DescriptionOutlinedIcon
    return (
      <Stack spacing={1} sx={{ ...frame, alignItems: 'center', justifyContent: 'center', p: 2, minHeight: 140, ...sx } as SxProps<Theme>}>
        <Icon color={isPdf ? 'error' : 'primary'} sx={{ fontSize: thumbnail ? 48 : 64 }} />
        <Typography variant="body2" color="text.secondary">{kind}</Typography>
        {!thumbnail && <Typography variant="body2" sx={{ wordBreak: 'break-all', textAlign: 'center' }}>{alt}</Typography>}
        {!thumbnail && (
          <Button variant="contained" startIcon={<DownloadOutlinedIcon />} href={file.url} download={alt}>Download</Button>
        )}
      </Stack>
    )
  }
  return (
    <Stack spacing={1}>
      <Box component="iframe" src={file.url} title={alt} sx={{ ...frame, border: 0, height: '75vh', ...sx } as SxProps<Theme>} />
      <Stack direction="row" spacing={1}>
        <Button size="small" startIcon={<OpenInNewIcon />} href={file.url} target="_blank" rel="noopener">Open in new tab</Button>
        <Button size="small" startIcon={<DownloadOutlinedIcon />} href={file.url} download={alt}>Download</Button>
      </Stack>
    </Stack>
  )
}

export function ReceiptImage({ receiptId }: { receiptId: number }) {
  return <AuthFile load={() => api.receiptImage(receiptId)} cacheKey={`receipt-${receiptId}`} alt="Receipt" />
}
