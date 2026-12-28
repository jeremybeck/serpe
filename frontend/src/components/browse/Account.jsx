import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { Drawer } from '@base-ui/react/drawer';
import { AlertDialog } from '@base-ui/react/alert-dialog';
import { ChevronRight, Heart, LogOut, Shield, UserRound, X } from 'lucide-react';
import * as api from '../../services/accountApi';
import { readSaved, toggleSaved, writeSaved } from './detailModel';
import { cleanForMerge, displayEntry, firstName, initials, validId } from './savedModel';
import { GoogleButton, forgetGoogleSelection, revokeGoogle, setCredentialHandler, signInAvailable } from './GoogleSignIn';

// Accounts v1 (A04): who is signed in, where saves live (the account when signed in, this device
// otherwise) and the notices of ruling §3. Signed-out saving works exactly as before A04.

const AccountContext = createContext(null);
export const useAccount = () => useContext(AccountContext);

const storage = () => { try { return window.localStorage; } catch { return null; } };
const OFFERED_KEY = 'serpe.signInOffered.v1';    // the first-save offer shows once per device
const CARD_KEY = 'serpe.syncCardDismissed.v1';   // the Saved card's ✕ collapses it for 30 days
const CARD_DAYS = 30;
const flag = {
  get: key => { try { return storage()?.getItem(key) ?? null; } catch { return null; } },
  set: (key, value) => { try { storage()?.setItem(key, value); } catch { /* private mode: the offer may repeat */ } },
};
const entryFor = road => ({ id: road.id, name: road.title ?? road.name ?? null, subtitle: road.subtitle ?? null, center: road.center ?? null });
const byRecent = list => [...list].sort((a, b) => (b.saved_at || '').localeCompare(a.saved_at || ''));
const addedText = n => `${n} ${n === 1 ? 'road' : 'roads'} from this phone ${n === 1 ? 'was' : 'were'} added to your saved roads.`;

