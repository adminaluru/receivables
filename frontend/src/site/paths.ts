// Kalven Technologies' public site lives under /kalven/... in the app. Its page data and menus
// (pages.ts, nav.ts, legacy.ts) keep their own site paths ("/company/profile", "/" for the home
// page); these helpers turn them into app routes and back.

export const KALVEN_BASE = '/kalven'

/** A Kalven site path as an app route: "/company/profile" -> "/kalven/company/profile", "/" -> "/kalven". */
export const kalvenPath = (sitePath: string): string => (sitePath === '/' ? KALVEN_BASE : `${KALVEN_BASE}${sitePath}`)

/** The Kalven site path of an app route: "/kalven/company/profile" -> "/company/profile". */
export const sitePathOf = (route: string): string =>
  route === KALVEN_BASE ? '/' : route.startsWith(`${KALVEN_BASE}/`) ? route.slice(KALVEN_BASE.length) : route

/** Links inside Kalven's page HTML point at site paths; send them to the app routes. Files under
 *  /site/ (images, PDFs) are static assets and keep their address. */
export const routeLinksInHtml = (html: string): string =>
  html.replace(/href="\/(?!site\/|kalven\/)/g, `href="${KALVEN_BASE}/`)
