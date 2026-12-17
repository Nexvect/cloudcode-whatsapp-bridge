import Link from "next/link";

export default function DashboardPage() {
  return (
    <div className="max-w-2xl space-y-4">
      <h1 className="text-2xl font-semibold">Dashboard</h1>
      <p className="text-gray-600">
        The foundation is in place. Inbox, Bulk Messaging, Contacts and Automations arrive in the
        next work packages.
      </p>
      <Link href="/status/" className="text-blue-700 underline">
        Check system status
      </Link>
    </div>
  );
}
