import nx from '@nx/eslint-plugin';
import nxJson from './nx.json' with { type: 'json' };

export const nxBoundariesConfig = {
  plugins: {
    '@nx': nx,
  },
  rules: {
    '@nx/enforce-module-boundaries': [
      'error',
      {
        depConstraints: nxJson.depConstraints,
      },
    ],
  },
};
