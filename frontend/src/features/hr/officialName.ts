export const nameFields = [
  ["full_legal_name", "Full legal name", 240],
  ["given_name", "Given name", 120],
  ["middle_name", "Middle name", 120],
  ["family_name", "Family name", 120],
  ["suffix", "Suffix", 40],
] as const;
export type LegalIdentity = Record<(typeof nameFields)[number][0], string | null>;

export function readLegalIdentity(fields: FormData) {
  const identity = Object.fromEntries(nameFields.map(([name]) => [name, String(fields.get(name) ?? "").trim() || null])) as LegalIdentity;
  return Object.values(identity).some(Boolean) ? identity : null;
}
