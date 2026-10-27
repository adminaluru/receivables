import { lazy } from 'react'
import { CssBaseline, ThemeProvider } from '@mui/material'
import { BrowserRouter, Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { AuthProvider } from './auth/AuthContext'
import { Layout } from './components/Layout'
import { AdminActivityPage } from './pages/AdminActivityPage'
import { AdminAdvancesPage } from './pages/AdminAdvancesPage'
import { AdminApprovalsPage } from './pages/AdminApprovalsPage'
import { AdminAuditPage } from './pages/AdminAuditPage'
import { AdminCompanyPage } from './pages/AdminCompanyPage'
import { AdminInquiriesPage } from './pages/AdminInquiriesPage'
import { AdminNotificationsPage } from './pages/AdminNotificationsPage'
import { AdminReceiptPage } from './pages/AdminReceiptPage'
import { AdminTimesheetReviewPage } from './pages/AdminTimesheetReviewPage'
import { AdminUserReportPage } from './pages/AdminUserReportPage'
import { AdminUsersPage } from './pages/AdminUsersPage'
import { ChangePasswordPage } from './pages/ChangePasswordPage'
import { DashboardPage } from './pages/DashboardPage'
import { LandingPage } from './pages/LandingPage'
import { LoginPage } from './pages/LoginPage'
import { NotificationsPage } from './pages/NotificationsPage'
import { OverviewPage } from './pages/OverviewPage'
import { ProfilePage } from './pages/ProfilePage'
import { ReceiptsPage } from './pages/ReceiptsPage'
import { ReviewPage } from './pages/ReviewPage'
import { TimesheetPage } from './pages/TimesheetPage'
import { UploadPage } from './pages/UploadPage'
import { LEGACY_ROUTES } from './site/legacy'
import { SiteLayout } from './site/SiteLayout'
import { theme } from './theme'

// The public site's pages carry all of its content; load them only when someone opens one.
const SitePage = lazy(() => import('./site/SitePage'))
const ContactPage = lazy(() => import('./site/InquiryPages').then((m) => ({ default: m.ContactPage })))
const AssessmentPage = lazy(() => import('./site/InquiryPages').then((m) => ({ default: m.AssessmentPage })))

/** Every page of the public site except the home page and the two forms. */
const SITE_PATHS = [
  '/customers', '/customers/testimonials', '/partners',
  '/products/technology', '/products/supply-chain', '/products/operations',
  '/services/technology', '/services/supply-chain', '/services/bpm', '/services/operations/business',
  '/services/operations/industrial', '/services/operations/quality', '/services/software-development',
  '/services/resource-augmentation',
  '/company/profile', '/company/management', '/company/careers', '/company/careers/benefits',
  '/company/careers/openings', '/company/certification', '/company/community', '/company/membership',
  '/resources', '/research', '/case-studies', '/case-studies/supply-chain-erp', '/case-studies/poisson-distribution',
  '/case-studies/automobile', '/white-papers', '/white-papers/supplier-carrier-management', '/news-events', '/privacy',
]

/** Unknown address: an old kalventech.com page (comp-profile.html, ...) goes to its new home. */
function NotFound() {
  const { pathname } = useLocation()
  const legacy = LEGACY_ROUTES[pathname.replace(/^\/+/, '').toLowerCase()]
  return <Navigate to={legacy ?? '/'} replace />
}

export default function App() {
  return (
    <ThemeProvider theme={theme}>
      <CssBaseline />
      <AuthProvider>
        <BrowserRouter>
          <Routes>
            <Route element={<SiteLayout />}>
              <Route path="/welcome" element={<LandingPage />} />
              <Route path="/contact" element={<ContactPage />} />
              <Route path="/free-business-assessment" element={<AssessmentPage />} />
              {SITE_PATHS.map((path) => <Route key={path} path={path} element={<SitePage />} />)}
            </Route>
            <Route path="/login" element={<LoginPage />} />
            <Route path="/change-password" element={<ChangePasswordPage />} />

            <Route element={<Layout role="user" />}>
              {/* Employees always start on their overview, including when they open the app already signed in. */}
              <Route path="/" element={<Navigate to="/overview" replace />} />
              <Route path="/profile" element={<ProfilePage />} />
              <Route path="/overview" element={<OverviewPage />} />
              <Route path="/report" element={<DashboardPage />} />
              <Route path="/upload" element={<UploadPage />} />
              <Route path="/receipts" element={<ReceiptsPage />} />
              <Route path="/receipts/:id" element={<ReviewPage />} />
              <Route path="/timesheets" element={<TimesheetPage />} />
              <Route path="/notifications" element={<NotificationsPage />} />
              <Route path="/advances" element={<Navigate to="/overview" replace />} />
            </Route>

            <Route element={<Layout role="admin" />}>
              <Route path="/admin" element={<AdminUsersPage />} />
              <Route path="/admin/users/:id" element={<AdminUserReportPage />} />
              <Route path="/admin/users/:id/receipts/:receiptId" element={<AdminReceiptPage />} />
              <Route path="/admin/timesheets/:submissionId" element={<AdminTimesheetReviewPage />} />
              <Route path="/admin/approvals" element={<AdminApprovalsPage />} />
              <Route path="/admin/advances" element={<AdminAdvancesPage />} />
              <Route path="/admin/inquiries" element={<AdminInquiriesPage />} />
              <Route path="/admin/activity" element={<AdminActivityPage />} />
              <Route path="/admin/audit" element={<AdminAuditPage />} />
              <Route path="/admin/notifications" element={<AdminNotificationsPage />} />
              <Route path="/admin/company" element={<AdminCompanyPage />} />
            </Route>

            <Route path="*" element={<NotFound />} />
          </Routes>
        </BrowserRouter>
      </AuthProvider>
    </ThemeProvider>
  )
}
