import { json, upload, type SavedRun } from "./api";

type Part = { iv: Uint8Array<ArrayBuffer>; body: ArrayBuffer };
type Job = { id: string; owner: string; parts: Part[] };
let account: Promise<{ owner: string; key: CryptoKey }> | undefined;
export function identify(secret: string, workspace: string) {
  account = secret
    ? (async () => {
        const bytes = new TextEncoder().encode(
          "fiscalguard offline v1/" + workspace + "/" + secret,
        );
        const digest = await crypto.subtle.digest("SHA-512", bytes);
        const key = await crypto.subtle.importKey(
          "raw",
          digest.slice(0, 32),
          "AES-GCM",
          false,
          ["encrypt", "decrypt"],
        );
        return {
          owner: Array.from(new Uint8Array(digest.slice(32))).join("."),
          key,
        };
      })()
    : undefined;
}
function access<T>(action: (s: IDBObjectStore) => IDBRequest<T>) {
  return new Promise<T>((resolve, reject) => {
    const db = indexedDB.open("fiscal-uploads", 1);
    db.onupgradeneeded = () =>
      db.result.createObjectStore("waiting", { keyPath: "id" });
    db.onerror = () => reject(db.error);
    db.onsuccess = () => {
      const tx = db.result.transaction("waiting", "readwrite");
      const request = action(tx.objectStore("waiting"));
      tx.oncomplete = () => resolve(request.result);
      tx.onabort = () => reject(tx.error);
      db.result.close();
    };
  });
}
export async function enqueue(files: File[]) {
  const active = await account;
  if (!active) throw Error("Sign in before queuing.");
  if (files.reduce((v, f) => v + f.size, 0) > 12 * 1024 ** 2)
    throw Error("Upload exceeds 12 MiB.");
  const parts: Part[] = [];
  for (const file of files) {
    const iv = crypto.getRandomValues(new Uint8Array(12));
    const payload = new Blob([
      JSON.stringify([file.name, file.type]),
      "\n",
      file,
    ]);
    parts.push({
      iv,
      body: await crypto.subtle.encrypt(
        { name: "AES-GCM", iv },
        active.key,
        await payload.arrayBuffer(),
      ),
    });
  }
  await access((s) =>
    s.put({ id: crypto.randomUUID(), owner: active.owner, parts }),
  );
}
let running = false;
export async function drain() {
  if (running || !account) return;
  running = true;
  const identity = account;
  try {
    const { owner, key } = await identity;
    const ids = await access((s) => s.getAllKeys());
    let sent = 0,
      failed = 0;
    for (const id of ids) {
      if (identity !== account) break;
      const job: Job = await access((s) => s.get(id));
      if (!job || job.owner !== owner) continue;
      try {
        const files: File[] = [];
        for (const { iv, body } of job.parts) {
          const data = new Uint8Array(
            await crypto.subtle.decrypt({ name: "AES-GCM", iv }, key, body),
          );
          const offset = data.indexOf(10);
          const [name, type] = JSON.parse(
            new TextDecoder().decode(data.subarray(0, offset)),
          );
          files.push(new File([data.slice(offset + 1)], name, { type }));
        }
        if (identity !== account) break;
        const body = upload(files[0]);
        for (const part of files.slice(1)) body.append("parts", part);
        await json<SavedRun>("audit/upload?provider=Offline", body);
        await access((s) => s.delete(id));
        sent++;
      } catch {
        failed++;
      }
    }
    return { sent, failed };
  } finally {
    running = false;
  }
}
