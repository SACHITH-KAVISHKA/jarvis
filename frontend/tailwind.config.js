/** @type {import('tailwindcss').Config} */
export default {
  darkMode: "class",
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        // Original, restrained palette — a calm slate base with a single cool
        // accent. Deliberately not a movie replica: no neon, no glowing rings.
        base: {
          950: "#0a0c10",
          900: "#0e1117",
          850: "#141821",
          800: "#1a1f2b",
          700: "#232a38",
          600: "#2f3747",
        },
        accent: {
          400: "#5e6ad2",
          500: "#4c5bd4",
          600: "#3f4bb8",
        },
        online: "#3fb950",
        warn: "#d29922",
        offline: "#f85149",
      },
      fontFamily: {
        sans: ["Inter", "system-ui", "-apple-system", "Segoe UI", "sans-serif"],
        mono: ["'JetBrains Mono'", "ui-monospace", "SFMono-Regular", "monospace"],
      },
      keyframes: {
        "fade-in": {
          "0%": { opacity: "0", transform: "translateY(4px)" },
          "100%": { opacity: "1", transform: "translateY(0)" },
        },
        blink: {
          "0%, 100%": { opacity: "1" },
          "50%": { opacity: "0.2" },
        },
      },
      animation: {
        "fade-in": "fade-in 0.2s ease-out",
        blink: "blink 1.1s ease-in-out infinite",
      },
    },
  },
  plugins: [],
};
