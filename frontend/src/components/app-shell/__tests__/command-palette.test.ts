import { House } from "lucide-react";
import { describe, expect, it } from "vitest";

import { filterCommands, type Command } from "@/components/app-shell/command-palette";
import { routeTitle } from "@/components/app-shell/navigation";

const command = (label: string, keywords = "", section = "Workspace"): Command => ({
  id: label,
  label,
  section,
  icon: House,
  keywords,
  run: () => {},
});

const commands = [
  command("Inbox", "conversations chats messages"),
  command("Contacts", "people customers"),
  command("Bulk messaging", "broadcast campaigns"),
  command("Dark theme", "appearance", "Theme"),
];

describe("filterCommands", () => {
  it("returns everything for an empty query", () => {
    expect(filterCommands(commands, "  ")).toHaveLength(4);
  });

  it("ranks label prefixes before keyword matches", () => {
    expect(filterCommands(commands, "c").map((c) => c.label)[0]).toBe("Contacts");
    expect(filterCommands(commands, "messag").map((c) => c.label)).toEqual([
      "Bulk messaging",
      "Inbox",
    ]);
  });

  it("needs every word to match", () => {
    expect(filterCommands(commands, "dark appearance").map((c) => c.label)).toEqual(["Dark theme"]);
    expect(filterCommands(commands, "dark people")).toEqual([]);
  });
});

describe("routeTitle", () => {
  it("names signed-in routes with or without the trailing slash", () => {
    expect(routeTitle("/")).toBe("Dashboard");
    expect(routeTitle("/settings/whatsapp")).toBe("WhatsApp accounts");
    expect(routeTitle("/bulk-messaging/runs/")).toBe("Bulk run history");
    expect(routeTitle("/nowhere/")).toBeNull();
  });
});
