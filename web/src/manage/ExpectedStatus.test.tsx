import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ResourceForm } from "./ResourceForm";
import { formatExpect, parseExpect } from "./statusCodes";
import { WebsiteForm } from "./WebsiteForm";

afterEach(cleanup);

describe("expected status codes (live test 2026-12-19: a redirect counted as healthy)", () => {
  it("reads codes and classes and names what is neither", () => {
    expect(parseExpect("200, 204 3XX")).toEqual({ value: [200, 204, "3xx"] });
    expect(parseExpect("200,200")).toEqual({ value: [200] });
    expect(parseExpect("2xx, 600")).toEqual({ error: "600 is neither a status code (100 to 599) nor a class like 2xx" });
    expect(parseExpect(" ")).toHaveProperty("error");
    expect(formatExpect([200, "3xx"])).toBe("200, 3xx");
  });

  it("a website can be checked for 2xx only", () => {
    const onSubmit = vi.fn();
    render(<WebsiteForm label="New website" submitLabel="Add website" onSubmit={onSubmit} onCancel={() => undefined} />);
    fireEvent.change(screen.getByLabelText("URL"), { target: { value: "https://shop.example/" } });
    fireEvent.change(screen.getByLabelText("Healthy when the answer is"), { target: { value: "2xx" } });
    fireEvent.click(screen.getByRole("button", { name: "Add website" }));
    expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({ expect_status: ["2xx"] }));
  });

  it("does not save a list it cannot read, and keeps the codes a website has", () => {
    const onSubmit = vi.fn();
    const site = { name: "shop", url: "https://shop.example/", expect_status: [200, 401] };
    render(<WebsiteForm label="Edit shop" value={site} submitLabel="Save" onSubmit={onSubmit} onCancel={() => undefined} />);
    const codes = screen.getByLabelText<HTMLInputElement>("Expected status codes");
    expect(codes.value).toBe("200, 401");
    fireEvent.change(codes, { target: { value: "200, banana" } });
    expect(screen.getByText(/banana is neither/)).toBeDefined();
    expect(screen.getByRole<HTMLButtonElement>("button", { name: "Save" }).disabled).toBe(true);
    fireEvent.change(codes, { target: { value: "2xx 401" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({ expect_status: ["2xx", 401] }));
  });

  it("an HTTP check of a device offers the same, a TCP check does not", () => {
    const onSubmit = vi.fn();
    render(
      <ResourceForm
        label="New device"
        value={{ name: "nas", type: "device" }}
        options={[]}
        zones={[]}
        submitLabel="Add"
        onSubmit={onSubmit}
        onCancel={() => undefined}
      />,
    );
    const address = screen.getByLabelText("Address");
    fireEvent.change(address, { target: { value: "192.0.2.10:22" } });
    expect(screen.queryByLabelText("Healthy when the answer is")).toBeNull();
    fireEvent.change(address, { target: { value: "https://nas.example/" } });
    fireEvent.change(screen.getByLabelText("Healthy when the answer is"), { target: { value: "2xx" } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    const submitted = onSubmit.mock.calls[0]?.[0] as { check?: { kind: string; expect_status?: unknown } };
    expect(submitted.check).toMatchObject({ kind: "http", expect_status: ["2xx"] });
  });
});
