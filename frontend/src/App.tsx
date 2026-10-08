import { CssBaseline, ThemeProvider } from '@mui/material'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { AuthProvider } from './auth/AuthContext'
import { Layout } from './components/Layout'
import { AdminActivityPage } from './pages/AdminActivityPage'
import { AdminApprovalsPage } from './pages/AdminApprovalsPage'
import { AdminAuditPage } from './pages/AdminAuditPage'
import { AdminReceiptPage } from './pages/AdminReceiptPage'
import { AdminTimesheetReviewPage } from './pages/AdminTimesheetReviewPage'
import { AdminUserReportPage } from './pages/AdminUserReportPage'
import { AdminUsersPage } from './pages/AdminUsersPage'
import { ChangePasswordPage } from './pages/ChangePasswordPage'
import { DashboardPage } from './pages/DashboardPage'
import { LoginPage } from './pages/LoginPage'
import { OverviewPage } from './pages/OverviewPage'
import { ReceiptsPage } from './pages/ReceiptsPage'
import { ReviewPage } from './pages/ReviewPage'
import { TimesheetPage } from './pages/TimesheetPage'
import { UploadPage } from './pages/UploadPage'
import { theme } from './theme'


export default function App() {
  return (
    <ThemeProvider theme={theme}>
      <CssBaseline />
      <AuthProvider>
        <BrowserRouter>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route path="/change-password" element={<ChangePasswordPage />} />

            <Route element={<Layout role="user" />}>
              <Route path="/" element={<OverviewPage />} />
              <Route path="/report" element={<DashboardPage />} />
              <Route path="/upload" element={<UploadPage />} />
              <Route path="/receipts" element={<ReceiptsPage />} />
              <Route path="/receipts/:id" element={<ReviewPage />} />
              <Route path="/timesheets" element={<TimesheetPage />} />
            </Route>

            <Route element={<Layout role="admin" />}>
              <Route path="/admin" element={<AdminUsersPage />} />
              <Route path="/admin/users/:id" element={<AdminUserReportPage />} />
              <Route path="/admin/users/:id/receipts/:receiptId" element={<AdminReceiptPage />} />
              <Route path="/admin/timesheets/:submissionId" element={<AdminTimesheetReviewPage />} />
              <Route path="/admin/approvals" element={<AdminApprovalsPage />} />
              <Route path="/admin/activity" element={<AdminActivityPage />} />
              <Route path="/admin/audit" element={<AdminAuditPage />} />
            </Route>

            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </BrowserRouter>
      </AuthProvider>
    </ThemeProvider>
  )
}
