import dns from 'dns';
import { execFile, execFileSync } from 'child_process';
import { join, dirname } from 'path';
import { fileURLToPath } from 'url';
import { createRequire } from 'module';

import { viteCommonjs } from '@originjs/vite-plugin-commonjs';
import legacy from '@vitejs/plugin-legacy';
import react from '@vitejs/plugin-react';
import tailwind from 'tailwindcss';
import autoprefixer from 'autoprefixer';
import { UserConfig, defineConfig, loadEnv } from 'vite';
import svgr from 'vite-plugin-svgr';
import viteTsConfigPaths from 'vite-tsconfig-paths';

// ESM-compatible __dirname and require
const __filename = fileURLToPath(import.meta.url);
const __dirname = dirname(__filename);
const require = createRequire(import.meta.url);

dns.setDefaultResultOrder('verbatim');

export default defineConfig(({ mode }): UserConfig => {
  const env = loadEnv(mode, process.cwd());
  // The backend that /api goes to; the frontend-dev container sets the Compose address.
  const apiProxyTarget = process.env.SIGMARAIL_API_PROXY_TARGET || 'http://localhost:5001';
  const git = (args: string[]) => {
    try { return execFileSync('git', args, { cwd: __dirname, encoding: 'utf8' }).trim(); }
    catch { return 'unknown'; }
  };
  const buildIdentity = {
    revision: env.SIGMARAIL_BUILD_REVISION || git(['rev-parse', 'HEAD']),
    branch: env.SIGMARAIL_BUILD_BRANCH || git(['branch', '--show-current']),
    source_tree: env.SIGMARAIL_BUILD_TREE || process.env.SIGMARAIL_BUILD_TREE || git(['rev-parse', '--show-toplevel']),
  };
  // The running build's identity, at /runtime/identity on the dev server and on preview (#734):
  // Studio's top bar reads it on every page load, so it never blocks the server (no execFileSync).
  const runIdentityCommand = (command: string, args: string[], timeout?: number) =>
    new Promise<string>((resolve, reject) => {
      execFile(command, args, { cwd: __dirname, encoding: 'utf8', timeout }, (error, stdout) =>
        error ? reject(error) : resolve(String(stdout).trim()),
      );
    });
  const runtimeIdentityHandler = (server: any) => async (_request: any, response: any) => {
    const address = server.httpServer?.address();
    let tailscale: unknown = { status: 'unavailable' };
    try {
      tailscale = JSON.parse(await runIdentityCommand('tailscale', ['serve', 'status', '--json'], 1500));
    } catch (error) {
      tailscale =
        (error as NodeJS.ErrnoException).code === 'ENOENT'
          ? { status: 'not checked', detail: "The tailscale command isn't available where this server runs." }
          : { status: 'unavailable', detail: error instanceof Error ? error.message : 'command failed' };
    }
    // The dev server serves the files as they are now, so its revision is read now, not at start.
    const live = { ...buildIdentity };
    if (!env.SIGMARAIL_BUILD_REVISION) live.revision = await runIdentityCommand('git', ['rev-parse', 'HEAD'], 5000).catch(() => live.revision);
    if (!env.SIGMARAIL_BUILD_BRANCH) live.branch = await runIdentityCommand('git', ['branch', '--show-current'], 5000).catch(() => live.branch);
    let dirty: boolean | undefined;
    try {
      dirty = Boolean(await runIdentityCommand('git', ['status', '--porcelain', '--untracked-files=no'], 5000));
    } catch {
      dirty = undefined;
    }
    response.statusCode = 200;
    response.setHeader('Content-Type', 'application/json');
    response.setHeader('Cache-Control', 'no-store');
    response.end(JSON.stringify({
      service: 'sigmarail-ui',
      ...live,
      dirty,
      process: { pid: process.pid, cwd: process.cwd(), port: typeof address === 'object' && address ? address.port : null },
      browser_origin: env.SIGMARAIL_RUNTIME_BROWSER_ORIGIN || null,
      tailscale,
    }));
  };
  const runtimeIdentityPlugin = {
    name: 'sigmarail-runtime-identity',
    configureServer(server: any) {
      server.middlewares.use('/runtime/identity', runtimeIdentityHandler(server));
    },
    configurePreviewServer(server: any) {
      server.middlewares.use('/runtime/identity', runtimeIdentityHandler(server));
    },
  };


  // expose .env as process.env instead of import.meta since jest does not import meta yet
  const envWithProcessPrefix = Object.entries(env).reduce((prev, [key, val]) => {
    return {
      ...prev,
      ['process.env.' + key]: `"${val}"`,
    };
  }, {});

  return {
    cacheDir: '../../node_modules/.vite/webapp',

    server: {
      port: 3000,
      host: 'localhost',
      allowedHosts: ['zechariah-untainting-unvolubly.ngrok-free.dev', 'turnip.tail850cb1.ts.net'],
      open: true,
      // Editing a test, story or e2e file must not reload every open page: those files aren't served,
      // and each reload refetches every module and API call in every reviewer's tab.
      watch: {
        ignored: ['**/*.test.*', '**/*.spec.*', '**/*.stories.*', '**/__tests__/**', '**/e2e/**'],
      },
      headers: {
        // Disable caching in development to prevent stale JavaScript
        'Cache-Control': 'no-store, no-cache, must-revalidate, proxy-revalidate',
        'Pragma': 'no-cache',
        'Expires': '0',
      },
      proxy: {
        '/api': {
          target: apiProxyTarget,
          changeOrigin: true,
          ws: true,
          cookieDomainRewrite: 'localhost',
          secure: false,
        },
        '/static/graphene_django': {
          target: apiProxyTarget,
          changeOrigin: true,
        },
      },
    },

    preview: {
      port: 4300,
      host: 'localhost',
    },

    define: { ...envWithProcessPrefix, __SIGMARAIL_BUILD__: JSON.stringify(buildIdentity) },

    css: {
      postcss: {
        plugins: [tailwind({ config: join(__dirname, 'tailwind.config.ts') }), autoprefixer()],
      },
    },

    plugins: [
      runtimeIdentityPlugin,
      legacy(),
      react(),
      viteTsConfigPaths({
        projects: ['../../tsconfig.base.json'],
      }),
      svgr({
        svgrOptions: { icon: true },
        include: ['**/*.svg', '**/*.svg?react'],
        exclude: [],
      }),
      viteCommonjs(),
    ],

    build: {
      outDir: 'build',
    },

    resolve: {
      // SigmaRail is a feature module in this webapp. Keep router context, just
      // like React context, on the single AppTension copy.
      dedupe: ['react', 'react-dom', 'react-router', 'react-router-dom'],
      // Vite 6: Default conditions changed - explicitly set if needed
      // Defaults are now: ['module', 'browser', 'development|production']
      conditions: ['module', 'browser', 'development', 'production'],
      alias: {
        'fs': require.resolve('rollup-plugin-node-builtins'),
        'path': require.resolve('rollup-plugin-node-builtins'),
      },
    },
  };
});
