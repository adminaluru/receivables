import { lazy } from 'react'
import { CssBaseline, ThemeProvider } from '@mui/material'
import { BrowserRouter, Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { AuthProvider } from './auth/AuthContext'
import { DemoBanner } from './components/DemoBanner'
import { Layout } from './components/Layout'
import { AdminActivityPage } from './pages/AdminActivityPage'
import { AdminAdvancesPage } from './pages/AdminAdvancesPage'
import { AdminApprovalsPage } from './pages/AdminApprovalsPage'
import { AdminAuditPage } from './pages/AdminAuditPage'
import { AdminClientsPage } from './pages/AdminClientsPage'
import { AdminClientPage } from './pages/AdminClientPage'
import { AdminPoliciesPage } from './pages/AdminPoliciesPage'
import { AdminCompanyPage } from './pages/AdminCompanyPage'
import { AdminRemindersPage } from './pages/AdminRemindersPage'
import { AdminAgentSuggestionsPage } from './pages/AdminAgentSuggestionsPage'
import { AdminDeadlinesPage } from './pages/AdminDeadlinesPage'
import { AdminInquiriesPage } from './pages/AdminInquiriesPage'
import { AdminInvoicePage } from './pages/AdminInvoicePage'
import { AdminInvoicesPage } from './pages/AdminInvoicesPage'
import { AdminPaymentsPage } from './pages/AdminPaymentsPage'
import { AdminNotificationsPage } from './pages/AdminNotificationsPage'
import { AdminReceiptPage } from './pages/AdminReceiptPage'
import { AdminTimesheetReviewPage } from './pages/AdminTimesheetReviewPage'
import { AdminUserReportPage } from './pages/AdminUserReportPage'
import { AdminUsersPage } from './pages/AdminUsersPage'
import { AdvancesPage } from './pages/AdvancesPage'
import { ChangePasswordPage } from './pages/ChangePasswordPage'
import { DashboardPage } from './pages/DashboardPage'
import { HomePage } from './pages/HomePage'
import { SignInPage } from './pages/SignInPage'
import { NotificationsPage } from './pages/NotificationsPage'
import { ProfilePage } from './pages/ProfilePage'
import { PublicApprovalPage } from './pages/PublicApprovalPage'
import { ReceiptsPage } from './pages/ReceiptsPage'
import { ReviewPage } from './pages/ReviewPage'
import { TimesheetPage } from './pages/TimesheetPage'
import { UploadPage } from './pages/UploadPage'
import { LandingPage } from './landing/LandingPage'
import { PrivacyNoticePage } from './landing/PrivacyNoticePage'
import { KalvenHomePage } from './site/KalvenHomePage'
import { LEGACY_ROUTES } from './site/legacy'
import { kalvenTheme } from './site/kalvenTheme'
import { kalvenPath } from './site/paths'
import { SiteLayout } from './site/SiteLayout'
import { theme } from './theme'

// The public site's pages carry all of its content; load them only when someone opens one.
const SitePage = lazy(() => import('./site/SitePage'))
const ContactPage = lazy(() => import('./site/InquiryPages').then((m) => ({ default: m.ContactPage })))
const AssessmentPage = lazy(() => import('./site/InquiryPages').then((m) => ({ default: m.AssessmentPage })))

/** Every page of Kalven's public site except its home page and the two forms (site paths: served
 *  under /kalven, see site/paths.ts). */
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

/** Kalven pages used to live at the top level (/company/profile, /welcome, ...). Their old
 *  addresses redirect to /kalven/..., keeping any ?query and #anchor. */
const MOVED_SITE_PATHS = ['/contact', '/free-business-assessment', ...SITE_PATHS]

function Redirect({ to }: { to: string }) {
  const { search, hash, state } = useLocation()
  return <Navigate to={`${to}${search}${hash}`} replace state={state} />
}

/** Unknown address: an old kalventech.com page (comp-profile.html, ...) goes to its new home. */
function NotFound() {
  const { pathname } = useLocation()
  const legacy = LEGACY_ROUTES[pathname.replace(/^\/+/, '').toLowerCase()]
  return <Navigate to={legacy ? kalvenPath(legacy) : '/'} replace />
}

export default function App() {
  return (
    <ThemeProvider theme={theme}>
      <CssBaseline />
      <DemoBanner />
      <AuthProvider>
        <BrowserRouter>
          <Routes>
            {/* The product's public home page; signed-in visitors see it too, with "Open app". */}
            <Route path="/" element={<LandingPage />} />
            <Route path="/privacy-notice" element={<PrivacyNoticePage />} />

            {/* Kalven's public site, under /kalven, keeps its own unchanged look. */}
            <Route element={<ThemeProvider theme={kalvenTheme}><SiteLayout /></ThemeProvider>}>
              <Route path={kalvenPath('/')} element={<KalvenHomePage />} />
              <Route path={kalvenPath('/contact')} element={<ContactPage />} />
              <Route path={kalvenPath('/free-business-assessment')} element={<AssessmentPage />} />
              {SITE_PATHS.map((path) => <Route key={path} path={kalvenPath(path)} element={<SitePage />} />)}
            </Route>
            <Route path="/welcome" element={<Redirect to={kalvenPath('/')} />} />
            {MOVED_SITE_PATHS.map((path) => <Route key={path} path={path} element={<Redirect to={kalvenPath(path)} />} />)}

            {/* A client's one-click timesheet approval: no sign-in, the link is the key. */}
            <Route path="/approve/:token" element={<PublicApprovalPage />} />
            <Route path="/signin" element={<SignInPage />} />
            <Route path="/login" element={<Redirect to="/signin" />} />
            <Route path="/change-password" element={<ChangePasswordPage />} />

            {/* Home after sign-in, for every role; the navigation follows who is signed in. */}
            <Route element={<Layout role="auto" />}>
              <Route path="/home" element={<HomePage />} />
            </Route>

            <Route element={<Layout role="user" />}>
              <Route path="/profile" element={<ProfilePage />} />
              {/* Overview became part of Home (UI spec 4.1); old links still land somewhere sensible. */}
              <Route path="/overview" element={<Navigate to="/home" replace />} />
              <Route path="/report" element={<DashboardPage />} />
              <Route path="/upload" element={<UploadPage />} />
              <Route path="/receipts" element={<ReceiptsPage />} />
              <Route path="/receipts/:id" element={<ReviewPage />} />
              <Route path="/timesheets" element={<TimesheetPage />} />
              <Route path="/notifications" element={<NotificationsPage />} />
              <Route path="/advances" element={<AdvancesPage />} />
            </Route>

            <Route element={<Layout role="admin" />}>
              <Route path="/admin" element={<AdminUsersPage />} />
              <Route path="/admin/users/:id" element={<AdminUserReportPage />} />
              <Route path="/admin/users/:id/receipts/:receiptId" element={<AdminReceiptPage />} />
              <Route path="/admin/timesheets/:submissionId" element={<AdminTimesheetReviewPage />} />
              <Route path="/admin/approvals" element={<AdminApprovalsPage />} />
              <Route path="/admin/advances" element={<AdminAdvancesPage />} />
              <Route path="/admin/agent-suggestions" element={<AdminAgentSuggestionsPage />} />
              <Route path="/admin/clients" element={<AdminClientsPage />} />
              <Route path="/admin/clients/:id" element={<AdminClientPage />} />
              <Route path="/admin/invoices" element={<AdminInvoicesPage />} />
              <Route path="/admin/invoices/:id" element={<AdminInvoicePage />} />
              <Route path="/admin/deadlines" element={<AdminDeadlinesPage />} />
              <Route path="/admin/payments" element={<AdminPaymentsPage />} />
              <Route path="/admin/policies" element={<AdminPoliciesPage />} />
              <Route path="/admin/inquiries" element={<AdminInquiriesPage />} />
              <Route path="/admin/activity" element={<AdminActivityPage />} />
              <Route path="/admin/audit" element={<AdminAuditPage />} />
              <Route path="/admin/notifications" element={<AdminNotificationsPage />} />
              <Route path="/admin/company" element={<AdminCompanyPage />} />
              <Route path="/admin/reminders" element={<AdminRemindersPage />} />
            </Route>

            <Route path="*" element={<NotFound />} />
          </Routes>
        </BrowserRouter>
      </AuthProvider>
    </ThemeProvider>
  )
}
