/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        // Page background
        page: "#0A0A0A",
        // Cards / panels
        panel: "#111111",
        "panel-border": "#1F1F1F",
        // Inputs and table rows
        input: "#161616",
        "input-border": "#262626",
        // Emerald accent
        emerald: {
          DEFAULT: "#10B981",
          light: "#34D399",
        },
        // Dirty / unsynced state
        dirty: "#F59E0B",
        // Removed offers
        removed: "#141414",
        "removed-text": "#6B7280",
      },
      borderRadius: {
        xl: "0.75rem",
      },
      fontFamily: {
        mono: [
          "ui-monospace",
          "SFMono-Regular",
          "Menlo",
          "Consolas",
          "Liberation Mono",
          "monospace",
        ],
      },
    },
  },
  plugins: [],
};