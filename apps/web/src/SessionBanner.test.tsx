// @vitest-environment jsdom
import {cleanup, fireEvent, render, screen} from "@testing-library/react";
import {afterEach, expect, it, vi} from "vitest";
import {I18nProvider} from "./i18n";
import {SessionBanner} from "./SessionBanner";

afterEach(cleanup);

it("signs in in a separate window first and only then offers to leave the page", async () => {
  const onWindow = vi.fn().mockRejectedValueOnce(new Error("Popup closed by user")).mockResolvedValueOnce({});
  const onRedirect = vi.fn();
  render(
    <I18nProvider initial="en">
      <SessionBanner onWindow={onWindow} onRedirect={onRedirect} />
    </I18nProvider>,
  );
  expect(screen.getByRole("alert").textContent).toContain("Your session has expired.");
  expect(screen.queryByRole("button", {name: "Sign in in this window"})).toBeNull();
  fireEvent.click(screen.getByRole("button", {name: "Sign in again"}));
  const here = await screen.findByRole("button", {name: "Sign in in this window"});
  expect(screen.getByRole("alert").textContent).toContain("text you have not saved here is then lost");
  expect(onRedirect).not.toHaveBeenCalled();
  fireEvent.click(here);
  expect(onRedirect).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByRole("button", {name: "Sign in again"}));
  expect(onWindow).toHaveBeenCalledTimes(2);
});
