// Bulk import (Phase 3 Step 10): one Excel workbook of clients, contacts, assignments and POs.
// Download the template, upload it filled in, read the preview (every problem by sheet, row and
// column; nothing saved), then confirm. The server re-checks the same file against the preview's
// token and saves all of it in one transaction, or nothing.
import { useRef, useState } from 'react'
import type { ReactNode } from 'react'
import {
  Alert, Box, Button, Card, CardContent, Chip, LinearProgress, Stack, Table, TableBody, TableCell, TableContainer,
  TableHead, TableRow, Typography,
} from '@mui/material'
import DownloadIcon from '@mui/icons-material/Download'
import UploadFileIcon from '@mui/icons-material/UploadFile'
import { api } from '../api/client'
import type { ImportCounts, ImportIssue, ImportPreview } from '../api/types'

const message = (e: unknown, fallback: string) => (e instanceof Error ? e.message : fallback)

const COUNTS: [keyof ImportCounts, string][] = [
  ['clients', 'clients'], ['contacts', 'contacts'], ['recipient_defaults', 'default recipients'],
  ['assignments', 'assignments'], ['bill_rates', 'bill rates'], ['pos', 'POs'],
]

function countsText(counts: ImportCounts) {
  return COUNTS.map(([k, label]) => `${counts[k]} ${label}`).join(', ')
}

function saveFile(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

function Scroll({ children }: { children: ReactNode }) {
  return <TableContainer sx={{ maxHeight: 320 }}>{children}</TableContainer>
}

function Issues({ issues }: { issues: ImportIssue[] }) {
  return (
    <Scroll>
      <Table size="small" stickyHeader>
        <TableHead>
          <TableRow><TableCell>Sheet</TableCell><TableCell>Row</TableCell><TableCell>Column</TableCell><TableCell>Problem</TableCell></TableRow>
        </TableHead>
        <TableBody>
          {issues.map((e, i) => (
            <TableRow key={i}>
              <TableCell>{e.sheet || 'Workbook'}</TableCell>
              <TableCell sx={{ fontFamily: 'monospace' }}>{e.row ?? '—'}</TableCell>
              <TableCell>{e.column || '—'}</TableCell>
              <TableCell>{e.message}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </Scroll>
  )
}

export function BulkImport({ onImported }: { onImported: () => void }) {
  const input = useRef<HTMLInputElement>(null)
  const [file, setFile] = useState<File | null>(null)
  const [preview, setPreview] = useState<ImportPreview | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  async function template() {
    setError('')
    try {
      saveFile(await api.importTemplate(), 'hourwisely-import-template.xlsx')
    } catch (e) {
      setError(message(e, 'Could not download the template'))
    }
  }

  async function check(chosen: File) {
    setFile(chosen)
    setPreview(null)
    setNotice('')
    setError('')
    setBusy(true)
    try {
      setPreview(await api.previewImport(chosen))
    } catch (e) {
      setError(message(e, 'Could not read the workbook'))
    } finally {
      setBusy(false)
    }
  }

  async function confirm() {
    if (!file || !preview?.preview_token) return
    setBusy(true)
    setError('')
    try {
      const r = await api.confirmImport(file, preview.preview_token)
      setNotice(`Imported: ${countsText(r.counts)}. It is recorded in the audit log.`)
      setPreview(null)
      setFile(null)
      onImported()
    } catch (e) {
      setError(message(e, 'Could not import the workbook'))
    } finally {
      setBusy(false)
    }
  }

  function reset() {
    setPreview(null)
    setFile(null)
    setError('')
  }

  const ok = preview !== null && preview.errors.length === 0 && preview.preview_token !== ''
  return (
    <Card>
      <CardContent>
        <Typography variant="h6">Import from Excel</Typography>
        <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
          Add many clients, contacts, assignments and POs at once. The import only adds; it never changes what is
          already here and never creates sign-in accounts. Nothing is saved until you confirm, and nothing at all if
          any row has a problem.
        </Typography>
        <input ref={input} type="file" hidden
          accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
          onChange={(e) => {
            const chosen = e.target.files?.[0]
            e.target.value = ''
            if (chosen) void check(chosen)
          }} />
        <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1.5} sx={{ mb: 1.5 }}>
          <Button variant="outlined" startIcon={<DownloadIcon />} onClick={() => void template()}>Download the template</Button>
          <Button variant="outlined" startIcon={<UploadFileIcon />} disabled={busy} onClick={() => input.current?.click()}>
            {file ? 'Choose another workbook' : 'Upload a filled-in workbook'}
          </Button>
        </Stack>
        {busy && <LinearProgress sx={{ mb: 1.5 }} />}
        {error && <Alert severity="error" sx={{ mb: 1.5 }} onClose={() => setError('')}>{error}</Alert>}
        {notice && <Alert severity="success" sx={{ mb: 1.5 }} onClose={() => setNotice('')}>{notice}</Alert>}

        {preview && file && (
          <Stack spacing={2}>
            <Alert severity={ok ? 'info' : 'error'}>
              {ok
                ? `Preview of ${file.name}: nothing has been saved yet. Confirming adds ${countsText(preview.counts)}.`
                : `${preview.errors.length} problem${preview.errors.length === 1 ? '' : 's'} in ${file.name}. `
                  + 'Nothing will be saved until every row is fixed: correct the workbook and upload it again.'}
            </Alert>
            {preview.errors.length > 0 && <Issues issues={preview.errors} />}
            {preview.warnings.length > 0 && (
              <Box>
                <Typography variant="subtitle2" gutterBottom>
                  Check these ({preview.warnings.length}): they don't stop the import
                </Typography>
                <Issues issues={preview.warnings} />
              </Box>
            )}
            {preview.created.length > 0 && (
              <Box>
                <Typography variant="subtitle2" gutterBottom>
                  {ok ? 'Will be added' : 'The rows without problems would add'} ({preview.created.length})
                </Typography>
                <Scroll>
                  <Table size="small" stickyHeader>
                    <TableHead>
                      <TableRow><TableCell>Sheet</TableCell><TableCell>Row</TableCell><TableCell>What</TableCell></TableRow>
                    </TableHead>
                    <TableBody>
                      {preview.created.map((c) => (
                        <TableRow key={`${c.sheet}-${c.row}`}>
                          <TableCell><Chip size="small" label={c.sheet} /></TableCell>
                          <TableCell sx={{ fontFamily: 'monospace' }}>{c.row}</TableCell>
                          <TableCell>{c.label}</TableCell>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                </Scroll>
              </Box>
            )}
            <Stack direction="row" spacing={1.5}>
              <Button variant="contained" disabled={busy || !ok} onClick={() => void confirm()}>Confirm and import</Button>
              <Button disabled={busy} onClick={reset}>Cancel</Button>
            </Stack>
          </Stack>
        )}
      </CardContent>
    </Card>
  )
}
