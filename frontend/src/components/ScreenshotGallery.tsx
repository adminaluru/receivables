// Thumbnails of timesheet attachments (screenshots, PDFs, Word documents); click one to open it. Shared by the user's
// timesheet page (with Remove) and the admin's approval page (read-only).
import { useState } from 'react'
import { Box, Button, Card, CardActions, CardContent, Dialog, DialogActions, DialogContent, Typography } from '@mui/material'
import type { TimesheetAttachment } from '../api/types'
import { AuthFile } from './common'

interface Props {
  attachments: TimesheetAttachment[]
  /** Fetches one attached file (user or admin endpoint). */
  load: (attachmentId: number) => Promise<Blob>
  /** Prefix that makes file cache keys unique to this week/user. */
  cachePrefix: string
  /** Shows a Remove button on each file; omit for read-only. */
  onRemove?: (attachmentId: number) => void
}

export function ScreenshotGallery({ attachments, load, cachePrefix, onRemove }: Props) {
  const [open, setOpen] = useState<TimesheetAttachment | null>(null)

  if (attachments.length === 0) return <Typography color="text.secondary">No files attached.</Typography>

  return (
    <>
      <Box sx={{ display: 'grid', gap: 1.5, gridTemplateColumns: 'repeat(auto-fill, minmax(160px, 1fr))' }}>
        {attachments.map((a) => (
          <Card key={a.id} variant="outlined">
            <CardContent sx={{ p: 1, cursor: 'zoom-in' }} onClick={() => setOpen(a)}>
              <AuthFile load={() => load(a.id)} cacheKey={`${cachePrefix}-${a.id}`} alt={a.original_filename || 'Timesheet attachment'}
                thumbnail sx={{ height: 140, objectFit: 'cover' }} />
              <Typography variant="caption" noWrap sx={{ display: 'block', mt: 0.5 }}>{a.original_filename || 'Attachment'}</Typography>
            </CardContent>
            {onRemove && (
              <CardActions sx={{ pt: 0 }}>
                <Button size="small" color="error" onClick={() => onRemove(a.id)}>Remove</Button>
              </CardActions>
            )}
          </Card>
        ))}
      </Box>

      <Dialog open={open !== null} onClose={() => setOpen(null)} maxWidth="lg" fullWidth>
        <DialogContent>
          {open && (
            <AuthFile load={() => load(open.id)} cacheKey={`${cachePrefix}-${open.id}-full`} alt={open.original_filename || 'Timesheet attachment'}
              sx={{ maxHeight: '80vh' }} />
          )}
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setOpen(null)}>Close</Button>
        </DialogActions>
      </Dialog>
    </>
  )
}
