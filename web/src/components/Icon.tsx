import type { CSSProperties } from 'react'
const paths = {
  hero: 'M3 5h18v14H3z M3 16l5-5 4 4 3-3 6 5 M14.5 8.5h.01',
  coupon: 'M3 6h18v4a2 2 0 0 0 0 4v4H3v-4a2 2 0 0 0 0-4z M14 7v2m0 3v1m0 3v1',
  products: 'M4 8h16l1 13H3z M8 8V6a4 4 0 0 1 8 0v2',
  mobile: 'M7 2h10a1 1 0 0 1 1 1v18a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V3a1 1 0 0 1 1-1z M11 18h2',
  desktop: 'M2 4h20v13H2z M12 17v4m-4 0h8', arrow: 'M5 12h14m-6-6 6 6-6 6',
  down: 'm6 9 6 6 6-6', up: 'm6 15 6-6 6 6', check: 'm4 12 5 5L20 6',
  send: 'M5 17 18 4M7 4h11v11', play: 'm8 5 11 7-11 7z',
  history: 'M3 10a9 9 0 1 1 1 7M3 4v6h6m3-3v6l4 2',
  edit: 'm4 16 12-12 4 4L8 20l-5 1z', layers: 'm2 8 10-5 10 5-10 5z M3 12l9 5 9-5m-18 4 9 5 9-5',
  chevron: 'm9 5 7 7-7 7', close: 'm5 5 14 14M19 5 5 19',
  globe: 'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0z M3 12h18m-9-9c-6 5-6 13 0 18 6-5 6-13 0-18z',
  reload: 'M20 5v6h-6m5-3a8 8 0 1 0 0 9',
  spark: 'm12 2 2.8 7.2L22 12l-7.2 2.8L12 22l-2.8-7.2L2 12l7.2-2.8z',
  bars: 'M3 16v4m4-8v8m4-12v12m4-16v16',
  wifi: 'M2 7c6-5 14-5 20 0m-17 4c4-3 10-3 14 0m-11 4c2-2 6-2 8 0m-5 4h2',
  battery: 'M2 6h17v12H2z M22 10v4 M5 9h11v6H5z'
}
export function Icon({ name, size = 18, style }: { name: keyof typeof paths; size?: number; style?: CSSProperties }) {
  return <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" style={style}><path d={paths[name]} /></svg>
}
