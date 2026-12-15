/** Avatar initials: "Priya Sharma" → "PS", "Priya" → "PR". */
export function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean)
  if (parts.length > 1) return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase()
  return (parts[0] ?? '').slice(0, 2).toUpperCase()
}
