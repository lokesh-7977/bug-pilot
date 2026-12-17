import {
  FlaskConical,
  Globe,
  type LucideIcon,
  Route as Path,
  RotateCcw,
  SlidersHorizontal,
  Sparkles,
} from "lucide-react";

export const MODE_KEYS = [
  "quick",
  "full",
  "journey",
  "api",
  "regression",
  "custom",
] as const;
export type Mode = (typeof MODE_KEYS)[number];

export const MODES: Record<
  Mode,
  { label: string; hint: string; icon: LucideIcon; ai?: true }
> = {
  quick: {
    label: "Quick website scan",
    hint: "Checks each page for errors, dead links, accessibility, phone layout and speed. Submits nothing.",
    icon: Globe,
  },
  full: {
    label: "Full website test",
    hint: "Opens every page, clicks the buttons, uses every field, and fills in and submits forms. Reports what breaks.",
    icon: Sparkles,
  },
  journey: {
    label: "User journey",
    hint: "An AI model tries to reach a goal you describe. The way there becomes a test.",
    icon: Path,
    ai: true,
  },
  api: {
    label: "API test",
    hint: "Sends requests and checks the answers. Uses your saved API tests.",
    icon: FlaskConical,
  },
  regression: {
    label: "Regression test",
    hint: "Runs saved tests again to see whether something broke.",
    icon: RotateCcw,
  },
  custom: {
    label: "Custom",
    hint: "Choose the checks, limits, login and recordings yourself.",
    icon: SlidersHorizontal,
  },
};
