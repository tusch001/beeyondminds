const DB_NAME = 'beeyondminds_ui_db';
const DB_VERSION = 1;
const STORE_PERKS = 'perks';

let dbPromise = null;

/**
 * Opens (and initializes if needed) the IndexedDB database.
 * @returns {Promise<IDBDatabase>}
 */
function openDB() {
  if (dbPromise) return dbPromise;

  dbPromise = new Promise((resolve, reject) => {
    const request = indexedDB.open(DB_NAME, DB_VERSION);

    request.onupgradeneeded = (event) => {
      const db = event.target.result;
      if (!db.objectStoreNames.contains(STORE_PERKS)) {
        db.createObjectStore(STORE_PERKS, { keyPath: 'id' });
      }
    };

    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });

  return dbPromise;
}

/**
 * Loads all saved perks/presets from IndexedDB.
 * @returns {Promise<Array<object>>}
 */
export async function getAllPerks() {
  const db = await openDB();
  return new Promise((resolve, reject) => {
    const tx = db.transaction(STORE_PERKS, 'readonly');
    const store = tx.objectStore(STORE_PERKS);
    const request = store.getAll();

    request.onsuccess = () => {
      const items = request.result || [];
      items.sort((a, b) => (b.updatedAt || 0) - (a.updatedAt || 0));
      resolve(items);
    };
    request.onerror = () => reject(request.error);
  });
}

/**
 * Creates or updates a perk/preset in IndexedDB.
 * @param {object} perk
 * @returns {Promise<object>}
 */
export async function savePerk(perk) {
  const db = await openDB();
  const record = {
    id: perk.id || crypto.randomUUID(),
    name: perk.name.trim(),
    workdir: (perk.workdir || '').trim(),
    url: perk.url.trim(),
    model: (perk.model || '').trim(),
    criticModel: (perk.criticModel || '').trim(),
    criticUrl: (perk.criticUrl || '').trim(),
    criticApiKey: perk.criticApiKey || '',
    criticMode: perk.criticMode || 'inherit',
    apiKey: perk.apiKey || '',
    mode: perk.mode === 'external' ? 'external' : 'local',
    updatedAt: Date.now(),
  };

  return new Promise((resolve, reject) => {
    const tx = db.transaction(STORE_PERKS, 'readwrite');
    const store = tx.objectStore(STORE_PERKS);
    const request = store.put(record);

    request.onsuccess = () => resolve(record);
    request.onerror = () => reject(request.error);
  });
}

/**
 * Deletes a perk/preset by ID from IndexedDB.
 * @param {string} id
 * @returns {Promise<void>}
 */
export async function deletePerk(id) {
  const db = await openDB();
  return new Promise((resolve, reject) => {
    const tx = db.transaction(STORE_PERKS, 'readwrite');
    const store = tx.objectStore(STORE_PERKS);
    const request = store.delete(id);

    request.onsuccess = () => resolve();
    request.onerror = () => reject(request.error);
  });
}
