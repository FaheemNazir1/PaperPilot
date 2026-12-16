/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      colors: {
        navy: {
          DEFAULT: '#202735',
          light: '#293245',
        },
        'slate-blue': {
          DEFAULT: '#35415A',
          soft: '#465473',
        },
        'fresh-sage': {
          DEFAULT: '#B6D894',
          hover: '#A6CD80',
          border: '#9CC278',
        },
        'pale-lime': {
          DEFAULT: '#E0F8C7',
          soft: '#EFFCE1',
        },
        workspace: '#F5F6F8',
        muted: '#737D8C',
        'border-subtle': '#E3E7ED',
      },
      fontFamily: {
        sans: ['Inter', 'system-ui', '-apple-system', 'BlinkMacSystemFont', 'Segoe UI', 'Roboto', 'sans-serif'],
        serif: ['Lora', 'Georgia', 'Cambria', 'Times New Roman', 'serif'],
        mono: ['JetBrains Mono', 'ui-monospace', 'SFMono-Regular', 'Menlo', 'Monaco', 'Consolas', 'monospace'],
      },
      boxShadow: {
        soft: '0 1px 2px rgba(32, 39, 53, 0.04), 0 2px 6px rgba(32, 39, 53, 0.03)',
        elevated: '0 6px 20px rgba(32, 39, 53, 0.08), 0 1px 3px rgba(32, 39, 53, 0.04)',
      },
    },
  },
  plugins: [],
};
