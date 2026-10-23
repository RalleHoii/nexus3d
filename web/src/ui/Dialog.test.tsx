import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Dialog } from "./Dialog";

afterEach(() => {
  cleanup();
});

describe("a dialog", () => {
  it("closes with Escape also when a control that got disabled dropped the focus", () => {
    const onClose = vi.fn();
    render(
      <Dialog label="Settings" onClose={onClose}>
        <button type="button">Save</button>
      </Dialog>,
    );
    const save = screen.getByRole("button", { name: "Save" });
    expect(document.activeElement).toBe(save);
    // Saving disables the button: the browser moves the focus to the page.
    save.blur();
    expect(document.activeElement).toBe(document.body);
    fireEvent.keyDown(document.body, { key: "Tab" });
    expect(document.activeElement).toBe(save); // Tab goes back in
    save.blur();
    fireEvent.keyDown(document.body, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("leaves Escape to the topmost dialog", () => {
    const outer = vi.fn();
    const inner = vi.fn();
    render(
      <>
        <Dialog label="Outer" onClose={outer}>
          <button type="button">a</button>
        </Dialog>
        <Dialog label="Inner" onClose={inner}>
          <button type="button">b</button>
        </Dialog>
      </>,
    );
    (document.activeElement as HTMLElement | null)?.blur();
    fireEvent.keyDown(document.body, { key: "Escape" });
    expect(inner).toHaveBeenCalledTimes(1);
    expect(outer).not.toHaveBeenCalled();
  });
});
