import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

// Testing Library only unmounts automatically when test globals are enabled; we keep globals
// off (explicit imports), so unmount after every test here. Otherwise a page rendered by one
// test is still in the DOM during the next one.
afterEach(() => {
  cleanup();
});

// jsdom has no layout: every element measures 0 × 0, so a virtualised list would render no
// rows. Give scroll containers marked `data-virtual-root` a viewport size, and stub scrolling.
// (Some test files run in the node environment, which has no DOM at all.)
for (const [property, size] of typeof HTMLElement === "undefined"
  ? []
  : ([
      ["clientHeight", 800],
      ["clientWidth", 600],
    ] as const)) {
  const original = Object.getOwnPropertyDescriptor(HTMLElement.prototype, property);
  Object.defineProperty(HTMLElement.prototype, property, {
    configurable: true,
    get(this: HTMLElement) {
      if (this.hasAttribute("data-virtual-root")) return size;
      return original?.get ? (original.get.call(this) as number) : 0;
    },
  });
}
if (typeof Element !== "undefined") {
  Element.prototype.scrollTo ??= function scrollTo() {};
  Element.prototype.scrollIntoView ??= function scrollIntoView() {};
}
