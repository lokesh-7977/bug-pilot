import { createFileRoute } from "@tanstack/react-router";
import { LandingPage } from "~/features/landing/landing-page";

export const Route = createFileRoute("/")({
  head: () => ({
    meta: [{ title: "BugPilot: give it a URL, let AI find the bugs" }],
  }),
  component: LandingPage,
});
