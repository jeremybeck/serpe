// Accounts v1 (A04): the device's saved-roads list and how it joins the account.

/** Limits shared with backend/api/accounts.py: the merge is all-or-nothing, so the device
 *  list is cleaned to fit them first (A03 review N2), never sent raw. */
export const MAX_MERGE = 1000, MAX_TEXT = 300, ROAD_ID_MAX = 200;

const text = value => (typeof value === 'string' ? value.slice(0, MAX_TEXT) : null);
const validCenter = value => Array.isArray(value) && value.length === 2 && value.every(v => typeof v === 'number' && Number.isFinite(v))
  && Math.abs(value[0]) <= 180 && Math.abs(value[1]) <= 90 ? value : null;
// QA D3: years outside 0001-9999 serialise ("0000-…", "-000001-…", "+275760-…") into strings the server's
// datetime.fromisoformat rejects, failing the whole merge; such dates are dropped (the server stamps now).
const validDate = value => {
  if (typeof value !== 'string') return null;
  const date = new Date(value), year = date.getUTCFullYear();
  return Number.isNaN(date.getTime()) || year < 1 || year > 9999 ? null : date.toISOString();
};
// Printable, like the server's str.isprintable(): no "Other" or "Separator" characters except the ASCII space.
export const validId = id => typeof id === 'string' && id.length >= 1 && id.length <= ROAD_ID_MAX && !/(?! )[\p{C}\p{Z}]/u.test(id);

/**
 * Device list → what POST /api/me/saved:merge accepts: valid ids only, one entry per road
 * (keeping the earliest saved date), bad centres and dates dropped rather than failing the
 * whole merge, newest first. Returns { batches, dropped }: batches of at most MAX_MERGE (the
 * server's limit), so nothing is cut off; dropped counts entries with no usable road id.
 */
export function cleanForMerge(list) {
  const byId = new Map();
  let dropped = 0;
  for (const item of Array.isArray(list) ? list : []) {
    if (!item || typeof item !== 'object' || !validId(item.id)) { dropped += 1; continue; }
    const road = { id: item.id, name: text(item.name), subtitle: text(item.subtitle), center: validCenter(item.center), saved_at: validDate(item.saved_at) };
    const seen = byId.get(road.id);
    if (!seen) { byId.set(road.id, road); continue; }
    if (road.saved_at && (!seen.saved_at || road.saved_at < seen.saved_at)) seen.saved_at = road.saved_at;
    for (const key of ['name', 'subtitle', 'center']) if (seen[key] == null && road[key] != null) seen[key] = road[key];
  }
  const roads = [...byId.values()].sort((a, b) => (b.saved_at || '').localeCompare(a.saved_at || ''))
    .map(({ saved_at, ...rest }) => (saved_at ? { ...rest, saved_at } : rest));
  const batches = [];
  for (let i = 0; i < roads.length; i += MAX_MERGE) batches.push(roads.slice(i, i + MAX_MERGE));
  return { batches, dropped };
}

/** A device entry as the Saved list shows it: name and subtitle are strings or null, so a malformed
 *  localStorage entry (a number, an object) can't crash the list's render or sort (A04 review item 2). */
export function displayEntry(item) {
  const asText = value => (typeof value === 'string' ? value : typeof value === 'number' && Number.isFinite(value) ? String(value) : null);
  return { ...item, name: asText(item.name), subtitle: asText(item.subtitle) };
}

/** Newest first, as the Saved list's default "Recent" order. */
export function sortSaved(items, sort, details = new Map()) {
  const list = [...items];
  if (sort === 'name') return list.sort((a, b) => (a.name || '').localeCompare(b.name || '', undefined, { sensitivity: 'base' }));
  if (sort === 'twistiest') {
    const score = item => details.get(item.id)?.peak_density ?? -1;
    return list.sort((a, b) => score(b) - score(a));
  }
  return list.sort((a, b) => (b.saved_at || '').localeCompare(a.saved_at || ''));
}

/** Initials for the account control when there's no picture. */
export function initials(user) {
  const source = (user?.name || user?.email || '').trim();
  const parts = source.split(/[\s@._-]+/).filter(Boolean);
  return (parts.length > 1 ? parts[0][0] + parts[1][0] : source.slice(0, 2)).toUpperCase() || '?';
}

export const firstName = user => (user?.name || '').trim().split(/\s+/)[0] || user?.email || 'you';
