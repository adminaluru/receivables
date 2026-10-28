// Today's look, kept unchanged for Kalven Technologies' public website pages (/kalven/...), so
// the product's new look never changes them. Applied in App.tsx around the site routes.
import { alpha, createTheme } from '@mui/material'

const INK = '#16213a'
const PRIMARY = '#2f5bd3'
const BORDER = '#e4e8f0'

export const kalvenTheme = createTheme({
  palette: {
    primary: { main: PRIMARY, light: '#7d9cf0', dark: '#1f3f9e' },
    secondary: { main: '#0e9f8f' },
    success: { main: '#178a5b' },
    warning: { main: '#c7781a', dark: '#9a5a0c' },
    error: { main: '#c8414b' },
    text: { primary: INK, secondary: '#5b6478' },
    divider: BORDER,
    background: { default: '#f5f7fb', paper: '#ffffff' },
  },
  shape: { borderRadius: 10 },
  typography: {
    fontFamily: '"Inter", system-ui, -apple-system, "Segoe UI", Roboto, sans-serif',
    h3: { fontWeight: 700, letterSpacing: '-0.02em' },
    h4: { fontWeight: 700, letterSpacing: '-0.015em' },
    h5: { fontWeight: 700, letterSpacing: '-0.01em' },
    h6: { fontWeight: 650 },
    subtitle1: { fontWeight: 650 },
    subtitle2: { fontWeight: 600 },
    overline: { fontWeight: 600, letterSpacing: '0.06em', lineHeight: 1.8 },
    button: { textTransform: 'none', fontWeight: 600 },
  },
  components: {
    MuiCssBaseline: {
      styleOverrides: { body: { WebkitFontSmoothing: 'antialiased' } },
    },
    MuiCard: {
      defaultProps: { variant: 'outlined' },
      styleOverrides: {
        root: { borderColor: BORDER, boxShadow: '0 1px 2px rgba(22, 33, 58, 0.04)' },
      },
    },
    MuiCardContent: {
      styleOverrides: { root: { padding: 20, '&:last-child': { paddingBottom: 20 } } },
    },
    MuiButton: {
      defaultProps: { disableElevation: true },
      styleOverrides: { root: { borderRadius: 8 }, sizeSmall: { borderRadius: 7 } },
    },
    MuiChip: {
      styleOverrides: { root: { fontWeight: 600, borderRadius: 7 }, sizeSmall: { height: 22, fontSize: '0.72rem' } },
    },
    MuiTableCell: {
      styleOverrides: {
        root: { borderColor: BORDER },
        head: {
          color: '#5b6478',
          fontSize: '0.72rem',
          fontWeight: 600,
          textTransform: 'uppercase',
          letterSpacing: '0.05em',
          backgroundColor: '#f9fafc',
        },
        footer: { color: INK, fontWeight: 650, fontSize: '0.875rem' },
      },
    },
    MuiTableRow: {
      styleOverrides: {
        root: { '&.Mui-selected, &.Mui-selected:hover': { backgroundColor: alpha(PRIMARY, 0.06) } },
      },
    },
    MuiTabs: {
      styleOverrides: { root: { minHeight: 40 }, indicator: { height: 3, borderRadius: 3 } },
    },
    MuiTab: {
      styleOverrides: { root: { textTransform: 'none', fontWeight: 600, minHeight: 40 } },
    },
    MuiAlert: {
      styleOverrides: { root: { borderRadius: 10, alignItems: 'center' } },
    },
    MuiDialog: {
      styleOverrides: { paper: { borderRadius: 14 } },
    },
    MuiTooltip: {
      styleOverrides: { tooltip: { backgroundColor: INK, fontSize: '0.75rem' }, arrow: { color: INK } },
    },
  },
})
