import type { ReactNode } from "react";
import { ApiError } from "./api";

export function errorText(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return "Something went wrong. Try again.";
}

export function Notice({ tone, children }: { tone: "info" | "error"; children: ReactNode }) {
  return <div className={`notice ${tone}`} role={tone === "error" ? "alert" : "status"}>{children}</div>;
}
