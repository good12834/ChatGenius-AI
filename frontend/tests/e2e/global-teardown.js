import { execSync } from "node:child_process";
import path from "node:path";

/** Runs once after the whole Playwright run. */
export default function globalTeardown() {
  const python = path.resolve(
    process.cwd(), "..", "backend", "venv", "Scripts", "python.exe"
  );
  const script = path.resolve(
    process.cwd(), "tests", "e2e", "cleanup.py"
  );
  execSync(`"${python}" "${script}"`, { stdio: "inherit" });
}
