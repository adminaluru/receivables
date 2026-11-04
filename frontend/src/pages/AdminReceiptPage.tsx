// Admin's view of one submitted receipt: the photo and what the user confirmed (read-only), and
// whether it is billed to a client (changeable, audited).
import { useEffect, useState } from 'react'
import { Alert, Box, Button, Card, CardContent, LinearProgress, Stack } from '@mui/material'
import ArrowBackIcon from '@mui/icons-material/ArrowBack'
import { useNavigate, useParams } from 'react-router-dom'
import { api } from '../api/client'
import type { ReceiptOut } from '../api/types'
import { AuthFile, SubmittedChip } from '../components/common'
import { PageHeader } from '../components/PageHeader'
import { ReceiptBillingCard } from '../components/ReceiptBillingCard'
import { ReceiptDetails } from '../components/ReceiptDetails'

export function AdminReceiptPage() {
  const params = useParams()
  const userId = Number(params.id)
  const receiptId = Number(params.receiptId)
  const navigate = useNavigate()
  const [receipt, setReceipt] = useState<ReceiptOut | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    api.userSubmittedReceipt(userId, receiptId)
      .then(setReceipt)
      .catch((e) => setError(e instanceof Error ? e.message : 'Could not load receipt'))
  }, [userId, receiptId])

  return (
    <Stack spacing={2}>
      <Button onClick={() => navigate(-1)} startIcon={<ArrowBackIcon />} sx={{ alignSelf: 'flex-start' }}>Back</Button>
      {error ? <Alert severity="error">{error}</Alert> : !receipt ? <LinearProgress /> : (
        <>
          <PageHeader title="Receipt" badge={<SubmittedChip />} subtitle="The receipt is read-only; its billing can be changed." />
          <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: { xs: '1fr', md: '5fr 7fr' }, alignItems: 'start' }}>
            <Card variant="outlined">
              <CardContent>
                <AuthFile load={() => api.userReceiptImage(userId, receiptId)} cacheKey={`admin-receipt-${userId}-${receiptId}`} alt="Receipt" />
              </CardContent>
            </Card>
            <Stack spacing={2}>
              <Card variant="outlined"><CardContent><ReceiptDetails receipt={receipt} /></CardContent></Card>
              <ReceiptBillingCard userId={userId} receiptId={receiptId} />
            </Stack>
          </Box>
        </>
      )}
    </Stack>
  )
}
