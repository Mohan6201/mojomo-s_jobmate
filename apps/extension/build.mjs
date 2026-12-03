import { copyFile } from 'node:fs/promises';

await Promise.all(['manifest.json', 'popup.html', 'popup.css'].map((name) => copyFile(name, 'dist/' + name)));
