import type { Metadata } from "next";

export const metadata: Metadata = { title: "Sign in" };

/** Placeholder: real sign-in (email + password + MFA) arrives in Work Package 2. */
export default function LoginPage() {
  return (
    <main className="mx-auto mt-24 w-full max-w-sm space-y-6 p-6">
      <h1 className="text-2xl font-semibold">Sign in</h1>
      <form className="space-y-4" aria-describedby="login-note">
        <div>
          <label htmlFor="email" className="block text-sm font-medium">
            Email
          </label>
          <input
            id="email"
            type="email"
            autoComplete="email"
            disabled
            className="mt-1 w-full rounded border border-gray-300 px-3 py-2"
          />
        </div>
        <div>
          <label htmlFor="password" className="block text-sm font-medium">
            Password
          </label>
          <input
            id="password"
            type="password"
            autoComplete="current-password"
            disabled
            className="mt-1 w-full rounded border border-gray-300 px-3 py-2"
          />
        </div>
        <button
          type="submit"
          disabled
          className="w-full rounded bg-gray-900 px-3 py-2 text-white disabled:opacity-50"
        >
          Sign in
        </button>
      </form>
      <p id="login-note" className="text-sm text-gray-500">
        Sign-in is not available yet. It is part of the next work package.
      </p>
    </main>
  );
}
