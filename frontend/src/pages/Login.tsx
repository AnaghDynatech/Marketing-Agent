import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { Button, PasswordInput, TextInput } from "@mantine/core";
import { IconChecks, IconFileText, IconSearch, IconSparkles, type Icon } from "@tabler/icons-react";
import { useAuth } from "../auth/AuthContext";
import { ApiError } from "../api";
import { Notice } from "../components/ui/Notice";

const POINTS: { icon: Icon; title: string; text: string }[] = [
  { icon: IconSearch, title: "Research", text: "finds the Microsoft updates and videos worth a post." },
  { icon: IconFileText, title: "Content", text: "drafts one-pagers and captions in Marketing's style." },
  { icon: IconChecks, title: "Approvals", text: "from a Marketing Head and the Director come before any post goes out." },
];

// Sign-in: a blue story panel (what the app does) beside the form. One column at <=760px,
// where the three points are hidden so the form stays near the top.
export default function Login() {
  const { login } = useAuth();
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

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
          <p className="ui-signin-lede">Use your Dynatech work email and password.</p>
          <form className="ui-signin-form" onSubmit={handleSubmit}>
            <TextInput
              label="Email"
              inputMode="email"
              autoComplete="username"
              placeholder="you@dynatechconsultancy.com"
              required
              autoFocus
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
            <Button type="submit" size="xl" loading={submitting} fullWidth>
              Sign in
            </Button>
          </form>
          <p className="ui-signin-footer">No account yet, or need a different role? Ask an Admin.</p>
        </section>
      </div>
    </main>
  );
}
