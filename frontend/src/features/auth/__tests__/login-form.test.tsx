import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { readTokenFromHash } from "@/features/auth/api";
import { LoginForm, safeNextPath } from "@/features/auth/login-form";
import { AuthProvider } from "@/lib/auth/auth-provider";

const replace = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ replace, push: vi.fn() }) }));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });

function renderLogin() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <AuthProvider>
        <LoginForm />
      </AuthProvider>
    </QueryClientProvider>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("LoginForm", () => {
  it("asks for the authenticator code when MFA is on, then signs in", async () => {
    const me = {
      user: {
        id: "u",
        email: "a@example.com",
        full_name: "Ayesha",
        status: "active",
        mfa_enabled: true,
      },
      platform_roles: [],
      platform_permissions: [],
      memberships: [],
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        if (url.endsWith("/auth/refresh")) return json(401, { error: { code: "SESSION_INVALID" } });
        if (url.endsWith("/auth/login"))
          return json(200, { mfa_required: true, mfa_token: "challenge" });
        if (url.endsWith("/auth/mfa/verify"))
          return json(200, { access_token: "tok", expires_in: 900 });
        if (url.endsWith("/me")) return json(200, me);
        return json(404, {});
      }),
    );
    renderLogin();

    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "a@example.com" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "a long password" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));

    const code = await screen.findByLabelText(/6-digit code/);
    fireEvent.change(code, { target: { value: "123456" } });
    fireEvent.click(screen.getByRole("button", { name: "Verify" }));

    await waitFor(() => expect(replace).toHaveBeenCalledWith("/"));
  });

  it("shows the server's error message on wrong credentials", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        json(401, {
          error: { code: "INVALID_CREDENTIALS", message: "Email or password is incorrect." },
        }),
      ),
    );
    renderLogin();
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "a@example.com" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "wrong" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Email or password is incorrect.");
  });
});

describe("helpers", () => {
  it("only redirects to same-site paths after login", () => {
    expect(safeNextPath("/settings/users/")).toBe("/settings/users/");
    expect(safeNextPath("https://evil.example")).toBe("/");
    expect(safeNextPath("//evil.example")).toBe("/");
    expect(safeNextPath(null)).toBe("/");
  });

  it("reads the token from the URL fragment", () => {
    expect(readTokenFromHash("#token=abc123")).toBe("abc123");
    expect(readTokenFromHash("")).toBe("");
  });
});
