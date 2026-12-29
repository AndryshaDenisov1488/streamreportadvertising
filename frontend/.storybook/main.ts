import path from 'node:path'
import { fileURLToPath } from 'node:url'

import type { StorybookConfig } from '@storybook/react-vite'
import { mergeConfig } from 'vite'

const dirname = path.dirname(fileURLToPath(import.meta.url))

const config: StorybookConfig = {
  stories: ['../src/**/*.stories.@(ts|tsx)'],
  framework: {
    name: '@storybook/react-vite',
    options: {},
  },
  async viteFinal(viteConfig) {
    // The component preview must not install the application's service worker.
    const plugins = viteConfig.plugins?.flat().filter(
      (plugin) => !plugin || !('name' in plugin) || !plugin.name.startsWith('vite-plugin-pwa'),
    )
    return mergeConfig({ ...viteConfig, plugins }, {
      resolve: {
        alias: { '@': path.resolve(dirname, '../src') },
      },
    })
  },
}
export default config
