export default function AuthLayout({ children }: LayoutProps<"/">) {
  return <main className="mx-auto mt-24 w-full max-w-sm space-y-6 p-6">{children}</main>;
}
