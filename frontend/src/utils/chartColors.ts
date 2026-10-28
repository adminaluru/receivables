// Chart colors by ROLE, from the validated reference palette (dataviz skill, light mode).
// Each entity keeps its color everywhere it appears. Validated pairs:
//   regular / overtime / expense  → CVD ΔE ≥ 9.2, normal ΔE ≥ 27.6
//   approved / waiting            → CVD ΔE 16.2, normal ΔE 30.3
// expense (#1baf7a) and waiting (#eda100) are below 3:1 on white, so their charts always ship
// with a legend carrying values and a table view (the "relief" rule). Re-validated on the
// Hourwisely white card surface; only the neutral grid/empty fills follow the brand tokens.
export const CHART = {
  regular: '#2a78d6',   // slot 1 blue
  overtime: '#eb6834',  // slot 2 orange
  expense: '#1baf7a',   // slot 3 aqua
  approved: '#008300',  // slot 6 green
  waiting: '#eda100',   // slot 4 yellow
  neutral: '#c3c2b7',   // "not submitted" / empty — gray, not a hue
  grid: '#DCE5E4',      // hairline gridlines (brand border token)
  empty: '#EEF3F2',     // empty-state fill (brand mist token)
} as const
