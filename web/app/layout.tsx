import type { Metadata } from "next";
import "./style.css";

export const metadata: Metadata = {
  title: "PrepBuddy | Candidate profile",
  description: "Build and confirm your candidate profile from your CV.",
};

export default function Layout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body><main className="shell">{children}</main></body>
    </html>
  );
}
