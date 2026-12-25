import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import {
  ArrowRight,
  Eye,
  EyeOff,
  KeyRound,
  LockKeyhole,
  ShieldCheck,
} from "lucide-react";
import { json, setKey } from "./api";
import mark from "./icon.svg";
import shield from "./core.svg";

export function Access({ children }: { children: ReactNode }) {
  const [stage, setStage] = useState<"locked" | "setup" | "open">("locked");
  const [show, toggle] = useState(false);
  const [busy, wait] = useState(false);
  const [error, report] = useState("");
  const setup = stage === "setup";
  useEffect(() => {
    function lock() {
      setKey("");
      setStage("locked");
      toggle(false);
      report("");
    }
    window.addEventListener("lock", lock);
    return () => window.removeEventListener("lock", lock);
  }, []);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const value = String(
      new FormData(event.currentTarget).get("credential"),
    ).trim();
    wait(true);
    report("");
    try {
      if (setup) await json("buyer", JSON.stringify({ tin: value }));
      else setKey(value);
      const session = await json<{ configured: boolean }>("session");
      toggle(false);
      setStage(session.configured ? "open" : "setup");
    } catch (e) {
      if (!setup) setKey("");
      report(e instanceof Error ? e.message : "Unable to connect.");
    } finally {
      wait(false);
    }
  }
  if (stage === "open") return children;
  return (
    <>
      <header>
        <div className="shell access-bar">
          <div className="brand">
            <img src={mark} alt="" />
            FiscalGuard <span>ZW</span>
          </div>
          <span>
            <LockKeyhole /> {setup ? "Setup" : "Locked"}
          </span>
        </div>
      </header>
      <main className="shell">
        <div className="overview access">
          <div className="intro">
            <div className="rate">
              <i /> ZIMRA FDMS <span /> TaRMS
            </div>
            <h1>
              Your VAT <br />
              workspace<span>.</span>
            </h1>
            <p>
              Check fiscal receipts, resolve exceptions and reconcile input VAT
              with your TaRMS schedule.
            </p>
          </div>
          <form className="unlock" onSubmit={submit} key={stage}>
            <div className="emblem">
              <img src={shield} alt="" />
            </div>
            <h2>{setup ? "Set up your workspace" : "Admin sign in"}</h2>
            <p>
              {setup
                ? "Enter your organisation’s 10-digit TIN. This permanently links the workspace to this buyer."
                : "Enter your admin secret to open the work queue."}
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
              <button
                type="button"
                disabled={busy}
                onClick={() => window.dispatchEvent(new Event("lock"))}
              >
                Cancel setup
              </button>
            ) : (
              <small>
                <ShieldCheck />
                The app forgets your key on refresh or sign out.
              </small>
            )}
          </form>
        </div>
      </main>
    </>
  );
}
