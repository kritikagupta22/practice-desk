/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx,ts,tsx}'],
  theme: {
    extend: {
      colors: {
        brand: {
          50: '#eef4ff',
          100: '#dce7ff',
          600: '#1d4ed8',
          700: '#1e40af',
          900: '#0f172a',
        },
      },
    },
  },
  plugins: [],
}
