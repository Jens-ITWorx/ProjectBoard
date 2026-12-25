// What the app keeps in this browser for one account. Signing out leaves favorites, the saved work view and the
// workload figures in place, because no server has a copy; "sign out and erase" in the settings removes them too.
// The look of the app (theme, density, motion, language) is no account data and always stays.
const byWorkspace = ["today:favorites:", "work-view:", "capacity:"]; // <prefix><workspace>:<account>

function remove(store: Storage, unwanted: (key: string) => boolean) {
  try {
    Array.from({length: store.length}, (_, i) => store.key(i))
      .filter((key): key is string => key !== null && unwanted(key))
      .forEach(key => store.removeItem(key));
  } catch {
    /* storage blocked: then nothing was kept either */
  }
}

/** Scroll positions belong to the visit that ends. */
export const forgetVisit = () => remove(sessionStorage, key => key.startsWith("scroll:"));

/** Everything personal of this account; other accounts on this browser keep theirs. */
export const forgetAccount = (account: string) =>
  remove(
    localStorage,
    key =>
      key.startsWith(`pref:stars:${encodeURIComponent(account)}:`) ||
      byWorkspace.some(prefix => key.startsWith(prefix) && key.slice(key.indexOf(":", prefix.length) + 1) === account),
  );
