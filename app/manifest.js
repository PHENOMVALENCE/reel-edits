export default function manifest() {
  return {
    name: 'Reel Edits',
    short_name: 'Reels',
    description: 'Turn short clips and photos into polished vertical reels.',
    start_url: '/',
    display: 'standalone',
    background_color: '#09080d',
    theme_color: '#09080d',
    icons: [{ src: '/icon.svg', sizes: 'any', type: 'image/svg+xml' }],
  };
}
