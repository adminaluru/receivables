// Upload one or more receipts (photos or PDFs). The API returns immediately (202); AI reading runs in
// the background, so this page polls each receipt until it is ready for review.
// On a phone or tablet, "Take photo" opens the back camera straight away (one photo per tap); the
// photo then goes through the same upload as a chosen file.
import { useEffect, useRef, useState } from 'react'
import type { ChangeEvent, DragEvent } from 'react'
import {
  Alert, Box, Button, Card, CardContent, LinearProgress, List, ListItem, ListItemText, Stack, Typography,
  useMediaQuery,
} from '@mui/material'
import CloudUploadIcon from '@mui/icons-material/CloudUpload'
import PhotoCameraIcon from '@mui/icons-material/PhotoCamera'
import { Link as RouterLink } from 'react-router-dom'
import { api } from '../api/client'
import type { ReceiptStatus } from '../api/types'
import { StatusChip } from '../components/common'
import { PageHeader } from '../components/PageHeader'

interface Tracked {
  key: string
  name: string
  receiptId?: number
  status?: ReceiptStatus
  duplicate?: boolean
  error?: string
}

const POLL_MS = 3000
const ACCEPT = 'image/jpeg,image/png,image/webp,application/pdf,.pdf'
// The camera: any image type, so phones offer the camera; they send the photo as a JPEG.
const CAMERA_ACCEPT = 'image/*'
// A touch screen as the main pointer: phones and tablets, where a camera is at hand.
const TOUCH_SCREEN = '(pointer: coarse)'

export function UploadPage() {
  const [items, setItems] = useState<Tracked[]>([])
  const [dragOver, setDragOver] = useState(false)
  const inputRef = useRef<HTMLInputElement>(null)
  const cameraRef = useRef<HTMLInputElement>(null)
  const touchScreen = useMediaQuery(TOUCH_SCREEN)

  const update = (key: string, patch: Partial<Tracked>) =>
    setItems((prev) => prev.map((it) => (it.key === key ? { ...it, ...patch } : it)))

  /** `label`: the name shown in the list (camera photos all arrive as "image.jpg"). */
  async function uploadFiles(files: FileList | File[], label?: string) {
    for (const file of Array.from(files)) {
      const key = `${file.name}-${file.size}-${Date.now()}-${Math.random()}`
      setItems((prev) => [{ key, name: label ?? file.name }, ...prev])
      try {
        const res = await api.uploadReceipt(file)
        update(key, { receiptId: res.receipt_id, status: res.status, duplicate: res.duplicate })
      } catch (err) {
        update(key, { error: err instanceof Error ? err.message : 'Upload failed' })
      }
    }
  }

  // Poll receipts still being read by the AI.
  const processingIds = items.filter((i) => i.status === 'processing' && i.receiptId).map((i) => i.receiptId!)
  const pollKey = processingIds.join(',')
  useEffect(() => {
    if (!pollKey) return
    const timer = setInterval(async () => {
      for (const id of pollKey.split(',').map(Number)) {
        try {
          const r = await api.getReceipt(id)
          setItems((prev) => prev.map((it) => (it.receiptId === id ? { ...it, status: r.status } : it)))
        } catch {
          /* transient error: try again on the next tick */
        }
      }
    }, POLL_MS)
    return () => clearInterval(timer)
  }, [pollKey])

  const onPick = (e: ChangeEvent<HTMLInputElement>) => {
    if (e.target.files) void uploadFiles(e.target.files)
    e.target.value = ''
  }
  const onPhoto = (e: ChangeEvent<HTMLInputElement>) => {
    const taken = new Date().toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })
    if (e.target.files) void uploadFiles(e.target.files, `Photo taken at ${taken}`)
    e.target.value = ''  // the same tap can take the next photo
  }
  const onDrop = (e: DragEvent) => {
    e.preventDefault()
    setDragOver(false)
    void uploadFiles(e.dataTransfer.files)
  }

  return (
    <Stack spacing={2}>
      <PageHeader title="Upload receipts" subtitle="Add photos or PDFs of your receipts. The AI reads each one; you review it before it counts." />
      <Card
        variant="outlined"
        onDragOver={(e) => { e.preventDefault(); setDragOver(true) }}
        onDragLeave={() => setDragOver(false)}
        onDrop={onDrop}
        sx={{ borderStyle: 'dashed', borderWidth: 2, borderColor: dragOver ? 'primary.main' : 'divider' }}
      >
        <CardContent sx={{ textAlign: 'center', py: 5 }}>
          <CloudUploadIcon color="primary" sx={{ fontSize: 48 }} />
          <Typography sx={{ mt: 1 }}>
            {touchScreen ? 'Take a photo of a receipt, or' : 'Drag photos or PDFs here, or'}
          </Typography>
          <Stack direction="row" spacing={1.5} useFlexGap sx={{ mt: 1, justifyContent: 'center', flexWrap: 'wrap' }}>
            {touchScreen && (
              <Button variant="contained" startIcon={<PhotoCameraIcon />} onClick={() => cameraRef.current?.click()}>
                Take photo
              </Button>
            )}
            <Button variant={touchScreen ? 'outlined' : 'contained'} onClick={() => inputRef.current?.click()}>
              Choose files
            </Button>
          </Stack>
          <input ref={inputRef} type="file" accept={ACCEPT} multiple hidden onChange={onPick} />
          <input ref={cameraRef} type="file" accept={CAMERA_ACCEPT} capture="environment" hidden onChange={onPhoto}
            aria-label="Take photo" data-testid="camera-input" />
          <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 1 }}>
            JPEG, PNG, WEBP or PDF (the AI reads the first page) · up to 10 MB each
          </Typography>
        </CardContent>
      </Card>

      {items.length > 0 && (
        <Card variant="outlined">
          <List dense>
            {items.map((it) => (
              <ListItem
                key={it.key}
                secondaryAction={
                  it.receiptId && (it.status === 'needs_review' || it.status === 'failed' || it.status === 'confirmed') ? (
                    <Button size="small" component={RouterLink} to={`/receipts/${it.receiptId}`}>
                      {it.status === 'confirmed' ? 'View' : it.status === 'failed' ? 'Enter manually' : 'Review'}
                    </Button>
                  ) : undefined
                }
              >
                <ListItemText
                  primary={
                    <Stack direction="row" spacing={1} sx={{ alignItems: 'center' }}>
                      <span>{it.name}</span>
                      {it.status && <StatusChip status={it.status} />}
                    </Stack>
                  }
                  secondary={
                    it.error ? <Box component="span" sx={{ color: 'error.main' }}>{it.error}</Box>
                      : it.duplicate ? 'Already uploaded — showing the existing receipt'
                      : it.status === 'processing' ? <LinearProgress sx={{ mt: 1, maxWidth: 240 }} />
                      : !it.status ? 'Uploading…' : undefined
                  }
                />
              </ListItem>
            ))}
          </List>
        </Card>
      )}
      <Alert severity="info">
        Reading a receipt with the local AI model can take up to a minute or two. You can leave this page — the
        receipt will wait for you under Expenses.
      </Alert>
    </Stack>
  )
}
