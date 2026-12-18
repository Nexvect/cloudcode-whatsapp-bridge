/** Join class names, skipping empty values. (No tailwind-merge: pass conflicting sizes as props.) */
export function cn(...classes: Array<string | false | null | undefined>): string {
  return classes.filter(Boolean).join(" ");
}
