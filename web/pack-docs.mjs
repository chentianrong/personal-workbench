import { copyFile, mkdir } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';

const source = new URL('./node_modules/swagger-ui-dist/', import.meta.url);
const destination = new URL('../src/personal_workbench/static/docs/', import.meta.url);
await mkdir(destination, { recursive: true });
await Promise.all(['swagger-ui.css', 'swagger-ui-bundle.js', 'LICENSE', 'NOTICE'].map(async name => {
  try {
    await copyFile(fileURLToPath(new URL(name, source)), fileURLToPath(new URL(name, destination)));
  } catch (error) {
    if (name !== 'NOTICE' || error.code !== 'ENOENT') throw error;
  }
}));
