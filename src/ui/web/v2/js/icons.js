// One icon set for the v2 shell: 16 px line icons, drawn with currentColor.
// glyph(name) returns markup; static HTML uses <span data-glyph="name">, filled
// here. Classic script sharing global scope with the other v2 files (load first).

const GLYPHS = {
  home: '<path d="M2.5 7.2 8 2.8l5.5 4.4v5.6a.7.7 0 0 1-.7.7H9.8V9.8H6.2v3.7h-3a.7.7 0 0 1-.7-.7z"/>',
  people: '<circle cx="6" cy="5.5" r="2.5"/><path d="M1.8 13.2c.3-2.3 2-3.7 4.2-3.7s3.9 1.4 4.2 3.7M10.6 3.3a2.4 2.4 0 0 1 0 4.4M12 9.9c1.3.5 2 1.6 2.2 3.3"/>',
  suggested: '<path d="M8 2v3.2M8 10.8V14M2 8h3.2M10.8 8H14M4 4l1.9 1.9M10.1 10.1 12 12M12 4l-1.9 1.9M5.9 10.1 4 12"/>',
  search: '<circle cx="7" cy="7" r="4.3"/><path d="m10.3 10.3 3.2 3.2"/>',
  settings: '<path d="M2.5 4.8h6M12 4.8h1.5M2.5 11.2H4M7.5 11.2h6"/><circle cx="10.2" cy="4.8" r="1.7"/><circle cx="5.8" cy="11.2" r="1.7"/>',
  sidebar: '<rect x="2.2" y="3" width="11.6" height="10" rx="2"/><path d="M6.4 3v10"/>',
  folder: '<path d="M2.2 12V4.4c0-.5.4-.9.9-.9h2.8l1.5 1.7h5.5c.5 0 .9.4.9.9V12c0 .5-.4.9-.9.9H3.1a.9.9 0 0 1-.9-.9z"/>',
  plus: '<path d="M8 3.2v9.6M3.2 8h9.6"/>',
  close: '<path d="m4 4 8 8M12 4l-8 8"/>',
  check: '<path d="m3.5 8.4 3 3 6-6.6"/>',
  more: '<circle cx="3.6" cy="8" r=".9" fill="currentColor"/><circle cx="8" cy="8" r=".9" fill="currentColor"/><circle cx="12.4" cy="8" r=".9" fill="currentColor"/>',
  filter: '<path d="M2.5 4.5h11M4.7 8h6.6M6.7 11.5h2.6"/>',
  idea: '<path d="M6 11.2h4M6.6 13.4h2.8M5.9 11c0-1.3-1.9-2-1.9-4.4a4 4 0 0 1 8 0c0 2.4-1.9 3.1-1.9 4.4"/>',
  star: '<path d="m8 2.4 1.7 3.5 3.8.6-2.8 2.7.7 3.8L8 11.200l-3.400 1.800.7-3.800L2.500 6.500l3.800-.6z"/>',
  up: '<path d="M5.300 7.200 7.900 2.400c.9 0 1.500.7 1.500 1.500v2.500h2.900c.8 0 1.300.7 1.200 1.500l-.7 4.300c-.1.600-.6 1-1.200 1H5.300zM5.300 7.200H2.700v6h2.600"/>',
  down: '<path d="M10.700 8.800 8.100 13.600c-.9 0-1.500-.7-1.500-1.500V9.600H3.700c-.8 0-1.300-.7-1.200-1.500l.7-4.300c.1-.6.600-1 1.200-1h6.300zM10.700 8.800h2.600v-6h-2.600"/>',
  lock: '<rect x="3.500" y="7" width="9" height="6.200" rx="1.500"/><path d="M5.500 7V5.200a2.500 2.500 0 0 1 5 0V7"/>',
  pause: '<path d="M5.800 3.800v8.400M10.200 3.800v8.400"/>',
  download: '<path d="M8 2.800v7M5 7l3 3 3-3M3 13h10"/>',
  out: '<path d="M5.500 10.500l5-5M6.200 5.500h4.300v4.300"/>',
};
function glyph(name){
  return `<svg class="gl" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${GLYPHS[name] || ''}</svg>`;
}
document.querySelectorAll('[data-glyph]').forEach(node => { node.innerHTML = glyph(node.dataset.glyph); });
