import nextVitals from 'eslint-config-next/core-web-vitals'

const config = [
  { ignores: ['.next/**', 'next-env.d.ts'] },
  ...nextVitals,
  {
    rules: {
      // Pages clear old data in an effect when the workspace changes. That is
      // intended, and only costs one extra render.
      'react-hooks/set-state-in-effect': 'warn',
    },
  },
]

export default config
