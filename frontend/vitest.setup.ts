import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

// Testing Library only unmounts automatically when test globals are enabled; we keep globals
// off (explicit imports), so unmount after every test here. Otherwise a page rendered by one
// test is still in the DOM during the next one.
afterEach(() => {
  cleanup();
});
