import { useState, type FormEvent } from "react";
import { Navigate, useNavigate } from "react-router-dom";
import { Button, Divider, PasswordInput, TextInput } from "@mantine/core";
import { IconChecks, IconFileText, IconSearch, IconSparkles, type Icon } from "@tabler/icons-react";
import { useAuth } from "../auth/AuthContext";
import { microsoftConfigured } from "../auth/microsoft";
import { ApiError } from "../api";
import { MicrosoftMark } from "../components/ui/MicrosoftMark";
import { Notice } from "../components/ui/Notice";

const POINTS: { icon: Icon; title: string; text: string }[] = [
  { icon: IconSearch, title: "Research", text: "finds the Microsoft updates and videos worth a post." },
  { icon: IconFileText, title: "Content", text: "drafts one-pagers and captions in Marketing's style." },
  { icon: IconChecks, title: "Approvals", text: "from a Marketing Head and the Director come before any post goes out." },
];

// Sign-in: a blue story panel (what the app does) beside the form. One column at <=760px,
// where the three points are hidden so the form stays near the top.
// With Microsoft sign-in set up (src/auth/microsoft.ts), its button is the main action and
// email + password stays below as a fallback; without it the page is the password form only.
export default function Login() {
  const { token, user, login, loginWithMicrosoft, microsoftBusy, microsoftError } = useAuth();
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  // Signed in (also right after Microsoft sends the browser back here): go to the app.
  if (token && user) return <Navigate to="/" replace />;

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await login(email, password);
      navigate("/");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Login failed. Please try again.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="ui-signin">
      <div className="ui-signin-card">
        <section className="ui-signin-story" aria-label="About Marketing Agent">
          <span className="ui-signin-disc" data-disc="a" aria-hidden="true" />
          <span className="ui-signin-disc" data-disc="b" aria-hidden="true" />
          <div className="ui-signin-brand">
            <span className="ui-signin-glass" data-size="lg" aria-hidden="true">
              <IconSparkles size={20} stroke={1.75} />
            </span>
            <span className="ui-signin-brand-name">Marketing Agent</span>
          </div>
          <div className="ui-signin-story-text">
            <p className="ui-signin-eyebrow">Dynatech Consultancy</p>
            <p className="ui-signin-headline">From Microsoft news to approved posts.</p>
          </div>
          <ul className="ui-signin-points">
            {POINTS.map(({ icon: PointIcon, title, text }) => (
              <li key={title} className="ui-signin-point">
                <span className="ui-signin-glass" aria-hidden="true">
                  <PointIcon size={18} stroke={1.75} />
                </span>
                <span>
                  <strong>{title}</strong> {text}
                </span>
              </li>
            ))}
          </ul>
        </section>

        <section className="ui-signin-action">
          <h1 className="ui-signin-title">Sign in</h1>
          <p className="ui-signin-lede">
            {microsoftConfigured
              ? "Use your Dynatech Microsoft account."
              : "Use your Dynatech work email and password."}
          </p>
          {microsoftConfigured && (
            <div className="ui-signin-provider">
              <Button
                size="xl"
                fullWidth
                loading={microsoftBusy}
                onClick={() => void loginWithMicrosoft()}
                leftSection={
                  <span className="ui-signin-provider-plate" aria-hidden="true">
                    <MicrosoftMark size={16} />
                  </span>
                }
              >
                Sign in with Microsoft
              </Button>
              {microsoftError && (
                <Notice tone="error" title="Microsoft sign-in failed">
                  {microsoftError}
                </Notice>
              )}
              <Divider className="ui-signin-or" label="or use your email and password" labelPosition="center" />
            </div>
          )}
          <form className="ui-signin-form" onSubmit={handleSubmit}>
            <TextInput
              label="Email"
              inputMode="email"
              autoComplete="username"
              placeholder="you@dynatechconsultancy.com"
              required
              autoFocus={!microsoftConfigured}
              value={email}
              onChange={(e) => setEmail(e.currentTarget.value)}
            />
            <PasswordInput
              label="Password"
              autoComplete="current-password"
              placeholder="Your password"
              required
              value={password}
              onChange={(e) => setPassword(e.currentTarget.value)}
            />
            {error && (
              <Notice tone="error" title="Sign-in failed">
                {error}
              </Notice>
            )}
            {microsoftConfigured ? (
              <Button type="submit" variant="default" size="lg" loading={submitting} disabled={microsoftBusy} fullWidth>
                Sign in with password
              </Button>
            ) : (
              <Button type="submit" size="xl" loading={submitting} fullWidth>
                Sign in
              </Button>
            )}
          </form>
          <p className="ui-signin-footer">No account yet, or need a different role? Ask an Admin.</p>
        </section>
      </div>
    </main>
  );
}
