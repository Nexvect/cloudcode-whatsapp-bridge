/** Every IANA time zone the browser knows, for the time zone suggestions. */
export function timeZones(): string[] {
  try {
    return Intl.supportedValuesOf("timeZone");
  } catch {
    return [];
  }
}

/** Whether the browser accepts a time zone name, ignoring case. */
export function knownTimeZone(name: string): boolean {
  try {
    new Intl.DateTimeFormat("en", { timeZone: name.trim() });
    return true;
  } catch {
    return false;
  }
}

/** A rule for time zone fields: empty is fine, anything else must be a real zone. */
export function timeZoneRule(message = "Choose a time zone from the list, like Asia/Karachi.") {
  return (value: string) => (value.trim() === "" || knownTimeZone(value) ? null : message);
}
