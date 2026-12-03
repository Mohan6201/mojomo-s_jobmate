const paths = {
  brand: 'M4 17l6-10 4 6 2-3 4 7M4 20h16M18 4v4m-2-2h4',
  collapse: 'M3 5h18v14H3zM9 5v14m7-10-3 3 3 3',
  expand: 'M3 5h18v14H3zM9 5v14m4-10 3 3-3 3',
  menu: 'M4 6h16M4 12h16M4 18h16',
  close: 'm6 6 12 12M18 6 6 18',
  refresh: 'M20 7v5h-5M4.7 10a8 8 0 0 1 13-4L20 9M4 17v-5h5m10.3 2a8 8 0 0 1-13 4L4 15',
  upload: 'M12 16V4m-5 5 5-5 5 5M4 15v5h16v-5',
  plus: 'M5 12h14m-7-7v14',
  pause: 'M9 5v14m6-14v14',
  play: 'm8 5 12 7-12 7z',
  external: 'M13 4h7v7m0-7-9 9m7 0v7H4V6h7',

  overview: 'M3 4h7v7H3zM14 4h7v7h-7zM3 15h7v6H3zM14 15h7v6h-7z',
  matches: 'M19 11a8 8 0 1 1-16 0 8 8 0 0 1 16 0ZM17 17l4 4',
  reviews: 'M7 4h10v3H7zM7 5H5v16h14V5h-2M8 13l2 2 5-5',
  applications: 'M3 8h18v12H3zM8 8V4h8v4M3 13h18M10 13v2h4v-2',
  profile: 'M16 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0ZM4 21v-2a4 4 0 0 1 4-4h8a4 4 0 0 1 4 4v2',
  settings: 'M4 7h16M4 17h16M9 4v6M15 14v6',
  arrow: 'M4 12h15m-6-6 6 6-6 6',
  activity: 'M3 12h4l3-7 4 14 3-7h4',
  logout: 'M10 4H5v16h5m4-13 5 5-5 5m-5-5h10',
};

export default function Icon({ name }) {
  return <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor"
    strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d={paths[name]} />
  </svg>;
}
