import { readFileSync, writeFileSync } from "node:fs";
const names = [
  "react",
  "react-dom",
  "scheduler",
  "lucide-react",
  "daisyui",
  "tailwindcss",
  "@fontsource-variable/ibm-plex-sans",
  "@fontsource/ibm-plex-mono",
];
const sections = names.map((name) => {
  const root = "node_modules/" + name;
  const { version } = JSON.parse(readFileSync(root + "/package.json", "utf8"));
  return (
    name + " " + version + "\n\n" + readFileSync(root + "/LICENSE", "utf8")
  );
});
writeFileSync(
  "../src/agent_studio/static/third-party.txt",
  sections.join("\n\n"),
);
