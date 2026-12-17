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
  sun: 'M12 4v2m0 12v2M4 12h2m12 0h2m-2.9-5.1-1.4 1.4M8.3 15.7l-1.4 1.4m0-10.2 1.4 1.4m7.4 7.4 1.4 1.4M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0Z',
  moon: 'M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5Z',
  theme: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18Zm0 2v14',
  sources: 'M4 6h16M4 12h16M4 18h10m4-2v4m-2-2h4',
  outreach: 'M4 6h16v12H4zM4 7l8 6 8-6',
  updates: 'M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9M13.7 21a2 2 0 0 1-3.4 0',
  linkedin: 'M16 8a6 6 0 0 1 6 6v7h-4v-7a2 2 0 0 0-4 0v7h-4v-7a6 6 0 0 1 6-6ZM2 9h4v12H2zM4 4a2 2 0 1 1 0 4 2 2 0 0 1 0-4Z',
  coach: 'M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3ZM19 10v2a7 7 0 0 1-14 0v-2M12 19v3',
  resume: 'M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8ZM14 2v6h6M8 13h8M8 17h5',
};

export default function Icon({ name }) {
  return (
    <svg
      viewBox="0 0 24 24"
      width="20"
      height="20"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.65"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d={paths[name]} />
    </svg>
  );
}
