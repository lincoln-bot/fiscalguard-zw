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

export const Admin = createContext({ unlocked: false, prompt: () => {} });

export function Access({
  close,
  unlock,
}: {
  close: () => void;
  unlock: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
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
        const session = await json<{ configured: boolean }>("auth/login", "{}");
        if (!session.configured) {
          toggle(false);
          setSetup(true);
          return;
        }
      }
      unlock();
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
          {setup ? "Set up your workspace" : "Admin sign in"}
        </h2>
        <p>
          {setup
            ? "Enter your organisation’s 10-digit TIN. This permanently links the workspace to this buyer."
            : "Enter your admin secret to edit receipts and manage schedules."}
        </p>
        <label htmlFor="credential">
          {setup ? "Buyer TIN" : "Admin secret"}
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
            placeholder={setup ? "10 digits" : "Enter your secret"}
            aria-describedby={error ? "access-error" : undefined}
          />
          {!setup && (
            <button
              type="button"
              aria-label={show ? "Hide secret" : "Show secret"}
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
          {busy
            ? "Checking…"
            : setup
              ? "Save and continue"
              : "Unlock workspace"}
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
      </form>
    </dialog>
  );
}
