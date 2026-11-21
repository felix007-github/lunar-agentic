module.exports = {
  testEnvironment: 'jsdom',
  testEnvironmentOptions: {
    customExportConditions: ['browser', 'development'],
  },
  testMatch: [
    '<rootDir>/src/modules/studio/editor/__tests__/**/*.spec.ts',
    '<rootDir>/src/modules/studio/editor/__tests__/**/*.spec.tsx',
  ],
  transform: {
    '^.+\\.tsx?$': [
      'ts-jest',
      {
        tsconfig: {
          target: 'ES2022',
          module: 'CommonJS',
          jsx: 'react-jsx',
          esModuleInterop: true,
          isolatedModules: true,
        },
        diagnostics: false,
      },
    ],
  },
  setupFilesAfterEnv: ['<rootDir>/test/editor-setup.cjs'],
  moduleNameMapper: {
    '^@studio/(.*)$': '<rootDir>/src/modules/studio/$1',
    '^@/(.*)$': '<rootDir>/src/$1',
  },
  clearMocks: true,
};
