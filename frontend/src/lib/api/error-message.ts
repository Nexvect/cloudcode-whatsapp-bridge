import { ApiError } from "@/lib/api/client";

/** Turn any thrown error into one sentence a user can act on. */
export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 429) return "Too many attempts. Wait a minute and try again.";
    return error.message;
  }
  return "Something went wrong. Check your connection and try again.";
}
