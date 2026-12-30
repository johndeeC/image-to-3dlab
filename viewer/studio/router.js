// Where you are in the studio, kept in the address so Back works and a link opens the right
// thing: #library, #create, #sound, #canvas, #asset=<id>, #kit=<id>, #making, #file (a model opened from this computer), and the pages
// under Help. No DOM here, so Node tests import this exact file.

const PLACES = ['library', 'create', 'sound', 'canvas', 'making', 'file', 'activity', 'news', 'guide', 'about', 'report'];
// the places that show one thing, named in the address
const WITH_ID = { asset: /^[0-9a-f]{12}$/, kit: /^[\w-]{1,80}$/, canvas: /^[\w-]{1,80}$/ };

/** What each place is called on the browser tab. An asset, a kit and an opened file use their own name. */
export const PLACE_NAMES = { library: 'Library', create: 'Create', sound: 'Sound', canvas: 'Canvas', activity: 'Activity', news: 'News',
  guide: 'How to use', about: 'About', report: 'Report a bug', making: 'Create', asset: 'Library', kit: 'Kit', file: 'Open a file' };

/** What an address asks for: {place, id}, or null when it names nothing we know. */
export function parseRoute(hash) {
  const text = String(hash || '').replace(/^#/, '');
  if (PLACES.includes(text)) return { place: text, id: null };
  const named = [...new URLSearchParams(text)].find(([place, id]) => Object.hasOwn(WITH_ID, place) && WITH_ID[place].test(id));
  return named ? { place: named[0], id: named[1] } : null;
}

/** The address for a place. */
export function routeHash(place, id = null) {
  return id ? `#${place}=${encodeURIComponent(id)}` : `#${place}`;
}

/** Which item of the rail is lit: an asset and a kit are part of the Library, a run is part of
 *  Create, and the pages under Help light Help. */
export function railItem(place) {
  if (['asset', 'kit', 'file'].includes(place)) return 'library';
  if (place === 'making') return 'create';
  if (['news', 'guide', 'about', 'report'].includes(place)) return 'help';
  return place;
}

/** Where the studio opens when the address asks for nothing: a run still going, else your
 *  Library, else Create when there is nothing in it yet. */
export function openingPlace({ running = null, count = 0 } = {}) {
  if (running) return 'making';
  return count ? 'library' : 'create';
}
