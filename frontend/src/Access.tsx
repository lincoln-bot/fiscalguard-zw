import {
  useEffect,
  useState,
  type FormEvent,
  useRef,
  createContext,
} from "react";
import {
  ArrowRight,
  Eye,
  EyeOff,
  KeyRound,
  X,
  ShieldCheck,
} from "lucide-react";
import { json, setKey } from "./api";

import shield from "./core.svg";

export type Person = {
  name: string;
  role: "admin" | "reviewer" | "viewer";
  workspace: string;
  configured: boolean;
};
export const Admin = createContext<{
  unlocked: boolean;
  prompt: () => void;
  person?: Person;
}>({ unlocked: false, prompt: () => {} });

export function Access({
  close,
  unlock,
}: {
  close: () => void;
  unlock: (person: Person) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const person = useRef<Person | null>(null);
  const [setup, setSetup] = useState(false);
  const [show, toggle] = useState(false);
  const [busy, wait] = useState(false);
  const [error, report] = useState("");
  useEffect(() => {
    dialog.current?.showModal();
  }, []);
  function cancel() {
    if (busy) return;
    setKey("");
    close();
  }
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const value = String(
      new FormData(event.currentTarget).get("credential"),
    ).trim();
    wait(true);
    report("");
    try {
      if (setup) {
        await json("buyer", JSON.stringify({ tin: value }));
      } else {
        setKey(value);
        const session = await json<Person>("auth/login", "{}");
        person.current = session;
        localStorage.fiscalWorkspace = session.workspace;
        setKey(value);
        if (!session.configured) {
          if (session.role !== "admin")
            throw Error("An administrator must configure the buyer first.");
          toggle(false);
          setSetup(true);
          return;
        }
      }
      unlock(person.current!);
    } catch (e) {
      if (!setup) setKey("");
      report(e instanceof Error ? e.message : "Unable to connect.");
    } finally {
      wait(false);
    }
  }
  return (
    <dialog
      className="access-modal"
      ref={dialog}
      aria-labelledby="access-title"
      onCancel={(e) => {
        e.preventDefault();
        cancel();
      }}
    >
      <form className="unlock" onSubmit={submit} key={String(setup)}>
        <button
          type="button"
          className="dismiss"
          aria-label="Close"
          disabled={busy}
          onClick={cancel}
        >
          <X />
        </button>
        <div className="emblem">
          <img src={shield} alt="" />
        </div>
        <h2 id="access-title">
          {setup ? "Set up your workspace" : "Sign in to FiscalGuard"}
        </h2>
        <p>
          {setup
            ? "Enter your organisation’s 10-digit TIN. This permanently links the workspace to this buyer."
            : "Use the personal access key issued for your workspace."}
        </p>
        <label htmlFor="credential">
          {setup ? "Buyer TIN" : "Personal access key"}
        </label>
        <div className="key-input">
          <KeyRound />
          <input
            id="credential"
            name="credential"
            autoFocus
            required
            type={setup || show ? "text" : "password"}
            autoComplete={setup ? "off" : "current-password"}
            inputMode={setup ? "numeric" : "text"}
            pattern={setup ? "[0-9]{10}" : undefined}
            placeholder={setup ? "10 digits" : "Paste your personal key"}
            aria-describedby={error ? "access-error" : undefined}
          />
          {!setup && (
            <button
              type="button"
              aria-label={show ? "Hide key" : "Show key"}
              onClick={() => toggle(!show)}
            >
              {show ? <EyeOff /> : <Eye />}
            </button>
          )}
        </div>
        {setup && (
          <label className="consent">
            <input type="checkbox" required />
            I’ve checked the buyer TIN.
          </label>
        )}
        {error && (
          <div id="access-error" role="alert">
            {error}
          </div>
        )}
        <button className="primary" disabled={busy}>
          {busy ? "Checking…" : setup ? "Save and continue" : "Sign in"}
          <ArrowRight />
        </button>
        {setup ? (
          <button type="button" disabled={busy} onClick={cancel}>
            Cancel setup
          </button>
        ) : (
          <small>
            <ShieldCheck />
            The app forgets your key on refresh or sign out.
          </small>
        )}
        <details>
          <summary>Privacy notice</summary>
          <p>
            Your organisation stores receipts, original photos, transcriptions,
            buyer and supplier details and review history for reconciliation.
            Authorised workspace users can read them. Offline OCR runs on the
            server. External AI receives images only when selected with consent
            in this app. Opening WhatsApp shares the draft with WhatsApp. Queued
            scans stay encrypted on this device until uploaded. Ask your
            administrator about access, corrections, deletion, retention and
            backup expiry. Use synthetic data until your organisation has
            approved these arrangements.
          </p>
        </details>
      </form>
    </dialog>
  );
}