export function AccountProvider({ children }) {
  const available = signInAvailable();
  const [user, setUser] = useState(available ? undefined : null); // undefined while checking
  const [server, setServer] = useState(null), [serverError, setServerError] = useState(false);
  const [device, setDevice] = useState(() => readSaved(storage()));
  const [toast, setToast] = useState(null), [panel, setPanel] = useState(null);
  const [cardDismissed, setCardDismissed] = useState(() => Date.now() - Date.parse(flag.get(CARD_KEY) || 0) < CARD_DAYS * 864e5);
  const pending = useRef(new Map()); // road id -> in-flight server change, so Undo runs after it
  const reloadDevice = useCallback(() => setDevice(readSaved(storage())), []);
  const notify = useCallback((text, action = null, ms = 4000) => setToast({ id: `${Date.now()}-${Math.random()}`, text, action, ms }), []);
  useEffect(() => {
    if (!toast) return undefined;
    const timer = setTimeout(() => setToast(current => (current?.id === toast.id ? null : current)), toast.ms);
    return () => clearTimeout(timer);
  }, [toast]);
  // Another tab changed the device list.
  useEffect(() => { const sync = () => reloadDevice(); window.addEventListener('storage', sync); return () => window.removeEventListener('storage', sync); }, [reloadDevice]);

  const loadServer = useCallback(async () => {
    try { setServer(byRecent(await api.listSaved())); setServerError(false); } catch { setServerError(true); }
  }, []);

  /** Device saves → account (union, earliest date). The device copy is cleared only after the server has
   *  confirmed every batch; on failure it stays and the next launch tries again (ruling §3). */
  const mergeDevice = useCallback(async () => {
    const { batches } = cleanForMerge(readSaved(storage()));
    let added = 0;
    for (const batch of batches) {
      added += (await api.mergeSaved(batch)).added;
      // QA D2: remove only what this batch sent and the server confirmed. A save made meanwhile
      // (another tab, or this one before the session check finished) stays for the next merge.
      const sent = new Set(batch.map(road => road.id));
      writeSaved(storage(), readSaved(storage()).filter(item => !sent.has(item.id)));
      reloadDevice();
    }
    // Entries with no usable road id (never sent) can't be opened or merged: not real saves, so they go too.
    const list = readSaved(storage());
    if (list.some(item => !validId(item.id))) { writeSaved(storage(), list.filter(item => validId(item.id))); reloadDevice(); }
    return added;
  }, [reloadDevice]);

  const finishSignIn = useCallback(async (me, explicit) => {
    setUser(me);
    let added = 0;
    try { added = await mergeDevice(); } catch { /* kept on the device; retried on the next launch */ }
    await loadServer();
    if (explicit) notify(added > 0 ? `Signed in. ${addedText(added)}` : `Signed in as ${firstName(me)}.`, null, 6000);
    else if (added > 0) notify(addedText(added)[0].toUpperCase() + addedText(added).slice(1), null, 6000);
  }, [loadServer, mergeDevice, notify]);

  useEffect(() => {
    if (!available) return;
    // GIS redirect mode lands back on /?signin=ok|failed (backend/api/accounts.py).
    const params = new URLSearchParams(window.location.search), redirect = params.get('signin');
    if (redirect) {
      params.delete('signin');
      const query = params.toString();
      window.history.replaceState(window.history.state, '', window.location.pathname + (query ? `?${query}` : '') + window.location.hash);
    }
    api.getMe().then(me => {
      if (me) finishSignIn(me, redirect === 'ok');
      else { setUser(null); if (redirect === 'failed') notify("Couldn't sign in. Try again."); }
    }).catch(() => setUser(null)); // offline or server trouble: saves go to the device and merge later
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const signIn = useCallback(async credential => {
    try {
      const me = await api.signInWithGoogle(credential);
      setPanel(null);
      await finishSignIn(me, true);
    } catch { notify("Couldn't sign in. Try again."); }
  }, [finishSignIn, notify]);
  useEffect(() => { setCredentialHandler(signIn); return () => setCredentialHandler(null); }, [signIn]);

  /** The server forgot the session (expired, deleted elsewhere): carry on signed out. */
  const lostSession = useCallback(error => {
    if (error?.status !== 401) return false;
    setUser(null); setServer(null);
    return true;
  }, []);

  const saveOnDevice = useCallback(road => {
    const result = toggleSaved(storage(), road);
    reloadDevice();
    if (!result.stored) return notify('Saving is unavailable in this browser.');
    if (available && !flag.get(OFFERED_KEY)) {
      flag.set(OFFERED_KEY, new Date().toISOString());
      return notify('Saved on this phone. Sign in to keep it on all your devices.', { label: 'Sign in', run: () => setPanel('signin') }, 6000);
    }
    return notify('Saved on this phone.');
  }, [available, notify, reloadDevice]);

  const save = useCallback(function saveRoad(road) {
    if (!user) return saveOnDevice(road);
    const entry = { ...entryFor(road), saved_at: new Date().toISOString() };
    setServer(list => [entry, ...(list || []).filter(item => item.id !== entry.id)]); // the heart fills at once
    notify('Saved.');
    const request = api.saveRoad(entry).then(saved => setServer(list => (list || []).map(item => (item.id === saved.id ? saved : item))))
      .catch(error => {
        setServer(list => (list || []).filter(item => item.id !== entry.id));
        if (lostSession(error)) return saveOnDevice(road);
        return notify("Couldn't save. Check your connection.", { label: 'Retry', run: () => saveRoad(road) }, 6000);
      });
    pending.current.set(entry.id, request);
    return request;
  }, [user, saveOnDevice, notify, lostSession]);

  const restore = useCallback(async original => {
    if (!user) {
      const list = readSaved(storage());
      if (!list.some(item => item.id === original.id)) { writeSaved(storage(), [...list, original]); reloadDevice(); }
      return setToast(null);
    }
    setToast(null);
    setServer(list => (list?.some(item => item.id === original.id) ? list : byRecent([original, ...(list || [])])));
    await pending.current.get(original.id)?.catch(() => {});
    // Merge restores the original saved date (the union keeps the earlier one).
    const back = { ...entryFor(original), ...(original.saved_at ? { saved_at: original.saved_at } : {}) };
    return api.mergeSaved([back]).then(result => setServer(byRecent(result.roads))).catch(() => {
      setServer(list => (list || []).filter(item => item.id !== original.id));
      notify("Couldn't save. Check your connection.", { label: 'Retry', run: () => restore(original) }, 6000);
    });
  }, [user, notify, reloadDevice]);

  const remove = useCallback(function removeRoad(item) {
    if (!user) {
      const list = readSaved(storage()), original = list.find(saved => saved.id === item.id) || item;
      if (!writeSaved(storage(), list.filter(saved => saved.id !== item.id))) return notify('Saving is unavailable in this browser.');
      reloadDevice();
      return notify('Removed from saved roads.', { label: 'Undo', run: () => restore(original) }, 5000);
    }
    const original = (server || []).find(saved => saved.id === item.id) || item;
    setServer(list => (list || []).filter(saved => saved.id !== item.id));
    notify('Removed from saved roads.', { label: 'Undo', run: () => restore(original) }, 5000);
    const request = api.unsaveRoad(item.id).catch(error => {
      if (lostSession(error)) return;
      setServer(list => (list && !list.some(saved => saved.id === original.id) ? byRecent([original, ...list]) : list));
      notify("Couldn't remove it. Check your connection.", { label: 'Retry', run: () => removeRoad(original) }, 6000);
    });
    pending.current.set(item.id, request);
    return request;
  }, [user, server, notify, reloadDevice, restore, lostSession]);

  const signOut = useCallback(async () => {
    // QA D1: device saves that haven't reached the account yet (a failed merge) get one more try while the
    // session still exists; whatever is confirmed leaves the device, anything still unmerged stays on it.
    if (readSaved(storage()).length) { try { await mergeDevice(); } catch { /* kept below */ } }
    try { await api.signOut(); } catch (error) {
      if (error.status !== 401) return notify("Couldn't sign out. Check your connection.");
    }
    forgetGoogleSelection();
    // Ruling §3 / owner decision 2: a shared phone keeps no copy of the account's list, but a save that
    // exists only here is never thrown away (ruling §3: "Nothing is lost silently").
    const inAccount = new Set((server || []).map(item => item.id));
    const usable = new Set(cleanForMerge(readSaved(storage())).batches.flat().map(road => road.id)); // junk ids can never merge
    const unmerged = readSaved(storage()).filter(item => usable.has(item.id) && !inAccount.has(item.id));
    writeSaved(storage(), unmerged); reloadDevice();
    setUser(null); setServer(null); setPanel(null);
    if (unmerged.length) {
      const n = unmerged.length;
      return notify(`Signed out. ${n} ${n === 1 ? 'road' : 'roads'} saved on this phone couldn't be added to your account yet, so ${n === 1 ? 'it stays' : 'they stay'} here.`, null, 8000);
    }
    return notify('Signed out. Your saved roads are still in your account.', null, 5000);
  }, [notify, reloadDevice, mergeDevice, server]);

  const deleteAccount = useCallback(async () => {
    const email = user?.email;
    try { await api.deleteAccount(); } catch (error) {
      if (!lostSession(error)) { notify("Couldn't delete your account. Check your connection."); return false; }
    }
    writeSaved(storage(), []); reloadDevice();
    setUser(null); setServer(null); setPanel(null);
    notify('Your Serpe account was deleted.', null, 5000);
    forgetGoogleSelection();
    if (email) revokeGoogle(email); // ruling §4: the next sign-in asks for consent again
    return true;
  }, [user, notify, reloadDevice, lostSession]);

  const dismissCard = useCallback(() => { flag.set(CARD_KEY, new Date().toISOString()); setCardDismissed(true); }, []);

  const deviceView = useMemo(() => device.map(displayEntry), [device]);
  const saved = user ? server : deviceView;
  const value = useMemo(() => ({
    available, user, checking: user === undefined, saved: saved || [], savedLoading: !!user && server === null && !serverError,
    savedError: !!user && serverError, reloadSaved: loadServer,
    isSaved: id => (saved || []).some(item => item.id === id),
    toggle: road => ((saved || []).some(item => item.id === road.id) ? remove(entryFor(road)) : save(road)),
    remove, signOut, deleteAccount, toast, dismissToast: () => setToast(null), panel, setPanel,
    cardDismissed, dismissCard, notify,
  }), [available, user, saved, server, serverError, loadServer, remove, save, signOut, deleteAccount, toast, panel, cardDismissed, dismissCard, notify]);
  return <AccountContext.Provider value={value}>{children}</AccountContext.Provider>;
}

/** Ruling §2: 32 px in a 44 px hit area at the right end of the search capsule. */
export function AccountControl() {
  const account = useAccount();
  if (!account?.available && !account?.user) return null;
  const { user } = account;
  if (user === undefined) return <span className="account-control" aria-hidden="true"><span className="account-avatar account-avatar-pending" /></span>;
  return <button className="account-control" aria-label={user ? `Account: ${user.name || user.email}` : 'Sign in'}
    onClick={() => account.setPanel(user ? 'menu' : 'signin')}>
    {user ? <Avatar user={user} size={32} /> : <span className="account-avatar account-avatar-out"><UserRound size={19} aria-hidden="true" /></span>}
  </button>;
}

function Avatar({ user, size }) {
  const [broken, setBroken] = useState(false);
  return user.picture && !broken
    ? <img className="account-avatar" src={user.picture} alt="" width={size} height={size} referrerPolicy="no-referrer" onError={() => setBroken(true)} />
    : <span className="account-avatar account-avatar-initials" style={{ width: size, height: size, fontSize: size * .4 }} aria-hidden="true">{initials(user)}</span>;
}

/** Ruling §3: notices in one spot above the sheet, role="status", with an optional action. */
export function AccountToast() {
  const account = useAccount(), toast = account?.toast;
  return <div className="account-toast-region" aria-live="polite">
    {toast && <p className="account-toast" role="status" key={toast.id}>
      <span>{toast.text}</span>
      {toast.action && <button onClick={() => { const run = toast.action.run; account.dismissToast(); run(); }}>{toast.action.label}</button>}
    </p>}
  </div>;
}

function Sheet({ container, open, onClose, label, className = '', children }) {
  return <Drawer.Root open={open} onOpenChange={next => { if (!next) onClose(); }}>
    {container && <Drawer.Portal container={container}>
      <Drawer.Backdrop className="browse-picker-backdrop" />
      <Drawer.Viewport className="browse-picker-viewport"><Drawer.Popup className={`browse-sort-picker account-sheet ${className}`} aria-label={label}>
        {children}
      </Drawer.Popup></Drawer.Viewport>
    </Drawer.Portal>}
  </Drawer.Root>;
}

/** Screens 3, 7 and 8: the sign-in sheet, the account menu and the delete dialog. */
export function AccountPanels({ container, onShowSaved }) {
  const account = useAccount();
  if (!account) return null;
  const { panel, setPanel, user } = account, close = () => setPanel(null);
  const count = account.saved.length;
  return <>
    <Sheet container={container} open={panel === 'signin' && !user} onClose={close} label="Sign in to Serpe" className="account-signin">
      <Drawer.Title>Sign in to Serpe</Drawer.Title>
      <Drawer.Description className="account-lede">Keep your saved roads on every device: phone, tablet and computer.</Drawer.Description>
      <p className="account-note">Serpe gets only your name, email address and profile picture from Google. Without signing in, saving still works on this phone.</p>
      <GoogleButton />
      <p className="account-sheet-links"><a href="/privacy">Privacy</a> · <Drawer.Close className="account-link-button">Not now</Drawer.Close></p>
    </Sheet>
    <Sheet container={container} open={panel === 'menu' && !!user} onClose={close} label="Account" className="account-menu">
      {user && <>
        <div className="account-menu-head">
          <Avatar user={user} size={56} />
          <div><Drawer.Title>{user.name || user.email}</Drawer.Title>
            <Drawer.Description className="account-menu-email">{user.email}<br /><span>Signed in with Google</span></Drawer.Description></div>
        </div>
        <ul className="account-menu-rows">
          <li><button onClick={() => { close(); onShowSaved(); }}><Heart size={18} fill="currentColor" aria-hidden="true" /><span>Saved roads</span><b>{count}</b><ChevronRight size={18} aria-hidden="true" /></button></li>
          <li><button onClick={() => account.signOut()}><LogOut size={18} aria-hidden="true" /><span>Sign out</span></button></li>
          <li><a href="/privacy"><Shield size={18} aria-hidden="true" /><span>Privacy</span><ChevronRight size={18} aria-hidden="true" /></a></li>
          <li><button className="account-danger" onClick={() => setPanel('delete')}><span>Delete account…</span></button></li>
        </ul>
      </>}
    </Sheet>
    <AlertDialog.Root open={panel === 'delete' && !!user} onOpenChange={next => { if (!next) setPanel('menu'); }}>
      {container && <AlertDialog.Portal container={container}>
        <AlertDialog.Backdrop className="browse-picker-backdrop" />
        <AlertDialog.Popup className="account-dialog">
          <AlertDialog.Title>Delete your Serpe account?</AlertDialog.Title>
          <AlertDialog.Description>This permanently deletes your <b>{count} saved {count === 1 ? 'road' : 'roads'}</b> and your name, email and picture from Serpe. It can't be undone.</AlertDialog.Description>
          <p className="account-dialog-note">Your Google account isn't affected. Roads saved on this phone are removed too.</p>
          <div className="account-dialog-actions">
            <AlertDialog.Close className="account-cancel">Cancel</AlertDialog.Close>
            <button className="account-delete" onClick={() => account.deleteAccount()}>Delete account</button>
          </div>
        </AlertDialog.Popup>
      </AlertDialog.Portal>}
    </AlertDialog.Root>
  </>;
}

/** Ruling §2, prompt 2: the tinted card at the top of Saved mode when signed out; ✕ collapses it to a
 *  one-line link at the end of the list for 30 days. Nothing here when sign-in isn't available. */
export function SavedSyncCard() {
  const account = useAccount();
  if (!account?.available || account.user || account.checking || account.cardDismissed || !account.saved.length) return null;
  return <section className="account-card" aria-label="Sign in to sync">
    <button className="account-card-close" aria-label="Hide for now" onClick={account.dismissCard}><X size={16} aria-hidden="true" /></button>
    <p><b>Saved on this phone only.</b> Sign in to keep your saved roads on all your devices.</p>
    <GoogleButton />
  </section>;
}

export function SavedSyncLink() {
  const account = useAccount();
  if (!account?.available || account.user || account.checking || !account.cardDismissed || !account.saved.length) return null;
  return <p className="account-sync-link"><button onClick={() => account.setPanel('signin')}>Sign in to sync</button></p>;
}

/** Screen 5. */
export function SavedEmpty() {
  const account = useAccount();
  return <div className="browse-empty account-empty">
    <Heart size={32} aria-hidden="true" className="account-empty-heart" />
    <h2>No saved roads yet</h2>
    <p>Tap ♡ on any road to keep it here. Saved roads show on the map with this chip on.</p>
    {account?.available && !account.user && !account.checking && <div className="account-empty-signin"><p>Saving on another device?</p><GoogleButton /></div>}
  </div>;
}
