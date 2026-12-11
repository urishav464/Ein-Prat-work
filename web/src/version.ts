// The version of web/supabase/v2.sql this build needs — the number
// public.v2_ping() returns as «v2». The home's answer carries it too; when the
// database's number is lower (or a door the site calls is missing: PostgREST's
// PGRST202), the site says so plainly — «run v2.sql again» — instead of
// showing screens whose buttons answer «not saved». Bump it together with the
// number in v2_ping(), in the same commit, whenever the site starts to depend
// on a change to v2.sql.
export const EXPECTED_V2 = 1;

export function isStale(v2: unknown): boolean {
  return typeof v2 !== "number" || v2 < EXPECTED_V2;
}

// PostgREST's «function not found» — a door this build calls is not in the database
export function missingDoor(error: { code?: string; message?: string } | null | undefined): boolean {
  return Boolean(error && (error.code === "PGRST202" || /could not find the function/i.test(error.message ?? "")));
}
