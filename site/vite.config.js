import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

function normalizeBase(publicUrl) {
  if (!publicUrl) {
    return '/';
  }
  const withLeadingSlash = publicUrl.startsWith('/') ? publicUrl : `/${publicUrl}`;
  return withLeadingSlash.endsWith('/') ? withLeadingSlash : `${withLeadingSlash}/`;
}

export default defineConfig({
  plugins: [react()],
  base: normalizeBase(process.env.PUBLIC_URL),
  envPrefix: ['VITE_', 'REACT_APP_'],
  build: {
    outDir: 'build',
    emptyOutDir: true,
  },
});
