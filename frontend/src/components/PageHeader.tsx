// Consistent page top: breadcrumb, title, optional subtitle and status chip, actions on the right.
import type { ReactNode } from 'react'
import { Stack, Typography } from '@mui/material'
import { useLocation } from 'react-router-dom'
import { breadcrumb } from '../navigation'

interface Props {
  /** Breadcrumb above the title (UI spec 2.2). Left out, it comes from the navigation, e.g. "Billing › Invoices". */
  kicker?: ReactNode
  title: ReactNode
  subtitle?: ReactNode
  /** Shown next to the title (e.g. a status chip). */
  badge?: ReactNode
  /** Buttons on the right; they wrap below the title on small screens. */
  actions?: ReactNode
}

function Crumbs({ group, page }: { group: string, page: string }) {
  return (
    <Typography component="nav" aria-label="Breadcrumb" variant="body2" color="text.secondary" sx={{ display: 'block', mb: 0.5 }}>
      {group}
      <Typography component="span" variant="body2" aria-hidden sx={{ mx: 0.75 }}>›</Typography>
      <Typography component="span" variant="body2" color="text.primary" aria-current="page">{page}</Typography>
    </Typography>
  )
}

export function PageHeader({ kicker, title, subtitle, badge, actions }: Props) {
  const { pathname } = useLocation()
  const crumbs = kicker === undefined ? breadcrumb(pathname) : null
  return (
    <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1.5}
      sx={{ justifyContent: 'space-between', alignItems: { xs: 'flex-start', sm: 'flex-end' } }}>
      <div>
        {crumbs && <Crumbs group={crumbs[0]} page={crumbs[1]} />}
        {kicker && (
          <Typography variant="body2" color="text.secondary" sx={{ display: 'block', mb: 0.5 }}>{kicker}</Typography>
        )}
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
