/** @type {import('tailwindcss').config} */
module.exports = {
  safelist: [
    // Feature gradient color stops (from features[].color dynamic concat)
    "from-violet-500",
    "to-indigo-500",
    "from-blue-500",
    "to-cyan-400",
    "from-fuchsia-500",
    "to-purple-500",
    "from-cyan-500",
    "to-blue-500",
    "from-emerald-500",
    "to-teal-400",
    "from-orange-500",
    "to-pink-500",
    // Common arbitrary opacity/color values used in class names throughout Home.jsx
    "bg-violet-500/10",
    "bg-white/[0.04]",
    "bg-gray-500/10",
    "bg-emerald-500/10",
    "bg-blue-500/20",
    "bg-violet-500/[0.08]",
  ],
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  darkMode: "class",
}