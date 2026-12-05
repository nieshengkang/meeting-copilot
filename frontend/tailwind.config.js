/** @type {import('tailwindcss').Config} */
module.exports = {
  darkMode: 'class',
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      fontFamily: {
        sans: [
          '"Noto Sans SC"',
          'Inter',
          '"PingFang SC"',
          '"Segoe UI"',
          '"Microsoft YaHei UI"',
          'system-ui',
          '-apple-system',
          'sans-serif',
        ],
      },
      colors: {
        canvas: 'rgb(var(--bg-canvas-rgb) / <alpha-value>)',
        surface: 'rgb(var(--bg-surface-rgb) / <alpha-value>)',
        subtle: 'rgb(var(--bg-subtle-rgb) / <alpha-value>)',
        'brand-soft': 'rgb(var(--bg-brand-soft-rgb) / <alpha-value>)',
        callout: 'rgb(var(--bg-callout-rgb) / <alpha-value>)',
        'callout-border': 'rgb(var(--border-callout-rgb) / <alpha-value>)',
        'success-soft': 'rgb(var(--bg-success-soft-rgb) / <alpha-value>)',
        'warning-soft': 'rgb(var(--bg-warning-soft-rgb) / <alpha-value>)',
        'danger-soft': 'rgb(var(--bg-danger-soft-rgb) / <alpha-value>)',
        'border-danger-soft': 'rgb(var(--border-danger-soft-rgb) / <alpha-value>)',
        'speaker-teal': 'rgb(var(--speaker-teal-rgb) / <alpha-value>)',
        'speaker-purple': 'rgb(var(--speaker-purple-rgb) / <alpha-value>)',
        hairline: 'rgb(var(--border-hairline-rgb) / <alpha-value>)',
        'border-soft': 'rgb(var(--border-soft-rgb) / <alpha-value>)',
        'ink-primary': 'rgb(var(--text-primary-rgb) / <alpha-value>)',
        'ink-secondary': 'rgb(var(--text-secondary-rgb) / <alpha-value>)',
        'ink-muted': 'rgb(var(--text-muted-rgb) / <alpha-value>)',
        brand: {
          DEFAULT: 'rgb(var(--brand-primary-rgb) / <alpha-value>)',
          hover: 'rgb(var(--brand-hover-rgb) / <alpha-value>)',
          soft: 'rgb(var(--bg-brand-soft-rgb) / <alpha-value>)',
        },
        status: {
          success: 'rgb(var(--status-success-rgb) / <alpha-value>)',
          warning: 'rgb(var(--status-warning-rgb) / <alpha-value>)',
          danger: 'rgb(var(--status-danger-rgb) / <alpha-value>)',
        },
      },
      boxShadow: {
        soft: '0 1px 3px 0 rgba(31, 36, 41, 0.05)',
        card: '0 1px 3px 0 rgba(31, 36, 41, 0.05)',
        popover: '0 8px 24px rgba(31, 35, 41, 0.10)',
        hud: '0 12px 36px -2px rgba(31, 35, 41, 0.14), 0 2px 6px rgba(31, 35, 41, 0.06)',
        modal: '0 12px 32px rgba(31, 35, 41, 0.14)',
      },
      keyframes: {
        'mc-fade-in': {
          from: { opacity: '0' },
          to: { opacity: '1' },
        },
        'mc-zoom-in': {
          from: { opacity: '0', transform: 'scale(0.97)' },
          to: { opacity: '1', transform: 'scale(1)' },
        },
        'mc-slide-in-right': {
          from: { transform: 'translateX(100%)' },
          to: { transform: 'translateX(0)' },
        },
      },
      animation: {
        'mc-fade-in': 'mc-fade-in 140ms ease-out',
        'mc-zoom-in': 'mc-zoom-in 150ms ease-out',
        'mc-slide-in-right': 'mc-slide-in-right 200ms cubic-bezier(0.16, 1, 0.3, 1)',
      },
    },
  },
  plugins: [],
};
