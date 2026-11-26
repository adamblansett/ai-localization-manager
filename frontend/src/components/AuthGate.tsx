import { useState, type FormEvent } from 'react';
import { Lock, UserCheck } from 'lucide-react';
import { apiClient, setAuthToken } from '../api/client';
import type { DemoAccountInfo, User } from '../types/api';

interface AuthGateProps {
  demoAccounts: DemoAccountInfo[];
  onAuthenticated: (user: User) => void;
}

export function AuthGate({ demoAccounts, onAuthenticated }: AuthGateProps) {
  const [mode, setMode] = useState<'login' | 'register'>('login');
  const [email, setEmail] = useState('linguist@l10n.local');
  const [fullName, setFullName] = useState('');
  const [password, setPassword] = useState('ChangeMe123!');
  const [busy, setBusy] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErrorMsg(null);
    try {
      const res =
        mode === 'login'
          ? await apiClient.login(email.trim(), password)
          : await apiClient.register({
              email: email.trim(),
              full_name: fullName.trim() || 'Localization User',
              password,
            });
      setAuthToken(res.access_token);
      onAuthenticated(res.user);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Authentication failed');
    } finally {
      setBusy(false);
    }
  }

  async function handleDemoLogin(account: DemoAccountInfo) {
    setBusy(true);
    setErrorMsg(null);
    try {
      const res = await apiClient.login(account.email, account.default_password);
      setAuthToken(res.access_token);
      onAuthenticated(res.user);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Demo login failed');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto max-w-md space-y-5 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
      <div className="flex items-center gap-2.5">
        <div className="rounded-lg bg-indigo-50 p-2 text-indigo-600">
          <Lock className="h-5 w-5" />
        </div>
        <div>
          <h2 className="text-base font-bold text-slate-900">
            {mode === 'login' ? 'Sign In to Localization Workbench' : 'Create Account'}
          </h2>
          <p className="text-xs text-slate-500">
            Role-based access controls govern edits, linguist approvals, and CI exports.
          </p>
        </div>
      </div>

      <form onSubmit={handleSubmit} className="space-y-3">
        {mode === 'register' && (
          <div>
            <label className="block text-xs font-medium text-slate-700" htmlFor="auth-full-name">
              Full Name
            </label>
            <input
              id="auth-full-name"
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
              required
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
            />
          </div>
        )}
        <div>
          <label className="block text-xs font-medium text-slate-700" htmlFor="auth-email">
            Email
          </label>
          <input
            id="auth-email"
            type="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            required
            className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
          />
        </div>
        <div>
          <label className="block text-xs font-medium text-slate-700" htmlFor="auth-password">
            Password
          </label>
          <input
            id="auth-password"
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
            className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
          />
        </div>

        {errorMsg && <p className="text-xs font-medium text-rose-600">{errorMsg}</p>}

        <button
          type="submit"
          disabled={busy}
          className="w-full rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
        >
          {busy ? 'Authenticating...' : mode === 'login' ? 'Sign In' : 'Register'}
        </button>
      </form>

      <div className="text-center">
        <button
          type="button"
          onClick={() => {
            setMode((prev) => (prev === 'login' ? 'register' : 'login'));
            setErrorMsg(null);
          }}
          className="text-xs font-medium text-indigo-600 hover:underline"
        >
          {mode === 'login' ? 'Need an account? Register' : 'Already have an account? Sign In'}
        </button>
      </div>

      {demoAccounts.length > 0 && (
        <div className="border-t border-slate-100 pt-4">
          <p className="mb-2 flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
            <UserCheck className="h-3.5 w-3.5 text-emerald-600" />
            Demo Role Quick Sign-In
          </p>
          <div className="grid grid-cols-2 gap-2">
            {demoAccounts.map((acc) => (
              <button
                key={acc.email}
                type="button"
                disabled={busy}
                onClick={() => void handleDemoLogin(acc)}
                className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-2 text-left text-xs hover:border-indigo-300 hover:bg-indigo-50/60"
              >
                <span className="block font-semibold text-slate-900">{acc.full_name}</span>
                <span className="block text-[10px] font-medium uppercase text-indigo-700">
                  {acc.role.replace('_', ' ')}
                </span>
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
