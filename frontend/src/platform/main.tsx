import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { CssBaseline, ThemeProvider } from '@mui/material'
import '@fontsource/manrope/400.css'
import '@fontsource/manrope/500.css'
import '@fontsource/manrope/600.css'
import '@fontsource/manrope/700.css'
import '@fontsource/jetbrains-mono/500.css'
import '../index.css'
import { theme } from '../theme'
import { PlatformApp } from './PlatformApp'

// The platform admin page (P7-06a): a separate entry, served only on the platform address. It shares
// the look of the company app but none of its pages, sign-in or storage.
createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <ThemeProvider theme={theme}>
      <CssBaseline />
      <PlatformApp />
    </ThemeProvider>
  </StrictMode>,
)
