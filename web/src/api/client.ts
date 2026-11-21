import createClient from "openapi-fetch";
import type { components, paths } from "./schema";

export type Schemas = components["schemas"];

/** One typed client for every route; types come from openapi.json (npm run gen:api). */
export const api = createClient<paths>({ baseUrl: "" });

export class ApiError extends Error {
  constructor(
    public kind: string,
    message: string,
    public problems: string[] = [],
    public status = 0,
  ) {
    super(message);
  }
}

type Reply<T> = { data?: T; error?: unknown; response: Response };

/** Returns the data or throws an ApiError built from the server's one error shape. */
export async function unwrap<T>(promise: Promise<Reply<T>>): Promise<T> {
  const { data, error, response } = await promise;
  if (error !== undefined || data === undefined) {
    const body = (error as { error?: Schemas["ErrorBody"] } | undefined)?.error;
    throw new ApiError(
      body?.kind ?? "Error",
      body?.message ?? `request failed (${response.status})`,
      body?.problems ?? [],
      response.status,
    );
  }
  return data;
}

export function errorText(e: unknown): string {
  if (e instanceof ApiError) {
    return e.problems.length ? `${e.message}\n- ${e.problems.join("\n- ")}` : e.message;
  }
  return e instanceof Error ? e.message : String(e);
}
