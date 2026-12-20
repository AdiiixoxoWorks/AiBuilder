/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        ink: {
          950: '#08090b',
          900: '#0b0c0f',
          850: '#101218',
          800: '#14171f',
          750: '#1a1e28',
          700: '#222733',
          600: '#2f3645',
          500: '#4a5366',
          300: '#9aa3b5',
          200: '#c7cedb',
          100: '#e8ecf3',
        },
        mcb: {
          50: '#fff1f2',
          100: '#ffe0e3',
          300: '#ff8a96',
          400: '#ff596a',
          500: '#ff3547',
          600: '#e11d33',
          700: '#b91528',
          900: '#5c0a14',
        },
        signal: '#5eead4',
        warn: '#ffb020',
      },
      fontFamily: {
        sans: ['"SF Pro Text"', '"Helvetica Neue"', 'Helvetica', 'Arial', 'system-ui', 'sans-serif'],
        display: ['"SF Pro Display"', '"Helvetica Neue"', 'Helvetica', 'Arial', 'system-ui', 'sans-serif'],
        mono: ['"SF Mono"', 'ui-monospace', 'Menlo', 'Consolas', 'monospace'],
      },
      boxShadow: {
        panel: '0 1px 0 0 rgba(255,255,255,0.04) inset, 0 18px 40px -24px rgba(0,0,0,0.9)',
        glow: '0 0 0 1px rgba(255,53,71,0.35), 0 0 28px -6px rgba(255,53,71,0.45)',
        signal: '0 0 24px -8px rgba(94,234,212,0.55)',
      },
      keyframes: {
        blink: { '0%,100%': { opacity: '1' }, '50%': { opacity: '0.25' } },
        pulseRing: { '0%': { boxShadow: '0 0 0 0 rgba(255,53,71,0.55)' }, '100%': { boxShadow: '0 0 0 14px rgba(255,53,71,0)' } },
        sweep: { '0%': { transform: 'translateX(-100%)' }, '100%': { transform: 'translateX(220%)' } },
        rise: { '0%': { opacity: '0', transform: 'translateY(6px)' }, '100%': { opacity: '1', transform: 'translateY(0)' } },
      },
      animation: {
        blink: 'blink 1.1s ease-in-out infinite',
        pulseRing: 'pulseRing 1.6s ease-out infinite',
        sweep: 'sweep 2.2s linear infinite',
        rise: 'rise 0.18s ease-out both',
      },
    },
  },
  plugins: [],
};
