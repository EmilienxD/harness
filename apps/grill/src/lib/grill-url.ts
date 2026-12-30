export const DEFAULT_GRILL_URL = "https://grill-me-in-cloud.vercel.app";

const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/iu;

function resolveOrigin(requestOrigin?: string): string {
  const origin = (process.env["HARNESS_GRILL_URL"] || requestOrigin || DEFAULT_GRILL_URL).trim().replace(/\/+$/u, "");
  const parsed = new URL(origin);
  if (parsed.origin !== origin)
    throw new Error("HARNESS_GRILL_URL must be an origin without a path, query, or fragment");
  return origin;
}

export function canonicalSessionUrl(provider: string, sessionId: string, requestOrigin?: string): string {
  const origin = resolveOrigin(requestOrigin);
  return `${origin}/?session=${encodeURIComponent(`${provider}:${sessionId}`)}`;
}

export function canonicalInterviewUrl(interviewId: string, requestOrigin?: string): string {
  const origin = resolveOrigin(requestOrigin);
  return `${origin}/?interview=${encodeURIComponent(interviewId)}`;
}

export type ParsedInterviewRef =
  | { kind: "interview"; id: string }
  | { kind: "legacy"; provider: string; sessionId: string };

/**
 * Parse a portable interview UUID, a legacy `provider:session_id` alias, or a full board URL
 * (`?interview=<uuid>` or `?session=<provider>:<session_id>`) into an unambiguous reference.
 */
export function parseInterviewReference(raw: string): ParsedInterviewRef | null {
  const trimmed = raw.trim();
  if (!trimmed) return null;

  if (/^https?:\/\//iu.test(trimmed)) {
    try {
      const url = new URL(trimmed);
      const interview = url.searchParams.get("interview")?.trim();
      if (interview && UUID_PATTERN.test(interview)) return { kind: "interview", id: interview.toLowerCase() };
      const session = url.searchParams.get("session")?.trim();
      if (session) return parseInterviewReference(session);
      return null;
    } catch {
      return null;
    }
  }

  if (UUID_PATTERN.test(trimmed)) return { kind: "interview", id: trimmed.toLowerCase() };

  const separator = trimmed.indexOf(":");
  if (separator > 0 && separator < trimmed.length - 1) {
    const provider = trimmed.slice(0, separator).trim();
    const sessionId = trimmed.slice(separator + 1);
    if (provider && sessionId) return { kind: "legacy", provider, sessionId };
  }
  return null;
}
