// The product's look in one place: palette, type, shape and component defaults, built from the
// design tokens in tokens.ts. Pages use theme values (primary.main, brand.ink, the `mono` type
// variant, …) so a change here restyles everything. Kalven's public site keeps its own theme
// (site/kalvenTheme.ts).
import { alpha, createTheme } from '@mui/material'
import { color, font, MIN_TAP, radius } from './tokens'

declare module '@mui/material/styles' {
  interface Palette {
    brand: typeof color
  }
  interface PaletteOptions {
    brand?: typeof color
  }
  interface TypographyVariants {
    mono: React.CSSProperties
  }
  interface TypographyVariantsOptions {
    mono?: React.CSSProperties
  }
}

declare module '@mui/material/Typography' {
  interface TypographyPropsVariantOverrides {
    mono: true
  }
}

const FOCUS_RING = { outline: `3px solid ${color.teal}`, outlineOffset: 2 }

const statusStyle = (text: string, bg: string) => ({ color: text, backgroundColor: bg, '& .MuiAlert-icon': { color: text } })

export const theme = createTheme({
  palette: {
    brand: color,
    primary: { main: color.teal, dark: color.tealDark, light: color.accent, contrastText: color.white },
    secondary: { main: color.ink, contrastText: color.white },
    success: { main: color.success.text, dark: color.success.text, light: color.success.bg, contrastText: color.white },
    warning: { main: color.warning.text, dark: color.warning.text, light: color.warning.bg, contrastText: color.white },
    error: { main: color.critical.text, dark: color.critical.text, light: color.critical.bg, contrastText: color.white },
    info: { main: color.panel, dark: color.ink, contrastText: color.white },
    text: { primary: color.ink, secondary: color.mutedOnLight },
    divider: color.border,
    background: { default: color.mist, paper: color.white },
  },
  shape: { borderRadius: radius.input },
  typography: {
    fontFamily: font.sans,
    h1: { fontWeight: 800, letterSpacing: '-0.03em' },
    h2: { fontWeight: 800, letterSpacing: '-0.025em' },
    h3: { fontWeight: 800, letterSpacing: '-0.02em' },
    h4: { fontWeight: 800, letterSpacing: '-0.015em' },
    h5: { fontWeight: 700, letterSpacing: '-0.01em' },
    h6: { fontWeight: 700 },
    subtitle1: { fontWeight: 700 },
    subtitle2: { fontWeight: 600 },
    body1: { fontWeight: 400 },
    body2: { fontWeight: 400 },
    overline: { fontWeight: 700, letterSpacing: '0.08em', lineHeight: 1.8 },
    button: { textTransform: 'none', fontWeight: 700 },
    // Numbers, dates and step numbers.
    mono: { fontFamily: font.mono, fontWeight: 500, fontVariantNumeric: 'tabular-nums' },
  },
  components: {
    MuiCssBaseline: {
      styleOverrides: {
        body: { WebkitFontSmoothing: 'antialiased' },
        // Keyboard focus is always visible; mouse clicks don't draw the ring.
        ':focus-visible': FOCUS_RING,
      },
    },
    MuiTypography: {
      defaultProps: { variantMapping: { mono: 'span' } },
    },
    MuiStack: {
      // Space items with CSS gap, so rows that wrap (stat figures on phones) don't indent.
      defaultProps: { useFlexGap: true },
    },
    MuiButtonBase: {
      styleOverrides: { root: { '&.Mui-focusVisible': FOCUS_RING } },
    },
    MuiButton: {
      defaultProps: { disableElevation: true },
      styleOverrides: {
        root: { borderRadius: radius.pill, minHeight: MIN_TAP, paddingLeft: 20, paddingRight: 20 },
        // Small buttons sit inside table rows; they keep a pill shape but a shorter height.
        sizeSmall: { minHeight: 34, paddingLeft: 14, paddingRight: 14 },
        sizeLarge: { minHeight: 52, paddingLeft: 28, paddingRight: 28, fontSize: '1rem' },
        outlined: { borderWidth: 1.5, '&:hover': { borderWidth: 1.5 } },
      },
    },
    MuiIconButton: {
      styleOverrides: { root: { minWidth: MIN_TAP, minHeight: MIN_TAP }, sizeSmall: { minWidth: 34, minHeight: 34 } },
    },
    MuiCard: {
      defaultProps: { variant: 'outlined' },
      styleOverrides: {
        root: { borderRadius: radius.card, borderColor: color.border, boxShadow: '0 1px 2px rgba(11, 29, 38, 0.04)' },
      },
    },
    MuiCardContent: {
      styleOverrides: { root: { padding: 24, '&:last-child': { paddingBottom: 24 } } },
    },
    MuiPaper: {
      styleOverrides: { rounded: { borderRadius: radius.card } },
    },
    MuiOutlinedInput: {
      styleOverrides: {
        root: {
          borderRadius: radius.input,
          backgroundColor: color.white,
          '& .MuiOutlinedInput-notchedOutline': { borderColor: color.inputBorder },
          '&:hover .MuiOutlinedInput-notchedOutline': { borderColor: color.ink },
        },
      },
    },
    MuiChip: {
      styleOverrides: {
        root: { fontWeight: 700, borderRadius: radius.pill },
        sizeSmall: { height: 24, fontSize: '0.72rem' },
      },
    },
    MuiAlert: {
      styleOverrides: {
        root: {
          borderRadius: radius.input,
          alignItems: 'center',
          // The three status pairs from the design (dark text on a light tint), plus info on mist.
          variants: [
            { props: { variant: 'standard', severity: 'warning' }, style: statusStyle(color.warning.text, color.warning.bg) },
            { props: { variant: 'standard', severity: 'error' }, style: statusStyle(color.critical.text, color.critical.bg) },
            { props: { variant: 'standard', severity: 'success' }, style: statusStyle(color.success.text, color.success.bg) },
            { props: { variant: 'standard', severity: 'info' }, style: { ...statusStyle(color.ink, color.mist), '& .MuiAlert-icon': { color: color.teal } } },
          ],
        },
      },
    },
    MuiTableCell: {
      styleOverrides: {
        root: { borderColor: color.border },
        head: {
          color: color.mutedOnLight,
          fontSize: '0.72rem',
          fontWeight: 700,
          textTransform: 'uppercase',
          letterSpacing: '0.06em',
          backgroundColor: color.mist,
        },
        footer: { color: color.ink, fontWeight: 700, fontSize: '0.875rem' },
      },
    },
    MuiTableRow: {
      styleOverrides: {
        root: { '&.Mui-selected, &.Mui-selected:hover': { backgroundColor: alpha(color.teal, 0.08) } },
      },
    },
    MuiTabs: {
      styleOverrides: { root: { minHeight: MIN_TAP }, indicator: { height: 3, borderRadius: 3 } },
    },
    MuiTab: {
      styleOverrides: { root: { textTransform: 'none', fontWeight: 700, minHeight: MIN_TAP } },
    },
    MuiLink: {
      defaultProps: { underline: 'hover' },
      styleOverrides: { root: { color: color.teal, fontWeight: 600 } },
    },
    MuiDialog: {
      styleOverrides: { paper: { borderRadius: radius.card } },
    },
    MuiTooltip: {
      styleOverrides: { tooltip: { backgroundColor: color.ink, fontSize: '0.75rem' }, arrow: { color: color.ink } },
    },
  },
})
