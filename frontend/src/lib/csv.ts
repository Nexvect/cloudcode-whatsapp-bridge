/**
 * Rows to CSV. Every cell is quoted so commas and quotes stay safe, and text that starts like a
 * formula (= + - @) gets a leading apostrophe so a spreadsheet shows it rather than runs it.
 */
export function toCsv(rows: Array<Array<string | number>>): string {
  const cell = (value: string | number) => {
    const text =
      typeof value === "string" && /^[=+\-@\t\r]/.test(value) ? `'${value}` : String(value);
    return `"${text.replace(/"/g, '""')}"`;
  };
  return rows.map((row) => row.map(cell).join(",")).join("\r\n");
}

/** Saves rows as a CSV file through a temporary link. */
export function downloadCsv(filename: string, rows: Array<Array<string | number>>) {
  const blob = new Blob([toCsv(rows)], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  URL.revokeObjectURL(url);
}
