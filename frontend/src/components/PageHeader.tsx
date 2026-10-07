// Consistent page top: title, optional subtitle and status chip, actions on the right.
import type { ReactNode } from 'react'
import { Stack, Typography } from '@mui/material'

interface Props {
  title: ReactNode
  subtitle?: ReactNode
  /** Shown next to the title (e.g. a status chip). */
  badge?: ReactNode
  /** Buttons on the right; they wrap below the title on small screens. */
  actions?: ReactNode
}

export function PageHeader({ title, subtitle, badge, actions }: Props) {
  return (
    <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1.5}
      sx={{ justifyContent: 'space-between', alignItems: { xs: 'flex-start', sm: 'flex-end' } }}>
      <div>
        <Stack direction="row" spacing={1} sx={{ alignItems: 'center', flexWrap: 'wrap' }}>
          <Typography variant="h5" component="h1">{title}</Typography>
          {badge}
        </Stack>
        {subtitle && <Typography color="text.secondary" sx={{ mt: 0.25 }}>{subtitle}</Typography>}
      </div>
      {actions && <Stack direction="row" spacing={1} sx={{ flexShrink: 0 }}>{actions}</Stack>}
    </Stack>
  )
}
